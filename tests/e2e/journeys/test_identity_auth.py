"""Identity journeys, auth-service side: verify email, lockout, MFA, refresh rotation, logout, /auth/me.

Every test registers its own users. Effects are asserted on auth_db rows (read-only) and on the
refused follow-up request, not on status codes alone.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from identity_helpers import AUTH, bearer, login, me, refresh_hash, register, totp

from wfe2e import db_row

MAX_LOGIN_ATTEMPTS = (
    5  # AuthService.max_login_attempts (services/auth-service/app/services/__init__.py)
)


def _user_row(email: str):
    return db_row(
        "auth",
        "select id, email_verified, email_verified_at, login_attempts, locked_until, mfa_enabled, mfa_secret "
        "from users where email = %s",
        (email,),
    )


def _bad_login(client, user, password="Wrong-Password-1!"):
    return client.post(f"{AUTH}/login", json={"email": user.email, "password": password})


@pytest.mark.journey
def test_register_verify_email_login(client, unique_user):
    user = unique_user("verify")
    tokens = register(client, user)
    row = _user_row(user.email)
    assert row["email_verified"] is False and row["email_verified_at"] is None
    assert me(client, tokens["access_token"])["email_verified"] is False

    # non-production resend returns the token in the body (there is no mail)
    r = client.post(f"{AUTH}/resend-verification", json={"email": user.email})
    assert r.status_code == 202, r.text
    token = r.json()["verification_token"]

    # a token is bound to its email: another address is refused and verifies nothing
    other = unique_user("verify-other")
    r = client.post(f"{AUTH}/verify-email", json={"token": token, "email": other.email})
    assert r.status_code == 400, r.text
    assert _user_row(user.email)["email_verified"] is False

    r = client.post(f"{AUTH}/verify-email", json={"token": token, "email": user.email})
    assert r.status_code == 200, r.text
    row = _user_row(user.email)
    assert row["email_verified"] is True and row["email_verified_at"] is not None

    # single use: the replay is refused
    r = client.post(f"{AUTH}/verify-email", json={"token": token, "email": user.email})
    assert r.status_code == 400, r.text

    # login works and /auth/me reflects the verified state
    access = login(client, user)["access_token"]
    body = me(client, access)
    assert body["email"] == user.email and body["email_verified"] is True

    # the per-email resend cooldown (120 s) applies to every address, so an immediate second resend is 429
    r = client.post(f"{AUTH}/resend-verification", json={"email": user.email})
    assert r.status_code == 429, r.text


@pytest.mark.journey
def test_auth_me_requires_a_valid_access_token(client, unique_user):
    user = unique_user("me")
    tokens = register(client, user)
    assert client.get(f"{AUTH}/me").status_code == 401
    assert client.get(f"{AUTH}/me", headers=bearer("not.a.jwt")).status_code == 401
    # a refresh token is not an access token
    assert client.get(f"{AUTH}/me", headers=bearer(tokens["refresh_token"])).status_code == 401
    assert me(client, tokens["access_token"])["email"] == user.email


@pytest.mark.journey
def test_failed_logins_count_then_lock_the_account(client, unique_user):
    user = unique_user("lock")
    register(client, user)
    assert _user_row(user.email)["login_attempts"] == 0

    for i in range(1, MAX_LOGIN_ATTEMPTS + 1):
        r = _bad_login(client, user)
        assert r.status_code == 401, r.text
        row = _user_row(user.email)
        assert (
            row["login_attempts"] == i
        ), f"attempt {i}: counter on the DB row is {row['login_attempts']}"
    row = _user_row(user.email)
    assert row["locked_until"] is not None, "the 5th failure must set locked_until"

    # locked: even the CORRECT password is refused with 429, and the counter does not move
    r = client.post(f"{AUTH}/login", json=user.login_payload())
    assert r.status_code == 429, r.text
    assert "locked" in r.json()["detail"].lower()
    assert _user_row(user.email)["login_attempts"] == MAX_LOGIN_ATTEMPTS


@pytest.mark.journey
def test_successful_login_resets_the_failed_counter(client, unique_user):
    user = unique_user("reset")
    register(client, user)
    for _ in range(2):
        assert _bad_login(client, user).status_code == 401
    assert _user_row(user.email)["login_attempts"] == 2
    login(client, user)
    row = _user_row(user.email)
    assert row["login_attempts"] == 0 and row["locked_until"] is None


def _concurrent_bad_logins(target, user, n):
    http, prefix = target

    def attempt(_):  # httpx.Client is thread-safe
        r = http.post(
            f"{prefix}/login", json={"email": user.email, "password": "Wrong-Password-1!"}
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(attempt, range(n)))


@pytest.mark.journey
def test_four_concurrent_bad_logins_are_exactly_four(client, auth_target, unique_user):
    """#1148 / #1122: failed-login increments are atomic (UPDATE ... SET n = n + 1).

    4 simultaneous wrong-password logins stay below the lock threshold (5), so nothing is refused early:
    every one is a 401 and the counter must be exactly 4. A read-modify-write counter loses updates here.
    """
    user = unique_user("race4")
    register(client, user)
    statuses = _concurrent_bad_logins(auth_target, user, 4)
    assert statuses == [401] * 4, statuses
    row = _user_row(user.email)
    assert (
        row["login_attempts"] == 4
    ), f"lost updates: 4 failed logins, counter says {row['login_attempts']}"
    assert row["locked_until"] is None


@pytest.mark.journey
def test_ten_concurrent_bad_logins_are_all_counted(client, auth_target, unique_user):
    """10 simultaneous bad logins. The lock trips at 5, so late requests may answer 429 without counting
    (the brief's 'exactly 10' cannot hold with MAX_LOGIN_ATTEMPTS=5). The invariant that must hold:
    every 401 is one increment (counter == number of 401s), every other answer is the lock 429, and the
    account ends locked.
    """
    user = unique_user("race10")
    register(client, user)
    statuses = _concurrent_bad_logins(auth_target, user, 10)
    n401 = statuses.count(401)
    assert n401 + statuses.count(429) == 10, statuses
    assert (
        n401 >= MAX_LOGIN_ATTEMPTS
    ), f"the lock must not trip before {MAX_LOGIN_ATTEMPTS} failures: {statuses}"
    row = _user_row(user.email)
    assert (
        row["login_attempts"] == n401
    ), f"{n401} failures answered 401 but the counter says {row['login_attempts']}"
    assert row["locked_until"] is not None


@pytest.mark.journey
def test_mfa_enroll_and_totp_login(client, auth_target, unique_user):
    """MFA through ``auth_target`` (the gateway by default). NOTE: /mfa/setup is limited to 5 per hour per IP
    (MFA_SETUP_RATE_LIMIT_ATTEMPTS) and the E2E profile must raise it (see scripts/e2e-hoststack.sh).
    """
    http, mfa = auth_target
    mfa = mfa  # path prefix of the target
    user = unique_user("mfa")
    tokens = register(client, user)
    access = tokens["access_token"]
    r = http.post(f"{mfa}/mfa/setup", headers=bearer(access), json={})
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    assert r.json()["totp_uri"].startswith("otpauth://totp/")

    row = _user_row(user.email)
    assert row["mfa_enabled"] is False, "setup alone must not enable MFA"
    assert (
        row["mfa_secret"] and secret not in row["mfa_secret"]
    ), "the secret must be stored encrypted"

    # a wrong code does not enable it
    wrong = "000000" if totp(secret) != "000000" else "111111"
    assert (
        http.post(f"{mfa}/mfa/verify", headers=bearer(access), json={"code": wrong}).status_code
        == 400
    )
    assert _user_row(user.email)["mfa_enabled"] is False

    r = http.post(f"{mfa}/mfa/verify", headers=bearer(access), json={"code": totp(secret)})
    assert r.status_code == 200, r.text
    assert _user_row(user.email)["mfa_enabled"] is True

    # password login now returns a challenge, NOT tokens
    r = http.post(f"{mfa}/login", json=user.login_payload())
    assert r.status_code == 200, r.text
    challenge = r.json()
    assert challenge["requires_mfa"] is True and "access_token" not in challenge

    # wrong code refused, right code (computed here from the enrolled secret) gives tokens
    r = http.post(
        f"{mfa}/mfa/login-verify",
        json={"mfa_challenge": challenge["mfa_challenge"], "code": "abcdef"},
    )
    assert r.status_code in (400, 401, 422), r.text
    r = http.post(
        f"{mfa}/mfa/login-verify",
        json={"mfa_challenge": challenge["mfa_challenge"], "code": totp(secret)},
    )
    assert r.status_code == 200, r.text
    assert me(client, r.json()["access_token"])["email"] == user.email

    # a challenge token is not an access token
    assert client.get(f"{AUTH}/me", headers=bearer(challenge["mfa_challenge"])).status_code == 401

    # a second setup is refused while enabled
    assert http.post(f"{mfa}/mfa/setup", headers=bearer(access), json={}).status_code == 409


@pytest.mark.journey
def test_refresh_rotation_and_token_type_separation(client, unique_user):
    user = unique_user("rot")
    register(client, user)
    t = login(client, user)
    access, refresh = t["access_token"], t["refresh_token"]

    # type separation, both directions
    r = client.post(f"{AUTH}/refresh", json={"refresh_token": access})
    assert (
        r.status_code == 401
    ), f"an ACCESS token must not be accepted as a refresh token: {r.text}"
    assert client.get(f"{AUTH}/me", headers=bearer(refresh)).status_code == 401

    # rotate
    r = client.post(f"{AUTH}/refresh", json={"refresh_token": refresh})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["refresh_token"] != refresh
    assert (
        db_row(
            "auth",
            "select 1 as x from refresh_tokens where token_hash = %s",
            (refresh_hash(refresh),),
        )
        is None
    )
    assert db_row(
        "auth",
        "select 1 as x from refresh_tokens where token_hash = %s",
        (refresh_hash(new["refresh_token"]),),
    )

    # reusing the rotated token is rejected
    r = client.post(f"{AUTH}/refresh", json={"refresh_token": refresh})
    assert r.status_code == 401, r.text


@pytest.mark.journey
def test_logout_revokes_refresh_token(client, unique_user):
    user = unique_user("out")
    register(client, user)
    t = login(client, user)
    r = client.post(
        f"{AUTH}/logout",
        json={"refresh_token": t["refresh_token"]},
        headers=bearer(t["access_token"]),
    )
    assert r.status_code == 204, r.text
    assert (
        db_row(
            "auth",
            "select 1 as x from refresh_tokens where token_hash = %s",
            (refresh_hash(t["refresh_token"]),),
        )
        is None
    )
    assert (
        client.post(f"{AUTH}/refresh", json={"refresh_token": t["refresh_token"]}).status_code
        == 401
    )


# Observed on the stack: logout with the refresh token in the body (what the web app sends) revokes only the
# refresh token; the access token keeps working until it expires (15 min). The Bearer-only path blacklists it.
@pytest.mark.journey
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "logout via refresh_token body does not blacklist the access token "
        "(still 200 on /auth/me); needs owner decision"
    ),
)
def test_logout_with_refresh_body_also_kills_the_access_token(client, unique_user):
    user = unique_user("out2")
    register(client, user)
    t = login(client, user)
    r = client.post(
        f"{AUTH}/logout",
        json={"refresh_token": t["refresh_token"]},
        headers=bearer(t["access_token"]),
    )
    assert r.status_code == 204, r.text
    assert client.get(f"{AUTH}/me", headers=bearer(t["access_token"])).status_code == 401
