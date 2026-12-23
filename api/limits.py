"""Allow each visitor 10 questions a minute. The counts are kept in memory only."""

import os
import time
from collections import deque
from collections.abc import Callable
from threading import Lock

from fastapi import Request

QUESTIONS, SECONDS = 10, 60
MAX_VISITORS = 5000  # enough for a demo, and small in memory


class Limiter:
    """Counts the questions of each visitor in the last minute."""

    def __init__(
        self,
        questions: int = QUESTIONS,
        seconds: float = SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.questions, self.seconds, self.clock = questions, seconds, clock
        self.asked: dict[str, deque[float]] = {}
        self.lock = Lock()

    def allow(self, visitor: str) -> bool:
        """Count one question, or return False if the visitor must wait."""
        now = self.clock()
        with self.lock:
            if len(self.asked) >= MAX_VISITORS:
                self._forget_old(now)
            times = self.asked.setdefault(visitor, deque())
            while times and now - times[0] >= self.seconds:
                times.popleft()
            if len(times) >= self.questions:
                return False
            times.append(now)
            return True

    def _forget_old(self, now: float) -> None:
        fresh = {v: t for v, t in self.asked.items() if t and now - t[-1] < self.seconds}
        # If thousands are active at once, start again rather than let memory grow.
        self.asked = fresh if len(fresh) < MAX_VISITORS else {}


def visitor_of(request: Request) -> str:
    """Return the visitor's address.

    On Render, every request comes from Render's proxy, which puts the visitor's address
    first in X-Forwarded-For. Anywhere else a visitor could write that header themselves,
    so it is ignored. Render sets the variable RENDER.
    """
    if os.environ.get("RENDER"):
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded[:64]
    return request.client.host if request.client else "unknown"
