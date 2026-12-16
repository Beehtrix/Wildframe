"""Smoke journey: register -> login -> /auth/me -> refresh -> logout, through the gateway.

Every step is asserted on its OBSERVABLE effect, not on "the request succeeded":

* register publishes ``user.registered`` on Kafka; the user-service consumer must turn
  it into a ``user_profiles`` row (read straight from users_db, bounded wait);
* login/refresh issue tokens whose server-side state is the ``refresh_tokens`` row in
  auth_db (stored as sha256 of the token): present after issue, consumed on refresh
  (rotation), gone after logout, and the revoked token is refused with 401.

Proven able to fail (AGENTS.md 19.1), see the PR body for the output:
  break: user-service restarted with KAFKA_BOOTSTRAP_SERVERS=localhost:1 (its consumer exits,
         the service stays healthy) -> test_smoke_journey goes red in the
         "user-service profile" wait, naming the hop, while every HTTP step is still green.
"""

from __future__ import annotations

import hashlib

import pytest

from wfe2e import db_row, wait_until

AUTH = "/auth/api/v1/auth"


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _refresh_row(token: str):
    """auth_db row that backs a refresh token (stored as sha256(token)); None once consumed/revoked."""
    digest = hashlib.sha256(token.encode()).hexdigest()
    return db_row(
        "auth", "select user_id, expires_at from refresh_tokens where token_hash = %s", (digest,)
    )


@pytest.mark.smoke
@pytest.mark.journey
@pytest.mark.kafka
def test_register_login_me_refresh_logout(client, unique_user):
    user = unique_user("smoke")

    # --- register
    r = client.post(f"{AUTH}/register", json=user.register_payload())
    assert r.status_code == 201, r.text
    registered = r.json()
    assert registered["access_token"] and registered["refresh_token"]

    # --- login
    r = client.post(f"{AUTH}/login", json=user.login_payload())
    assert r.status_code == 200, r.text
    tokens = r.json()
    access, refresh = tokens["access_token"], tokens["refresh_token"]
    assert refresh != registered["refresh_token"], "login must issue a new refresh token"

    # --- /auth/me returns THIS user
    r = client.get(f"{AUTH}/me", headers=_bearer(access))
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["email"] == user.email
    user_id = me["id"]

    # --- observable effect of the user.registered event (Kafka -> user-service consumer -> users_db)
    profile = wait_until(
        lambda: db_row(
            "user", "select user_id, is_active from user_profiles where user_id = %s", (user_id,)
        ),
        timeout=None,
        desc=f"user.registered -> user-service default profile row for user {user_id}",
        logs=("user-service", "auth-service"),
    )
    assert profile["is_active"] is True

    # --- server-side state behind the refresh token we hold
    old_row = _refresh_row(refresh)
    assert old_row is not None, "login must persist the refresh token in auth_db.refresh_tokens"
    assert str(old_row["user_id"]) == user_id

    # --- refresh rotates: new pair, old token consumed and refused
    r = client.post(f"{AUTH}/refresh", json={"refresh_token": refresh})
    assert r.status_code == 200, r.text
    rotated = r.json()
    new_access, new_refresh = rotated["access_token"], rotated["refresh_token"]
    assert new_refresh != refresh
    assert _refresh_row(refresh) is None, "refresh must consume the old refresh token"
    assert _refresh_row(new_refresh) is not None, "refresh must persist the new refresh token"
    assert client.post(f"{AUTH}/refresh", json={"refresh_token": refresh}).status_code == 401
    assert client.get(f"{AUTH}/me", headers=_bearer(new_access)).status_code == 200

    # --- logout (refresh token in the body, as the web app does) revokes the refresh token
    r = client.post(
        f"{AUTH}/logout", json={"refresh_token": new_refresh}, headers=_bearer(new_access)
    )
    assert r.status_code == 204, r.text
    assert _refresh_row(new_refresh) is None, "logout must delete the refresh token row"
    r = client.post(f"{AUTH}/refresh", json={"refresh_token": new_refresh})
    assert (
        r.status_code == 401
    ), f"a logged-out refresh token must be refused, got {r.status_code}: {r.text}"


# KNOWN BUG, one assertion only: through the gateway a body-less POST /auth/logout answers 502
# (the same request direct to auth-service answers 204). Fix: PR #1232 (gateway proxy error mapping).
# TODO(#1232): remove this marker when #1232 merges. It is strict, so once the fix is on the stack
# this test XPASSes and therefore FAILS, which is the reminder to delete the marker.
@pytest.mark.journey
@pytest.mark.xfail(
    strict=True, reason="gateway 502 on body-less POST /auth/logout, see PR #1232 (f2)"
)
def test_logout_with_bearer_only_through_gateway(client, unique_user):
    user = unique_user("logout")
    tokens = client.post(f"{AUTH}/register", json=user.register_payload()).json()
    access = tokens["access_token"]
    r = client.post(f"{AUTH}/logout", headers=_bearer(access))  # no body: Bearer access token only
    assert r.status_code == 204, f"{r.status_code}: {r.text}"
    # the access token is blacklisted by logout
    assert client.get(f"{AUTH}/me", headers=_bearer(access)).status_code == 401
