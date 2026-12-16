"""A stale Stripe event must never overwrite a newer one, in either order.

``sync_subscription_from_stripe`` used to read the subscription with a plain
SELECT, compare ``event_created`` with ``last_stripe_event_ts`` and write.
Billing runs READ COMMITTED and Stripe sends ``customer.subscription.updated``
and ``.deleted`` close together, each with its own event id (so each passes the
webhook inbox claim). Two workers could both read the pre-update row, both pass
the guard, and the stale event decided the final status while the watermark
moved backwards.

These tests drive the real service over two real PostgreSQL sessions (SQLite
ignores ``FOR UPDATE``). The interleaving is fixed without sleeps: the first
event runs to completion but does not commit, the second starts as a task, and
the test waits until that task has finished or is blocked on a row lock held by
the first (``pg_blocking_pids``) before committing the first. The committed
result must equal applying the events in ``created`` order.

Needs PostgreSQL: ``TEST_DATABASE_URL`` (CI sets it), else a throwaway
``postgres:15`` container via testcontainers.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.billing_routes import get_billing_service
from app.models import Base, RevenueTier, Subscription, SubscriptionStatus
from app.repositories import SubscriptionRepository

_DEADLINE_SECONDS = 30
ACTIVE, CANCELLED = SubscriptionStatus.ACTIVE, SubscriptionStatus.CANCELLED


@pytest.fixture(scope="module")
def postgres_url() -> Iterator[str]:
    """TEST_DATABASE_URL, or a throwaway postgres:15 container."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url
        return
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:15") as postgres:
        yield postgres.get_connection_url()


@pytest_asyncio.fixture
async def engine(postgres_url: str) -> AsyncIterator[AsyncEngine]:
    """Engine on a private, committed schema (dropped afterwards)."""
    url = make_url(postgres_url).set(drivername="postgresql+asyncpg")
    schema = f"tsync_{uuid4().hex[:12]}"
    admin = create_async_engine(url)
    async with admin.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    try:
        async with scoped.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield scoped
    finally:
        await scoped.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


async def _seed(factory: async_sessionmaker[AsyncSession], start: SubscriptionStatus) -> UUID:
    user_id = uuid4()
    async with factory() as session:
        sub = await SubscriptionRepository(session).create(
            user_id, RevenueTier.SVOD, Decimal("9.99")
        )
        if start == CANCELLED:
            sub.status = CANCELLED
            sub.is_active = False
            sub.tier = RevenueTier.AVOD
            sub.monthly_price = Decimal("0.00")
        await session.commit()
    return user_id


async def _committed(factory: async_sessionmaker[AsyncSession], user_id: UUID) -> Subscription:
    async with factory() as session:
        return (
            await session.execute(select(Subscription).where(Subscription.user_id == user_id))
        ).scalar_one()


async def _finished_or_blocked(task: asyncio.Task, engine: AsyncEngine, pid: int) -> None:
    """Latch: return once ``task`` has finished or ``pid`` waits on a lock."""
    async with engine.connect() as monitor:
        while not task.done():
            blocked = await monitor.execute(
                text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"), {"pid": pid}
            )
            if blocked.scalar_one():
                return
            await asyncio.sleep(0.005)


# (start status, [(stripe status, created), ...], expected final status, expected watermark)
SCENARIOS = {
    "stale-cancel-vs-newer-reactivation": (
        ACTIVE,
        [("canceled", 1000), ("active", 2000)],
        ACTIVE,
        2000,
    ),
    "newer-cancel-vs-stale-active": (
        CANCELLED,
        [("canceled", 2000), ("active", 1000)],
        CANCELLED,
        2000,
    ),
    "newer-cancel-vs-stale-active-from-active": (
        ACTIVE,
        [("canceled", 2000), ("active", 1000)],
        CANCELLED,
        2000,
    ),
}


