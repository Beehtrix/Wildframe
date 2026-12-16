"""Browse / list / detail / ratings: response fields must match what is in the content database.

Proven able to fail: a deliberately wrong expectation per key assertion (method a); see the PR body.
"""

from __future__ import annotations

import pytest
from catalog_helpers import (
    CONTENT,
    admin,
    make_content,
    make_genre,
    set_status,  # noqa: F401
    signup,
)

from wfe2e import db_row, db_rows, wait_until

pytestmark = pytest.mark.journey


def _content_row(content_id: str) -> dict:
    return db_row(
        "content",
        "select title, slug, description, content_type, status, poster_url, imdb_rating, "
        "audience_score, total_votes, is_premium, can_stream, duration_minutes, published_at "
        "from content where id = %s",
        (content_id,),
    )


def test_detail_matches_database(client, admin):
    genre = make_genre(client, admin, "detail")
    item = make_content(
        client,
        admin,
        genre_ids=[genre["id"]],
        poster_url="https://img.example.com/p.jpg",
        imdb_rating=8.25,
        is_premium=True,
        can_stream=True,
    )
    set_status(client, admin, item["id"], "published")

    r = client.get(f"{CONTENT}/content/{item['id']}")
    assert r.status_code == 200, r.text
    body = r.json()
    row = _content_row(item["id"])
    assert row["status"].lower() == "published" and row["published_at"] is not None
    for field in (
        "title",
        "slug",
        "description",
        "poster_url",
        "is_premium",
        "can_stream",
        "duration_minutes",
    ):
        assert body[field] == row[field], f"{field}: API {body[field]!r} != DB {row[field]!r}"
    # the DB stores the enum member names (upper case); the API serialises the value
    assert body["status"] == row["status"].lower() == "published"
    assert body["content_type"] == row["content_type"].lower() == "movie"
    assert body["imdb_rating"] == pytest.approx(row["imdb_rating"]) == pytest.approx(8.25)
    assert body["audience_score"] == pytest.approx(row["audience_score"])
    assert [g["id"] for g in body["genres"]] == [genre["id"]]
    link = db_rows(
        "content", "select genre_id from content_genre where content_id = %s", (item["id"],)
    )
    assert [str(x["genre_id"]) for x in link] == [genre["id"]]


def test_list_filters_and_pagination_match_database(client, admin):
    # one title per genre: sharing a genre between titles loses the earlier association (xfail test below)
    genre = make_genre(client, admin, "list")
    item = make_content(client, admin, genre_ids=[genre["id"]], imdb_rating=6.5)
    set_status(client, admin, item["id"], "published")

    listed = client.get(f"{CONTENT}/content", params={"genre_id": genre["id"]}).json()
    assert [c["id"] for c in listed] == [item["id"]]
    entry, row = listed[0], _content_row(item["id"])
    for field in ("title", "slug", "description", "poster_url", "is_premium"):
        assert entry[field] == row[field], f"{field}: list {entry[field]!r} != DB {row[field]!r}"
    assert entry["content_type"] == row["content_type"].lower()
    assert entry["audience_score"] == pytest.approx(row["audience_score"])
    assert entry["imdb_rating"] == pytest.approx(6.5)
    assert [g["id"] for g in entry["genres"]] == [genre["id"]]

    # status filter: published shows it, archived does not, until it is archived
    def ids(status):
        return {
            c["id"]
            for c in client.get(
                f"{CONTENT}/content",
                params={"genre_id": genre["id"], "status": status, "page_size": 100},
            ).json()
        }

    assert item["id"] in ids("published") and item["id"] not in ids("archived")
    set_status(client, admin, item["id"], "archived")
    assert item["id"] not in ids("published") and item["id"] in ids("archived")

    # type filter
    typed = client.get(
        f"{CONTENT}/content", params={"genre_id": genre["id"], "content_type": "series"}
    ).json()
    assert typed == []

    # pagination over the whole catalog: bounded pages, disjoint, no 4xx
    p1 = client.get(f"{CONTENT}/content", params={"page": 1, "page_size": 2}).json()
    p2 = client.get(f"{CONTENT}/content", params={"page": 2, "page_size": 2}).json()
    assert len(p1) == 2 and len(p2) == 2 and not ({c["id"] for c in p1} & {c["id"] for c in p2})
    assert client.get(f"{CONTENT}/content", params={"page_size": 101}).status_code == 422


