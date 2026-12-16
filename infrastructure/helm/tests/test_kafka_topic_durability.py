#!/usr/bin/env python3
"""Chart policy test: KafkaTopic durability comes from values, production is replicated.

A topic with ``replicas: 1`` loses data when its one broker dies, and a topic
without ``min.insync.replicas`` lets ``acks=all`` producers (the SDK default)
succeed with a single copy. Production must run 3 replicas with
``min.insync.replicas=2`` and an explicit retention; dev and staging keep a
single replica (one broker) with ``min.insync.replicas=1`` so producers can write.
"""

import subprocess
from pathlib import Path

import yaml

HELM = Path(__file__).resolve().parent.parent
CHART = HELM / "wildframe"


def kafka_topics(namespace, values_file):
    cmd = ["helm", "template", "wildframe", str(CHART), "--namespace", namespace]
    if values_file:
        cmd += ["-f", str(HELM / values_file)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0, f"helm template failed: {res.stderr}"
    docs = [d for d in yaml.safe_load_all(res.stdout) if d and d["kind"] == "KafkaTopic"]
    assert docs, "no KafkaTopic rendered"
    return docs


def test_production_topics_are_replicated_with_min_isr_and_retention():
    for doc in kafka_topics("wildframe-production", "values-production.yaml"):
        spec = doc["spec"]
        assert spec["replicas"] == 3, f"{spec['topicName']}: replicas {spec['replicas']}"
        cfg = spec["config"]
        assert int(cfg["min.insync.replicas"]) == 2, spec["topicName"]
        assert int(cfg["retention.ms"]) >= 24 * 3600 * 1000, spec["topicName"]


def test_min_isr_never_exceeds_replicas():
    for namespace, values in [
        ("wildframe", None),
        ("wildframe-staging", "values-staging.yaml"),
        ("wildframe-production", "values-production.yaml"),
    ]:
        for doc in kafka_topics(namespace, values):
            spec = doc["spec"]
            cfg = spec.get("config", {})
            assert "retention.ms" in cfg, f"{values}: {spec['topicName']} has no explicit retention"
            assert int(cfg["min.insync.replicas"]) <= spec["replicas"], (
                f"{values}: {spec['topicName']} min.insync.replicas > replicas "
                "would block every acks=all producer"
            )
