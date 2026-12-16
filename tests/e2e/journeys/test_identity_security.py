"""Identity journeys: JWKS trust, MFA-secret key separation (#767), consent, the shipped /auth rate limit,
and the identity routes that exist in the code but are not mounted (strict xfail, one per gap)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import uuid

import jwt  # PyJWT, only to FORGE tokens in the test (tests/e2e/requirements.txt)
import pytest
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from identity_helpers import AUTH, USERS, bearer, env_int, new_account, register, totp

from wfe2e import db_row

PRIVACY = "/auth/api/v1/privacy"


# --------------------------------------------------------------------------- JWKS
def _b64url_json(obj) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()


@pytest.mark.journey
def test_token_signed_by_another_key_is_rejected_everywhere(client, unique_user):
    """A token with real claims and the real ``kid`` but signed by a foreign RSA key must be refused by
    auth-service AND by user-service (which verifies through auth-service's JWKS)."""
    user, uid, tokens = new_account(client, unique_user, "jwks")
    real = tokens["access_token"]
    # control: the genuine token is accepted by both
    assert client.get(f"{AUTH}/me", headers=bearer(real)).status_code == 200
    assert client.get(f"{USERS}/profiles/{uid}", headers=bearer(real)).status_code == 200

    jwks = client.get("/auth/.well-known/jwks.json").json()["keys"]
    assert jwks and jwks[0]["alg"] == "RS256"
    header = jwt.get_unverified_header(real)
    claims = jwt.decode(real, options={"verify_signature": False})
    claims["exp"] = int(time.time()) + 600

    foreign = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = foreign.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    forged = jwt.encode(
        claims, pem, algorithm="RS256", headers={k: v for k, v in header.items() if k == "kid"}
    )
    # unsigned token with the same claims
    unsigned = f"{_b64url_json({'alg': 'none', 'typ': 'JWT'})}.{_b64url_json(claims)}."
    # real header + payload, signature of another token (tampered signature)
    h, p, s = real.split(".")
    tampered = f"{h}.{p}.{s[:-4]}{'AAAA' if not s.endswith('AAAA') else 'BBBB'}"

    for name, token in [
        ("foreign RSA key, same kid", forged),
        ("alg none", unsigned),
        ("tampered signature", tampered),
    ]:
        assert (
            client.get(f"{AUTH}/me", headers=bearer(token)).status_code == 401
        ), f"auth-service accepted {name}"
        r = client.get(f"{USERS}/profiles/{uid}", headers=bearer(token))
        assert r.status_code == 401, f"user-service accepted {name}: {r.status_code} {r.text}"


# --------------------------------------------------------------------------- #767
def _fernet(key: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


@pytest.mark.journey
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="#767: MFA secrets are Fernet-encrypted with a key derived from JWT_SECRET_KEY "
    "(MFA_ENCRYPTION_KEY is unset), so the signing-key secret also decrypts every stored TOTP secret",
)
def test_mfa_secret_is_not_decryptable_with_the_jwt_secret(client, auth_target, unique_user):
    """Read-only: enrol MFA, read users.mfa_secret from auth_db, try the JWT secret as the Fernet key.

    Needs E2E_JWT_SECRET_KEY (the auth-service JWT_SECRET_KEY of the stack under test). The secure
    behaviour is that it does NOT decrypt; today it does, hence the strict xfail.
    """
    key = os.environ.get("E2E_JWT_SECRET_KEY")
    if not key:
        raise RuntimeError(
            "set E2E_JWT_SECRET_KEY to the stack's JWT_SECRET_KEY (not a skip: this test needs it)"
        )
    user, uid, tokens = new_account(client, unique_user, "k767")
    http, prefix = auth_target
    r = http.post(f"{prefix}/mfa/setup", headers=bearer(tokens["access_token"]), json={})
    if (
        r.status_code != 200
    ):  # a precondition, NOT an AssertionError (that would be swallowed by the xfail)
        raise RuntimeError(
            f"MFA setup did not work, so #767 was not checked: {r.status_code} {r.text}"
        )
    secret = r.json()["secret"]
    stored = db_row("auth", "select mfa_secret from users where id = %s", (str(uid),))["mfa_secret"]
    assert secret not in stored
    try:
        recovered = _fernet(key).decrypt(stored.encode()).decode()
    except InvalidToken:
        recovered = None
    assert (
        recovered != secret
    ), "the stored TOTP secret was decrypted with the JWT signing secret alone"


# --------------------------------------------------------------------------- consent
@pytest.mark.journey
def test_consent_is_recorded_and_owner_only(client, unique_user):
    owner, oid, otok = new_account(client, unique_user, "cons")
    other, _, xtok = new_account(client, unique_user, "cons-x")
    oh, xh = bearer(otok["access_token"]), bearer(xtok["access_token"])
    body = {
        "user_id": str(oid),
        "consent_type": "marketing",
        "jurisdiction": "GDPR",
        "granted": True,
        "version": "1.0",
    }

    r = client.post(f"{PRIVACY}/consent", headers=oh, json=body)
    assert r.status_code == 201, r.text
    row = db_row(
        "auth",
        "select granted, granted_at, version from consent_records where user_id = %s and consent_type = 'marketing'",
        (str(oid),),
    )
    assert row["granted"] is True and row["granted_at"] is not None and row["version"] == "1.0"
    assert (
        client.post(f"{PRIVACY}/consent", headers=oh, json=body).status_code == 409
    )  # one record per type

    listed = client.get(f"{PRIVACY}/consent", headers=oh, params={"user_id": str(oid)}).json()
    assert [c["consent_type"] for c in listed] == ["marketing"]

    # another user can neither read nor write the owner's consent, and learns nothing
    r = client.get(f"{PRIVACY}/consent", headers=xh, params={"user_id": str(oid)})
    assert r.status_code == 403 and "marketing" not in r.text
    r = client.post(f"{PRIVACY}/consent", headers=xh, json={**body, "consent_type": "analytics"})
    assert r.status_code == 403
    assert (
        db_row(
            "auth",
            "select 1 as x from consent_records where user_id = %s and consent_type = 'analytics'",
            (str(oid),),
        )
        is None
    )
    assert client.get(f"{PRIVACY}/consent", params={"user_id": str(oid)}).status_code == 401


# --------------------------------------------------------------------------- shipped rate limit
@pytest.mark.journey
@pytest.mark.shipped_limits
def test_auth_rate_limit_returns_429_after_the_configured_limit(client, unique_user):
    """Gateway ``RATE_LIMIT_AUTH`` (shipped: 5 per 60 s per IP, all of /auth/*).

    The limit is read from E2E_RATE_LIMIT_AUTH (default 5, the shipped value in
    services/api-gateway/app/core/settings.py). Needs a gateway running the SHIPPED limits, so it is
    deselected by default (pytest.ini: -m "not shipped_limits"). Run it ALONE on a stack started with
    HS_E2E_LIMITS=0, with no other /auth traffic from this IP in the last 60 s:
        pytest tests/e2e -m shipped_limits
    It fails (no 429) on the raised-limit host stack, which is the point of the marker.
    """
    limit = env_int("E2E_RATE_LIMIT_AUTH", 5)
    burst = env_int("E2E_RATE_LIMIT_BURST_AUTH", 10)
    assert (
        limit < burst
    ), "the sustained limit must be the binding one for this test (burst is per 10 s)"
    ghost = unique_user("rl")
    statuses = [
        client.post(
            f"{AUTH}/login", json={"email": ghost.email, "password": ghost.password}
        ).status_code
        for _ in range(limit + 1)
    ]
    assert (
        statuses[:limit] == [401] * limit
    ), f"the first {limit} requests must reach auth-service: {statuses}"
    assert (
        statuses[limit] == 429
    ), f"request {limit + 1} must be rate limited, got {statuses} (is this stack on raised limits?)"


# --------------------------------------------------------------------------- not mounted (strict xfail)
# Each of these routers exists in the code (services/<svc>/app/api/routes/<name>.py) but is never
# include_router'ed, so the gateway answers 404. Each test states what the journey would assert; it flips
# (XPASS = failure) when the router is mounted, which is also the moment its authorization needs review.
GAP = "router defined but never mounted (404 on the stack)"


@pytest.mark.journey
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=f"user-service child-accounts: {GAP}; also has no auth dependency",
)
def test_child_account_link_requires_the_parent_and_is_persisted(client, unique_user):
    parent, pid, ptok = new_account(client, unique_user, "par")
    child, cid, _ = new_account(client, unique_user, "kid")
    body = {"child_user_id": str(cid), "parent_user_id": str(pid), "relationship": "parent"}
    # when mounted it must refuse an anonymous caller (today's code has no auth dependency at all)
    assert client.post(f"{USERS}/child-accounts", json=body).status_code in (401, 403)
    r = client.post(f"{USERS}/child-accounts", headers=bearer(ptok["access_token"]), json=body)
    assert r.status_code == 201, r.text
    row = db_row(
        "user",
        "select parental_consent_verified from child_accounts where child_user_id = %s",
        (str(cid),),
    )
    assert row == {"parental_consent_verified": False}
    assert [
        c["child_user_id"]
        for c in client.get(
            f"{USERS}/child-accounts/{pid}", headers=bearer(ptok["access_token"])
        ).json()
    ] == [str(cid)]


