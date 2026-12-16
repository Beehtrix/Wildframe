"""Billing must refuse tokens that omit exp, iat or aud (issue #1304).

``verify_with_jwks`` used to be a private copy of the SDK verifier that relied on
python-jose, which only validates a claim when it is *present*. A correctly signed
token with no ``exp`` (never expires) or no ``aud`` (audience restriction skipped)
was therefore accepted by the service that moves money. These tests mint such
tokens with the shared test key and require a 401 at the HTTP dependency and a
``JWTError`` at the verifier.
"""

from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from jose import jwt
from wildframe_auth import JWTError

from app.api import billing_routes
from app.core.jwt_verifier import verify_token, verify_with_jwks
from tests._auth_tokens import access_claims
from tests._test_jwks import JWKS, PRIVATE_PEM


def _mint(**drop_or_override) -> str:
    """Sign a valid access token, then drop (``None``) or override claims."""
    claims = access_claims(uuid4())
    for name, value in drop_or_override.items():
        if value is None:
            claims.pop(name, None)
        else:
            claims[name] = value
    return jwt.encode(claims, PRIVATE_PEM, algorithm="RS256", headers={"kid": "k1"})


def test_control_valid_token_is_accepted():
    # Guards the tests below: if the control fails, the 401s prove nothing.
    assert verify_with_jwks(_mint(), JWKS)["type"] == "access"


@pytest.mark.parametrize("claim", ["exp", "iat", "aud", "iss", "sub", "type"])
def test_token_missing_required_claim_is_rejected(claim):
    with pytest.raises(JWTError):
        verify_with_jwks(_mint(**{claim: None}), JWKS)


@pytest.mark.parametrize("claim", ["exp", "iat", "aud"])
async def test_verify_token_async_rejects_missing_claim(claim):
    with pytest.raises(JWTError):
        await verify_token(_mint(**{claim: None}), jwks_override=JWKS)


@pytest.mark.parametrize("claim", ["exp", "iat", "aud"])
async def test_get_current_user_id_returns_401_for_missing_claim(claim):
    token = _mint(**{claim: None})
    with pytest.raises(HTTPException) as exc:
        await billing_routes.get_current_user_id(authorization=f"Bearer {token}")
    assert exc.value.status_code == 401


async def test_get_current_user_id_401_when_subject_absent():
    # The verifier already requires sub; this pins the route-level guard, which
    # used to turn a missing subject into the string "None" before the check.
    with patch.object(billing_routes, "verify_jwt_token", new=AsyncMock(return_value={"av": 0})):
        with patch.object(billing_routes, "_enforce_auth_version", new=AsyncMock()):
            with pytest.raises(HTTPException) as exc:
                await billing_routes.get_current_user_id(authorization="Bearer x")
    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid token subject"
