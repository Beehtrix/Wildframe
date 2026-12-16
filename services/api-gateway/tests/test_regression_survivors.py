"""Regression tests for faults that survived the Q2 mutation study (G6, G9)."""

# Fixtures are imported from the sibling test modules that define them (pytest
# resolves them by name), which ruff reads as unused imports / redefinitions.
# ruff: noqa: F401, F811

from unittest.mock import MagicMock

import pytest

import app.middleware as mw
from app.middleware import BodyLimitMiddleware, get_optional_user
from tests.test_body_streaming import _call_next_stream, _make_request
from tests.test_security import (
    AUDIENCE,
    _request,
    _token,
    auth,
    installed_auth,
)

# ---------------------------------------------------------------------------
# G9: the gateway must enforce the issuer claim.
# ---------------------------------------------------------------------------


async def test_a_validly_signed_token_with_the_wrong_issuer_is_anonymous(
    installed_auth,
):
    """Signature, audience, expiry and type are all fine; only ``iss`` is wrong.

    ``get_optional_user`` feeds the rate-limit identity and age claims, so a
    token from a foreign issuer must not be treated as an identity.
    """
    forged = _token("user-1", iss="https://not-our-issuer.example")
    request = _request(headers={"authorization": f"Bearer {forged}"})

    assert await installed_auth.verify_token(request) is None
    assert await get_optional_user(request) is None


async def test_the_same_token_with_the_right_issuer_is_accepted(installed_auth):
    """Control for the test above: the only difference is ``iss``."""
    good = _token("user-1")
    request = _request(headers={"authorization": f"Bearer {good}"})

    payload = await get_optional_user(request)
    assert payload is not None
    assert payload["sub"] == "user-1"
    assert payload["aud"] == AUDIENCE


# ---------------------------------------------------------------------------
# G6: Content-Length boundary of BodyLimitMiddleware.
# ---------------------------------------------------------------------------


def _middleware() -> BodyLimitMiddleware:
    """A middleware carrying the limits the running gateway is configured with."""
    mw._GLOBAL_BODY_CURRENT = 0
    mw._GLOBAL_STREAM_COUNT = 0
    return BodyLimitMiddleware(app=MagicMock())


async def _status_for(middleware, *, path, content_type, content_length) -> int:
    request = _make_request(
        path=path,
        headers=[("content-type", content_type), ("content-length", str(content_length))],
    )
    response = await middleware.dispatch(request, _call_next_stream)
    return response.status_code


# (case id, path, content type, which limit applies)
_LIMIT_CASES = [
    ("default", "/content/api/v1/items", "application/json", "max_request_body"),
    ("multipart", "/content/api/v1/items", "multipart/form-data; boundary=x", "max_multipart_body"),
    ("uploads-path", "/uploads/api/v1/sessions", "application/json", "max_multipart_body"),
]


@pytest.mark.parametrize(
    ("path", "ctype", "attr"), [c[1:] for c in _LIMIT_CASES], ids=[c[0] for c in _LIMIT_CASES]
)
async def test_content_length_equal_to_the_limit_is_accepted(path, ctype, attr):
    middleware = _middleware()
    limit = getattr(middleware, attr)
    assert limit > 1024  # the real configured limit, not a toy value

    assert await _status_for(middleware, path=path, content_type=ctype, content_length=limit) == 200


@pytest.mark.parametrize(
    ("path", "ctype", "attr"), [c[1:] for c in _LIMIT_CASES], ids=[c[0] for c in _LIMIT_CASES]
)
async def test_content_length_one_over_the_limit_is_413(path, ctype, attr):
    middleware = _middleware()
    limit = getattr(middleware, attr)

    status = await _status_for(middleware, path=path, content_type=ctype, content_length=limit + 1)
    assert status == 413


@pytest.mark.parametrize(
    ("path", "ctype", "attr"), [c[1:] for c in _LIMIT_CASES], ids=[c[0] for c in _LIMIT_CASES]
)
async def test_content_length_double_the_limit_is_413(path, ctype, attr):
    middleware = _middleware()
    limit = getattr(middleware, attr)

    status = await _status_for(middleware, path=path, content_type=ctype, content_length=2 * limit)
    assert status == 413
