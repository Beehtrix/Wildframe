"""Auth contract for the child-account, DSAR and privacy routers (now mounted).

Per route: 401 anonymous, 403 for another user, 2xx for the owner. Requests carry real RS256
tokens verified through the real ``get_current_user_id`` chain (JWKS stubbed, as in
``test_auth_dependencies``); only the database session is swapped for SQLite.
"""

# covers: user-service | POST /api/v1/child-accounts | authn,authz
# covers: user-service | POST /api/v1/child-accounts/{child_id}/confirm | authn,authz
# covers: user-service | DELETE /api/v1/child-accounts/{child_id} | authn,authz
# covers: user-service | POST /api/v1/child-accounts/{child_id}/verify | authn,authz
# covers: user-service | GET /api/v1/child-accounts/{user_id} | authn,authz
# covers: user-service | POST /api/v1/dsar | authn,authz
# covers: user-service | GET /api/v1/dsar/{dsar_id} | authn,authz
# covers: user-service | POST /api/v1/privacy/consent | authn,authz
# covers: user-service | GET /api/v1/privacy/consent | authn,authz
# covers: user-service | GET /api/v1/privacy/preferences | authn,authz
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
import wildframe_auth
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.routes import router as api_router
from app.core.database import get_db_session
from app.core.settings import settings
from app.models import Base
from tests._test_jwks import JWKS, PRIVATE_PEM
from wildframe_auth.verifier import clear_jwks_cache


def _token(sub, role=None) -> str:
    claims = {
        "sub": str(sub),
        "type": "access",
        "aud": settings.JWT_AUDIENCE,
        "iss": settings.JWT_ISSUER,
        "av": 0,
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        "iat": datetime.now(UTC),
    }
    if role:
        claims["role"] = role
    return jwt.encode(claims, PRIVATE_PEM, algorithm="RS256", headers={"kid": "k1"})


def hdr(sub, role=None):
    return {"Authorization": f"Bearer {_token(sub, role)}"}


@pytest.fixture(autouse=True)
def _jwks(monkeypatch):
    async def fetch(url):
        return JWKS

    monkeypatch.setattr(wildframe_auth.verifier, "fetch_jwks", fetch)
    clear_jwks_cache()
    yield
    clear_jwks_cache()


