import asyncio
import unittest

from scripts import migrate


class FakeCursor:
    def __init__(self, documents):
        self.documents = list(documents)

    def __aiter__(self):
        self._iter = iter(self.documents)
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration:
            raise StopAsyncIteration


class FakeCollection:
    def __init__(self, name, events, groups=()):
        self.name = name
        self.events = events
        self.groups = groups
        self.indexes = {}

    async def aggregate(self, pipeline):
        # PyMongo async: aggregate() is a coroutine returning a cursor.
        self.events.append((self.name, "aggregate"))
        return FakeCursor(self.groups)

    async def delete_many(self, query):
        self.events.append((self.name, "delete_many", tuple(query["_id"]["$in"])))

    async def create_index(self, keys, **options):
        self.events.append((self.name, "create_index", options["name"]))
        self.indexes[options["name"]] = (keys, options)
        return options["name"]


def build(events, groups=()):
    return {
        "matches": FakeCollection("matches", events, groups),
        "generated_profiles": FakeCollection("generated_profiles", events),
        "recruiter_users": FakeCollection("recruiter_users", events),
        "password_reset_tokens": FakeCollection("password_reset_tokens", events),
        "rate_limit_events": FakeCollection("rate_limit_events", events),
    }


DUPLICATES = [
    {"_id": {"job_id": "j1", "candidate_id": "c1"}, "keep_id": "m3", "ids": ["m3", "m1", "m2"], "count": 3},
    {"_id": {"job_id": "j2", "candidate_id": "c2"}, "keep_id": "m5", "ids": ["m5", "m4"], "count": 2},
]


class MigrateTests(unittest.TestCase):
    def test_dedupe_runs_before_unique_index_and_keeps_newest(self):
        events = []
        result = asyncio.run(migrate.run(build(events, DUPLICATES)))

        self.assertEqual(result["duplicate_matches_removed"], 3)
        deletes = [e for e in events if e[1] == "delete_many"]
        self.assertEqual(deletes, [("matches", "delete_many", ("m1", "m2")), ("matches", "delete_many", ("m4",))])
        first_index = next(i for i, e in enumerate(events) if e[1] == "create_index")
        last_delete = max(i for i, e in enumerate(events) if e[1] == "delete_many")
        self.assertLess(last_delete, first_index)

    def test_dry_run_changes_nothing(self):
        events = []
        result = asyncio.run(migrate.run(build(events, DUPLICATES), dry_run=True))
        self.assertEqual(result["duplicate_matches_removed"], 3)
        self.assertEqual(result["indexes"], [])
        self.assertFalse([e for e in events if e[1] in {"delete_many", "create_index"}])

    def test_creates_every_index_the_startup_hook_used_to_plus_rate_limit_ttl(self):
        collections = build([])
        names = asyncio.run(migrate.run(collections))["indexes"]
        self.assertEqual(
            set(names),
            {
                "unique_job_candidate_match",
                "unique_profile_match",
                "unique_recruiter_email",
                "unique_password_reset_token",
                "expire_password_reset_tokens",
                "rate_limit_key_at",
                "expire_rate_limit_events",
            },
        )
        _keys, ttl = collections["rate_limit_events"].indexes["expire_rate_limit_events"]
        self.assertEqual(ttl["expireAfterSeconds"], 0)
        _keys, unique = collections["matches"].indexes["unique_job_candidate_match"]
        self.assertTrue(unique["unique"])

    def test_second_run_is_a_no_op_for_data(self):
        events = []
        asyncio.run(migrate.run(build(events, [])))
        asyncio.run(migrate.run(build(events, [])))
        self.assertFalse([e for e in events if e[1] == "delete_many"])

    def test_startup_hook_no_longer_creates_indexes_or_dedupes(self):
        from pathlib import Path

        source = Path(__file__).with_name("main.py").read_text(encoding="utf-8")
        self.assertNotIn("create_index(", source)
        self.assertNotIn("deduplicate_match_documents", source)


if __name__ == "__main__":
    unittest.main()
