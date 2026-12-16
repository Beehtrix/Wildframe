"""Grafana can jump from a Loki log line to its trace and back (#1299)."""

import json
import re
from pathlib import Path

import yaml

DS = Path(__file__).resolve().parents[2] / "infrastructure/grafana/provisioning/datasources"


def _datasources() -> dict[str, dict]:
    out = {}
    for f in DS.glob("*.y*ml"):
        for d in yaml.safe_load(f.read_text())["datasources"]:
            out[d["name"]] = d
    return out


def test_loki_derived_field_points_at_the_trace_datasource():
    ds = _datasources()
    field = ds["Loki"]["jsonData"]["derivedFields"][0]
    assert field["datasourceUid"] == ds["Jaeger"]["uid"]
    assert ds["Jaeger"]["type"] == "jaeger"


def test_derived_field_regex_matches_the_documented_log_line_shape():
    """Matches the SDK's json.dumps output (`"trace_id": "<32 hex>"`); the SDK test
    test_log_inside_a_span_carries_its_trace_and_span_ids pins that the formatter emits it."""
    field = _datasources()["Loki"]["jsonData"]["derivedFields"][0]
    trace_id = "0af7651916cd43dd8448eb211c80319c"
    line = json.dumps(
        {"level": "INFO", "message": "m", "trace_id": trace_id, "span_id": "b7ad6b7169203331"}
    )
    m = re.search(field["matcherRegex"], line)
    assert m and m.group(1) == trace_id
    assert not re.search(field["matcherRegex"], json.dumps({"trace_id": ""}))


def test_every_datasource_uid_is_unique():
    uids = [d["uid"] for d in _datasources().values()]
    assert len(uids) == len(set(uids)) == 3
