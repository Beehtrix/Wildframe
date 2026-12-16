"""Shared helpers for the identity journeys (no test logic here)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import time
from uuid import UUID

AUTH = "/auth/api/v1/auth"
USERS = "/users/api/v1"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def totp(secret_b32: str, at: float | None = None, step: int = 30, digits: int = 6) -> str:
    """RFC 6238 TOTP (SHA-1), computed here so the test does not depend on the code under test."""
    key = base64.b32decode(secret_b32.upper() + "=" * (-len(secret_b32) % 8))
    counter = int((time.time() if at is None else at) // step)
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[off : off + 4])[0] & 0x7FFFFFFF) % 10**digits
    return str(code).zfill(digits)


def register(client, user) -> dict:
    r = client.post(f"{AUTH}/register", json=user.register_payload())
    assert r.status_code == 201, r.text
    return r.json()


def login(client, user) -> dict:
    r = client.post(f"{AUTH}/login", json=user.login_payload())
    assert r.status_code == 200, r.text
    return r.json()


def me(client, access: str) -> dict:
    r = client.get(f"{AUTH}/me", headers=bearer(access))
    assert r.status_code == 200, r.text
    return r.json()


def new_account(client, unique_user, tag: str):
    """Register a fresh user; returns (user, user_id, tokens)."""
    user = unique_user(tag)
    tokens = register(client, user)
    return user, UUID(me(client, tokens["access_token"])["id"]), tokens


def refresh_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))
