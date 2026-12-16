"""Unique test identities. Every test makes its own users; nothing is shared or reused."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass

RUN_ID = os.environ.get("E2E_RUN_ID") or uuid.uuid4().hex[:8]
PASSWORD = "SecurePass123!"


@dataclass(frozen=True)
class E2EUser:
    email: str
    password: str
    first_name: str
    last_name: str

    def register_payload(self) -> dict[str, str]:
        return {
            "email": self.email,
            "password": self.password,
            "first_name": self.first_name,
            "last_name": self.last_name,
        }

    def login_payload(self) -> dict[str, str]:
        return {"email": self.email, "password": self.password}


def new_user(tag: str = "user") -> E2EUser:
    """A brand-new identity: ``e2e-<run>-<tag>-<random>@example.com`` (example.com is reserved, mail never leaves)."""
    local = f"e2e-{RUN_ID}-{tag}-{uuid.uuid4().hex[:10]}"
    return E2EUser(
        email=f"{local}@example.com".lower(),
        password=PASSWORD,
        first_name="E2E",
        last_name=tag.title(),
    )
