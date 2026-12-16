"""docs/OBSERVABILITY.md must only query metrics that exist."""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOC = (REPO / "docs/OBSERVABILITY.md").read_text()
METRICS = (REPO / "packages/sdk/wildframe_observability/metrics.py").read_text()


def test_every_metric_in_the_runbook_is_defined():
    names = set(re.findall(r"\b(http_[a-z_]+?)(?:_bucket)?\b(?=[{\[ )])", DOC))
    assert names
    for n in names:
        assert f'"{n}"' in METRICS, n

