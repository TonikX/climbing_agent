"""Apply reviewed city, address and website data to existing public OSM gyms."""
import argparse
import asyncio
from collections import Counter
import json
import sys
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, TypeAdapter
from sqlalchemy import select, text

from app.db import SessionFactory
from app.models import ExternalRef, Location
from app.osm_gyms import SOURCE


class Details(BaseModel):
    model_config = ConfigDict(extra="forbid")
    osm_id: str = Field(pattern=r"^(node|way|relation)/[1-9][0-9]*$")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    city: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)] | None = None
    website: HttpUrl | None = None
    closed: bool | None = None
    source_url: HttpUrl


async def enrich(details: list[Details], apply: bool):
    keys = {entry.osm_id for entry in details}
    if not keys or len(keys) != len(details):
        raise ValueError("Gym details must include distinct source IDs")
    async with SessionFactory() as session:
        if not await session.scalar(text("SELECT pg_try_advisory_xact_lock(718394139490)")):
            raise RuntimeError("Another OSM gym import is running")
        rows = await session.execute(select(ExternalRef.external_id, Location).join(
            Location, Location.id == ExternalRef.location_id).where(
            ExternalRef.system == SOURCE, ExternalRef.entity_type == "location", ExternalRef.external_id.in_(keys),
            Location.type == "gym", Location.visibility == "public", Location.owner_id.is_(None),
        ).order_by(Location.id).with_for_update(of=Location))
        gyms = dict(rows.all())
        if keys != set(gyms):
            raise ValueError(f"Unknown public OSM gym IDs: {sorted(keys - set(gyms))}")
        if len({gym.id for gym in gyms.values()}) != len(keys):
            raise ValueError("Multiple detail rows refer to the same gym")
        counts = Counter()
        for entry in details:
            gym = gyms[entry.osm_id]
            values = entry.model_dump(mode="json", exclude_none=True, exclude={"osm_id", "source_url", "closed"})
            values["gym_details_source"] = str(entry.source_url)
            if entry.closed is not None:
                values["gym_closed"] = entry.closed
            counts["updated" if any(getattr(gym, key) != value for key, value in values.items()) else "unchanged"] += 1
            counts.update(key for key in ("city", "address", "website") if values.get(key) or getattr(gym, key))
            if apply:
                for key, value in values.items():
                    setattr(gym, key, value)
        if apply:
            await session.commit()
        else:
            await session.rollback()
        return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write changes; by default only report them")
    args = parser.parse_args()
    details = TypeAdapter(list[Details]).validate_python(json.load(sys.stdin))
    print(json.dumps(asyncio.run(enrich(details, args.apply)), ensure_ascii=False))


if __name__ == "__main__":
    main()