@pytest.mark.journey
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=f"user-service /dsar: {GAP}; also has no auth dependency",
)
def test_dsar_request_is_owner_only(client, unique_user):
    owner, oid, otok = new_account(client, unique_user, "dsar")
    other, _, xtok = new_account(client, unique_user, "dsar-x")
    body = {"user_id": str(oid), "request_type": "access"}
    assert client.post(f"{USERS}/dsar", json=body).status_code in (401, 403)
    r = client.post(f"{USERS}/dsar", headers=bearer(otok["access_token"]), json=body)
    assert r.status_code == 201, r.text
    dsar_id = r.json()["id"]
    assert db_row("user", "select user_id from dsar_requests where id = %s", (dsar_id,)) is not None
    assert (
        client.get(f"{USERS}/dsar/{dsar_id}", headers=bearer(otok["access_token"])).status_code
        == 200
    )
    r = client.get(f"{USERS}/dsar/{dsar_id}", headers=bearer(xtok["access_token"]))
    assert r.status_code in (403, 404) and str(oid) not in r.text


@pytest.mark.journey
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=f"per-service DSAR export (content /dsar/export/{{uid}}): {GAP}",
)
def test_dsar_export_is_available_to_the_owner_only(client, unique_user):
    owner, oid, otok = new_account(client, unique_user, "exp")
    other, _, xtok = new_account(client, unique_user, "exp-x")
    path = f"/content/api/v1/dsar/export/{oid}"
    r = client.get(path, headers=bearer(otok["access_token"]))
    assert r.status_code == 200, r.text
    r = client.get(path, headers=bearer(xtok["access_token"]))
    assert r.status_code in (403, 404) and str(oid) not in r.text


