"""wait_until: the only way a test waits. No time.sleep in tests."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, TypeVar

from .settings import SETTINGS

T = TypeVar("T")


def _log_tails(services: Iterable[str], lines: int = 6) -> str:
    out = []
    for svc in services:
        path = Path(SETTINGS.log_dir) / f"{svc}.log"
        if path.is_file():
            tail = path.read_text(errors="replace").splitlines()[-lines:]
            out.append(f"--- tail of {path} ---\n" + "\n".join(line[:240] for line in tail))
    return "\n".join(out)


def wait_until(
    predicate: Callable[[], T],
    timeout: float | None,
    desc: str,
    *,
    interval: float = 0.5,
    logs: Iterable[str] = (),
) -> T:
    """Poll ``predicate`` until it returns a truthy value, and return that value.

    Raises AssertionError naming ``desc``, the budget, the last value and the last
    exception when the deadline passes, so a red run says WHICH hop never completed.
    ``timeout=None`` uses the suite's hop budget (E2E_HOP_TIMEOUT, default 30 s).
    ``logs`` names host-stack services whose log tails are appended to the failure.
    Exceptions raised by the predicate are treated as "not yet" and reported at the end.
    """
    budget = SETTINGS.hop_timeout if timeout is None else timeout
    deadline = time.monotonic() + budget
    last_value: Any = None
    last_exc: BaseException | None = None
    attempts = 0
    while True:
        attempts += 1
        try:
            last_value = predicate()
            last_exc = None
            if last_value:
                return last_value
        except Exception as exc:  # noqa: BLE001 - a predicate that is not ready may raise anything
            last_exc = exc
        if time.monotonic() >= deadline:
            break
        time.sleep(interval)
    msg = (
        f"timed out after {budget:g}s ({attempts} attempts) waiting for: {desc}\n"
        f"  last value: {last_value!r}\n  last error: {last_exc!r}"
    )
    tails = _log_tails(logs)
    if tails:
        msg += "\n" + tails
    raise AssertionError(msg)
