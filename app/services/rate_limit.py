"""A small in-memory sliding-window rate limiter (decision D17).

It lives in the process's memory, so it resets on restart and isn't shared between
instances. That's fine for one free Render instance and a "be polite to a free API" limit.
The login lock-out, which matters for security, is stored in the database instead.
"""

import threading
from collections import defaultdict, deque
from datetime import datetime, timedelta


class SlidingWindowLimiter:
    def __init__(self, limit: int, window: timedelta) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[object, deque[datetime]] = defaultdict(deque)
        # Route handlers run in a thread pool, so two requests can arrive at the same time.
        self._lock = threading.Lock()

    def allow(self, key: object, now: datetime) -> bool:
        """Record a hit for `key` and say whether it's within the limit."""
        with self._lock:
            hits = self._hits[key]
            # Forget hits that have slid out of the window.
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False  # refused hits are not recorded, so waiting always helps
            hits.append(now)
            return True
