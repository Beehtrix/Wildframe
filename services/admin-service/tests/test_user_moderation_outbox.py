"""Regression tests for #1054: moderation state and its event are atomic.

The defect: ``moderate_user`` committed the moderation row, *then* published
``user.moderated``. If the broker (or the process) failed in between, the user
stayed suspended in ``admin_db`` while auth-service still saw them as active
and kept letting them log in. The fix writes the event to a transactional
outbox in the same transaction and delivers it afterwards, retrying until it
succeeds.

These tests run against SQLite and never touch a real broker.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from wildframe_events import InMemoryEventPublisher

from app.core import events as events_mod
from app.core.events import reset_event_publisher
from app.models.admin import Base
from app.services.admin import AdminService

DEFECT = (
    "moderate_user raised after committing the moderation row, so the user is "
    "suspended in admin_db while auth-service never receives user.moderated and "
    "still lets them log in (#1054)"
)


class FailingPublisher:
    """A broker that is reachable enough to accept a call, then fails."""

    def __init__(self):
        self.attempts = 0

    async def publish(self, _event):
        self.attempts += 1
        raise OSError("broker unreachable")


@pytest.fixture
async def service(tmp_path, monkeypatch):
    """A real AdminService over SQLite with a failing broker."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'outbox.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    publisher = FailingPublisher()
    monkeypatch.setattr(events_mod, "_publisher", publisher)
    async with factory() as session:
        yield AdminService(session), session, publisher
    reset_event_publisher()
    await engine.dispose()


async def _moderate(svc: AdminService, status: str = "suspended") -> dict:
    try:
        return await svc.moderate_user("u-1", status, "fraud", "admin-1", "10.0.0.1")
    except Exception as exc:  # noqa: BLE001 - the failure itself is the defect
        pytest.fail(f"{DEFECT}: {type(exc).__name__}: {exc}")


async def test_moderation_survives_a_broker_outage(service):
    svc, _, publisher = service

    result = await _moderate(svc)

    assert result["user_id"] == "u-1"
    assert result["status"] == "suspended"
    history = await svc.get_user_moderation_history("u-1")
    assert history is not None
    assert history["status"] == "suspended"
    await svc.drain_outbox()
    assert publisher.attempts >= 1, "the outage was never exercised"


async def test_the_undelivered_event_is_kept_in_the_outbox(service):
    svc, session, _ = service
    await _moderate(svc)

    from app.models.admin import OutboxEvent

    rows = (await session.execute(select(OutboxEvent))).scalars().all()
    assert len(rows) == 1
    row = rows[0]
    assert row.topic == "user.moderated"
    assert row.status == "pending"
    assert row.event_key == "moderated:u-1"
    assert row.event_id
    assert row.payload["user_id"] == "u-1"
    assert row.payload["status"] == "suspended"
    assert row.payload["moderated_by"] == "admin-1"
    assert row.dispatched_at is None


async def test_recovery_delivers_the_pending_event_exactly_once(service, monkeypatch):
    svc, session, _ = service
    await _moderate(svc)

    recovered = InMemoryEventPublisher()
    monkeypatch.setattr(events_mod, "_publisher", recovered)

    drained = await svc.drain_outbox()

    assert drained == 1
    assert len(recovered.sent) == 1
    from app.models.admin import OutboxEvent

    row = (await session.execute(select(OutboxEvent))).scalar_one()
    event = recovered.sent[0]
    assert event.topic == "user.moderated"
    assert event.event_id == row.event_id
    assert event.payload["user_id"] == "u-1"
    assert event.payload["status"] == "suspended"
    assert row.status == "dispatched"
    assert row.dispatched_at is not None

    # A second drain has nothing left to deliver.
    assert await svc.drain_outbox() == 0
    assert len(recovered.sent) == 1


async def test_a_failed_delivery_stays_pending_for_the_next_attempt(service, monkeypatch):
    svc, session, _ = service
    await _moderate(svc)

    from app.models.admin import OutboxEvent

    row = (await session.execute(select(OutboxEvent))).scalar_one()
    assert row.status == "pending"
    event_id = row.event_id

    # Still failing: the drain must not drop or duplicate the row.
    assert await svc.drain_outbox() == 1
    await session.refresh(row)
    assert row.status == "pending"

    # Recovery drains the same row once, not twice.
    recovered = InMemoryEventPublisher()
    monkeypatch.setattr(events_mod, "_publisher", recovered)
    assert await svc.drain_outbox() == 1
    assert len(recovered.sent) == 1
    assert recovered.sent[0].event_id == event_id
    await session.refresh(row)
    assert row.status == "dispatched"


