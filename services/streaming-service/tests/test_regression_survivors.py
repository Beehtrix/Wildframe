"""Regression tests for faults that survived the Q2 mutation study (S10).

The maturity gate's boundary was only ever exercised with ages far from
``min_age``, so ``<`` -> ``<=`` in ``check_maturity`` passed the whole suite.
These tests sit exactly on the boundary.

The router is not mounted in the production app (see
``test_unmounted_routers.py``); it is mounted on a throwaway app here, with the
same fake session, so the real handler logic is what runs.
"""

# Fixtures are imported from the sibling test modules that define them (pytest
# resolves them by name), which ruff reads as unused imports / redefinitions.
# ruff: noqa: F401, F811

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from test_unmounted_routers import (
    FakeScalarResult,
    _maturity_row,
    maturity_client,
)

MIN_AGE = 16


def _check(client, *, user_age: int, parental_consent: bool | None = None) -> dict:
    client.session.execute = AsyncMock(
        return_value=FakeScalarResult(_maturity_row(min_age=MIN_AGE))
    )
    payload = {"user_id": str(uuid4()), "content_id": str(uuid4()), "user_age": user_age}
    if parental_consent is not None:
        payload["parental_consent"] = parental_consent
    response = client.post("/maturity/check", json=payload)
    assert response.status_code == 200
    return response.json()


@pytest.mark.unit
def test_viewer_exactly_at_min_age_is_allowed(maturity_client):
    body = _check(maturity_client, user_age=MIN_AGE)
    assert body["allowed"] is True
    assert body["min_age"] == MIN_AGE


@pytest.mark.unit
def test_viewer_one_year_under_min_age_without_consent_is_denied(maturity_client):
    body = _check(maturity_client, user_age=MIN_AGE - 1)
    assert body["allowed"] is False
    assert body["requires_consent"] is True
    assert body["reason"] == f"Requires age {MIN_AGE} or parental consent"


@pytest.mark.unit
def test_viewer_one_year_under_min_age_with_consent_is_allowed(maturity_client):
    body = _check(maturity_client, user_age=MIN_AGE - 1, parental_consent=True)
    assert body["allowed"] is True
    assert body["min_age"] == MIN_AGE
