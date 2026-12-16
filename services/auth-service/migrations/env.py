"""Alembic environment (async engine).

The URL is ``DATABASE_URL`` (the variable the service's Settings reads), and the
target metadata is every declarative Base the service defines, collected the
same way ``scripts/schema_bootstrap.py`` does. Several services keep their
compliance tables on separate Bases, so a single ``Base.metadata`` would
silently leave those tables out of ``alembic check`` and autogenerate.

This file is identical in every service (``tests/contract/test_alembic_env_identical.py``
enforces that), so change all of them together.
"""

import asyncio
import importlib
import os
import pkgutil
from logging.config import fileConfig

from alembic import context
from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

config = context.config
if config.config_file_name is not None:
    # disable_existing_loggers=False: keep the service's own loggers alive when
    # alembic runs in-process (tests, tooling).
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def collect_metadata() -> list[MetaData]:
    """Every distinct MetaData reachable from ``app.models``."""
    import app.models as models_pkg

    try:
        from app.models import Base
    except ImportError:  # some services keep Base in a submodule
        from app.models.admin import Base  # type: ignore[no-redef]

    found: list[MetaData] = []

    def _add(base) -> None:
        if base is not None and all(base.metadata is not m for m in found):
            found.append(base.metadata)

    _add(Base)
    for info in pkgutil.iter_modules(getattr(models_pkg, "__path__", []) or []):
        module = importlib.import_module(f"{models_pkg.__name__}.{info.name}")
        _add(getattr(module, "Base", None))
    return found


target_metadata = collect_metadata()


def get_url() -> str:
    # DATABASE_URL is the variable the service's Settings reads, so this is the
    # same value. It is read directly first because the migration Job runs with
    # only ENVIRONMENT/DATABASE_URL set: importing app.core.settings there would
    # fail its production validation (JWT keys, Kafka, ...) before any
    # migration ran. Settings is the fallback for local runs using .env files.
    url = os.environ.get("DATABASE_URL")
    if not url:
        from app.core.settings import settings

        url = settings.DATABASE_URL
    if not url:
        raise RuntimeError("DATABASE_URL is not configured; cannot run migrations")
    return url


def run_migrations_offline() -> None:
    """Emit SQL to stdout instead of connecting (``alembic upgrade head --sql``)."""
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    # NullPool: one short-lived connection, closed when the Job exits.
    engine = create_async_engine(get_url(), poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(do_run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
