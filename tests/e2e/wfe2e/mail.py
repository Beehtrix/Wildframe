"""Mailpit read-back (REST). Mail is observed, never mocked."""

from __future__ import annotations

from typing import Any

import httpx

from .settings import SETTINGS


def mailpit_messages(to: str) -> list[dict[str, Any]]:
    """Messages addressed to ``to`` (newest first). Empty list when none has arrived.

    Raises AssertionError if this stack has no Mailpit (E2E_MAILPIT_URL empty): a mail
    assertion on a stack that cannot deliver mail must fail, not pass vacuously.
    """
    if not SETTINGS.mailpit_url:
        raise AssertionError(
            "mailpit_messages() used but E2E_MAILPIT_URL is empty: this stack has no Mailpit"
        )
    r = httpx.get(f"{SETTINGS.mailpit_url}/api/v1/search", params={"query": f"to:{to}"}, timeout=10)
    r.raise_for_status()
    return r.json().get("messages") or []
