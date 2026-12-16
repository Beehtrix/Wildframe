"""One trace must span gateway -> service -> Kafka consumer (#1297).

Uses the OpenTelemetry in-memory exporter. The gateway and service are real
FastAPI apps instrumented the way ``wire_observability`` does it, linked by the
real :class:`TracingTransport`; the event goes through ``KafkaEventPublisher``
(fake aiokafka producer) and its headers are replayed into
``KafkaEventSubscriber._process_message``.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from wildframe_events.event import DomainEvent
from wildframe_events.publisher import KafkaEventPublisher
from wildframe_events.subscriber import KafkaEventSubscriber
from wildframe_events.topics import Topic
from wildframe_observability.httpx_tracing import TracingTransport
from wildframe_observability.logging import correlation_id_var, request_id_var


class _Producer:
    def __init__(self, **kwargs):
        pass

    async def start(self):
        pass

    async def stop(self):
        pass

    async def send_and_wait(self, *, topic, key, value, headers=None):
        _Producer.sent.append({"topic": topic, "key": key, "value": value, "headers": headers})


_Producer.sent = []


@pytest.fixture
def spans():
    """Install an in-memory provider as the global one for this test only."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    once = trace._TRACER_PROVIDER_SET_ONCE
    saved = (trace._TRACER_PROVIDER, once._done)
    trace._TRACER_PROVIDER, once._done = provider, True
    try:
        yield provider, exporter
    finally:
        trace._TRACER_PROVIDER, once._done = saved


@pytest.mark.asyncio
async def test_single_trace_spans_gateway_service_and_consumer(spans, monkeypatch):
    provider, exporter = spans
    import aiokafka

    monkeypatch.setattr(aiokafka, "AIOKafkaProducer", _Producer)
    _Producer.sent = []
    handled = []

    # --- service: handles the HTTP call and publishes a domain event --------
    service = FastAPI()
    publisher = KafkaEventPublisher("kafka:9092")

    @service.post("/register")
    async def register():
        await publisher.publish(
            DomainEvent.create(Topic.CONTENT_UPLOADED, "k1", {"content_id": "c1"}, producer="svc")
        )
        return {"ok": True}

    FastAPIInstrumentor.instrument_app(service, tracer_provider=provider)

    # --- gateway: proxies to the service through the shared client ---------
    client = httpx.AsyncClient(
        transport=TracingTransport(httpx.ASGITransport(app=service)), base_url="http://svc"
    )
    gateway = FastAPI()

    @gateway.post("/api/register")
    async def proxy():
        request_id_var.set("req-from-gateway-1")
        correlation_id_var.set("corr-from-gateway-1")
        r = await client.post("/register")
        return r.json()

    FastAPIInstrumentor.instrument_app(gateway, tracer_provider=provider)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=gateway), base_url="http://gw"
    ) as edge:
        resp = await edge.post("/api/register")
    assert resp.status_code == 200

    # --- consumer: replay the produced message into the subscriber ---------
    msg = _Producer.sent[0]
    header_names = {k for k, _ in msg["headers"]}
    assert {"traceparent", "x-correlation-id"} <= header_names

    sub = KafkaEventSubscriber("kafka:9092", "g1")

    async def handler(event):
        handled.append((event, trace.get_current_span().get_span_context().trace_id))

    await sub.subscribe(Topic.CONTENT_UPLOADED, handler)
    raw = json.dumps(msg["value"].to_dict()).encode()
    message = SimpleNamespace(
        topic=Topic.CONTENT_UPLOADED, key=b"k1", value=raw, headers=msg["headers"], timestamp=None
    )
    await sub._process_message(message)

    finished = exporter.get_finished_spans()
    trace_ids = {s.context.trace_id for s in finished}
    assert len(trace_ids) == 1, [(s.name, hex(s.context.trace_id)) for s in finished]
    kinds = {s.kind for s in finished}
    assert {SpanKind.SERVER, SpanKind.CLIENT, SpanKind.PRODUCER, SpanKind.CONSUMER} <= kinds
    # the handler ran inside the consumer span, on the same trace
    assert handled and handled[0][1] == next(iter(trace_ids))
    # correlation ID survived the Kafka hop
    assert handled[0][0].correlation_id == "corr-from-gateway-1"
    consumer = next(s for s in finished if s.kind == SpanKind.CONSUMER)
    producer = next(s for s in finished if s.kind == SpanKind.PRODUCER)
    assert consumer.parent.span_id == producer.context.span_id


def test_without_a_tracer_provider_nothing_is_injected():
    from wildframe_observability.tracing import kafka_headers

    names = {k for k, _ in kafka_headers()}
    assert "traceparent" not in names


@pytest.mark.asyncio
async def test_consumer_takes_correlation_id_from_headers_when_envelope_has_none(spans):
    handled = []
    sub = KafkaEventSubscriber("kafka:9092", "g1")

    async def handler(event):
        handled.append(event)

    await sub.subscribe(Topic.CONTENT_UPLOADED, handler)
    event = DomainEvent(
        topic=Topic.CONTENT_UPLOADED, key="k", payload={"content_id": "c"}, correlation_id=None
    )
    message = SimpleNamespace(
        topic=Topic.CONTENT_UPLOADED,
        key=b"k",
        value=json.dumps(event.to_dict()).encode(),
        headers=[("x-correlation-id", b"hdr-corr-0001")],
        timestamp=None,
    )
    await sub._process_message(message)
    assert handled[0].correlation_id == "hdr-corr-0001"
