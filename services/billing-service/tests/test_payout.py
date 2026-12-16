"""Tests for payout ledger."""

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from app.models import PayoutLedger, PayoutStatus


def _ledger(**kw):
    base = dict(
        creator_id=uuid4(),
        amount=Decimal("100.00"),
        idempotency_key=f"k-{uuid4()}",
        breakdown={"floor_payment": "100.00"},
        cycle_start=datetime(2026, 1, 1),
        cycle_end=datetime(2026, 2, 1),
    )
    base.update(kw)
    return PayoutLedger(**base)


def test_ledger_model():
    rec = _ledger()
    assert rec.amount == Decimal("100.00")
    assert rec.breakdown == {"floor_payment": "100.00"}


def test_ledger_status_is_explicit():
    rec = _ledger(status=PayoutStatus.COMPLETED)
    assert rec.status is PayoutStatus.COMPLETED
