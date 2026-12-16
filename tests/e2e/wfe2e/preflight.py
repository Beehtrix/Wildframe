"""Preflight: is the stack this suite needs actually there? Returns problems; never skips."""

from __future__ import annotations

import httpx
import psycopg2

from .settings import SERVICE_DATABASES, SETTINGS


def check_stack() -> list[str]:
    problems: list[str] = []
    # 1. gateway (the contract: everything under test goes through it)
    try:
        r = httpx.get(f"{SETTINGS.base_url}/gateway/health", verify=SETTINGS.tls_verify, timeout=5)
        if r.status_code != 200:
            problems.append(
                f"gateway {SETTINGS.base_url}/gateway/health returned HTTP {r.status_code}"
            )
    except httpx.HTTPError as exc:
        problems.append(f"gateway {SETTINGS.base_url} is unreachable: {exc!r}")
    # 2. every service database (effect assertions read them; an empty DB means schema bootstrap did not run)
    for svc in SERVICE_DATABASES:
        try:
            conn = psycopg2.connect(SETTINGS.db_dsn(svc), connect_timeout=5)
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "select count(*) from information_schema.tables where table_schema = 'public'"
                    )
                    tables = cur.fetchone()[0]
            finally:
                conn.close()
            if tables == 0 and svc not in SETTINGS.known_empty_dbs:
                problems.append(
                    f"database for '{svc}' has no tables (schema bootstrap did not run)"
                )
        except psycopg2.Error as exc:
            problems.append(
                f"database for '{svc}' unreachable (E2E_DB_DSN_{svc.upper()}): {str(exc).strip()[:160]}"
            )
    # 3. Elasticsearch
    try:
        r = httpx.get(f"{SETTINGS.es_url}/_cluster/health", timeout=5)
        if r.status_code != 200:
            problems.append(f"elasticsearch {SETTINGS.es_url} returned HTTP {r.status_code}")
    except httpx.HTTPError as exc:
        problems.append(f"elasticsearch {SETTINGS.es_url} is unreachable (E2E_ES_URL): {exc!r}")
    # 4. Mailpit, only when this stack has one
    if SETTINGS.mailpit_url:
        try:
            r = httpx.get(f"{SETTINGS.mailpit_url}/api/v1/info", timeout=5)
            if r.status_code != 200:
                problems.append(f"mailpit {SETTINGS.mailpit_url} returned HTTP {r.status_code}")
        except httpx.HTTPError as exc:
            problems.append(
                f"mailpit {SETTINGS.mailpit_url} is unreachable "
                f"(E2E_MAILPIT_URL; set it empty if this stack has none): {exc!r}"
            )
    return problems
