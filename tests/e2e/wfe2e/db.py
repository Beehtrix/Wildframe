"""Read-only database assertions. Tests observe state; they never write it."""

from __future__ import annotations

from typing import Any

import psycopg2
import psycopg2.extras

from .settings import SETTINGS


def _connect(service: str):
    conn = psycopg2.connect(SETTINGS.db_dsn(service), connect_timeout=5)
    # Server-enforced: any INSERT/UPDATE/DELETE/DDL raises ReadOnlySqlTransaction.
    conn.set_session(readonly=True, autocommit=True)
    return conn


def db_rows(service: str, sql: str, params: Any = None) -> list[dict[str, Any]]:
    """Run a SELECT against ``service``'s database and return all rows as dicts.

    ``params`` uses psycopg2 placeholders (``%s`` with a tuple, ``%(n)s`` with a dict).
    """
    conn = _connect(service)
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def db_row(service: str, sql: str, params: Any = None) -> dict[str, Any] | None:
    """First row of a read-only query, or None. Use inside wait_until for async effects."""
    rows = db_rows(service, sql, params)
    return rows[0] if rows else None
