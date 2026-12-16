"""A table name must be declared in exactly one metadata set (#999).

billing-service declared ``payout_ledger`` twice, on two different declarative
Bases with disjoint columns. ``scripts/schema_bootstrap.py`` refuses that
("declared in more than one metadata set", exit 1), so none of billing's tables
were ever created and every route 500'd with ``relation "subscriptions"`` does
not exist.

Red check: restoring ``app/models/payout_ledger.py`` (the second declaration)
makes the first two tests fail.
"""

import importlib.util
import sys
from collections import defaultdict
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

_BOOTSTRAP = Path(__file__).resolve().parents[3] / "scripts" / "schema_bootstrap.py"


@pytest.fixture(scope="module")
def bootstrap():
    spec = importlib.util.spec_from_file_location("schema_bootstrap_under_test", _BOOTSTRAP)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def test_every_table_is_declared_in_exactly_one_metadata_set(bootstrap):
    bases = bootstrap.collect_bases()
    assert bases, "collect_bases() found no declarative Base"
    declared_in = defaultdict(set)
    for base in bases:
        for table in base.metadata.sorted_tables:
            declared_in[table.name].add(id(base.metadata))
    assert "payout_ledger" in declared_in, "payout_ledger is not declared at all"
    dupes = sorted(n for n, ids in declared_in.items() if len(ids) > 1)
    assert dupes == []


class _NoLiveTables:
    def get_table_names(self):
        return []


def test_bootstrap_collision_check_passes_for_billing(bootstrap):
    # reconcile_columns raises SystemExit on a collision before it touches the
    # connection, so this runs offline: with no live tables it must return [].
    with patch.object(bootstrap, "sa_inspect", return_value=_NoLiveTables()):
        added = bootstrap.reconcile_columns(MagicMock(), bootstrap.collect_bases())
    assert added == []


def test_payout_ledger_is_the_model_the_repository_uses():
    from app.models import PayoutLedger

    cols = set(PayoutLedger.__table__.columns.keys())
    assert {"idempotency_key", "amount", "cycle_start", "cycle_end", "breakdown"} <= cols
    assert not {"payout_id", "gross_cents", "tax_cents", "net_cents"} & cols
