"""Regression tests for faults that survived the Q2 mutation study (B10)."""

# Fixtures are imported from the sibling test modules that define them (pytest
# resolves them by name), which ruff reads as unused imports / redefinitions.
# ruff: noqa: F401, F811

from decimal import Decimal
from uuid import uuid4

import pytest

from app.models import RevenueTier
from app.repositories import SubscriptionRepository
from tests.test_repositories import db_session


@pytest.mark.asyncio
async def test_get_by_user_returns_only_that_users_subscription(db_session):
    """Two users' rows live in the same table; each lookup must be scoped.

    Repository tests used a single user, so dropping the ``user_id`` filter
    returned that one row either way. With two rows an unfiltered query
    returns the wrong row or raises ``MultipleResultsFound``.
    """
    user_a, user_b = uuid4(), uuid4()
    repo = SubscriptionRepository(db_session)
    sub_a = await repo.create(user_a, RevenueTier.AVOD, Decimal("0.00"))
    sub_b = await repo.create(user_b, RevenueTier.SVOD, Decimal("7.99"))
    await db_session.commit()

    found_a = await repo.get_by_user(user_a)
    found_b = await repo.get_by_user(user_b)

    assert found_a is not None and found_b is not None
    assert (found_a.id, found_a.user_id, found_a.tier) == (sub_a.id, user_a, RevenueTier.AVOD)
    assert (found_b.id, found_b.user_id, found_b.tier) == (sub_b.id, user_b, RevenueTier.SVOD)
    assert await repo.get_by_user(uuid4()) is None
