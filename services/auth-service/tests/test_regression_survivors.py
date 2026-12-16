"""Regression tests for gaps found by the Q2 mutation study (auth-service).

* ``POST /auth/change-password`` bumps ``auth_version`` and revokes refresh
  tokens as two separate steps. The existing route test asserts both in one
  body, so a regression in one step is caught but not isolated. One test per
  step, against the live route, so each failure names the step that broke.
* ``GET /auth/me`` with a token whose ``aud`` is not this service's.
"""

# Fixtures are imported from the sibling test modules that define them (pytest
# resolves them by name), which ruff reads as unused imports / redefinitions.
# ruff: noqa: F401, F811

from jose import jwt

from test_auth_routes_gaps import (
    GOOD_PASSWORD,
    _register,
    _token_for,
    app_db,
    client,
    make_client,
)

NEW_PASSWORD = "BrandNewPass456!"


def _change_password(client, account):
    return client.post(
        "/api/v1/auth/change-password",
        json={"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD},
        headers=account["headers"],
    )


def _login(client, account):
    response = client.post(
        "/api/v1/auth/login", json={"email": account["email"], "password": NEW_PASSWORD}
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_change_password_invalidates_the_old_access_token(client):
    """The ``auth_version`` bump: the pre-change access token stops working."""
    account = _register(client, email="cp-av@example.com")
    assert client.get("/api/v1/auth/me", headers=account["headers"]).status_code == 200

    assert _change_password(client, account).status_code == 204

    stale = client.get("/api/v1/auth/me", headers=account["headers"])
    assert stale.status_code == 401
    # Control: the account itself is fine; a token minted after the change works.
    fresh = _login(client, account)
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {fresh['access_token']}"}
        ).status_code
        == 200
    )


def test_change_password_revokes_the_old_refresh_token(client):
    """The revoke step: the pre-change refresh token can no longer be redeemed."""
    account = _register(client, email="cp-revoke@example.com")

    assert _change_password(client, account).status_code == 204

    old = client.post("/api/v1/auth/refresh", json={"refresh_token": account["refresh_token"]})
    assert old.status_code == 401
    # Control: a refresh token issued after the change is redeemable.
    fresh = _login(client, account)
    renewed = client.post("/api/v1/auth/refresh", json={"refresh_token": fresh["refresh_token"]})
    assert renewed.status_code == 200


def test_me_rejects_a_token_issued_for_a_foreign_audience(client):
    """Right user, key, issuer, type, version and expiry; only ``aud`` is foreign."""
    account = _register(client, email="aud@example.com")
    user_id = jwt.get_unverified_claims(account["access_token"])["sub"]

    good = _token_for(account["email"], user_id=user_id)
    foreign = _token_for(account["email"], user_id=user_id, aud="some-other-service")

    control = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {good}"})
    assert control.status_code == 200
    rejected = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {foreign}"})
    assert rejected.status_code == 401
