"""Sliding-window rate limiter for login attempts (P6-T02)."""

import threading
import time


class LoginRateLimiter:
    """In-memory sliding-window limiter over a bounded key set.

    Fails closed: unknown keys start with an empty window. Stale entries are
    pruned on access so memory stays bounded by recent activity.
    """

    def __init__(self, max_attempts=5, window_seconds=300, now=None, max_keys=1024):
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1.")
        if window_seconds < 1:
            raise ValueError("window_seconds must be at least 1.")
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._now = now or time.time
        self._hits = {}
        self._lock = threading.Lock()

    def allow(self, key):
        """Record an attempt for ``key``; return True if it is within the limit."""
        with self._lock:
            now = self._now()
            recent = [
                t for t in self._hits.get(key, [])
                if now - t < self.window_seconds
            ]
            if len(recent) >= self.max_attempts:
                self._hits[key] = recent
                self._prune(now)
                return False
            recent.append(now)
            self._hits[key] = recent
            self._prune(now)
            return True

    def _prune(self, now):
        stale = [key for key, times in self._hits.items() if not times or now - times[-1] >= self.window_seconds]
        for key in stale:
            del self._hits[key]
        if len(self._hits) > self.max_keys:
            # Evict oldest keys first to bound memory.
            ordered = sorted(self._hits.items(), key=lambda item: item[1][-1])
            for key, _ in ordered[: len(self._hits) - self.max_keys]:
                del self._hits[key]
