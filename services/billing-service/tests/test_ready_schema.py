"""/ready must fail when the schema is missing, even though the database answers SELECT 1."""

import json
from unittest.mock import AsyncMock, patch

import app.main as main_module
from app.core.database import DatabaseManager


def _ready_endpoint():
    app = main_module.create_app()
    return next(r.endpoint for r in app.routes if getattr(r, "path", None) == "/ready")


async def _call_ready(schema_ok: bool):
    with (
        patch.object(DatabaseManager, "health_check", AsyncMock(return_value=True)),
        patch.object(main_module, "schema_ready", AsyncMock(return_value=schema_ok)),
        patch.object(main_module.redis, "from_url", AsyncMock(return_value=AsyncMock())),
    ):
        return await _ready_endpoint()()


async def test_ready_is_503_when_the_schema_is_missing():
    resp = await _call_ready(schema_ok=False)
    assert resp.status_code == 503
    body = json.loads(resp.body)
    assert body["status"] == "not_ready"
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["schema"] == "missing"


async def test_ready_reports_schema_ok_when_tables_exist():
    resp = await _call_ready(schema_ok=True)
    assert isinstance(resp, dict), resp
    assert resp["checks"]["schema"] == "ok"


def test_sentinel_table_is_declared():
    assert main_module.SCHEMA_SENTINEL_TABLES


async def test_ready_is_503_against_a_real_empty_database():
    """The reported failure: reachable database, zero tables, /ready said 'database ok'."""
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    previous = DatabaseManager.engine
    DatabaseManager.engine = engine
    try:
        with (
            patch.object(DatabaseManager, "health_check", AsyncMock(return_value=True)),
            patch.object(main_module.redis, "from_url", AsyncMock(return_value=AsyncMock())),
        ):
            resp = await _ready_endpoint()()
    finally:
        DatabaseManager.engine = previous
        await engine.dispose()
    assert resp.status_code == 503
    assert json.loads(resp.body)["checks"]["schema"] == "missing"
