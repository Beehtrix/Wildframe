"""Playback: sessions, manifest entitlement (#1024), signed URLs, and the per-user concurrent-session cap.

Facts the assertions rest on (read from streaming-service and observed on the stack):
  * GET /manifests/{id} and GET /episodes/{id}/manifest need an ACTIVE playback session of the caller for that exact
    episode + content (``require_manifest_session``); without one the answer is 403. That guard is the "entitlement" #1024
    restored. (Subscription tiers are NOT checked by streaming-service: a product question, not asserted here.)
  * Signed URL = HMAC(secret, session|episode|expiry): tampering with signature or expiry is 403, and it dies with the session.
  * MAX_ACTIVE_SESSIONS = 5 per user and the policy is NEWEST DEVICE WINS (#490): session N+1 is ACCEPTED and the OLDEST
    active session is completed, so the active count never exceeds 5. It is not "N+1 rejected".

Proven able to fail: inverted key assertions (method a); entitlement additionally has a positive/negative pair
(same request, with vs without a session), see the PR body.
"""

from __future__ import annotations

import uuid

import pytest
from catalog_helpers import (
    STREAMING,
    admin,
    fire_parallel,
    make_content,
    make_episode,
    fire_parallel,
    new_client,  # noqa: F401
    set_status,
    signup,
)

from wfe2e import db_row, db_rows, wait_until

pytestmark = pytest.mark.journey

CAP = 5


def _series_with_manifest(client, admin):
    item = make_content(client, admin, content_type="series")
    set_status(client, admin, item["id"], "published")
    episode_id = make_episode(client, admin, item["id"])
    r = client.post(
        f"{STREAMING}/manifests",
        json={"episode_id": episode_id, "content_id": item["id"]},
        headers=admin.h,
    )
    assert r.status_code == 201, r.text
    return item, episode_id, r.json()


def _start(client, who, content_id, episode_id=None, device=None):
    body = {
        "user_id": who.id,
        "content_id": content_id,
        "device_id": device or f"dev-{uuid.uuid4().hex[:8]}",
    }
    if episode_id:
        body["episode_id"] = episode_id
    return client.post(f"{STREAMING}/playback-sessions", json=body, headers=who.h)


def _active_count(user_id: str) -> int:
    return db_row(
        "streaming",
        "select count(*) n from playback_session where user_id = %s "
        "and upper(status::text) = 'ACTIVE'",
        (user_id,),
    )["n"]


def test_session_and_manifest_for_entitled_viewer(client, admin):
    item, episode_id, manifest = _series_with_manifest(client, admin)
    viewer = signup(client, "viewer")

    r = _start(client, viewer, item["id"], episode_id, "tv-1")
    assert r.status_code == 201, r.text
    sess = r.json()
    row = db_row(
        "streaming",
        "select user_id::text u, content_id::text c, episode_id::text e, device_id, status::text s "
        "from playback_session where id = %s",
        (sess["id"],),
    )
    assert (row["u"], row["c"], row["e"], row["device_id"]) == (
        viewer.id,
        item["id"],
        episode_id,
        "tv-1",
    )
    assert row["s"].upper() == "ACTIVE"

    m = client.get(f"{STREAMING}/episodes/{episode_id}/manifest", headers=viewer.h)
    assert m.status_code == 200, m.text
    assert m.headers["cache-control"] == "private, no-store"
    got = m.json()
    stored = db_row(
        "streaming",
        "select protocol, manifest_url, manifest_content from video_manifest where id = %s",
        (manifest["id"],),
    )
    assert (
        got["id"] == manifest["id"]
        and got["episode_id"] == episode_id
        and got["content_id"] == item["id"]
    )
    assert got["manifest_url"] == stored["manifest_url"]
    assert stored["manifest_content"].startswith("#EXTM3U")
    # by manifest id too
    assert (
        client.get(f"{STREAMING}/manifests/{manifest['id']}", headers=viewer.h).status_code == 200
    )