def test_ratings_update_aggregate_and_database(client, admin):
    item = make_content(client, admin)
    set_status(client, admin, item["id"], "published")
    a, b = signup(client, "rater-a"), signup(client, "rater-b")
    url = f"{CONTENT}/content/{item['id']}/ratings"

    assert client.post(url, json={"rating": 8}).status_code == 401  # anonymous cannot rate

    r = client.post(url, json={"rating": 8, "review": "solid"}, headers=a.h)
    assert r.status_code == 201, r.text
    row = _content_row(item["id"])
    assert row["total_votes"] == 1 and row["audience_score"] == pytest.approx(8.0)

    assert client.post(url, json={"rating": 5}, headers=b.h).status_code == 201
    row = _content_row(item["id"])
    assert row["total_votes"] == 2 and row["audience_score"] == pytest.approx(6.5)

    rows = db_rows(
        "content",
        "select user_id::text as u, rating, review from content_rating where content_id = %s "
        "order by rating",
        (item["id"],),
    )
    assert [(x["u"], x["rating"]) for x in rows] == [(b.id, 5), (a.id, 8)]
    listed = client.get(url).json()
    assert sorted(x["rating"] for x in listed) == [5, 8]
    detail = client.get(f"{CONTENT}/content/{item['id']}").json()
    assert detail["total_votes"] == 2 and detail["audience_score"] == pytest.approx(6.5)


def test_reviews_route_is_not_exposed(client, admin):
    """Product gap, asserted so it flips when it ships: services/content-service/app/api/routes/reviews.py defines
    POST /reviews but the router is never included, so no review can be written. Ratings carry the review text.
    """
    item = make_content(client, admin)
    user = signup(client, "reviewer")
    body = {"content_id": item["id"], "user_id": user.id, "rating": 4, "text": "great"}
    for path in ("/content/reviews", f"{CONTENT}/reviews", f"{CONTENT}/content/reviews"):
        assert client.post(path, json=body, headers=user.h).status_code in (404, 405), path


# ---- known defects (strict xfail: they turn red when fixed, then delete the marker) -------------------------------


@pytest.mark.xfail(
    strict=True,
    reason='UNFILED (e3 report D1): Genre.content is typed Mapped["Content"] (scalar) in '
    "services/content-service/app/models/__init__.py, so a second title in a genre "
    "deletes the first title's content_genre row",
)
def test_genre_can_hold_many_titles(client, admin):
    genre = make_genre(client, admin, "shared")
    first = make_content(client, admin, genre_ids=[genre["id"]])
    second = make_content(client, admin, genre_ids=[genre["id"]])
    rows = db_rows(
        "content",
        "select content_id::text as c from content_genre where genre_id = %s",
        (genre["id"],),
    )
    assert sorted(r["c"] for r in rows) == sorted([first["id"], second["id"]])
    listed = client.get(
        f"{CONTENT}/content", params={"genre_id": genre["id"], "page_size": 100}
    ).json()
    assert sorted(c["id"] for c in listed) == sorted([first["id"], second["id"]])


@pytest.mark.xfail(
    strict=True,
    reason="rc2-races #4 + e3 report D2: ContentRepository.get_by_id ignores deleted_at, so a "
    "soft-deleted title is still served by GET /content/{id} (also rc2-races #4)",
)
def test_deleted_content_detail_is_404(client, admin):
    item = make_content(client, admin)
    assert client.delete(f"{CONTENT}/content/{item['id']}", headers=admin.h).status_code == 204
    assert (
        db_row("content", "select deleted_at from content where id = %s", (item["id"],))[
            "deleted_at"
        ]
        is not None
    )
    r = client.get(f"{CONTENT}/content/{item['id']}")
    assert r.status_code == 404, f"deleted title still served: {r.status_code} {r.text[:120]}"


@pytest.mark.xfail(
    strict=True,
    reason="UNFILED (e3 report D3): GET /content/{id} and GET /content serve DRAFT titles to "
    "anonymous callers (no status filter, no auth)",
)
def test_draft_content_is_not_public(client, admin):
    item = make_content(client, admin)
    r = client.get(f"{CONTENT}/content/{item['id']}")  # no Authorization header at all
    assert r.status_code in (
        401,
        403,
        404,
    ), f"draft served anonymously: {r.status_code} {r.json().get('title')!r}"


@pytest.mark.xfail(
    strict=True,
    reason="rc2-races #2 (reports/rc2-races.md): rate_content recomputes the aggregate from "
    "rows visible at READ COMMITTED, so concurrent raters lose votes",
)
def test_concurrent_ratings_are_all_counted(client, admin):
    from catalog_helpers import fire_parallel, new_client

    item = make_content(client, admin)
    set_status(client, admin, item["id"], "published")
    raters = [signup(client, f"cr{i}") for i in range(8)]
    url = f"{CONTENT}/content/{item['id']}/ratings"

    def rate(who):
        with new_client() as c:
            return c.post(url, json={"rating": 6}, headers=who.h).status_code

    codes = fire_parallel(rate, raters, ok=201)
    assert codes == [201] * len(raters)
    assert (
        db_row(
            "content", "select count(*) n from content_rating where content_id = %s", (item["id"],)
        )["n"]
        == 8
    )
    votes = wait_until(
        lambda: _content_row(item["id"])["total_votes"], timeout=10, desc="total_votes written"
    )
    assert votes == 8, f"8 ratings stored but content.total_votes == {votes}"
