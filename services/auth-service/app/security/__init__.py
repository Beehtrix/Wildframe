import base64
import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import bcrypt
from app.core.settings import settings
import jwt
from wildframe_auth import ExpiredSignatureError, JWTError

from app.models import User

logger = logging.getLogger(__name__)

# bcrypt silently truncates its input at 72 BYTES. Anything past that is
# ignored, so two passwords sharing their first 72 bytes are
# interchangeable and either one authenticates. The cap is therefore the
# algorithm's limit, measured in bytes rather than characters -- 40
# multi-byte characters already exceed it.
PASSWORD_MAX_LENGTH: int = 72

COMMON_PASSWORDS: frozenset[str] = frozenset(
    {
        "password",
        "password1",
        "password123",
        "passw0rd",
        "qwerty123",
        "letmein1",
        "welcome1",
        "admin123",
        "iloveyou1",
        "abc12345",
        "p@ssw0rd",
        "12345678",
        "123456789",
        "1234567890",
        "password1234",
        "password12345",
        "qwerty123456",
        "1q2w3e4r5t6y",
        "aaaaaaaaaaaa",
        "123412341234",
        "abcdabcdabcd",
        "letmein12345",
        "welcomewelco",
        "administrator1",
    }
)


def normalize_email(email: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFC", email).strip().casefold()


def _encode_password(password: str) -> bytes:
    encoded = password.encode("utf-8")
    if len(encoded) > PASSWORD_MAX_LENGTH:
        raise ValueError(
            f"password cannot be longer than {PASSWORD_MAX_LENGTH} bytes "
            f"(got {len(encoded)}); bcrypt ignores everything past that"
        )
    return encoded


def role_for_email(email: str | None) -> str:
    if not email:
        return "user"
    admins = {a.strip().lower() for a in settings.ADMIN_EMAILS.split(",") if a.strip()}
    return "admin" if email.strip().lower() in admins else "user"


def _get_signing_key() -> str:
    from app.security.jwks import get_private_key_pem

    return get_private_key_pem()


#: Present on every token auth-service mints. The subject is checked separately
#: because email-verification tokens carry ``user_id`` but no ``sub``.
REQUIRED_TOKEN_CLAIMS = ("exp", "iat", "iss", "aud", "type")


def _verify_via_jwks(token: str, token_type: str) -> dict:
    from app.security.jwks import get_jwk_for_kid

    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as e:
        raise JWTError(f"invalid header: {e}") from e
    alg = header.get("alg")
    kid = header.get("kid")
    if alg != settings.JWT_ALGORITHM:
        raise JWTError(f"unsupported alg {alg}")
    if not kid:
        raise JWTError("missing kid")
    jwk = get_jwk_for_kid(kid)
    if jwk is None:
        raise JWTError(f"unknown kid {kid}")
    try:
        payload = jwt.decode(
            token,
            jwt.PyJWK(jwk).key,
            algorithms=[settings.JWT_ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
            leeway=settings.JWT_LEEWAY_SECONDS,
        )
    except jwt.ExpiredSignatureError as e:
        raise ExpiredSignatureError(str(e)) from e
    except jwt.MissingRequiredClaimError as e:
        raise JWTError(f"missing required claims: {e.claim}") from e
    except jwt.PyJWTError as e:
        raise JWTError(str(e)) from e
    # Libraries validate exp/iat/aud/iss only when the claim is *present*, so a
    # correctly signed token that omits them would be honoured (never expires, no
    # audience restriction). Every token this service issues carries all of
    # these, so absence is always tampering or a foreign signer. Checked here
    # rather than via jose options so the rule survives a library swap.
    missing = sorted(c for c in REQUIRED_TOKEN_CLAIMS if c not in payload)
    if not (payload.get("sub") or payload.get("user_id")):
        missing.append("sub")
    if missing:
        raise JWTError(f"missing required claims: {', '.join(missing)}")
    if payload.get("type") != token_type:
        raise JWTError(f"Invalid token type: expected {token_type}")
    return payload


class PasswordManager:
    _dummy_hash: str | None = None

    @staticmethod
    def hash_password(password: str) -> str:
        salt = bcrypt.gensalt(rounds=settings.PASSWORD_BCRYPT_ROUNDS)
        return bcrypt.hashpw(_encode_password(password), salt).decode("utf-8")

    @classmethod
    def dummy_hash(cls) -> str:
        if cls._dummy_hash is None:
            salt = bcrypt.gensalt(rounds=settings.PASSWORD_BCRYPT_ROUNDS)
            cls._dummy_hash = bcrypt.hashpw(b"timing-equalizer-dummy", salt).decode("utf-8")
        return cls._dummy_hash

    @staticmethod
    def verify_password(plain_password: str, hashed_password: str) -> bool:
        try:
            return bcrypt.checkpw(
                _encode_password(plain_password),
                hashed_password.encode("utf-8"),
            )
        except (ValueError, TypeError):
            return False

    @staticmethod
    def needs_rehash(hashed_password: str) -> bool:
        try:
            rounds = int(hashed_password.split("$")[2])
        except (IndexError, ValueError):
            return False
        return rounds < settings.PASSWORD_BCRYPT_ROUNDS


class TokenManager:
    @staticmethod
    def create_access_token(user_id: UUID, email: str, auth_version: int = 0) -> str:
        now = datetime.now(UTC)
        expires_at = now + timedelta(minutes=settings.JWT_EXPIRATION_MINUTES)
        payload = {
            "sub": str(user_id),
            "user_id": str(user_id),
            "email": email,
            "role": role_for_email(email),
            "type": "access",
            "av": auth_version,
            "arv": settings.ADMIN_ROLE_VERSION,
            "iat": now,
            "exp": expires_at,
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "jti": f"access_{user_id}_{now.timestamp()}",
        }
        return jwt.encode(
            payload,
            _get_signing_key(),
            algorithm=settings.JWT_ALGORITHM,
            headers={"kid": settings.JWT_KEY_ID},
        )

    @staticmethod
    def create_refresh_token(user_id: UUID) -> str:
        now = datetime.now(UTC)
        expires_at = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRATION_DAYS)
        payload = {
            "sub": str(user_id),
            "user_id": str(user_id),
            "type": "refresh",
            "iat": now,
            "exp": expires_at,
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "jti": f"refresh_{user_id}_{now.timestamp()}",
        }
        return jwt.encode(
            payload,
            _get_signing_key(),
            algorithm=settings.JWT_ALGORITHM,
            headers={"kid": settings.JWT_KEY_ID},
        )

    @staticmethod
    def create_email_verification_token(user_id: UUID, email: str) -> str:
        now = datetime.now(UTC)
        expires_at = now + timedelta(hours=settings.EMAIL_VERIFICATION_EXPIRATION_HOURS)
        payload = {
            "user_id": str(user_id),
            "email": email,
            "type": "email_verification",
            "iat": now,
            "exp": expires_at,
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "jti": f"emailverify_{user_id}_{now.timestamp()}",
        }
        return jwt.encode(
            payload,
            _get_signing_key(),
            algorithm=settings.JWT_ALGORITHM,
            headers={"kid": settings.JWT_KEY_ID},
        )

    @staticmethod
    def create_mfa_challenge_token(user_id: UUID, email: str) -> str:
        now = datetime.now(UTC)
        expires_at = now + timedelta(minutes=settings.MFA_CHALLENGE_EXPIRATION_MINUTES)
        payload = {
            "sub": str(user_id),
            "user_id": str(user_id),
            "email": email,
            "type": "mfa_challenge",
            "iat": now,
            "exp": expires_at,
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "jti": f"mfa_{user_id}_{now.timestamp()}",
        }
        return jwt.encode(
            payload,
            _get_signing_key(),
            algorithm=settings.JWT_ALGORITHM,
            headers={"kid": settings.JWT_KEY_ID},
        )

    @staticmethod
    def verify_mfa_challenge(token: str) -> UUID | None:
        try:
            payload = TokenManager.verify_token(token, token_type="mfa_challenge")
            if payload is None:
                return None
            user_id = payload.get("user_id") or payload.get("sub")
            if user_id:
                return UUID(user_id)
        except Exception:
            return None
        return None

    @staticmethod
    def create_admin_step_up_token(
        user_id: UUID,
        email: str,
        auth_version: int,
        amr: list[str],
        scope: str = "admin:destructive",
    ) -> str:
        now = datetime.now(UTC)
        exp_minutes = getattr(settings, "STEP_UP_EXPIRATION_MINUTES", 5)
        expires_at = now + timedelta(minutes=exp_minutes)
        payload = {
            "sub": str(user_id),
            "user_id": str(user_id),
            "email": email,
            "role": "admin",
            "type": "admin_step_up",
            "av": auth_version,
            "arv": settings.ADMIN_ROLE_VERSION,
            "amr": amr,
            "scope": scope,
            "iat": now,
            "exp": expires_at,
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "jti": f"stepup_{user_id}_{now.timestamp()}_{uuid.uuid4().hex[:8]}",
        }
        return jwt.encode(
            payload,
            _get_signing_key(),
            algorithm=settings.JWT_ALGORITHM,
            headers={"kid": settings.JWT_KEY_ID},
        )

    @staticmethod
    def hash_token(token: str) -> str:
        """Digest a signed JWT for at-rest storage.

        Never call this with a password -- use PasswordManager.hash_password,
        which is bcrypt. SHA-256 is correct here because the preimage is a
        high-entropy signed token, not a low-entropy secret.
        """
        # This hashes a high-entropy RS256-signed JWT for at-rest lookup, never a
        # password. All call sites were traced: auth.py:116/393/543 pass the
        # Authorization token or a verification token, services/__init__.py:280
        # passes an MFA challenge (itself a signed JWT), :355/:407 pass refresh
        # tokens. Every password in this service goes through
        # PasswordManager.hash_password (bcrypt); TokenManager and PasswordManager
        # are never cross-wired. The two sites that hash before verifying
        # (auth.py:116, services/__init__.py:407) feed only SELECT/DELETE lookups,
        # so no attacker-chosen string is ever stored as a digest.
        #
        # A slow KDF here would be a net loss: hash_token runs inside the
        # get_current_user dependency, i.e. on every authenticated request, to
        # protect a preimage that is already unbrute-forceable (recovering it
        # means forging an RSA signature, not enumerating a dictionary).
        # codeql[py/weak-sensitive-data-hashing]
        return hashlib.sha256(token.encode()).hexdigest()

    @staticmethod
    def verify_token(token: str, token_type: str = "access") -> dict[str, Any] | None:
        try:
            payload = _verify_via_jwks(token, token_type)
            return payload
        except ExpiredSignatureError:
            logger.debug("Token expired")
            return None
        except JWTError as e:
            if "Invalid token type" in str(e):
                raise
            logger.warning(f"Token verification failed: {e}")
            return None

    def create_access_token_for_user(self, user: User) -> str:
        return TokenManager.create_access_token(user.id, user.email, user.auth_version)

    def create_refresh_token_for_user(self, user: User) -> tuple[str, str, datetime]:
        now = datetime.now(UTC)
        expires_at = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRATION_DAYS)
        token = TokenManager.create_refresh_token(user.id)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        return token, token_hash, expires_at

    def verify_refresh_token(self, token: str) -> UUID | None:
        try:
            payload = TokenManager.verify_token(token, token_type="refresh")
            if payload is None:
                return None
            user_id = payload.get("user_id") or payload.get("sub")
            if user_id:
                return UUID(user_id)
        except Exception:
            return None
        return None

    @staticmethod
    def hash_refresh_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()


