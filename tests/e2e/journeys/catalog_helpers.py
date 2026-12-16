"""Shared helpers for the catalog / playback journeys (distinct file name on purpose: sibling
workers add their own ``journeys/*`` modules).

Everything here talks to the gateway; nothing writes to a service database.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import httpx
import pytest

from wfe2e import SETTINGS, new_user

AUTH = "/auth/api/v1/auth"
CONTENT = "/content/api/v1"
SEARCH = "/search/api/v1/search"
STREAMING = "/streaming/api/v1"
ANALYTICS = "/analytics/api/v1/analytics"
NOTIFICATIONS = "/notifications/api/v1/notifications"
RECOMMENDATIONS = "/recommendations/api/v1/recommendations"

# docker-compose / host stack: this address is in ADMIN_EMAILS, so auth-service issues role=admin tokens for it.
ADMIN_EMAIL = "demo@wildframe.com"
ADMIN_PASSWORD = "SecurePass123!"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def tag() -> str:
    """Short unique, lowercase, alphanumeric token: usable in slugs, and as ONE search term in a title."""
    return uuid.uuid4().hex[:10]


@dataclass(frozen=True)
class Account:
    id: str
    email: str
    token: str

    @property
    def h(self) -> dict[str, str]:
        return bearer(self.token)


def signup(client: httpx.Client, label: str = "u") -> Account:
    """Register + log in a brand-new user; returns id, email and access token."""
    user = new_user(label)
    r = client.post(f"{AUTH}/register", json=user.register_payload())
    assert r.status_code == 201, r.text
    r = client.post(f"{AUTH}/login", json=user.login_payload())
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    me = client.get(f"{AUTH}/me", headers=bearer(token))
    assert me.status_code == 200, me.text
    return Account(id=me.json()["id"], email=user.email, token=token)


def admin_login(client: httpx.Client) -> Account:
    """The stack's admin (ADMIN_EMAILS allow-list). Registered on first use; the token must say role=admin."""
    client.post(
        f"{AUTH}/register",
        json={
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD,
            "first_name": "Demo",
            "last_name": "Admin",
        },
    )  # 409 when it exists
    r = client.post(f"{AUTH}/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, f"admin login failed: {r.status_code} {r.text}"
    token = r.json()["access_token"]
    me = client.get(f"{AUTH}/me", headers=bearer(token)).json()
    assert me["role"] == "admin", f"{ADMIN_EMAIL} is not admin on this stack: {me}"
    return Account(id=me["id"], email=ADMIN_EMAIL, token=token)


def make_genre(client: httpx.Client, admin: Account, label: str = "g") -> dict:
    t = tag()
    r = client.post(
        f"{CONTENT}/genres",
        json={"name": f"E2E {label} {t}", "slug": f"e2e-{label}-{t}"},
        headers=admin.h,
    )
    assert r.status_code == 201, r.text
    return r.json()


def make_content(
    client: httpx.Client,
    admin: Account,
    *,
    genre_ids=(),
    content_type: str = "movie",
    word: str | None = None,
    **extra,
) -> dict:
    """Create a DRAFT title. ``word`` is the single unique search term inside the title (returned as ['word'])."""
    word = word or f"zq{tag()}"
    body = {
        "title": f"{word} Chronicle",
        "slug": f"e2e-{word}",
        "description": f"E2E catalog title {word}",
        "content_type": content_type,
        "duration_minutes": 90,
        "genre_ids": list(genre_ids),
        **extra,
    }
    r = client.post(f"{CONTENT}/content", json=body, headers=admin.h)
    assert r.status_code == 201, r.text
    created = r.json()
    created["word"] = word
    return created


def set_status(client: httpx.Client, admin: Account, content_id: str, status: str) -> dict:
    r = client.post(
        f"{CONTENT}/content/{content_id}/publish", json={"status": status}, headers=admin.h
    )
    assert r.status_code == 200, f"set status {status}: {r.status_code} {r.text}"
    return r.json()


def search_ids(client: httpx.Client, who: Account, word: str) -> list[str]:
    r = client.get(f"{SEARCH}/query", params={"q": word}, headers=who.h)
    assert r.status_code == 200, r.text
    return [item["id"] for item in r.json()["results"]]


def make_episode(client: httpx.Client, admin: Account, content_id: str) -> str:
    """Season 1 / episode 1 of a series; returns the episode id."""
    s = client.post(
        f"{CONTENT}/content/{content_id}/seasons",
        json={"season_number": 1, "title": "S1"},
        headers=admin.h,
    )
    assert s.status_code == 201, s.text
    e = client.post(
        f"{CONTENT}/content/{content_id}/seasons/{s.json()['id']}/episodes",
        json={"episode_number": 1, "title": "E1", "duration_minutes": 10},
        headers=admin.h,
    )
    assert e.status_code == 201, e.text
    return e.json()["id"]


def new_client() -> httpx.Client:
    """A separate client (own connection pool), for tests that fire requests from threads."""
    return httpx.Client(
        base_url=SETTINGS.base_url, verify=SETTINGS.tls_verify, timeout=SETTINGS.request_timeout
    )


@pytest.fixture(scope="session")
def admin(client: httpx.Client) -> Account:
    """Session-wide admin identity (read-only credential; every test still creates its own content)."""
    return admin_login(client)


def fire_parallel(fn, items, ok: int, rounds: int = 8) -> list[int]:
    """Run ``fn(item) -> status`` for every item at the same instant (barrier), from separate threads.

    The gateway sheds load with 429 ("Global body budget exceeded") when many bodies arrive together, and a shared
    stack may be busy with other suites. A 429 means the request was NOT processed, so those items are re-fired in
    the next (again concurrent) round. Returns one final status per item; the caller asserts they are all ``ok``.
    """
    import threading
    from concurrent.futures import ThreadPoolExecutor

    items = list(items)
    final: dict[int, int] = {}
    pending = list(range(len(items)))
    for _ in range(rounds):
        barrier = threading.Barrier(len(pending))

        def run(i):
            barrier.wait()
            return i, fn(items[i])

        with ThreadPoolExecutor(len(pending)) as pool:
            results = list(pool.map(run, pending))
        final.update(dict(results))
        pending = [i for i, code in results if code == 429]
        if not pending:
            break
    return [final[i] for i in range(len(items))]