def test_manifest_refused_without_an_active_session(client, admin):
    """#1024: any authenticated user used to be able to fetch any manifest by id."""
    item, episode_id, manifest = _series_with_manifest(client, admin)
    entitled, stranger = signup(client, "entitled"), signup(client, "stranger")
    assert _start(client, entitled, item["id"], episode_id).status_code == 201

    # same requests: the entitled user is served, the stranger is refused, anonymous is unauthenticated
    for path in (
        f"{STREAMING}/manifests/{manifest['id']}",
        f"{STREAMING}/episodes/{episode_id}/manifest",
    ):
        assert client.get(path, headers=entitled.h).status_code == 200, path
        denied = client.get(path, headers=stranger.h)
        assert denied.status_code == 403, f"{path}: {denied.status_code} {denied.text}"
        assert "manifest_content" not in denied.text and "#EXTM3U" not in denied.text
        assert client.get(path).status_code == 401, path

    # a session for a DIFFERENT title does not entitle the manifest of this one
    other = make_content(client, admin)
    assert _start(client, stranger, other["id"]).status_code == 201
    assert (
        client.get(f"{STREAMING}/episodes/{episode_id}/manifest", headers=stranger.h).status_code
        == 403
    )

    # ending the session revokes access
    sess = db_row(
        "streaming", "select id::text i from playback_session where user_id = %s", (entitled.id,)
    )["i"]
    assert (
        client.post(
            f"{STREAMING}/playback-sessions/{sess}/end", json={}, headers=entitled.h
        ).status_code
        == 204
    )
    assert (
        client.get(f"{STREAMING}/episodes/{episode_id}/manifest", headers=entitled.h).status_code
        == 403
    )


def test_manifest_creation_and_foreign_sessions_are_protected(client, admin):
    item, episode_id, _ = _series_with_manifest(client, admin)
    a, b = signup(client, "owner"), signup(client, "intruder")
    r = client.post(
        f"{STREAMING}/manifests",
        json={"episode_id": episode_id, "content_id": item["id"]},
        headers=a.h,
    )
    assert r.status_code == 403, r.text  # manifest generation is admin-only
    assert _start(client, b, item["id"], episode_id).status_code == 201
    r = client.post(
        f"{STREAMING}/playback-sessions",
        headers=a.h,
        json={"user_id": b.id, "content_id": item["id"], "device_id": "x"},
    )
    assert r.status_code == 403, "a user must not open sessions for someone else"
    sess = db_row(
        "streaming", "select id::text i from playback_session where user_id = %s", (b.id,)
    )["i"]
    assert client.get(f"{STREAMING}/playback-sessions/{sess}", headers=a.h).status_code == 403


def _signed(client, viewer, item, episode_id, ttl=None):
    sess = _start(client, viewer, item["id"], episode_id).json()
    body = {"session_id": sess["id"], "content_id": item["id"]}
    if ttl:
        body["ttl_seconds"] = ttl
    r = client.post(f"{STREAMING}/playback-sessions/signed-url", json=body, headers=viewer.h)
    assert r.status_code == 201, r.text
    return sess, r.json()


def _swap(url: str, key: str, value: str) -> str:
    head, _, query = url.partition("?")
    parts = [
        f"{k}={value if k == key else v}" for k, v in (p.split("=", 1) for p in query.split("&"))
    ]
    return head + "?" + "&".join(parts)


