"""Kafka trace-context propagation helpers; need only ``opentelemetry-api``.

See :mod:`wildframe_observability.httpx_tracing` for the HTTP client side.

* :func:`kafka_headers` / :func:`context_from_kafka_headers` carry the trace
  context and the correlation/request IDs across Kafka in message headers.
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence

from opentelemetry import context as otel_context
from opentelemetry.propagate import extract, inject

from wildframe_observability.logging import get_correlation_id, get_request_id

_TRACER_NAME = "wildframe_observability.httpx"

CORRELATION_HEADER = "x-correlation-id"
REQUEST_HEADER = "x-request-id"


def kafka_headers() -> list[tuple[str, bytes]]:
    """Headers for an outgoing Kafka message: trace context + correlation IDs."""
    carrier: dict[str, str] = {}
    inject(carrier)
    for name, value in (
        (CORRELATION_HEADER, get_correlation_id()),
        (REQUEST_HEADER, get_request_id()),
    ):
        if value:
            carrier[name] = value
    return [(k, v.encode("utf-8")) for k, v in carrier.items()]


def _headers_to_dict(headers: Iterable[tuple[str, Any]] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in headers or ():
        try:
            k, v = item
        except (TypeError, ValueError):
            continue
        if isinstance(v, (bytes, bytearray)):
            v = bytes(v).decode("utf-8", "replace")
        if isinstance(k, str) and isinstance(v, str):
            out[k.lower()] = v
    return out


def context_from_kafka_headers(
    headers: Sequence[tuple[str, Any]] | None,
) -> tuple[otel_context.Context, dict[str, str]]:
    """Extract (otel context, lower-cased header dict) from consumed headers."""
    as_dict = _headers_to_dict(headers)
    return extract(as_dict), as_dict
