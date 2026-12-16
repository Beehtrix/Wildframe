"""Analytics event ingestion and ``client_event_id`` idempotency.

A client retry (or a double click) re-sends the same ``client_event_id``: exactly ONE row must exist, also when the
copies arrive at the same moment (#1143 / #1170 enforce it with a unique key at commit; before that it was a
Redis SET NX).  NOTE: the shared stack currently runs main at 289bcdf8, which does NOT contain #1170, so this
test exercises the older Redis-NX path; it must stay green on both implementations.

Proven able to fail: inverted row-count assertion (method a). A true break (analytics-service with no dedup store)
needs its own instance behind its own gateway, which this stack layout does not offer; see the PR body.
"""

from __future__ import annotations

import uuid

import pytest
from catalog_helpers import ANALYTICS, fire_parallel, new_client, signup

from wfe2e import db_row, db_rows, wait_until

pytestmark = pytest.mark.journey

PARALLEL = 10


def _post(client, path, **kw):
    """POST, re-sent while the gateway sheds load with 429 (request not processed; the suite shares the stack)."""
    return wait_until(
        lambda: (lambda r: r if r.status_code != 429 else None)(client.post(path, **kw)),
        timeout=20,
        desc=f"POST {path} not load-shed (429)",
    )


def _settled_rows(user_id: str, marker: str, n: int) -> list[dict]:
    """Rows for a marker once ``n`` are visible. The API acknowledges BEFORE the row is committed (the commit runs in
    the request-scoped session teardown), so a read right after the response can see 0 rows: wait for ``n``, then
    re-read once so a surplus (a duplicate) committing just after is still caught."""
    wait_until(
        lambda: len(_event_rows(user_id, marker)) >= n,
        timeout=None,
        desc=f"{n} analytics event row(s) for marker {marker} committed",
        logs=("analytics-service",),
    )
    return _event_rows(user_id, marker)


def _event_rows(user_id: str, marker: str) -> list[dict]:
    return db_rows(
        "analytics",
        "select event_type, event_data, content_id::text as content_id from events "
        "where user_id = %s and event_data ->> 'marker' = %s",
        (user_id, marker),
    )


def _post_in_parallel(user, path: str, body: dict, copies: int = PARALLEL) -> list[int]:
    def fire(_):
        with new_client() as c:
            return c.post(path, json=body, headers=user.h).status_code

    return fire_parallel(fire, range(copies), ok=200)


def test_event_is_recorded_with_its_payload(client):
    user = signup(client, "ev")
    marker, content_id = uuid.uuid4().hex, str(uuid.uuid4())
    r = _post(
        client,
        f"{ANALYTICS}/events",
        headers=user.h,
        json={
            "user_id": user.id,
            "event_type": "page_view",
            "event_data": {"marker": marker, "page": "/browse"},
            "content_id": content_id,
        },
    )
    assert r.status_code == 200 and r.json() == {"status": "logged"}
    rows = _settled_rows(user.id, marker, 1)
    assert len(rows) == 1
    assert rows[0]["event_type"] == "page_view" and rows[0]["content_id"] == content_id
    assert rows[0]["event_data"] == {"marker": marker, "page": "/browse"}
    listed = client.get(f"{ANALYTICS}/user-events/{user.id}", headers=user.h).json()
    assert [e["event_type"] for e in listed["events"] if e["data"].get("marker") == marker] == [
        "page_view"
    ]


def test_same_client_event_id_posted_concurrently_stores_exactly_one_row(client):
    user = signup(client, "idem")
    marker = uuid.uuid4().hex
    body = {
        "user_id": user.id,
        "event_type": "play",
        "event_data": {"marker": marker},
        "client_event_id": f"evt-{marker}",
    }

    codes = _post_in_parallel(user, f"{ANALYTICS}/events", body)
    assert codes == [200] * PARALLEL, f"every retry must be acknowledged, got {codes}"
    assert (
        len(_settled_rows(user.id, marker, 1)) == 1
    ), "same client_event_id x10 in parallel must be ONE row"

    # a later retry is still absorbed
    assert _post(client, f"{ANALYTICS}/events", json=body, headers=user.h).status_code == 200
    assert len(_settled_rows(user.id, marker, 1)) == 1


def test_distinct_and_missing_client_event_ids_are_all_stored(client):
    user = signup(client, "idem-neg")
    marker = uuid.uuid4().hex

    def post(cid):
        body = {"user_id": user.id, "event_type": "click", "event_data": {"marker": marker}}
        if cid:
            body["client_event_id"] = cid
        assert _post(client, f"{ANALYTICS}/events", json=body, headers=user.h).status_code == 200

    post(f"a-{marker}")
    post(f"b-{marker}")
    post(None)
    post(None)
    assert len(_settled_rows(user.id, marker, 4)) == 4, "dedup must key on client_event_id only"

    # the key is per user: another user may reuse the same client_event_id
    other = signup(client, "idem-neg2")
    other_marker = uuid.uuid4().hex
    for _ in range(2):
        _post(
            client,
            f"{ANALYTICS}/events",
            headers=other.h,
            json={
                "user_id": other.id,
                "event_type": "click",
                "event_data": {"marker": other_marker},
                "client_event_id": f"a-{marker}",
            },
        )
    assert len(_settled_rows(other.id, other_marker, 1)) == 1


def test_view_event_client_event_id_concurrent_exactly_one_row(client):
    user = signup(client, "view")
    content_id = str(uuid.uuid4())
    body = {
        "content_id": content_id,
        "viewer_id": user.id,
        "watch_duration_seconds": 120,
        "content_duration_seconds": 3600,
        "completion_pct": 3.3,
        "playback_quality": "720p",
        "client_event_id": f"view-{uuid.uuid4().hex}",
    }
    codes = _post_in_parallel(user, f"{ANALYTICS}/view-events", body)
    assert codes == [200] * PARALLEL, codes
    wait_until(
        lambda: db_row(
            "analytics", "select 1 x from content_view_events where viewer_id = %s", (user.id,)
        ),
        timeout=None,
        desc="view event row committed",
        logs=("analytics-service",),
    )
    rows = db_rows(
        "analytics",
        "select watch_duration_seconds w, content_duration_seconds d, playback_quality q "
        "from content_view_events where viewer_id = %s and content_id = %s",
        (user.id, content_id),
    )
    assert [(r["w"], r["d"], r["q"]) for r in rows] == [(120, 3600, "720p")]


def test_cannot_log_events_for_another_user(client):
    a, b = signup(client, "ev-a"), signup(client, "ev-b")
    marker = uuid.uuid4().hex
    r = _post(
        client,
        f"{ANALYTICS}/events",
        headers=b.h,
        json={"user_id": a.id, "event_type": "page_view", "event_data": {"marker": marker}},
    )
    assert r.status_code == 404  # denial is a 404 here (does not reveal the account)
    assert _event_rows(a.id, marker) == []
    assert client.get(f"{ANALYTICS}/user-events/{a.id}", headers=b.h).status_code == 404
    assert (
        _post(client, f"{ANALYTICS}/events", json={"user_id": a.id, "event_type": "x"}).status_code
        == 401
    )
