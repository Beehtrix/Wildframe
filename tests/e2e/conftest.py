"""Fixtures for the real-stack E2E suite. See tests/e2e/README.md.

There is NO skip path here. If the stack is not up, the session ends with a non-zero
exit and a message that says what to start. (tests/integration/conftest.py skips
instead, which turns a dead stack into a green run; this suite must never do that.)
"""

from __future__ import annotations

import httpx
import pytest

from wfe2e import SETTINGS, E2EUser, new_user
from wfe2e.preflight import check_stack


def pytest_sessionstart(session: pytest.Session) -> None:
    problems = check_stack()
    if problems:
        bullet = "\n  - ".join(problems)
        pytest.exit(
            "E2E PREFLIGHT FAILED: the stack these tests need is not available. Nothing was run.\n"
            f"  - {bullet}\n\n"
            f"Settings: {SETTINGS.describe()}\n"
            "Start the host stack:  scripts/e2e-hoststack.sh up   (see scripts/README.md)\n"
            "or point the suite elsewhere with E2E_BASE_URL / E2E_DB_DSN_<SVC> / E2E_ES_URL / E2E_MAILPIT_URL "
            "(see tests/e2e/README.md).",
            returncode=2,
        )


@pytest.fixture(scope="session")
def client() -> httpx.Client:
    """httpx client bound to the gateway. TLS is verified against the dev cert (see wfe2e.settings)."""
    with httpx.Client(
        base_url=SETTINGS.base_url,
        verify=SETTINGS.tls_verify,
        timeout=SETTINGS.request_timeout,
        follow_redirects=False,
    ) as c:
        yield c


@pytest.fixture()
def unique_user():
    """Factory: ``unique_user()`` -> a fresh E2EUser. Call it as often as the test needs identities."""

    def factory(tag: str = "user") -> E2EUser:
        return new_user(tag)

    return factory