def test_signed_url_verifies_and_tampering_is_rejected(client, admin):
    item, episode_id, manifest = _series_with_manifest(client, admin)
    viewer = signup(client, "signed")
    sess, signed = _signed(client, viewer, item, episode_id, ttl=3600)
    url = "/streaming" + signed["signed_url"]
    assert f"/episodes/{episode_id}/manifest" in url

    # valid: works with NO bearer token (the signature is the credential)
    ok = client.get(url)
    assert ok.status_code == 200, ok.text
    assert ok.json()["id"] == manifest["id"] and ok.headers["cache-control"] == "private, no-store"

    sig = signed["signed_url"].split("signature=")[1].split("&")[0]
    flipped = ("0" if sig[0] != "0" else "1") + sig[1:]
    expires = int(signed["signed_url"].split("expires=")[1])
    for desc, bad in {
        "flipped signature": _swap(url, "signature", flipped),
        "truncated signature": _swap(url, "signature", sig[:-4]),
        "extended expiry (signature no longer matches)": _swap(
            url, "expires", str(expires + 86400)
        ),
        "other session id": _swap(url, "session_id", str(uuid.uuid4())),
    }.items():
        r = client.get(bad)
        assert r.status_code == 403, f"{desc}: expected 403, got {r.status_code} {r.text[:120]}"
        assert "#EXTM3U" not in r.text, desc

    # the same signature is bound to ITS episode: it cannot open another episode's manifest
    other_ep = str(uuid.uuid4())
    r = client.get(url.replace(f"/episodes/{episode_id}/", f"/episodes/{other_ep}/"))
    assert r.status_code == 403, r.text

    # ending the session kills the (still unexpired, still correctly signed) URL
    assert (
        client.post(
            f"{STREAMING}/playback-sessions/{sess['id']}/end", json={}, headers=viewer.h
        ).status_code
        == 204
    )
    r = client.get(url)
    assert r.status_code == 403, f"a signed URL must not outlive its session: {r.status_code}"


@pytest.mark.slow
def test_signed_url_expires(client, admin):
    """Shortest allowed ttl is 60 s: poll (no sleep) until the same URL flips from 200 to 403."""
    item, episode_id, _ = _series_with_manifest(client, admin)
    viewer = signup(client, "expiry")
    _, signed = _signed(client, viewer, item, episode_id, ttl=60)
    url = "/streaming" + signed["signed_url"]
    assert client.get(url).status_code == 200, "must be valid before it expires"
    wait_until(
        lambda: client.get(url).status_code == 403,
        timeout=90,
        interval=2,
        desc="signed URL (ttl 60 s) turns 403 after its expiry",
    )


@pytest.mark.xfail(
    strict=True, reason="gateway answers 502 to a body-less POST (upstream 204), see PR #1232 (f2)"
)
def test_end_session_without_body_through_gateway(client, admin):
    item = make_content(client, admin)
    viewer = signup(client, "end")
    sess = _start(client, viewer, item["id"]).json()
    r = client.post(f"{STREAMING}/playback-sessions/{sess['id']}/end", headers=viewer.h)  # no body
    assert r.status_code == 204, f"{r.status_code}: {r.text[:100]}"


def test_concurrent_session_cap_newest_device_wins(client, admin):
    item = make_content(client, admin)
    viewer = signup(client, "cap")
    ids = []
    for n in range(CAP + 1):  # N + 1 sequential sessions, N = 5
        r = _start(client, viewer, item["id"], device=f"seq-{n}")
        assert r.status_code == 201, f"session {n + 1}: {r.status_code} {r.text}"
        ids.append(r.json()["id"])
    assert _active_count(viewer.id) == CAP, "never more than 5 active sessions"
    statuses = {
        r["i"]: r["s"].upper()
        for r in db_rows(
            "streaming",
            "select id::text i, status::text s from playback_session where user_id = %s",
            (viewer.id,),
        )
    }
    assert len(statuses) == CAP + 1
    assert statuses[ids[0]] != "ACTIVE", "the OLDEST session is the one that is ended (#490)"
    assert all(statuses[i] == "ACTIVE" for i in ids[1:])
    listed = client.get(f"{STREAMING}/users/{viewer.id}/playback-sessions", headers=viewer.h).json()
    assert sorted(s["id"] for s in listed) == sorted(ids[1:])


def test_concurrent_session_cap_holds_under_parallel_starts(client, admin):
    item = make_content(client, admin)
    viewer = signup(client, "cap-par")
    n = CAP * 3

    def start(i):
        with new_client() as c:
            return _start(c, viewer, item["id"], device=f"par-{i}").status_code

    codes = fire_parallel(start, range(n), ok=201)
    assert codes == [201] * n, codes
    total = db_row(
        "streaming", "select count(*) n from playback_session where user_id = %s", (viewer.id,)
    )["n"]
    assert total == n, "every start must be recorded"
    assert (
        _active_count(viewer.id) == CAP
    ), f"{n} parallel starts left {_active_count(viewer.id)} active (cap {CAP})"
