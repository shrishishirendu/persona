"""Rate limits shared across serverless instances, stored in MongoDB (ARCHITECTURE.md A7).

Each allowed attempt is one document in the ``rate_limit_events`` collection. A
TTL index on ``expires_at`` (created by ``scripts/migrate.py``) removes old
attempts; queries only count attempts inside the window, so limits stay correct
even before the TTL monitor has run.

Keys are stored as SHA-256 hashes so the collection holds no emails, IPs or
interview tokens.
"""

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from fastapi import HTTPException

RATE_LIMIT_COLLECTION_NAME = "rate_limit_events"


def _hash_key(scope: str, key: str) -> str:
    return hashlib.sha256(f"{scope}:{key}".encode("utf-8")).hexdigest()


class RateLimit:
    """Sliding-window limit: at most ``limit`` attempts per key in ``window_seconds``.

    A blocked attempt is not recorded, so a caller who waits out the window is
    let back in rather than being locked out indefinitely.
    """

    def __init__(
        self,
        scope: str,
        limit: int,
        window_seconds: int,
        collection,
        message: str = "Too many requests. Please try again later.",
        clock: Optional[Callable[[], datetime]] = None,
    ):
        if limit < 1 or window_seconds < 1:
            raise ValueError("limit and window_seconds must be positive")
        self.scope = scope
        self.limit = limit
        self.window = timedelta(seconds=window_seconds)
        self.collection = collection
        self.message = message
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    async def check(self, key: str) -> None:
        """Record an attempt for ``key`` or raise HTTP 429 if the limit is reached."""
        now = self._clock()
        hashed = _hash_key(self.scope, key)
        recent = await self.collection.count_documents(
            {"key": hashed, "at": {"$gte": now - self.window}}
        )
        if recent >= self.limit:
            raise HTTPException(429, self.message)
        await self.collection.insert_one(
            {
                "key": hashed,
                "scope": self.scope,
                "at": now,
                "expires_at": now + self.window,
            }
        )
