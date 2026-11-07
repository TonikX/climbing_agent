"""Import named indoor climbing venues from OpenStreetMap (ODbL)."""
import argparse
import asyncio
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
import json
from math import asin, cos, radians, sin, sqrt
import re
import sys
import unicodedata
from urllib.parse import urlencode
from urllib.request import Request, urlopen


COUNTRIES = {"RU": "Russia", "TR": "Turkey"}
SOURCE = "openstreetmap"
LICENSE = "https://www.openstreetmap.org/copyright"
ENDPOINT = "https://maps.mail.ru/osm/tools/overpass/api/interpreter"
GYM_NAME = re.compile(r"скалодром\s+\S|центр\s+скалолазания|скалолазный\s+центр|boulder\s*gym|climbing\s*gym|tırmanış\s+(evi|salonu)|tırmanma\s+salonu", re.IGNORECASE)


@dataclass(frozen=True)
class Gym:
    key: str
    name: str
    country: str
    city: str | None
    region: str | None
    latitude: Decimal
    longitude: Decimal


def fetch(endpoint):
    snapshot = {}
    for country in COUNTRIES:
        # A small thematic result, one bounded query per country.
        query = f'''[out:json][timeout:60];
area["ISO3166-1"="{country}"]["admin_level"="2"]->.country;
nwr["sport"="climbing"]["name"](area.country);
out center;'''
        request = Request(endpoint + "?" + urlencode({"data": query}), headers={
            "User-Agent": "ClimbingJournal-GymCatalog/1.0 (+https://132-243-114-242.sslip.io/)",
            "Accept": "application/json",
        })
        with urlopen(request, timeout=90) as response:
            result = json.load(response)
        if result.get("remark") or not result.get("elements"):
            raise ValueError(f"Incomplete Overpass response for {country}")
        snapshot[country] = result["elements"]
    return snapshot


def gym_from_element(element, country):
    tags = element.get("tags", {})
    name = tags.get("name", "").strip()
    if ("climbing" not in {sport.strip() for sport in tags.get("sport", "").split(";")}
            or tags.get("natural") or tags.get("indoor") == "no"
            or tags.get("leisure") == "pitch"
            or tags.get("climbing") in {"area", "crag", "route", "boulder", "route_bottom", "route_top"}
            or any(tags.get(key) for key in ("abandoned", "disused", "demolished", "abandoned:sport", "disused:sport"))):
        return None
    indoor = (tags.get("indoor") == "yes" or tags.get("leisure") == "sports_hall"
              or tags.get("building") not in (None, "no", "roof", "construction")
              or any(key.startswith("climbing:") and key.endswith(":indoor") and value not in ("no", "0")
                     for key, value in tags.items()))
    facility = (tags.get("leisure") in ("sports_centre", "fitness_centre") and (tags.get("website") or tags.get("contact:website") or GYM_NAME.search(name)))
    indoor = indoor or (tags.get("outdoor") != "yes" and (facility or GYM_NAME.search(name)))
    point = element.get("center", element)
    if not indoor or not name or len(name) > 200 or "lat" not in point or "lon" not in point:
        return None
    if element.get("type") not in ("node", "way", "relation") or type(element.get("id")) is not int:
        return None
    lat, lon = Decimal(str(point["lat"])), Decimal(str(point["lon"]))
    if not lat.is_finite() or not lon.is_finite() or abs(lat) > 90 or abs(lon) > 180:
        return None
    return Gym(f"{element['type']}/{element['id']}", name, country,
               (tags.get("addr:city") or tags.get("addr:town") or "").strip()[:200] or None,
               (tags.get("addr:region") or tags.get("addr:state") or "").strip()[:200] or None,
               round(lat, 6), round(lon, 6))


def normalized(name):
    return "".join(char for char in unicodedata.normalize("NFKD", name.casefold()) if char.isalnum())


def nearby(first, second):
    lat1, lon1, lat2, lon2 = map(radians, (first.latitude, first.longitude, second.latitude, second.longitude))
    distance = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 12_742_000 * asin(min(1, sqrt(distance))) <= 100


