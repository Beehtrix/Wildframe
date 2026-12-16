"""Identity journeys, user-service side: profile CRUD, devices, preferences, cross-user denials.

Body-less POSTs are sent with ``json={}``: through the gateway a body-less POST answers 502 (PR #1232).
"""

from __future__ import annotations

import uuid

import pytest
from identity_helpers import USERS, bearer, new_account

from wfe2e import db_row, wait_until


def _profile_row(user_id):
    return db_row(
        "user",
        "select bio, language, country, public_profile, is_active, completed_onboarding "
        "from user_profiles where user_id = %s",
        (str(user_id),),
    )


def _wait_profile(user_id):
    """register publishes user.registered; user-service's consumer creates the default profile."""
    return wait_until(
        lambda: _profile_row(user_id),
        timeout=None,
        desc=f"user.registered -> default profile for {user_id}",
        logs=("user-service", "auth-service"),
    )


@pytest.mark.journey
@pytest.mark.kafka
def test_profile_crud_is_persisted(client, unique_user):
    user, uid, tokens = new_account(client, unique_user, "prof")
    h = bearer(tokens["access_token"])
    before = _wait_profile(uid)
    assert before["bio"] == ""

    r = client.get(f"{USERS}/profiles/{uid}", headers=h)
    assert r.status_code == 200 and r.json()["user_id"] == str(uid)

    r = client.patch(
        f"{USERS}/profiles/{uid}",
        headers=h,
        json={"bio": "e2e bio", "country": "NZ", "public_profile": True},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["bio"], r.json()["country"]) == ("e2e bio", "NZ")
    row = _profile_row(uid)
    assert (row["bio"], row["country"], row["public_profile"]) == ("e2e bio", "NZ", True)

    # read-back through the API and the "complete" view
    assert client.get(f"{USERS}/profiles/{uid}", headers=h).json()["bio"] == "e2e bio"
    complete = client.get(f"{USERS}/profiles/{uid}/complete", headers=h)
    assert complete.status_code == 200 and complete.json()["profile"]["bio"] == "e2e bio"

    # validation: bio may not be null, and over-long bio is refused; the row is unchanged
    assert client.patch(f"{USERS}/profiles/{uid}", headers=h, json={"bio": None}).status_code == 422
    assert (
        client.patch(f"{USERS}/profiles/{uid}", headers=h, json={"bio": "x" * 501}).status_code
        == 422
    )
    assert _profile_row(uid)["bio"] == "e2e bio"

    r = client.post(f"{USERS}/profiles/{uid}/onboarding/complete", headers=h, json={})
    assert r.status_code == 200, r.text
    assert _profile_row(uid)["completed_onboarding"] is True


@pytest.mark.journey
@pytest.mark.kafka
def test_device_and_preference_lifecycle(client, unique_user):
    user, uid, tokens = new_account(client, unique_user, "dev")
    h = bearer(tokens["access_token"])
    _wait_profile(uid)
    device_key = f"e2e-dev-{uuid.uuid4().hex[:8]}"
    r = client.post(
        f"{USERS}/devices",
        headers=h,
        json={"device_id": device_key, "device_name": "Laptop", "device_type": "web"},
    )
    assert r.status_code == 201, r.text
    dev_id = r.json()["id"]

    def row():
        return db_row(
            "user", "select device_name, is_active from user_devices where id = %s", (dev_id,)
        )

    assert row() == {"device_name": "Laptop", "is_active": True}
    assert [d["id"] for d in client.get(f"{USERS}/devices/{uid}", headers=h).json()] == [dev_id]

    assert (
        client.patch(
            f"{USERS}/devices/{dev_id}", headers=h, json={"device_name": "Desk"}
        ).status_code
        == 200
    )
    assert row()["device_name"] == "Desk"
    assert (
        client.post(f"{USERS}/devices/{dev_id}/deactivate", headers=h, json={}).status_code == 200
    )
    assert row()["is_active"] is False
    assert client.delete(f"{USERS}/devices/{dev_id}", headers=h).status_code == 204
    assert row() is None

    r = client.patch(
        f"{USERS}/preferences/{uid}", headers=h, json={"theme": "dark", "autoplay": False}
    )
    assert r.status_code == 200, r.text
    prefs = db_row(
        "user", "select theme, autoplay from user_preferences where user_id = %s", (str(uid),)
    )
    assert prefs == {"theme": "dark", "autoplay": False}
    assert (
        client.patch(f"{USERS}/preferences/{uid}", headers=h, json={"theme": "neon"}).status_code
        == 422
    )


@pytest.mark.journey
@pytest.mark.kafka
def test_other_users_are_denied_and_nothing_changes(client, unique_user):
    owner, oid, otok = new_account(client, unique_user, "own")
    intruder, _, itok = new_account(client, unique_user, "int")
    oh, ih = bearer(otok["access_token"]), bearer(itok["access_token"])
    _wait_profile(oid)
    assert (
        client.patch(f"{USERS}/profiles/{oid}", headers=oh, json={"bio": "mine"}).status_code == 200
    )
    dev = client.post(
        f"{USERS}/devices",
        headers=oh,
        json={
            "device_id": f"e2e-{uuid.uuid4().hex[:8]}",
            "device_name": "Mine",
            "device_type": "ios",
        },
    ).json()["id"]

    # every user-scoped read/write by another user is 403 with no data in the body
    for method, path, body in [
        ("GET", f"/profiles/{oid}", None),
        ("GET", f"/profiles/{oid}/complete", None),
        ("PATCH", f"/profiles/{oid}", {"bio": "pwned"}),
        ("POST", f"/profiles/{oid}/onboarding/complete", {}),
        ("GET", f"/devices/{oid}", None),
        ("GET", f"/preferences/{oid}", None),
        ("PATCH", f"/preferences/{oid}", {"theme": "light"}),
        ("GET", f"/subscriptions/{oid}", None),
        ("POST", f"/subscriptions/{oid}/upgrade?new_tier=premium", {}),
    ]:
        r = client.request(method, f"{USERS}{path}", headers=ih, json=body)
        assert r.status_code == 403, f"{method} {path} as another user: {r.status_code} {r.text}"
        assert "mine" not in r.text and str(oid) not in r.text.replace(
            "Not authorized to access this user", ""
        )
        # and without any token
        assert (
            client.request(method, f"{USERS}{path}", json=body).status_code == 401
        ), f"{method} {path} unauthenticated"

    # device routes are keyed by device id: another user's token must not touch it (403 or 404, never 2xx)
    for method, path, body in [
        ("PATCH", f"/devices/{dev}", {"device_name": "pwned"}),
        ("POST", f"/devices/{dev}/deactivate", {}),
        ("DELETE", f"/devices/{dev}", None),
    ]:
        r = client.request(method, f"{USERS}{path}", headers=ih, json=body)
        assert r.status_code in (
            403,
            404,
        ), f"{method} {path} as another user: {r.status_code} {r.text}"

    # the DB proves nothing changed
    prof = _profile_row(oid)
    assert prof["bio"] == "mine" and prof["completed_onboarding"] is False
    assert db_row(
        "user", "select device_name, is_active from user_devices where id = %s", (dev,)
    ) == {
        "device_name": "Mine",
        "is_active": True,
    }
    assert (
        db_row(
            "user",
            "select subscription_tier from user_subscription_profiles where user_id = %s",
            (str(oid),),
        )["subscription_tier"]
        == "free"
    )
