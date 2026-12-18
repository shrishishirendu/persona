import asyncio
import unittest
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from rate_limit import RateLimit


class FakeEvents:
    """Minimal stand-in for the rate_limit_events collection."""

    def __init__(self):
        self.documents = []

    async def count_documents(self, query):
        since = query["at"]["$gte"]
        return sum(
            1
            for doc in self.documents
            if doc["key"] == query["key"] and doc["at"] >= since
        )

    async def insert_one(self, document):
        self.documents.append(dict(document))


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


class RateLimitTests(unittest.TestCase):
    def setUp(self):
        self.events = FakeEvents()
        self.clock = Clock()
        self.limit = RateLimit(
            scope="test",
            limit=3,
            window_seconds=60,
            collection=self.events,
            message="slow down",
            clock=self.clock,
        )

    def check(self, key="client-a"):
        asyncio.run(self.limit.check(key))

    def test_allows_up_to_limit_then_raises_429_without_recording(self):
        for _ in range(3):
            self.check()
        with self.assertRaises(HTTPException) as raised:
            self.check()
        self.assertEqual(raised.exception.status_code, 429)
        self.assertEqual(raised.exception.detail, "slow down")
        self.assertEqual(len(self.events.documents), 3)

    def test_window_slides_so_old_attempts_stop_counting(self):
        for _ in range(3):
            self.check()
        self.clock.advance(61)
        self.check()
        self.assertEqual(len(self.events.documents), 4)

    def test_keys_are_limited_independently(self):
        for _ in range(3):
            self.check("client-a")
        self.check("client-b")

    def test_stored_documents_hold_hashed_key_and_ttl_expiry(self):
        self.check("person@example.com")
        doc = self.events.documents[0]
        self.assertNotIn("person@example.com", doc["key"])
        self.assertEqual(len(doc["key"]), 64)
        self.assertEqual(doc["scope"], "test")
        self.assertEqual(doc["expires_at"] - doc["at"], timedelta(seconds=60))

    def test_same_key_in_different_scopes_does_not_collide(self):
        other = RateLimit("other", 3, 60, self.events, clock=self.clock)
        for _ in range(3):
            self.check("shared")
        asyncio.run(other.check("shared"))

    def test_rejects_non_positive_configuration(self):
        with self.assertRaises(ValueError):
            RateLimit("bad", 0, 60, self.events)


if __name__ == "__main__":
    unittest.main()
