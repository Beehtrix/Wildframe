#!/usr/bin/env python3
"""Chart test: billing-service must receive its Stripe credentials in production.

billing-service's settings validator rejects the placeholder Stripe key and
webhook secret when ENVIRONMENT=production (the chart's default), so a Deployment
without secretKeyRefs for them crash-loops. Every assertion shells out to
`helm template` and parses the render.

Usage:
    python3 tests/test_billing_stripe_secrets.py
"""

from __future__ import annotations

import yaml

from test_production_external import PROD, assert_fail, assert_success, helm_template

NS = "wildframe-production"
STRIPE_ENV = ("STRIPE_API_KEY", "STRIPE_WEBHOOK_SECRET")


def stripe_refs(stdout: str) -> dict[str, dict[str, tuple]]:
    """{deployment: {env name: (secret name, key)}} for the Stripe env vars."""
    found: dict[str, dict[str, tuple]] = {}
    for doc in yaml.safe_load_all(stdout):
        if not doc or doc.get("kind") != "Deployment":
            continue
        for container in doc["spec"]["template"]["spec"].get("containers", []):
            for env in container.get("env", []):
                if env.get("name") in STRIPE_ENV:
                    ref = env["valueFrom"]["secretKeyRef"]
                    found.setdefault(doc["metadata"]["name"], {})[env["name"]] = (
                        ref["name"],
                        ref["key"],
                    )
    return found


def test_production_injects_stripe_secrets_into_billing_only():
    res = helm_template(NS, PROD, [])
    assert_success(res, "production render")
    assert stripe_refs(res.stdout) == {
        "billing-service": {
            "STRIPE_API_KEY": ("wildframe-runtime", "STRIPE_API_KEY"),
            "STRIPE_WEBHOOK_SECRET": ("wildframe-runtime", "STRIPE_WEBHOOK_SECRET"),
        }
    }


def test_rendered_refs_follow_configured_key_names():
    res = helm_template(
        NS,
        PROD,
        [("secrets.stripeApiKeyKey", "KEY_V2"), ("secrets.stripeWebhookSecretKey", "WH_V2")],
    )
    assert_success(res, "production with renamed keys")
    refs = stripe_refs(res.stdout)["billing-service"]
    assert refs["STRIPE_API_KEY"][1] == "KEY_V2"
    assert refs["STRIPE_WEBHOOK_SECRET"][1] == "WH_V2"


def test_production_fails_loudly_without_stripe_keys():
    for key in ("stripeApiKeyKey", "stripeWebhookSecretKey"):
        res = helm_template(NS, PROD, [(f"secrets.{key}", "")])
        assert_fail(res, f"production with empty {key}")
        assert f"secrets.{key}" in res.stderr, res.stderr.strip()


def test_default_render_still_works():
    assert_success(helm_template("wildframe", None, []), "default values")


if __name__ == "__main__":
    for check in (
        test_production_injects_stripe_secrets_into_billing_only,
        test_rendered_refs_follow_configured_key_names,
        test_production_fails_loudly_without_stripe_keys,
        test_default_render_still_works,
    ):
        check()
        print("ok", check.__name__)
