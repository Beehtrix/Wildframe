"""Service layer for Auth Service."""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.repositories import (
    LoginAuditRepository,
    RefreshTokenRepository,
    TokenBlacklistRepository,
    UserRepository,
)
from app.schemas import (
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from app.security import PasswordManager, TokenManager
from app.core.settings import settings
from fastapi import HTTPException, status

logger = logging.getLogger(__name__)


class MfaChallengeRequired(Exception):
    """Raised when login succeeded (password) but MFA proof is pending."""

    def __init__(self, challenge_token: str):
        self.challenge_token = challenge_token
        super().__init__("MFA verification required")


class AuthService:
    """Business logic for authentication."""

    def __init__(
        self,
        user_repo: UserRepository,
        token_repo: RefreshTokenRepository,
        audit_repo: LoginAuditRepository,
        password_manager: PasswordManager,
        token_manager: TokenManager,
        blacklist_repo: TokenBlacklistRepository | None = None,
    ):
        self.user_repo = user_repo
        self.token_repo = token_repo
        self.audit_repo = audit_repo
        self.password_manager = password_manager
        self.token_manager = token_manager
        self.blacklist_repo = blacklist_repo
        self.max_login_attempts = 5
        self.lockout_minutes = 15

    async def register(
        self,
        request: UserRegisterRequest,
    ) -> UserResponse:
        """Register new user."""
        # Check if user exists
        existing_user = await self.user_repo.get_by_email(request.email)
        if existing_user:
            logger.warning(f"Registration failed: user already exists")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="User with this email already exists",
            )

        # Hash password
        password_hash = self.password_manager.hash_password(request.password)

        # Create user
        try:
            user = await self.user_repo.create(
                email=request.email,
                password_hash=password_hash,
                first_name=request.first_name,
                last_name=request.last_name,
            )
            await self.user_repo.commit()
            logger.info(f"User registered: {user.id}")

            # Fan out so user-service provisions the default profile and
            # notification-service can welcome the user. Publishing failures
            # must not roll back the registration.
            from app.core.events import get_event_publisher, user_registered_event

            try:
                await get_event_publisher().publish(user_registered_event(str(user.id), user.email))
            except Exception:  # noqa: BLE001
                logger.exception("failed to publish user.registered for %s", user.id)

            return UserResponse.from_orm(user)
        except Exception as e:  # noqa: BLE001
            logger.error(f"Registration error: {e!s}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to create user",
            )

    async def login(
        self,
        request: UserLoginRequest,
        ip_address: str,
    ) -> TokenResponse:
        """Authenticate user and return tokens."""
        # Get user
        user = await self.user_repo.get_by_email(request.email)

        if not user:
            logger.warning(f"Login failed: user not found")
            # Timing equalization (#163/#436): burn the same bcrypt work as a
            # real verification so unknown-user is not distinguishable from
            # wrong-password by response latency.
            self.password_manager.verify_password(request.password, PasswordManager.dummy_hash())
            await self.audit_repo.create(
                user_id=UUID(int=0),  # Unknown user
                status="failed",
                ip_address=ip_address,
            )
            await self.audit_repo.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        # #848: use User.is_locked rather than re-deriving the comparison here.
        # The property normalises tzinfo, so it is correct whether the stored
        # locked_until came back from a TIMESTAMP WITH or WITHOUT TIME ZONE
        # column. Open-coding `locked_until > datetime.now(UTC)` raised
        # TypeError (naive vs aware) on the stored value, turning the 429 into a
        # 500 and skipping the "locked" audit row.
        if user.is_locked:
            logger.warning(f"Login failed: user locked: {user.id}")
            await self.audit_repo.create(
                user_id=user.id,
                status="locked",
                ip_address=ip_address,
            )
            await self.audit_repo.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Account temporarily locked due to too many failed attempts",
            )

        # Moderation enforcement (#admin-suspend): a suspended/banned account is
        # deactivated by the user.moderated consumer.
        #
        # #874: this is enforced upstream, by the `is_active IS TRUE` filter in
        # UserRepository.get_by_email -- a suspended row is never returned, so
        # `user` is None above and this login already failed with the generic
        # 401 "Invalid email or password". There used to be a 403 "Account
        # suspended" branch here, but it was unreachable: no caller could
        # observe it, and the only tests that "covered" it mocked the lookup to
        # hand back a row the real repository can never produce.
        #
        # The branch was deleted rather than made reachable on purpose. A 403
        # is only correct if the caller has already proved they own the account;
        # on the login endpoint they have proved nothing, so a suspended account
        # answering 403 while an unknown address answers 401 is an account
        # enumeration oracle. The 401 is the deliberate choice: it costs a
        # suspended user a support ticket and keeps the two indistinguishable.

        # Verify password
        if not self.password_manager.verify_password(request.password, user.password_hash):
            logger.warning(f"Login failed: invalid password: {user.id}")

            # Increment failed attempts
            user = await self.user_repo.increment_login_attempts(user.id)
            assert user is not None  # known to exist (fetched at start of login)
            # Lock user if too many attempts
            if user.login_attempts >= self.max_login_attempts:
                locked_until = datetime.now(UTC) + timedelta(minutes=self.lockout_minutes)
                user = await self.user_repo.update(user.id, locked_until=locked_until)
                assert user is not None
            await self.user_repo.commit()

            await self.audit_repo.create(
                user_id=user.id,
                status="failed",
                ip_address=ip_address,
            )
            await self.audit_repo.commit()

            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        # Reset login attempts on successful login
        await self.user_repo.reset_login_attempts(user.id)

        # Transparent hash upgrade (#437): if the stored bcrypt cost factor is
        # below the configured work factor, rehash now that the password is
        # verified. Verification itself was never weakened.
        if self.password_manager.needs_rehash(user.password_hash):
            user = await self.user_repo.update(
                user.id,
                password_hash=self.password_manager.hash_password(request.password),
            )
            assert user is not None  # known to exist (fetched earlier this call)
            logger.info(
                "upgraded password hash cost factor on login",
                extra={"user_id": str(user.id)},
            )

        user = await self.user_repo.update(user.id, last_login_at=datetime.now(UTC))
        assert user is not None  # known to exist (fetched earlier this call)
        await self.user_repo.commit()

        # Create audit record
        await self.audit_repo.create(
            user_id=user.id,
            status="success",
            ip_address=ip_address,
        )
        await self.audit_repo.commit()

        # MFA gate: password verified, but the user must prove TOTP possession
        if user.mfa_enabled:
            challenge = self.token_manager.create_mfa_challenge_token(user.id, user.email)
            logger.info(f"Login awaiting MFA challenge for user: {user.id}")
            raise MfaChallengeRequired(challenge)

        # Generate tokens
        access_token = self.token_manager.create_access_token(
            user.id, user.email, user.auth_version
        )
        (
            refresh_token_str,
            refresh_token_hash,
            expires_at,
        ) = self.token_manager.create_refresh_token_for_user(user)

        # Store refresh token
        await self.token_repo.create(
            user_id=user.id,
            token_hash=refresh_token_hash,
            expires_at=expires_at,
        )
        await self.token_repo.commit()

        logger.info(f"User logged in: {user.id}")
        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token_str,
            expires_in=900,  # 15 minutes
            token_type="bearer",
        )

    async def complete_mfa_login(
        self, challenge_token: str, code: str, ip_address: str
    ) -> TokenResponse:
        """Complete a password-verified login with a valid TOTP code.

        Verifies the short-lived ``mfa_challenge`` token (proof that the
        password check already passed), then validates the TOTP code before
        issuing real access/refresh tokens.
        """
        user_id = self.token_manager.verify_mfa_challenge(challenge_token)
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired MFA challenge",
            )

        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found",
            )
        if not getattr(user, "mfa_enabled", False):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="MFA is not enabled for this user",
            )

        import pyotp
        from app.security import SecretCipher

        secret = SecretCipher.decrypt(user.mfa_secret) if user.mfa_secret else ""
        if not secret or not pyotp.TOTP(secret).verify(code, valid_window=1):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid MFA code",
            )

        # Single-use challenge (#221): atomically consume the challenge
        # before issuing tokens. The token_blacklist primary key on
        # token_hash makes concurrent consumption race-safe: exactly one
        # request wins the INSERT, every other gets a 401.
        if self.blacklist_repo is not None:
            challenge_hash = self.token_manager.hash_token(challenge_token)
            if await self.blacklist_repo.is_blacklisted(challenge_hash):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or expired MFA challenge",
                )
            from sqlalchemy.exc import IntegrityError

            try:
                await self.blacklist_repo.create(
                    token_hash=challenge_hash,
                    user_id=user_id,
                    expires_at=datetime.now(UTC)
                    + timedelta(minutes=settings.MFA_CHALLENGE_EXPIRATION_MINUTES),
                )
                await self.blacklist_repo.commit()
            except IntegrityError:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or expired MFA challenge",
                )

        # MFA passed — issue tokens (mirrors the tail of login()).
        access_token = self.token_manager.create_access_token(
            user.id, user.email, user.auth_version
        )
        (
            refresh_token_str,
            refresh_token_hash,
            expires_at,
        ) = self.token_manager.create_refresh_token_for_user(user)

        await self.token_repo.create(
            user_id=user.id,
            token_hash=refresh_token_hash,
            expires_at=expires_at,
        )
        await self.token_repo.commit()

        logger.info(f"MFA login completed for user: {user.id}")
        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token_str,
            expires_in=900,  # 15 minutes
            token_type="bearer",
        )

    async def refresh_token(self, refresh_token: str) -> TokenResponse:
        """Refresh access token."""
        # Verify and decode refresh token
        user_id = self.token_manager.verify_refresh_token(refresh_token)
        if not user_id:
            logger.warning("Token refresh failed: invalid token")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid refresh token",
            )

        # Get user
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            logger.warning(f"Token refresh failed: user not found: {user_id}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found",
            )

        # Suspended/banned accounts cannot mint new tokens either -- enforced by the
        # same `is_active IS TRUE` filter in UserRepository.get_by_id, so a
        # suspended row is never returned here. This 403 was likewise dead code
        # (#874); see the note in `login` for why the 401 above is the
        # deliberate answer rather than a distinct "suspended" response.

        token_hash = self.token_manager.hash_refresh_token(refresh_token)
        stored_token = await self.token_repo.consume(token_hash)
        if not stored_token:
            logger.warning(f"Token refresh failed: token not stored or already consumed: {user_id}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token not found",
            )
        if str(stored_token.user_id) != str(user_id):
            logger.warning(f"Token refresh failed: user mismatch: {user_id}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token not found",
            )
        expires_at = stored_token.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at < datetime.now(UTC):
            await self.token_repo.commit()
            logger.warning(f"Token refresh failed: token expired: {user_id}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token expired",
            )

        access_token = self.token_manager.create_access_token(
            user.id, user.email, user.auth_version
        )
        (
            new_refresh_token,
            new_token_hash,
            new_expires_at,
        ) = self.token_manager.create_refresh_token_for_user(user)

        await self.token_repo.create(
            user_id=user.id,
            token_hash=new_token_hash,
            expires_at=new_expires_at,
        )
        await self.token_repo.commit()

        logger.info(f"Token refreshed for user: {user.id}")
        return TokenResponse(
            access_token=access_token,
            refresh_token=new_refresh_token,
            expires_in=900,  # 15 minutes
            token_type="bearer",
        )

    async def logout(self, refresh_token: str) -> bool:
        """Logout user by revoking refresh token."""
        try:
            token_hash = self.token_manager.hash_refresh_token(refresh_token)
            success = await self.token_repo.revoke(token_hash)
            await self.token_repo.commit()

            if success:
                logger.info("User logged out")
            return success
        except Exception as e:  # noqa: BLE001
            logger.error(f"Logout error: {e!s}")
            return False

    async def get_current_user(self, user_id: UUID) -> UserResponse:
        """Get current user profile."""
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )
        return UserResponse.from_orm(user)

    async def change_password(
        self,
        user_id: UUID,
        old_password: str,
        new_password: str,
    ) -> bool:
        """Change user password."""
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )

        # Verify old password
        if not self.password_manager.verify_password(old_password, user.password_hash):
            logger.warning(f"Password change failed: invalid password: {user.id}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid password",
            )

        # Hash new password
        new_hash = self.password_manager.hash_password(new_password)

        # Update password and advance the account's auth version: every
        # access token issued before this change carries an older "av"
        # claim and is rejected at the boundary (#79/#99).
        await self.user_repo.update(
            user_id, password_hash=new_hash, auth_version=user.auth_version + 1
        )
        await self.user_repo.commit()

        # Security policy: a password change invalidates all existing
        # sessions — every refresh token for the user is revoked so a
        # stolen token cannot outlive the credential rotation (#221).
        revoked = await self.token_repo.revoke_all_for_user(user_id)
        await self.token_repo.commit()
        logger.info(f"Password changed for user: {user.id}; revoked {revoked} refresh token(s)")
        return True
