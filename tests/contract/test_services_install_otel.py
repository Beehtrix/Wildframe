"""Every service image must install the OpenTelemetry packages (#1298).

`wire_observability` imports the OTel SDK, OTLP exporter and FastAPI
instrumentation lazily and, when they are missing, logs one error and runs with
no spans. The SDK is copied into each image rather than pip-installed, so its
own dependencies never arrive: the service's requirements.txt has to name them.
Ten of fifteen services did not, so setting JAEGER_ENABLED=true changed nothing.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SERVICES = sorted(
    p for p in (Path(__file__).resolve().parents[2] / "services").glob("*/requirements.txt")
)
REQUIRED = (
    "opentelemetry-api",
    "opentelemetry-sdk",
    "opentelemetry-exporter-otlp-proto-grpc",
    "opentelemetry-instrumentation-fastapi",
)


@pytest.mark.parametrize("req", SERVICES, ids=lambda p: p.parent.name)
def test_service_requirements_include_the_otel_runtime(req: Path):
    text = req.read_text()
    missing = [
        name for name in REQUIRED if not re.search(rf"^{re.escape(name)}==\S+", text, re.MULTILINE)
    ]
    assert not missing, f"{req.parent.name} requirements.txt lacks pinned {missing}"