@pytest_asyncio.fixture
async def client(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/auth.db")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    session = factory()
    app = FastAPI()
    app.include_router(api_router, prefix="/api/v1")
    app.dependency_overrides[get_db_session] = lambda: session
    with TestClient(app) as c:
        yield c
    await session.close()
    await engine.dispose()


CONSENT = {"consent_type": "marketing", "jurisdiction": "GDPR", "granted": True, "version": "1"}


def test_routes_are_mounted_on_the_real_app():
    from app.main import create_app

    paths = set(create_app().openapi()["paths"])
    for p in (
        "/api/v1/child-accounts",
        "/api/v1/child-accounts/{child_id}/verify",
        "/api/v1/child-accounts/{child_id}/confirm",
        "/api/v1/child-accounts/{user_id}",
        "/api/v1/dsar",
        "/api/v1/dsar/{dsar_id}",
        "/api/v1/privacy/consent",
        "/api/v1/privacy/preferences",
    ):
        assert p in paths, p


# ------------------------------------------------------------------ child accounts
def _link(client, parent, child):
    return client.post(
        "/api/v1/child-accounts",
        headers=hdr(parent),
        json={"child_user_id": str(child), "parent_user_id": str(parent)},
    )


def test_child_link_anonymous_401_and_not_persisted(client):
    parent, child = uuid4(), uuid4()
    body = {"child_user_id": str(child), "parent_user_id": str(parent)}
    assert client.post("/api/v1/child-accounts", json=body).status_code == 401
    assert client.get(f"/api/v1/child-accounts/{parent}").status_code == 401
    assert client.get(f"/api/v1/child-accounts/{parent}", headers=hdr(parent)).json() == []


def test_child_link_cannot_claim_another_user_as_parent(client):
    victim_parent, attacker, child = uuid4(), uuid4(), uuid4()
    r = client.post(
        "/api/v1/child-accounts",
        headers=hdr(attacker),
        json={"child_user_id": str(child), "parent_user_id": str(victim_parent)},
    )
    assert r.status_code == 403


def test_child_link_parent_comes_from_the_token_when_body_omits_it(client):
    parent, child = uuid4(), uuid4()
    r = client.post(
        "/api/v1/child-accounts", headers=hdr(parent), json={"child_user_id": str(child)}
    )
    assert r.status_code == 201
    assert r.json()["parent_user_id"] == str(parent)
    assert r.json()["parental_consent_verified"] is False


def test_child_link_owner_201_and_only_parent_reads(client):
    parent, child, other = uuid4(), uuid4(), uuid4()
    assert _link(client, parent, child).status_code == 201
    got = client.get(f"/api/v1/child-accounts/{parent}", headers=hdr(parent))
    assert got.status_code == 200 and [c["child_user_id"] for c in got.json()] == [str(child)]
    assert client.get(f"/api/v1/child-accounts/{parent}", headers=hdr(other)).status_code == 403
    # admins are not parents either: reading children is parent-only
    assert (
        client.get(f"/api/v1/child-accounts/{parent}", headers=hdr(other, "admin")).status_code
        == 403
    )


def test_child_cannot_link_self(client):
    u = uuid4()
    assert _link(client, u, u).status_code == 400


def test_new_link_is_pending_until_the_child_confirms(client):
    parent, child = uuid4(), uuid4()
    rec = _link(client, parent, child).json()
    assert rec["confirmed_at"] is None
    url = f"/api/v1/child-accounts/{rec['id']}/confirm"
    assert client.post(url).status_code == 401
    # neither the requesting parent nor a stranger can confirm on the child's behalf
    assert client.post(url, headers=hdr(parent)).status_code == 403
    assert client.post(url, headers=hdr(uuid4())).status_code == 403
    ok = client.post(url, headers=hdr(child))
    assert ok.status_code == 200 and ok.json()["confirmed_at"] is not None
    # an admin may also confirm
    other = _link(client, parent, uuid4()).json()
    assert (
        client.post(
            f"/api/v1/child-accounts/{other['id']}/confirm", headers=hdr(uuid4(), "admin")
        ).status_code
        == 200
    )


def test_parent_cannot_self_verify_consent(client):
    """The exploit: link any child_user_id, then mark parental consent verified yourself."""
    parent, child, other = uuid4(), uuid4(), uuid4()
    rec = _link(client, parent, child).json()
    client.post(f"/api/v1/child-accounts/{rec['id']}/confirm", headers=hdr(child))
    url = f"/api/v1/child-accounts/{rec['id']}/verify"
    assert client.post(url).status_code == 401
    for caller in (parent, child, other):
        r = client.post(url, headers=hdr(caller))
        assert r.status_code == 403, caller
    got = client.get(f"/api/v1/child-accounts/{parent}", headers=hdr(parent)).json()
    assert got[0]["parental_consent_verified"] is False
    ok = client.post(url, headers=hdr(uuid4(), "admin"))
    assert ok.status_code == 200 and ok.json()["parental_consent_verified"] is True


def test_admin_cannot_verify_a_link_the_child_has_not_confirmed(client):
    parent, child = uuid4(), uuid4()
    rec = _link(client, parent, child).json()
    r = client.post(f"/api/v1/child-accounts/{rec['id']}/verify", headers=hdr(uuid4(), "admin"))
    assert r.status_code == 409


def test_child_can_decline_a_squatted_link_and_parent_can_cancel_pending(client):
    squatter, parent, child = uuid4(), uuid4(), uuid4()
    rec = _link(client, squatter, child).json()
    assert _link(client, parent, child).status_code == 409  # squat blocks the real parent
    url = f"/api/v1/child-accounts/{rec['id']}"
    assert client.delete(url).status_code == 401
    assert client.delete(url, headers=hdr(uuid4())).status_code == 403
    assert client.delete(url, headers=hdr(child)).status_code == 204
    assert _link(client, parent, child).status_code == 201
    pend = client.get(f"/api/v1/child-accounts/{parent}", headers=hdr(parent)).json()[0]
    assert (
        client.delete(f"/api/v1/child-accounts/{pend['id']}", headers=hdr(parent)).status_code
        == 204
    )


# ------------------------------------------------------------------------------ DSAR
def test_dsar_create_and_get_401_403_2xx(client):
    owner, other = uuid4(), uuid4()
    body = {"user_id": str(owner), "request_type": "access"}
    assert client.post("/api/v1/dsar", json=body).status_code == 401
    # another user cannot file a DSAR in the owner's name
    assert client.post("/api/v1/dsar", headers=hdr(other), json=body).status_code == 403
    r = client.post("/api/v1/dsar", headers=hdr(owner), json=body)
    assert r.status_code == 201 and r.json()["user_id"] == str(owner)
    url = f"/api/v1/dsar/{r.json()['id']}"
    assert client.get(url).status_code == 401
    denied = client.get(url, headers=hdr(other))
    assert denied.status_code == 403 and str(owner) not in denied.text
    assert client.get(url, headers=hdr(owner)).status_code == 200


def test_dsar_subject_comes_from_the_token_when_body_omits_it(client):
    owner = uuid4()
    r = client.post("/api/v1/dsar", headers=hdr(owner), json={"request_type": "deletion"})
    assert r.status_code == 201 and r.json()["user_id"] == str(owner)


def test_dsar_get_unknown_is_404_for_an_authenticated_caller(client):
    assert client.get(f"/api/v1/dsar/{uuid4()}", headers=hdr(uuid4())).status_code == 404


# --------------------------------------------------------------------------- privacy
def test_consent_create_401_403_2xx(client):
    owner, other = uuid4(), uuid4()
    body = {"user_id": str(owner), **CONSENT}
    assert client.post("/api/v1/privacy/consent", json=body).status_code == 401
    assert client.post("/api/v1/privacy/consent", headers=hdr(other), json=body).status_code == 403
    ok = client.post("/api/v1/privacy/consent", headers=hdr(owner), json=body)
    assert ok.status_code == 201 and ok.json()["user_id"] == str(owner)


@pytest.mark.parametrize("path", ["/api/v1/privacy/consent", "/api/v1/privacy/preferences"])
def test_privacy_reads_401_403_2xx_and_admin(client, path):
    owner, other, admin = uuid4(), uuid4(), uuid4()
    client.post("/api/v1/privacy/consent", headers=hdr(owner), json=CONSENT)
    q = f"{path}?user_id={owner}"
    assert client.get(q).status_code == 401
    assert client.get(q, headers=hdr(other)).status_code == 403
    assert client.get(q, headers=hdr(owner)).status_code == 200
    assert client.get(q, headers=hdr(admin, "admin")).status_code == 200
    # no user_id: always the caller's own records, never someone else's
    mine = client.get(path, headers=hdr(other))
    assert mine.status_code == 200
    assert str(owner) not in mine.text
