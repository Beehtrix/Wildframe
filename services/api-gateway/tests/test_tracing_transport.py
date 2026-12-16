import pytest


@pytest.mark.asyncio
async def test_shared_upstream_client_propagates_trace_context():
    """The shared client must go through TracingTransport (sends traceparent)."""
    from wildframe_observability.httpx_tracing import TracingTransport

    import app.middleware as mw

    async with mw.shared_client_lifespan():
        assert isinstance(mw.get_shared_client()._transport, TracingTransport)
