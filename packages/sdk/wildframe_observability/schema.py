"""Readiness helper: is the service's schema present?

``SELECT 1`` only proves the database accepts connections. A service whose
schema bootstrap failed (or never ran) answers ``/ready`` 200 and then 500s on
every real request, so readiness must also confirm that the service's tables
exist. One catalog lookup per sentinel table is cheap enough for a probe that
runs every few seconds.
"""

from __future__ import annotations

import logging
from typing import Any, Iterable

from sqlalchemy import inspect

logger = logging.getLogger(__name__)


async def schema_ready(engine: Any, sentinel_tables: Iterable[str]) -> bool:
    """Return True only if every sentinel table exists. Never raises.

    ``engine`` is an ``AsyncEngine`` (``None`` or any error yields False).
    Callers pick a table the service always creates (for example its primary
    model's table) so an empty database cannot pass.
    """
    tables = list(sentinel_tables)
    if engine is None or not tables:
        return False
    try:
        async with engine.connect() as conn:
            for table in tables:
                if not await conn.run_sync(
                    lambda sync_conn, t=table: inspect(sync_conn).has_table(t)
                ):
                    logger.error("Readiness: sentinel table %r is missing", table)
                    return False
    except Exception as exc:  # noqa: BLE001 - readiness must degrade, not raise
        logger.error("Readiness schema check failed: %s", exc)
        return False
    return True