@pytest.mark.parametrize("arrival_reversed", [False, True], ids=["listed-first", "listed-second"])
@pytest.mark.parametrize("scenario", SCENARIOS)
async def test_first_event_uncommitted_second_arrives(engine, scenario, arrival_reversed):
    """Event 1 holds its (uncommitted) write while event 2 runs on another session."""
    start, events, want_status, want_ts = SCENARIOS[scenario]
    if arrival_reversed:
        events = events[::-1]
    factory = async_sessionmaker(engine, expire_on_commit=False)
    user_id = await _seed(factory, start)

    (st1, ts1), (st2, ts2) = events
    async with asyncio.timeout(_DEADLINE_SECONDS):
        async with factory() as first, factory() as second:
            svc1 = await get_billing_service(first)
            svc2 = await get_billing_service(second)
            await svc1.sync_subscription_from_stripe(user_id, st1, ts1)
            await first.flush()
            pid = (await second.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            task = asyncio.create_task(svc2.sync_subscription_from_stripe(user_id, st2, ts2))
            try:
                await _finished_or_blocked(task, engine, pid)
                await first.commit()
                await task
                await second.commit()
            finally:
                if not task.done():
                    task.cancel()

    sub = await _committed(factory, user_id)
    assert (sub.status, sub.is_active, sub.last_stripe_event_ts) == (
        want_status,
        want_status == ACTIVE,
        want_ts,
    ), f"stale event decided the outcome: {sub.status} active={sub.is_active} ts={sub.last_stripe_event_ts}"


@pytest.mark.parametrize("scenario", SCENARIOS)
async def test_concurrent_events_repeated(engine, scenario):
    """Unsynchronised gather, 20 times: the newest event always wins."""
    start, events, want_status, want_ts = SCENARIOS[scenario]
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def deliver(user_id: UUID, stripe_status: str, created: int) -> None:
        async with factory() as session:
            svc = await get_billing_service(session)
            await svc.sync_subscription_from_stripe(user_id, stripe_status, created)
            await session.commit()

    async with asyncio.timeout(_DEADLINE_SECONDS):
        for _ in range(20):
            user_id = await _seed(factory, start)
            await asyncio.gather(*(deliver(user_id, st, ts) for st, ts in events))
            sub = await _committed(factory, user_id)
            assert (sub.status, sub.last_stripe_event_ts) == (want_status, want_ts)


def test_subscription_read_for_sync_takes_a_row_lock():
    """Compiled SQL carries FOR UPDATE (the lock itself is proven above)."""
    captured = []

    class _Session:
        async def execute(self, stmt):
            captured.append(stmt)
            raise RuntimeError("stop")

    with pytest.raises(RuntimeError):
        asyncio.run(SubscriptionRepository(_Session()).get_by_user_for_update(uuid4()))
    sql = str(captured[0].compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in sql


async def test_reactivation_restores_tier_and_price_under_the_lock(engine):
    """canceled -> active: tier/price come back from the Stripe item (#1343)."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    user_id = await _seed(factory, ACTIVE)
    for stripe_status, created, extra in (
        ("canceled", 1000, {}),
        ("active", 2000, {"tier": RevenueTier.SVOD, "monthly_price": Decimal("7.99")}),
    ):
        async with factory() as session:
            svc = await get_billing_service(session)
            await svc.sync_subscription_from_stripe(user_id, stripe_status, created, **extra)
            await session.commit()
    sub = await _committed(factory, user_id)
    assert (sub.status, sub.tier, sub.monthly_price, sub.cancelled_at) == (
        ACTIVE,
        RevenueTier.SVOD,
        Decimal("7.99"),
        None,
    )
    assert sub.last_stripe_event_ts == 2000


async def test_stale_active_does_not_restore_tier_on_a_cancelled_subscription(engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    user_id = await _seed(factory, ACTIVE)
    async with factory() as session:
        svc = await get_billing_service(session)
        await svc.sync_subscription_from_stripe(user_id, "canceled", 2000)
        await svc.sync_subscription_from_stripe(user_id, "active", 1000)
        await session.commit()
    sub = await _committed(factory, user_id)
    assert (sub.status, sub.tier) == (CANCELLED, RevenueTier.AVOD)
