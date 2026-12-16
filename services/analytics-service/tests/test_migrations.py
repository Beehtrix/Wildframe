"""Alembic migrations are the deploy path: pin that they match the models.

Runs against a real PostgreSQL (``TEST_DATABASE_URL``, as in CI, or a
testcontainers instance); each test works in its own scratch database.
The shared logic lives in ``scripts/migration_checks.py``; this file is
identical in every database-backed service.
"""

import importlib.util
import os
import sys
from pathlib import Path

import pytest

SERVICE_DIR = Path(__file__).resolve().parents[1]
_HELPER = SERVICE_DIR.parents[1] / "scripts" / "migration_checks.py"


def _load_helper():
    spec = importlib.util.spec_from_file_location("migration_checks", _HELPER)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclass/annotations lookups need it registered
    spec.loader.exec_module(module)
    return module


mc = _load_helper()


@pytest.fixture(scope="module")
def admin_url():
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url
        return
    try:
        from testcontainers.postgres import PostgresContainer
    except ImportError:  # pragma: no cover - environment problem, not a test outcome
        pytest.fail("set TEST_DATABASE_URL to a PostgreSQL server (or install testcontainers)")
    with PostgresContainer("postgres:15") as pg:
        yield pg.get_connection_url()


def _ok(proc, what):
    assert proc.returncode == 0, f"{what} failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
    return proc


def test_single_head_and_baseline_present():
    versions = sorted(p.name for p in (SERVICE_DIR / "migrations" / "versions").glob("*.py"))
    assert versions and versions[0].startswith("0001_"), versions


def test_upgrade_head_equals_create_all(admin_url):
    with mc.scratch_database(admin_url) as migrated, mc.scratch_database(admin_url) as created:
        _ok(mc.alembic(SERVICE_DIR, migrated, "upgrade", "head"), "alembic upgrade head")
        _ok(mc.create_all(SERVICE_DIR, created), "create_all bootstrap")
        diff = mc.schema_diff(mc.reflect(migrated), mc.reflect(created))
        assert diff == [], "alembic schema differs from create_all:\n" + "\n".join(diff)


def test_alembic_check_reports_no_drift(admin_url):
    with mc.scratch_database(admin_url) as url:
        _ok(mc.alembic(SERVICE_DIR, url, "upgrade", "head"), "alembic upgrade head")
        proc = mc.alembic(SERVICE_DIR, url, "check")
        assert proc.returncode == 0, f"drift between models and migrations:\n{proc.stdout}\n{proc.stderr}"


def test_stamp_head_adopts_an_existing_create_all_database(admin_url):
    """The documented path for databases built before migrations existed."""
    with mc.scratch_database(admin_url) as url:
        _ok(mc.create_all(SERVICE_DIR, url), "create_all bootstrap")
        _ok(mc.alembic(SERVICE_DIR, url, "stamp", "head"), "alembic stamp head")
        _ok(mc.alembic(SERVICE_DIR, url, "check"), "alembic check after stamp")
        _ok(mc.alembic(SERVICE_DIR, url, "upgrade", "head"), "alembic upgrade head after stamp")


def test_downgrade_base_then_upgrade_head(admin_url):
    with mc.scratch_database(admin_url) as url:
        _ok(mc.alembic(SERVICE_DIR, url, "upgrade", "head"), "upgrade head")
        _ok(mc.alembic(SERVICE_DIR, url, "downgrade", "base"), "downgrade base")
        assert mc.table_names(url) <= {"alembic_version"}
        assert mc.enum_names(url) == set(), "downgrade left enum types behind"
        _ok(mc.alembic(SERVICE_DIR, url, "upgrade", "head"), "upgrade head again")
        _ok(mc.alembic(SERVICE_DIR, url, "check"), "alembic check after round trip")


def test_drift_detection_catches_a_column_without_a_revision(admin_url):
    """Red/green canary: the drift check must be able to fail."""
    with mc.scratch_database(admin_url) as url:
        _ok(mc.alembic(SERVICE_DIR, url, "upgrade", "head"), "upgrade head")
        assert mc.drift_ops(url, add_column_to_first_table=False) == []
        ops = mc.drift_ops(url, add_column_to_first_table=True)
        assert any("drift_probe_without_revision" in repr(op) for op in ops), ops
