"""Sweep unreferenced training objects. Dry run by default; --apply deletes them.

Run as a maintenance job using control DB credentials, never an HTTP endpoint.
"""
import argparse
import asyncio
from datetime import UTC, datetime, timedelta
from sqlalchemy import or_, select
from app.db import ControlSessionFactory, control_engine
from app.models import TrainingPhoto
from app.photo_storage import get_store, PREFIX


async def sweep(apply=False):
    store = get_store()
    cursor = None
    scanned = removed = 0
    cutoff = datetime.now(UTC) - timedelta(hours=24)
    while True:
        args = {"Bucket": store.bucket, "Prefix": PREFIX, "MaxKeys": 200}
        if cursor:
            args["ContinuationToken"] = cursor
        page = await asyncio.to_thread(store.client.list_objects_v2, **args)
        candidates = [o["Key"] for o in page.get("Contents", []) if o["LastModified"] < cutoff]
        async with ControlSessionFactory() as session:
            rows = (await session.execute(select(TrainingPhoto.object_key, TrainingPhoto.thumbnail_key).where(
                or_(TrainingPhoto.object_key.in_(candidates), TrainingPhoto.thumbnail_key.in_(candidates))))).all()
        referenced = {key for row in rows for key in row}
        unused = [key for key in candidates if key not in referenced]
        if apply and unused:
            await asyncio.to_thread(store.delete, unused)
        scanned += len(page.get("Contents", []))
        removed += len(unused)
        if not page.get("IsTruncated"):
            break
        cursor = page["NextContinuationToken"]
    print(f"scanned={scanned} unreferenced={removed} deleted={removed if apply else 0}")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        await sweep(args.apply)
    finally:
        await control_engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