@pytest.mark.journey
def test_nobody_else_can_read_another_users_dsar_export(client, unique_user):
    """Guard that holds today and after the export is mounted: another user never gets data (403 or 404)."""
    owner, oid, _ = new_account(client, unique_user, "exg")
    other, _, xtok = new_account(client, unique_user, "exg-x")
    for path in (f"/content/api/v1/dsar/export/{oid}", f"{USERS}/dsar/{uuid.uuid4()}"):
        r = client.get(path, headers=bearer(xtok["access_token"]))
        assert r.status_code in (403, 404), f"{path}: {r.status_code} {r.text}"
        assert str(oid) not in r.text


@pytest.mark.journey
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=f"auth-service age verification (/age/verify, /age/check): {GAP}",
)
def test_age_verification_is_recorded(client, unique_user):
    user, uid, tok = new_account(client, unique_user, "age")
    r = client.post(
        "/auth/api/v1/age/verify",
        headers=bearer(tok["access_token"]),
        json={
            "user_id": str(uid),
            "declared_age": 12,
            "jurisdiction": "GDPR",
            "verification_method": "self_declare",
        },
    )
    assert r.status_code == 201, r.text
    assert db_row(
        "auth", "select is_minor from age_verifications where user_id = %s", (str(uid),)
    ) == {"is_minor": True}


@pytest.mark.journey
@pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"auth-service /dsar/verify: {GAP}")
def test_dsar_identity_verification_rejects_another_users_token(client, unique_user):
    owner, oid, otok = new_account(client, unique_user, "dv")
    other, _, xtok = new_account(client, unique_user, "dv-x")
    body = {"user_id": str(oid), "verification_method": "email"}
    assert (
        client.post(
            "/auth/api/v1/dsar/verify", headers=bearer(xtok["access_token"]), json=body
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/auth/api/v1/dsar/verify", headers=bearer(otok["access_token"]), json=body
        ).status_code
        == 200
    )


@pytest.mark.journey
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=f"user-service /privacy/consent: {GAP}; also has no auth dependency",
)
def test_user_service_consent_requires_auth(client, unique_user):
    user, uid, tok = new_account(client, unique_user, "ucons")
    body = {
        "user_id": str(uid),
        "consent_type": "marketing",
        "jurisdiction": "GDPR",
        "granted": True,
        "version": "1.0",
    }
    assert client.post(f"{USERS}/privacy/consent", json=body).status_code in (401, 403)
    assert (
        client.post(
            f"{USERS}/privacy/consent", headers=bearer(tok["access_token"]), json=body
        ).status_code
        == 201
    )
