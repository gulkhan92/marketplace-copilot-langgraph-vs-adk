"""Concurrency control. A single local model server runs one request at a time, so runs wait in
a bounded queue. A client sees its place (`queued` event), a full queue is refused at once, and a
wait that exceeds the timeout ends the run. Per user rate limits are separate."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque


class QueueFullError(Exception):
    """The queue is full; try again later."""


class QueueTimeoutError(Exception):
    """The run waited too long for a free slot."""


class RunGate:
    def __init__(self, max_concurrent: int = 1, max_queue: int = 8) -> None:
        self.max_concurrent = max_concurrent
        self.max_queue = max_queue
        self._sem = asyncio.Semaphore(max_concurrent)
        self.running = 0
        self.waiting = 0

    def would_overflow(self) -> bool:
        return self._sem.locked() and self.waiting >= self.max_queue

    def position(self) -> tuple[int, int]:
        """(place in the queue, runs ahead including the running ones) a new run would get."""
        if not self._sem.locked():
            return 1, 0
        return self.waiting + 1, self.waiting + self.running

    async def acquire(self, timeout: float) -> None:
        if self._sem.locked():
            if self.waiting >= self.max_queue:
                raise QueueFullError
            self.waiting += 1
            try:
                async with asyncio.timeout(timeout):
                    await self._sem.acquire()
            except TimeoutError as exc:
                raise QueueTimeoutError from exc
            finally:
                self.waiting -= 1
        else:
            await self._sem.acquire()
        self.running += 1

    def release(self) -> None:
        self.running -= 1
        self._sem.release()


class UserRateLimiter:
    """Sliding window per user, in memory. It protects the model server from one account; the
    per address limits of the other endpoints stay with slowapi."""

    def __init__(self, per_minute: int, window_seconds: float = 60.0) -> None:
        self.per_minute = per_minute
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> float | None:
        """Records a hit. Returns None when allowed, else the seconds until the next slot."""
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.per_minute:
            return max(0.1, self.window - (now - hits[0]))
        hits.append(now)
        return None

    def reset(self) -> None:
        self._hits.clear()