class SecretCipher:
    @staticmethod
    def _fernet(key_str: str):
        from cryptography.fernet import Fernet

        key = base64.urlsafe_b64encode(hashlib.sha256(key_str.encode()).digest())
        return Fernet(key)

    @classmethod
    def _keys(cls) -> list[str]:
        keys: list[str] = []
        if settings.MFA_ENCRYPTION_KEY:
            keys.append(settings.MFA_ENCRYPTION_KEY)
        if settings.JWT_SECRET_KEY:
            keys.append(settings.JWT_SECRET_KEY)
        keys.extend(k for k in settings.MFA_ENCRYPTION_KEY_PREVIOUS if k)
        return keys

    @classmethod
    def encrypt(cls, plaintext: str) -> str:
        return str(cls._fernet(cls._keys()[0]).encrypt(plaintext.encode()).decode())

    @classmethod
    def decrypt(cls, token: str) -> str:
        from cryptography.fernet import InvalidToken

        last_error: Exception | None = None
        for key in cls._keys():
            try:
                return str(cls._fernet(key).decrypt(token.encode()).decode())
            except (InvalidToken, ValueError, TypeError) as exc:
                last_error = exc
        logger.warning(f"Secret decryption failed with all keys: {last_error!s}")
        return ""


class RateLimiter:
    @staticmethod
    def get_rate_limit_key(
        identifier: str,
        action: str,
    ) -> str:
        return f"ratelimit:{action}:{identifier}"

    @staticmethod
    def get_window_size(action: str) -> tuple[int, int]:
        if action == "login":
            return (
                settings.LOGIN_RATE_LIMIT_ATTEMPTS,
                settings.LOGIN_RATE_LIMIT_WINDOW,
            )
        elif action == "registration":
            return (
                settings.REGISTRATION_RATE_LIMIT_ATTEMPTS,
                settings.REGISTRATION_RATE_LIMIT_WINDOW,
            )
        else:
            return (10, 3600)