async def _add(session, key, status, created_at):
    from app.models.admin import OutboxEvent

    row = OutboxEvent(
        topic="user.moderated",
        event_key=key,
        payload={"user_id": key, "status": status},
        status="pending",
        created_at=created_at,
    )
    session.add(row)
    return row


TTL = timedelta(seconds=60)


async def test_claim_releases_only_the_oldest_event_for_each_partition(service):
    svc, session, _ = service
    now = datetime.now(UTC)
    first = await _add(session, "moderated:u-1", "suspended", now)
    later = await _add(session, "moderated:u-1", "active", now + timedelta(seconds=1))
    other = await _add(session, "moderated:u-2", "banned", now)
    await session.commit()

    claimed = await svc.outbox_repo.claim_pending("drain-a", 10, TTL)
    assert {e.id for e in claimed} == {first.id, other.id}
    await session.commit()

    # A failed first event stays pending and keeps blocking the later one.
    await svc.outbox_repo.release_claim(first.id, "drain-a", error="x", max_attempts=5)
    claimed_again = await svc.outbox_repo.claim_pending("drain-b", 10, TTL)
    assert {e.id for e in claimed_again} == {first.id}

    assert await svc.outbox_repo.mark_dispatched(first.id, "drain-b")
    claimed_after = await svc.outbox_repo.claim_pending("drain-c", 10, TTL)
    assert {e.id for e in claimed_after} == {later.id}


async def test_a_claimed_row_is_not_claimable_until_the_claim_expires(service):
    svc, session, _ = service
    row = await _add(session, "moderated:u-1", "suspended", datetime.now(UTC))
    await session.commit()

    assert [e.id for e in await svc.outbox_repo.claim_pending("drain-a", 10, TTL)] == [row.id]
    await session.commit()
    assert await svc.outbox_repo.claim_pending("drain-b", 10, TTL) == []

    # A crashed drain: its claim is older than the TTL, so another drain takes over,
    # and the stale holder can no longer settle the row.
    assert [e.id for e in await svc.outbox_repo.claim_pending("drain-b", 10, timedelta(0))] == [
        row.id
    ]
    assert not await svc.outbox_repo.mark_dispatched(row.id, "drain-a")
    assert await svc.outbox_repo.mark_dispatched(row.id, "drain-b")


async def test_the_request_path_never_publishes(service):
    svc, session, publisher = service
    await _moderate(svc)
    assert publisher.attempts == 0, "moderate_user drained the outbox inline"


async def test_publish_runs_with_no_transaction_open(service, monkeypatch):
    svc, session, _ = service
    await _moderate(svc)
    seen = []

    class Probe:
        async def publish(self, _event):
            seen.append(session.in_transaction())

    monkeypatch.setattr(events_mod, "_publisher", Probe())
    assert await svc.drain_outbox() == 1
    assert seen == [False], "the broker was called inside an open DB transaction"


async def test_an_always_failing_event_is_retired_and_stops_blocking_its_user(service, monkeypatch):
    from app.core.settings import settings
    from app.models.admin import OutboxEvent

    svc, session, publisher = service
    await _moderate(svc, "suspended")
    await _moderate(svc, "banned")  # later event for the same user

    for _ in range(settings.OUTBOX_MAX_ATTEMPTS):
        await svc.drain_outbox()
    first, second = (
        (await session.execute(select(OutboxEvent).order_by(OutboxEvent.id))).scalars().all()
    )
    await session.refresh(first)
    assert (first.status, first.attempts) == ("failed", settings.OUTBOX_MAX_ATTEMPTS)
    assert "broker unreachable" in (first.last_error or "")
    assert second.status == "pending"

    recovered = InMemoryEventPublisher()
    monkeypatch.setattr(events_mod, "_publisher", recovered)
    assert await svc.drain_outbox() == 1
    assert [e.payload["status"] for e in recovered.sent] == ["banned"]
    # The retired event is not retried.
    assert await svc.drain_outbox() == 0
