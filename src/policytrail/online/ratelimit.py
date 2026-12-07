"""Per-client sliding-window rate limit for ``/api/timeline`` (protects the free Groq quota).

Requests answered from the in-memory cache are not counted.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, per_minute: int, window: float = 60.0, clock=time.monotonic):
        self.limit, self.window, self.clock = per_minute, window, clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, client: str, cached: bool = False) -> float | None:
        """None = allowed (and counted); otherwise seconds until the client may try again."""
        if cached:
            return None
        now = self.clock()
        with self._lock:
            q = self._hits[client]
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= self.limit:
                return self.window - (now - q[0])
            q.append(now)
            return None
