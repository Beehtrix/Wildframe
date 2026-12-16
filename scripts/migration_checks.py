"""Shared checks behind every service's ``tests/test_migrations.py``.

One implementation, loaded by file path from each service's test (the same way
``test_model_registry_collisions.py`` loads ``schema_bootstrap.py``), so the 14
database-backed services cannot drift apart on what "migrations are correct"
means.

Everything runs against a real PostgreSQL server. Each check creates scratch
databases on that server and drops them afterwards; the server is whatever
``TEST_DATABASE_URL`` points at (CI's ``postgres:15`` service) or a
testcontainers instance.

Alembic and ``schema_bootstrap.py`` run in a subprocess with ``cwd`` set to the
service directory, because every service owns a top-level ``app`` package and
``app.core.settings`` reads ``DATABASE_URL`` once at import.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import os
import subprocess
import sys
import uuid
from pathlib import Path

from sqlalchemy import Column, Integer, MetaData, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

REPO = Path(__file__).resolve().parents[1]
BOOTSTRAP = REPO / "scripts" / "schema_bootstrap.py"
IGNORED_TABLES = {"alembic_version"}


def to_asyncpg(url: str) -> str:
    return make_url(url).set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)


@contextlib.contextmanager
def scratch_database(admin_url: str):
    """Create an empty database on the server behind ``admin_url``; drop it on exit."""
    name = f"mig_{uuid.uuid4().hex[:12]}"
    base = make_url(to_asyncpg(admin_url))

    async def _ddl(sql: str) -> None:
        engine = create_async_engine(base, isolation_level="AUTOCOMMIT")
        try:
            async with engine.connect() as conn:
                await conn.execute(text(sql))
        finally:
            await engine.dispose()

    asyncio.run(_ddl(f'CREATE DATABASE "{name}"'))
    try:
        yield base.set(database=name).render_as_string(hide_password=False)
    finally:
        asyncio.run(_ddl(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def _run(
    service_dir: Path, argv: list[str], url: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(service_dir), **(extra_env or {})}
    return subprocess.run(
        argv, cwd=service_dir, env=env, capture_output=True, text=True, timeout=300, check=False
    )


def alembic(service_dir: Path, url: str, *args: str) -> subprocess.CompletedProcess:
    # Mimic the Helm migration Job: ENVIRONMENT=production and DATABASE_URL are
    # the only settings it provides, so migrations/env.py must not need the
    # service's full (validated) Settings.
    return _run(
        service_dir,
        [sys.executable, "-m", "alembic", *args],
        url,
        {"ENVIRONMENT": "production"},
    )


def create_all(service_dir: Path, url: str) -> subprocess.CompletedProcess:
    """Build the schema the way init_schemas.py / compose-smoke do today."""
    return _run(service_dir, [sys.executable, str(BOOTSTRAP), url], url)


async def _reflect(url: str) -> dict:
    engine = create_async_engine(url)

    def _inspect(sync_conn) -> dict:
        from sqlalchemy import inspect

        insp = inspect(sync_conn)
        out: dict = {"enums": sorted((e["name"], tuple(e["labels"])) for e in insp.get_enums())}
        for table in sorted(set(insp.get_table_names()) - IGNORED_TABLES):
            out[table] = {
                "columns": sorted(
                    (
                        c["name"],
                        str(c["type"]),
                        c["nullable"],
                        str(c.get("default")),
                        str(c.get("identity")),
                    )
                    for c in insp.get_columns(table)
                ),
                "pk": (insp.get_pk_constraint(table)["name"], insp.get_pk_constraint(table)["constrained_columns"]),
                "fks": sorted(
                    (
                        f["name"],
                        tuple(f["constrained_columns"]),
                        f["referred_table"],
                        tuple(f["referred_columns"]),
                        str(f.get("options")),
                    )
                    for f in insp.get_foreign_keys(table)
                ),
                "uniques": sorted(
                    (u["name"], tuple(u["column_names"])) for u in insp.get_unique_constraints(table)
                ),
                "checks": sorted(
                    (c["name"], c["sqltext"]) for c in insp.get_check_constraints(table)
                ),
                "indexes": sorted(
                    (
                        i["name"],
                        tuple(str(c) for c in i["column_names"]),
                        bool(i.get("unique")),
                        str(i.get("dialect_options")),
                    )
                    for i in insp.get_indexes(table)
                ),
            }
        return out

    try:
        async with engine.connect() as conn:
            return await conn.run_sync(_inspect)
    finally:
        await engine.dispose()


def reflect(url: str) -> dict:
    """A normalised, comparable description of every table, index, constraint and enum."""
    return asyncio.run(_reflect(url))


def schema_diff(a: dict, b: dict) -> list[str]:
    """Human-readable differences between two ``reflect`` results."""
    lines = []
    for key in sorted(set(a) | set(b)):
        if key not in a:
            lines.append(f"only in right: {key}")
        elif key not in b:
            lines.append(f"only in left: {key}")
        elif a[key] != b[key]:
            if isinstance(a[key], dict):
                for part in sorted(a[key]):
                    if a[key][part] != b[key][part]:
                        lines.append(f"{key}.{part}: {a[key][part]!r} != {b[key][part]!r}")
            else:
                lines.append(f"{key}: {a[key]!r} != {b[key]!r}")
    return lines


def table_names(url: str) -> set[str]:
    async def _go() -> set[str]:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:
                rows = await conn.execute(
                    text("select table_name from information_schema.tables where table_schema='public'")
                )
                return {r[0] for r in rows}
        finally:
            await engine.dispose()

    return asyncio.run(_go())


def enum_names(url: str) -> set[str]:
    return {name for name, _ in reflect(url)["enums"]}


def _load_bootstrap():
    spec = importlib.util.spec_from_file_location("schema_bootstrap_for_migrations", BOOTSTRAP)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def drift_ops(url: str, *, add_column_to_first_table: bool) -> list:
    """What alembic would autogenerate against ``url``, optionally pretending a model gained a column.

    Runs in the caller's process, so the service's ``app`` package must be
    importable (it is: pytest runs from the service directory).
    """
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    copy = MetaData()
    for base in _load_bootstrap().collect_bases():
        for table in base.metadata.tables.values():
            table.to_metadata(copy)
    if add_column_to_first_table:
        first = next(iter(copy.sorted_tables))
        first.append_column(Column("drift_probe_without_revision", Integer()))

    async def _go() -> list:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:

                def _compare(sync_conn):
                    ctx = MigrationContext.configure(
                        sync_conn,
                        opts={"compare_type": True, "compare_server_default": True},
                    )
                    return compare_metadata(ctx, copy)

                return await conn.run_sync(_compare)
        finally:
            await engine.dispose()

    return asyncio.run(_go())
