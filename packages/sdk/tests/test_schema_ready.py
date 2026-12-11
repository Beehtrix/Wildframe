import pytest
from sqlalchemy import Column, Integer, MetaData, Table
from sqlalchemy.ext.asyncio import create_async_engine

from wildframe_observability.schema import schema_ready


@pytest.fixture
async def engine():
    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    yield eng
    await eng.dispose()


async def _create(engine, name):
    md = MetaData()
    Table(name, md, Column("id", Integer, primary_key=True))
    async with engine.begin() as conn:
        await conn.run_sync(md.create_all)


async def test_empty_database_is_not_ready(engine):
    assert await schema_ready(engine, ["subscriptions"]) is False


async def test_sentinel_table_present_is_ready(engine):
    await _create(engine, "subscriptions")
    assert await schema_ready(engine, ["subscriptions"]) is True


async def test_every_sentinel_must_exist(engine):
    await _create(engine, "subscriptions")
    assert await schema_ready(engine, ["subscriptions", "refunds"]) is False


async def test_no_engine_or_no_sentinels_is_not_ready(engine):
    assert await schema_ready(None, ["subscriptions"]) is False
    assert await schema_ready(engine, []) is False


async def test_connection_error_is_not_ready():
    eng = create_async_engine("sqlite+aiosqlite:////nonexistent-dir/x.db")
    try:
        assert await schema_ready(eng, ["subscriptions"]) is False
    finally:
        await eng.dispose()
