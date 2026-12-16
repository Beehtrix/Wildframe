"""httpx client tracing that needs only ``opentelemetry-api`` (no extra package).

:class:`TracingTransport` wraps an httpx transport so every outbound request
runs in a CLIENT span and carries a W3C ``traceparent`` header. With no tracer
provider configured the API is a no-op and nothing is injected.
"""

from __future__ import annotations

import httpx
from opentelemetry import trace
from opentelemetry.propagate import inject
from opentelemetry.trace import SpanKind, Status, StatusCode

_TRACER_NAME = "wildframe_observability.httpx"


class TracingTransport(httpx.AsyncBaseTransport):
    """Async httpx transport that traces and propagates context upstream."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        tracer = trace.get_tracer(_TRACER_NAME)
        with tracer.start_as_current_span(
            f"HTTP {request.method}",
            kind=SpanKind.CLIENT,
            attributes={
                "http.request.method": request.method,
                "url.full": _redact_url(request.url),
                "server.address": request.url.host,
            },
        ) as span:
            carrier: dict[str, str] = {}
            inject(carrier)
            for name, value in carrier.items():
                request.headers[name] = value
            try:
                response = await self._inner.handle_async_request(request)
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                raise
            span.set_attribute("http.response.status_code", response.status_code)
            if response.status_code >= 500:
                span.set_status(Status(StatusCode.ERROR))
            return response

    async def aclose(self) -> None:
        await self._inner.aclose()


def _redact_url(url: httpx.URL) -> str:
    """URL without query string or credentials (both may carry secrets/PII)."""
    return f"{url.scheme}://{url.host}{':' + str(url.port) if url.port else ''}{url.path}"
