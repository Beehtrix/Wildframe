"""A throttled key must reopen once its original window has elapsed (#1242).

``allow()`` used to run ``INCR`` and ``EXPIRE key window`` on every call. Once
a bucket was over its limit, every rejected request pushed the expiry forward,
so a client retrying the throttled flow stayed locked out for as long as it kept
trying. The TTL must be set only when the key is created, so the window stays
fixed and the bucket reopens after ``window_seconds``.
"""

import asyncio
import contextlib
from unittest.mock import patch

import pytest
from app.core import rate_limit

KEY = "registration:email:window-ttl@example.com"


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class _FakeServer:
    """Redis values plus absolute expiry times, with a controllable clock."""

    def __init__(self, clock: _FakeClock) -> None:
        self.clock = clock
        self.counts: dict[str, int] = {}
        self.expiry: dict[str, float] = {}

    def _live(self, key: str) -> bool:
        if key in self.expiry and self.clock() >= self.expiry[key]:
            self.counts.pop(key, None)
            self.expiry.pop(key, None)
        return key in self.counts

    def incr(self, key: str) -> int:
        self._live(key)
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    def expire(self, key: str, ttl: int, nx: bool = False) -> None:
        if key not in self.counts:
            return
        # EXPIRE key ttl NX sets the expiry only when the key has none.
        if nx and key in self.expiry:
            return
        self.expiry[key] = self.clock() + ttl


class _FakePipeline:
    def __init__(self, server: _FakeServer) -> None:
        self._server = server
        self._queued: list[tuple[str, str, int, bool]] = []

    async def __aenter__(self) -> "_FakePipeline":
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False

    def incr(self, key: str) -> None:
        self._queued.append(("incr", key, 0, False))

    def expire(self, key: str, ttl: int, nx: bool = False) -> None:
        self._queued.append(("expire", key, ttl, nx))

    async def execute(self) -> list[int]:
        results: list[int] = []
        for op, key, ttl, nx in self._queued:
            if op == "incr":
                results.append(self._server.incr(key))
            else:
                self._server.expire(key, ttl, nx=nx)
        self._queued.clear()
        return results


class _FakeClient:
    def __init__(self, server: _FakeServer) -> None:
        self._server = server

    def pipeline(self, transaction: bool = True) -> _FakePipeline:
        return _FakePipeline(self._server)

    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None) -> bool:
        return True


@pytest.fixture
def limiter(monkeypatch):
    clock = _FakeClock()
    server = _FakeServer(clock)
    client = _FakeClient(server)

    @contextlib.contextmanager
    def _patched():
        with patch.object(rate_limit, "_get_client", return_value=client):
            yield

    monkeypatch.setattr("app.core.rate_limit.time", lambda: clock.now, raising=False)
    return server, clock, _patched()


def test_bucket_reopens_after_original_window_despite_retries(limiter):
    """Calls at t=0,1,2 pass; calls at t=2.5 are throttled and must not extend
    the window, so the call when the original window ends at t=3 is allowed."""
    server, clock, guard = limiter
    with guard:
        results = []
        for t in (0.0, 1.0, 2.0, 2.5, 2.9, 3.0):
            clock.now = t
            results.append(asyncio.run(rate_limit.allow(KEY, max_requests=3, window_seconds=3)))
    assert results == [True, True, True, False, False, True]
