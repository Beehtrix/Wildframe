"""Catalog -> Kafka -> search-service -> Elasticsearch journeys.

content-service publishes ``content.published|unpublished|deleted`` after commit; search-service's
consumer re-fetches the title and upserts / removes the ES document (index alias ``content``,
document id = content id). Each test creates its own title with a unique one-word token, so it never
depends on what else is in the index.

Proven able to fail (AGENTS.md 19.1, see the PR body for the red output):
  * publish test: the assertion on the indexed ``title`` / ``status`` / ``genres`` inverted
    (method a), plus a wrong-index lookup showing the hop wait names the Kafka -> ES hop.
  * unpublish / delete tests: the "gone" wait inverted to expect the document to stay.
"""

from __future__ import annotations

import pytest
from catalog_helpers import (
    CONTENT,
    make_content,
    make_genre,
    search_ids,  # noqa: F401
    set_status,
    signup,
)

from wfe2e import db_row, es_doc, wait_until

pytestmark = [pytest.mark.journey, pytest.mark.kafka, pytest.mark.es]


def _gone_from_search(client, viewer, item):
    """GET _doc is real-time but _search only sees a delete after the next ES refresh (~1 s).

    So wait for it; do not assert once.
    """
    wait_until(
        lambda: item["id"] not in search_ids(client, viewer, item["word"]),
        timeout=None,
        desc=f"GET /search/query stops returning {item['id']} (ES refresh after the delete)",
    )


def _published_title(client, admin, genre):
    item = make_content(client, admin, genre_ids=[genre["id"]], imdb_rating=7.5)
    return item


def test_publish_indexes_title_and_makes_it_searchable(client, admin, unique_user):
    genre = make_genre(client, admin, "idx")
    item = _published_title(client, admin, genre)
    viewer = signup(client, "searcher")

    # a draft is not in the index and not searchable
    assert es_doc("content", item["id"]) is None
    assert item["id"] not in search_ids(client, viewer, item["word"])

    set_status(client, admin, item["id"], "published")

    doc = wait_until(
        lambda: es_doc("content", item["id"]),
        timeout=None,
        desc=f"content.published -> search-service -> ES doc {item['id']}",
        logs=("search-service", "content-service"),
    )
    # the indexed document carries the catalog fields the search UI renders
    assert doc["title"] == item["title"]
    assert doc["description"] == item["description"]
    assert doc["content_type"] == "movie"
    assert doc["genres"] == [genre["name"]]
    assert doc["status"] == "published"

    hits = wait_until(
        lambda: [
            h
            for h in client.get(
                "/search/api/v1/search/query", params={"q": item["word"]}, headers=viewer.h
            ).json()["results"]
            if h["id"] == item["id"]
        ],
        timeout=None,
        desc="published title returned by GET /search/query",
    )
    assert len(hits) == 1
    assert hits[0]["title"] == item["title"] and hits[0]["genres"] == [genre["name"]]


@pytest.mark.parametrize("terminal", ["archived", "draft"])
def test_unpublish_removes_title_from_search(client, admin, terminal):
    genre = make_genre(client, admin, "unpub")
    item = _published_title(client, admin, genre)
    viewer = signup(client, "searcher")
    set_status(client, admin, item["id"], "published")
    wait_until(
        lambda: es_doc("content", item["id"]),
        timeout=None,
        desc="published title indexed first",
        logs=("search-service",),
    )

    assert set_status(client, admin, item["id"], terminal)["status"] == terminal

    wait_until(
        lambda: es_doc("content", item["id"]) is None,
        timeout=None,
        desc=f"content.unpublished ({terminal}) -> search-service removes ES doc {item['id']}",
        logs=("search-service", "content-service"),
    )
    _gone_from_search(client, viewer, item)


def test_delete_removes_title_from_search_and_listing(client, admin):
    genre = make_genre(client, admin, "del")
    item = _published_title(client, admin, genre)
    viewer = signup(client, "searcher")
    set_status(client, admin, item["id"], "published")
    wait_until(
        lambda: es_doc("content", item["id"]),
        timeout=None,
        desc="published title indexed first",
        logs=("search-service",),
    )

    r = client.delete(f"{CONTENT}/content/{item['id']}", headers=admin.h)
    assert r.status_code == 204, r.text

    wait_until(
        lambda: es_doc("content", item["id"]) is None,
        timeout=None,
        desc=f"content.deleted -> search-service removes ES doc {item['id']}",
        logs=("search-service", "content-service"),
    )
    _gone_from_search(client, viewer, item)
    # the catalog row is soft-deleted and drops out of listings (detail: see test_catalog_browse xfail)
    assert (
        db_row("content", "select deleted_at from content where id = %s", (item["id"],))[
            "deleted_at"
        ]
        is not None
    )
    listed = client.get(
        f"{CONTENT}/content", params={"genre_id": genre["id"], "page_size": 100}
    ).json()
    assert item["id"] not in [c["id"] for c in listed]


def test_non_admin_cannot_publish(client, admin):
    """Publishing is the trigger of the whole indexing chain: a plain user must not be able to pull it."""
    item = make_content(client, admin)
    user = signup(client, "nopub")
    r = client.post(
        f"{CONTENT}/content/{item['id']}/publish", json={"status": "published"}, headers=user.h
    )
    assert r.status_code in (401, 403), r.text
    # and the effect did not happen: still a draft, still not indexed
    assert client.get(f"{CONTENT}/content/{item['id']}").json()["status"] == "draft"
    assert es_doc("content", item["id"]) is None
