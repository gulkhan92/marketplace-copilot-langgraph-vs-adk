"""Progressive backoff for failed logins, keyed by account and client address.

State is held in process memory. A deployment with several API processes needs a shared store;
the per-address rate limit (slowapi) has the same property. See docs/SECURITY.md."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class _Entry:
    failures: int
    last_failure: float


class LoginThrottle:
    def __init__(
        self,
        free_attempts: int = 3,
        base_seconds: float = 2.0,
        max_seconds: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = 10_000,
    ) -> None:
        self.free_attempts = free_attempts
        self.base_seconds = base_seconds
        self.max_seconds = max_seconds
        self.clock = clock
        self.max_entries = max_entries
        self._entries: dict[str, _Entry] = {}

    def _delay(self, failures: int) -> float:
        if failures < self.free_attempts:
            return 0.0
        return min(self.base_seconds * 2 ** (failures - self.free_attempts), self.max_seconds)

    def retry_after(self, key: str) -> float:
        """Seconds the caller must wait before another attempt, 0 when allowed."""
        entry = self._entries.get(key)
        if entry is None:
            return 0.0
        remaining = entry.last_failure + self._delay(entry.failures) - self.clock()
        return max(0.0, remaining)

    def record_failure(self, key: str) -> None:
        now = self.clock()
        if len(self._entries) >= self.max_entries:
            self._prune(now)
        entry = self._entries.get(key)
        if entry is None:
            self._entries[key] = _Entry(1, now)
        else:
            entry.failures += 1
            entry.last_failure = now

    def record_success(self, key: str) -> None:
        self._entries.pop(key, None)

    def reset(self) -> None:
        self._entries.clear()

    def _prune(self, now: float) -> None:
        stale = [k for k, e in self._entries.items() if now - e.last_failure > self.max_seconds * 2]
        for k in stale:
            del self._entries[k]
        if len(self._entries) >= self.max_entries:
            oldest = sorted(self._entries, key=lambda k: self._entries[k].last_failure)
            for k in oldest[: len(oldest) // 2]:
                del self._entries[k]
