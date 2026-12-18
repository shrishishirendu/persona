"""Idempotent database migration: match dedupe and every index the app relies on.

Moved out of the FastAPI startup hook (ARCHITECTURE.md A5) so cold starts do no
database maintenance. Safe to run any number of times: dedupe only touches
duplicate groups, and create_index is a no-op when the same index exists.

Run after a deploy that adds or changes an index, and once on any new database:

    cd backend
    python -m scripts.migrate            # or: python scripts/migrate.py
    python -m scripts.migrate --dry-run  # report duplicates, change nothing
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

if __package__ in (None, ""):
    # Allow `python scripts/migrate.py` as well as `python -m scripts.migrate`.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def deduplicate_match_documents(matches_collection, *, dry_run: bool = False) -> int:
    """Keep the newest match per (job_id, candidate_id); return how many were removed."""
    pipeline = [
        {"$sort": {"updated_at": -1, "created_at": -1}},
        {
            "$group": {
                "_id": {"job_id": "$job_id", "candidate_id": "$candidate_id"},
                "keep_id": {"$first": "$_id"},
                "ids": {"$push": "$_id"},
                "count": {"$sum": 1},
            }
        },
        {"$match": {"count": {"$gt": 1}}},
    ]

    removed = 0
    async for group in await matches_collection.aggregate(pipeline):
        duplicate_ids = [match_id for match_id in group["ids"] if match_id != group["keep_id"]]
        if not duplicate_ids:
            continue
        removed += len(duplicate_ids)
        if not dry_run:
            await matches_collection.delete_many({"_id": {"$in": duplicate_ids}})
    return removed


def index_specs(collections: dict) -> list[tuple]:
    """(collection, keys, options) for every index the app relies on."""
    return [
        (
            collections["matches"],
            [("job_id", 1), ("candidate_id", 1)],
            {"unique": True, "name": "unique_job_candidate_match"},
        ),
        (
            collections["generated_profiles"],
            [("match_id", 1)],
            {"unique": True, "name": "unique_profile_match"},
        ),
        (
            collections["recruiter_users"],
            [("email_normalized", 1)],
            {"unique": True, "name": "unique_recruiter_email"},
        ),
        (
            collections["password_reset_tokens"],
            [("token_hash", 1)],
            {"unique": True, "name": "unique_password_reset_token"},
        ),
        (
            collections["password_reset_tokens"],
            [("expires_at", 1)],
            {"expireAfterSeconds": 0, "name": "expire_password_reset_tokens"},
        ),
        (
            collections["rate_limit_events"],
            [("key", 1), ("at", 1)],
            {"name": "rate_limit_key_at"},
        ),
        (
            collections["rate_limit_events"],
            [("expires_at", 1)],
            {"expireAfterSeconds": 0, "name": "expire_rate_limit_events"},
        ),
    ]


async def ensure_indexes(collections: dict) -> list[str]:
    created = []
    for collection, keys, options in index_specs(collections):
        created.append(await collection.create_index(keys, **options))
    return created


async def run(collections: dict, *, dry_run: bool = False) -> dict:
    # Dedupe first: the unique match index cannot be built while duplicates exist.
    removed = await deduplicate_match_documents(collections["matches"], dry_run=dry_run)
    indexes = [] if dry_run else await ensure_indexes(collections)
    return {"duplicate_matches_removed": removed, "indexes": indexes}


def default_collections() -> dict:
    import db

    return {
        "matches": db.matches_collection,
        "generated_profiles": db.generated_profiles_collection,
        "recruiter_users": db.recruiter_users_collection,
        "password_reset_tokens": db.password_reset_tokens_collection,
        "rate_limit_events": db.rate_limit_events_collection,
    }


async def _main(dry_run: bool) -> dict:
    import db

    try:
        return await run(default_collections(), dry_run=dry_run)
    finally:
        await db.mongo_client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Dedupe matches and ensure MongoDB indexes")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="count duplicate matches without deleting anything or creating indexes",
    )
    args = parser.parse_args()
    result = asyncio.run(_main(args.dry_run))
    mode = "dry-run" if args.dry_run else "migration"
    removed_label = "would remove" if args.dry_run else "removed"
    print(f"[{mode}] duplicate matches {removed_label}: {result['duplicate_matches_removed']}")
    for name in result["indexes"]:
        print(f"[{mode}] index ensured: {name}")


if __name__ == "__main__":
    main()
