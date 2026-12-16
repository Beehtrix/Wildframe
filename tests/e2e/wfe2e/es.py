"""Elasticsearch assertions over plain HTTP (no client library needed)."""

from __future__ import annotations

from typing import Any

import httpx

from .settings import SETTINGS


def es_doc(index: str, doc_id: str) -> dict[str, Any] | None:
    """``_source`` of a document, or None when the index or document does not exist (yet)."""
    r = httpx.get(f"{SETTINGS.es_url}/{index}/_doc/{doc_id}", timeout=10)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json().get("_source")


def es_search(index: str, query: dict[str, Any]) -> list[dict[str, Any]]:
    """Hits' ``_source`` for a query body (``{"query": {...}}``); [] if the index does not exist yet."""
    r = httpx.post(f"{SETTINGS.es_url}/{index}/_search", json=query, timeout=10)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    return [h["_source"] for h in r.json()["hits"]["hits"]]
