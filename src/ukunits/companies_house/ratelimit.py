import time
from collections import deque


class RateLimiter:
    """Sliding window: at most `max_calls` in any `period` seconds."""

    def __init__(self, max_calls: int, period: float):
        self.max_calls = max_calls
        self.period = period
        self._calls: deque[float] = deque()

    def wait(self) -> None:
        now = time.monotonic()
        while self._calls and now - self._calls[0] > self.period:
            self._calls.popleft()
        if len(self._calls) >= self.max_calls:
            time.sleep(max(self.period - (now - self._calls[0]) + 0.05, 0))
        self._calls.append(time.monotonic())
