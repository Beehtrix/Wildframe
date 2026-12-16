"""Journey-level fixtures."""

from __future__ import annotations

import os

import httpx
import pytest

from wfe2e import SETTINGS


@pytest.fixture(scope="session")
def auth_target(client):
    """(client, auth path prefix) for tests that PROVE a fix lands in auth-service.

    Default: the gateway. ``E2E_AUTH_DIRECT_URL=http://host:port`` points those tests at one extra auth-service
    instance (same database) instead, so a fix or a deliberate defect can be tried without touching the shared
    stack (used for the 'proven able to fail' runs in the PR; never set in CI).
    """
    direct = os.environ.get("E2E_AUTH_DIRECT_URL")
    if not direct:
        yield client, "/auth/api/v1/auth"
        return
    with httpx.Client(base_url=direct.rstrip("/"), timeout=SETTINGS.request_timeout) as c:
        yield c, "/api/v1/auth"