def collect(snapshot):
    if set(snapshot) != set(COUNTRIES):
        raise ValueError("The snapshot must cover Russia and Turkey")
    groups = {}
    reviewed = {}
    seen = set()
    for code, country in COUNTRIES.items():
        candidates = [gym for item in snapshot[code] if (gym := gym_from_element(item, country))]
        if not candidates:
            raise ValueError(f"No confirmed indoor candidates in {code}")
        reviewed[code] = {"fetched": len(snapshot[code]), "indoor_candidates": len(candidates)}
        for gym in sorted(candidates, key=lambda gym: (not bool(gym.city), gym.key.startswith("node/"), gym.key)):
            if gym.key in seen:
                continue
            seen.add(gym.key)
            namesakes = groups.setdefault((code, normalized(gym.name)), [])
            group = next((entry for entry in namesakes if nearby(entry[0], gym)), None)
            if group is None:
                namesakes.append([gym])
            else:
                group.append(gym)
    return [group for namesakes in groups.values() for group in namesakes], reviewed


async def import_gyms(groups, apply):
    from sqlalchemy import select, text

    from app.db import SessionFactory
    from app.models import ExternalRef, Location

    counts = {country: Counter() for country in COUNTRIES.values()}
    async with SessionFactory() as session:
        if not await session.scalar(text("SELECT pg_try_advisory_xact_lock(718394139490)")):
            raise RuntimeError("Another OSM gym import is running")
        refs = (await session.scalars(select(ExternalRef).where(
            ExternalRef.system == SOURCE, ExternalRef.entity_type == "location"))).all()
        by_key = {ref.external_id: ref for ref in refs}
        for group in groups:
            gym = group[0]
            saved = {by_key[entry.key].location_id for entry in group if entry.key in by_key}
            if len(saved) > 1:
                counts[gym.country]["conflicts"] += 1
                continue
            item = await session.get(Location, next(iter(saved))) if saved else None
            if saved and (not item or item.type != "gym" or item.visibility != "public" or item.owner_id is not None):
                raise ValueError("Refusing to modify a non-public gym")
            values = {"name": gym.name, "country": gym.country,
                      "latitude": gym.latitude, "longitude": gym.longitude}
            if gym.city:
                values["city"] = gym.city
            if gym.region:
                values["region"] = gym.region
            if item and item.gym_details_source:
                # A later map import should not undo reviewed branch names or cities.
                values.pop("name", None)
                if item.city:
                    values.pop("city", None)
            if not item:
                counts[gym.country]["created"] += 1
                if apply:
                    item = Location(type="gym", visibility="public", **values)
                    session.add(item)
                    await session.flush()
            else:
                changed = any(getattr(item, key) != value for key, value in values.items())
                counts[gym.country]["updated" if changed else "unchanged"] += 1
                if apply:
                    for key, value in values.items():
                        setattr(item, key, value)
            if apply:
                session.add_all(ExternalRef(system=SOURCE, entity_type="location", external_id=entry.key,
                                            url=f"https://www.openstreetmap.org/{entry.key}", location_id=item.id)
                                for entry in group if entry.key not in by_key)
        if apply:
            await session.commit()
        else:
            await session.rollback()
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fetch", action="store_true", help="Write the source snapshot as JSON to stdout")
    mode.add_argument("--dry-run", action="store_true", help="Review a snapshot from stdin without writing")
    mode.add_argument("--apply", action="store_true", help="Import a reviewed snapshot from stdin")
    parser.add_argument("--endpoint", default=ENDPOINT)
    args = parser.parse_args()
    if args.fetch:
        print(json.dumps(fetch(args.endpoint)))
        return
    groups, reviewed = collect(json.load(sys.stdin))
    counts = asyncio.run(import_gyms(groups, args.apply))
    report = {"mode": "apply" if args.apply else "dry-run", "license": LICENSE, "source": reviewed,
              "changes": counts, "examples": {country: [g[0].name for g in groups if g[0].country == country][:10]
                                             for country in COUNTRIES.values()}}
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
