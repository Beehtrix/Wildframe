"""JSON logs carry trace_id/span_id so Loki can link a line to its trace (#1299)."""

import json
import logging

from opentelemetry.sdk.trace import TracerProvider

from wildframe_observability.logging import JSONFormatter, service_slug, set_request_id

SCHEMA = {
    "timestamp",
    "level",
    "logger",
    "message",
    "request_id",
    "correlation_id",
    "trace_id",
    "span_id",
    "service_name",
    "service",
}


def _line(fmt: JSONFormatter) -> dict:
    rec = logging.LogRecord("t", logging.INFO, "f", 1, "msg", None, None)
    return json.loads(fmt.format(rec))


def test_log_inside_a_span_carries_its_trace_and_span_ids():
    tracer = TracerProvider().get_tracer("t")
    set_request_id("req-corr-0001")
    try:
        with tracer.start_as_current_span("op") as span:
            out = _line(JSONFormatter(service_name="Api Gateway"))
    finally:
        set_request_id("")  # do not leak into other tests
    ctx = span.get_span_context()
    assert out["trace_id"] == format(ctx.trace_id, "032x")
    assert out["span_id"] == format(ctx.span_id, "016x")
    assert out["request_id"] == "req-corr-0001"


def test_schema_is_fixed_and_ids_are_empty_outside_a_span():
    out = _line(JSONFormatter(service_name="Api Gateway"))
    assert SCHEMA <= out.keys()
    assert out["trace_id"] == "" and out["span_id"] == ""
    # raw name kept (matches the Prometheus `service` label source), slug added
    assert out["service_name"] == "Api Gateway" and out["service"] == "api-gateway"


def test_service_slug():
    assert service_slug("Media Pipeline") == "media-pipeline"
    assert service_slug("auth-service") == "auth-service"
