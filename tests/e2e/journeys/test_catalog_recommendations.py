"""Recommendations for a user: what recommendation-service serves must be what it stored, and what it stored must
be published, live catalog content. Cold start (no preferences) uses content-service's trending list.

Proven able to fail: inverted key assertions (method a), see the PR body.
"""

from __future__ import annotations

import pytest
from catalog_helpers import (
    RECOMMENDATIONS,
    admin,
    make_content,
    make_genre,
    set_status,  # noqa: F401
    signup,
)

from wfe2e import db_rows, wait_until

pytestmark = pytest.mark.journey


def test_cold_start_recommendations_are_stored_and_published(client, admin):
    published = make_content(client, admin)
    set_status(client, admin, published["id"], "published")
    draft = make_content(client, admin)
    user = signup(client, "rec")

    r = client.get(f"{RECOMMENDATIONS}/for-user/{user.id}", params={"limit": 100}, headers=user.h)
    assert r.status_code == 200, r.text
    body = r.json()
    recs = body["recommendations"]
    assert body["total"] == len(recs) > 0, "a brand-new user must still get a populated rail"
    assert {x["reason"] for x in recs} == {"Popular on Wildframe"}

    # what was served is what is stored for this user (one row per title)
    rows = db_rows(
        "recommendation",
        "select content_id::text as c, score from recommendations where user_id = %s",
        (user.id,),
    )
    assert sorted(x["c"] for x in rows) == sorted(x["content_id"] for x in recs)
    assert len({x["c"] for x in rows}) == len(rows), "duplicate recommendation rows"

    # every recommended title is a live, published catalog entry; the draft is never recommended
    ids = [x["content_id"] for x in recs]
    live = db_rows(
        "content",
        "select id::text as id from content where id = any(%s::uuid[]) "
        "and upper(status::text) = 'PUBLISHED' and deleted_at is null",
        (ids,),
    )
    assert sorted(x["id"] for x in live) == sorted(ids)
    assert draft["id"] not in ids


def test_recommendations_are_private_to_the_user(client):
    a, b = signup(client, "rec-a"), signup(client, "rec-b")
    r = client.get(f"{RECOMMENDATIONS}/for-user/{a.id}", headers=b.h)
    assert (
        r.status_code == 404
    )  # 404 by design (#435/#622): other users' existence is not disclosed
    assert client.get(f"{RECOMMENDATIONS}/for-user/{a.id}").status_code == 401


@pytest.mark.xfail(
    strict=True,
    reason="UNFILED (e3 report D4): recommendation-service calls GET "
    "/api/v1/genres/{id}/content, which content-service does not serve (404), so "
    "generation fails and a user with liked genres gets an EMPTY rail",
)
def test_liked_genre_drives_recommendations(client, admin):
    genre = make_genre(client, admin, "liked")
    item = make_content(client, admin, genre_ids=[genre["id"]])
    set_status(client, admin, item["id"], "published")
    user = signup(client, "rec-liked")

    r = client.put(
        f"{RECOMMENDATIONS}/preferences/{user.id}",
        json={"liked_genres": [genre["slug"]]},
        headers=user.h,
    )
    assert r.status_code == 200, r.text
    recs = wait_until(
        lambda: client.get(f"{RECOMMENDATIONS}/for-user/{user.id}", headers=user.h).json()[
            "recommendations"
        ],
        timeout=5,
        desc="recommendations for the liked genre",
    )
    assert [x["content_id"] for x in recs] == [item["id"]]
    assert recs[0]["reason"] == f"Because you like {genre['name']}"
