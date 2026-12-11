"""auth-service must refuse correctly signed tokens that omit exp, iat or aud (#1304).

python-jose validates ``exp``/``iat``/``aud`` only when the claim is present, so
``TokenManager.verify_token`` used to accept a token signed with the service key
that never expires or carries no audience. Tokens are minted with the service's
own signing key and key id, the same way ``TokenManager`` signs them.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from jose import jwt

from app.core.settings import settings
from app.security import TokenManager, _get_signing_key
from app.security.jwks import get_current_jwk


def _mint(token_type="access", **overrides):
    """Sign a complete, valid token; ``None`` as a value drops that claim."""
    now = datetime.now(UTC)
    uid = str(uuid.uuid4())
    claims = {
        "sub": uid,
        "user_id": uid,
        "type": token_type,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
    }
    if token_type == "access":
        claims["av"] = 0
    for name, value in overrides.items():
        if value is None:
            claims.pop(name, None)
        else:
            claims[name] = value
    return jwt.encode(
        claims,
        _get_signing_key(),
        algorithm=settings.JWT_ALGORITHM,
        headers={"kid": get_current_jwk()["kid"]},
    )


def test_control_a_complete_token_is_accepted():
    # Guards the tests below: if this fails, their rejections prove nothing.
    assert TokenManager.verify_token(_mint(), "access")["type"] == "access"


@pytest.mark.parametrize("claim", ["exp", "iat", "aud", "iss", "type"])
def test_access_token_missing_a_required_claim_is_rejected(claim):
    # ``type`` is deliberately in the list: verify_token compares it to the
    # expected type, so a missing one is rejected on that path or the new one.
    try:
        result = TokenManager.verify_token(_mint(**{claim: None}), "access")
    except Exception:
        return  # raised (type mismatch path) is also a rejection
    assert result is None


@pytest.mark.parametrize("token_type", ["refresh", "mfa_challenge"])
@pytest.mark.parametrize("claim", ["exp", "iat", "aud"])
def test_other_token_types_missing_a_required_claim_are_rejected(token_type, claim):
    assert TokenManager.verify_token(_mint(token_type, **{claim: None}), token_type) is None


def test_token_with_neither_sub_nor_user_id_is_rejected():
    assert TokenManager.verify_token(_mint(sub=None, user_id=None), "access") is None


def test_email_verification_token_without_sub_is_still_accepted():
    # Email-verification tokens identify the user by ``user_id`` only.
    token = TokenManager.create_email_verification_token(uuid.uuid4(), "a@example.com")
    assert TokenManager.verify_token(token, "email_verification") is not None


def test_issued_tokens_of_every_type_still_verify():
    uid = uuid.uuid4()
    assert TokenManager.verify_token(TokenManager.create_access_token(uid, "a@b.co"), "access")
    assert TokenManager.verify_token(TokenManager.create_refresh_token(uid), "refresh")
    assert TokenManager.verify_token(
        TokenManager.create_mfa_challenge_token(uid, "a@b.co"), "mfa_challenge"
    )
