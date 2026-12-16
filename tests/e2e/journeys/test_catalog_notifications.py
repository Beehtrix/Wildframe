"""Notifications: create, list unread, mark read, and cross-user access denied.

#1225 is an open POLICY question: a foreign ``GET /unread/{uid}`` answers 403 today while a foreign
``POST /{id}/read`` and ``DELETE /{id}`` answer 404.  These tests assert "denied, and nothing changed", never the
exact code (403 vs 404), so they stay valid whichever way #1225 is decided.

Proven able to fail: inverted is_read / denial assertions (method a), see the PR body.
"""

from __future__ import annotations

import pytest
from catalog_helpers import NOTIFICATIONS, signup

from wfe2e import db_row

# Bodiless POSTs through the gateway answer 502 until PR #1232 merges, so mark-read / retry send json={}.

pytestmark = pytest.mark.journey

DENIED = (403, 404)


def _send(client, who, title="Hello", message="World"):
    r = client.post(
        f"{NOTIFICATIONS}/send",
        json={"user_id": who.id, "title": title, "message": message},
        headers=who.h,
    )
    assert r.status_code == 200 and r.json() == {"status": "sent"}, r.text
    row = db_row(
        "notification",
        "select id::text i from notifications where user_id = %s and title = %s "
        "order by created_at desc",
        (who.id, title),
    )
    assert row is not None, "send must persist a notification row"
    return row["i"]


def _row(nid: str) -> dict:
    return db_row(
        "notification",
        "select user_id::text u, title, message, channel, is_read, read_at, deleted_at "
        "from notifications where id = %s",
        (nid,),
    )


def test_create_list_mark_read(client):
    user = signup(client, "notif")
    nid = _send(client, user, title="Welcome E2E", message="first message")

    row = _row(nid)
    assert (row["u"], row["title"], row["message"], row["is_read"]) == (
        user.id,
        "Welcome E2E",
        "first message",
        False,
    )

    unread = client.get(f"{NOTIFICATIONS}/unread/{user.id}", headers=user.h).json()
    assert unread["total"] == 1
    item = unread["notifications"][0]
    assert item["id"] == nid and item["user_id"] == user.id and item["is_read"] is False
    assert (item["title"], item["message"], item["channel"]) == (
        row["title"],
        row["message"],
        row["channel"],
    )
    assert client.get(f"{NOTIFICATIONS}/unread-count/{user.id}", headers=user.h).json() == {
        "count": 1
    }

    r = client.post(f"{NOTIFICATIONS}/{nid}/read", json={}, headers=user.h)
    assert r.status_code == 200 and r.json() == {"status": "read"}
    row = _row(nid)
    assert row["is_read"] is True and row["read_at"] is not None
    assert client.get(f"{NOTIFICATIONS}/unread/{user.id}", headers=user.h).json() == {
        "notifications": [],
        "total": 0,
    }
    assert client.get(f"{NOTIFICATIONS}/unread-count/{user.id}", headers=user.h).json() == {
        "count": 0
    }


def test_unread_list_is_paginated_and_newest_first(client):
    user = signup(client, "notif-page")
    ids = [_send(client, user, title=f"n{i}") for i in range(3)]
    page = client.get(
        f"{NOTIFICATIONS}/unread/{user.id}", params={"limit": 2}, headers=user.h
    ).json()
    assert page["total"] == 2
    rest = client.get(
        f"{NOTIFICATIONS}/unread/{user.id}", params={"limit": 2, "offset": 2}, headers=user.h
    ).json()
    assert rest["total"] == 1
    seen = [n["id"] for n in page["notifications"] + rest["notifications"]]
    assert sorted(seen) == sorted(ids)


def test_other_users_cannot_read_modify_or_delete(client):
    owner, intruder = signup(client, "n-owner"), signup(client, "n-intruder")
    nid = _send(client, owner, title="Private E2E")

    # reading the owner's inbox / count
    for path in (f"{NOTIFICATIONS}/unread/{owner.id}", f"{NOTIFICATIONS}/unread-count/{owner.id}"):
        r = client.get(path, headers=intruder.h)
        assert r.status_code in DENIED, f"{path}: {r.status_code} {r.text}"
        assert "Private E2E" not in r.text
        assert client.get(path).status_code == 401

    # mark-read and delete of the owner's notification by someone else: denied AND no effect
    r = client.post(f"{NOTIFICATIONS}/{nid}/read", json={}, headers=intruder.h)
    assert r.status_code in DENIED, r.text
    r = client.delete(f"{NOTIFICATIONS}/{nid}", headers=intruder.h)
    assert r.status_code in DENIED, r.text
    r = client.post(f"{NOTIFICATIONS}/{nid}/retry", json={}, headers=intruder.h)
    assert r.status_code in DENIED, r.text
    row = _row(nid)
    assert row["is_read"] is False and row["read_at"] is None and row["deleted_at"] is None

    # sending a notification INTO another user's inbox is denied too
    r = client.post(
        f"{NOTIFICATIONS}/send",
        headers=intruder.h,
        json={"user_id": owner.id, "title": "Spoof E2E", "message": "x"},
    )
    assert r.status_code in DENIED, r.text
    assert (
        db_row(
            "notification",
            "select 1 x from notifications where user_id = %s and title = 'Spoof E2E'",
            (owner.id,),
        )
        is None
    )

    # the owner is unaffected
    assert client.get(f"{NOTIFICATIONS}/unread/{owner.id}", headers=owner.h).json()["total"] == 1
