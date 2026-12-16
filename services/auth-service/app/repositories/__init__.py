"""Repository layer for Auth Service."""

import logging
from datetime import UTC
from uuid import UUID

from app.models import (
    ConsentRecord,  # noqa: F401
    LoginAudit,
    PrivacyNotice,  # noqa: F401
    RefreshToken,
    TokenBlacklist,
    User,
)
from app.security import normalize_email
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


class BaseRepository:
    """Base repository with common CRUD operations."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def commit(self) -> None:
        """Commit transaction."""
        await self.session.commit()

    async def rollback(self) -> None:
        """Rollback transaction."""
        await self.session.rollback()

    async def flush(self) -> None:
        """Flush pending changes."""
        await self.session.flush()


class UserRepository(BaseRepository):
    """Repository for User model operations."""

    async def create(self, email: str, password_hash: str, **kwargs) -> User:
        """Create new user."""
        try:
            user = User(email=normalize_email(email), password_hash=password_hash, **kwargs)
            self.session.add(user)
            await self.flush()
            logger.info(f"Created user: {email}", extra={"user_id": str(user.id)})
            return user
        except Exception as e:
            await self.rollback()
            logger.error(f"Error creating user: {e!s}")
            raise

    async def get_by_email(self, email: str) -> User | None:
        """Get user by email (NFC-normalized + casefolded, #161).

        #874: filtering ``is_active`` here -- rather than returning the row and
        letting the service decide -- is deliberate and load-bearing. It is what
        makes a suspended account indistinguishable from one that does not
        exist, because both produce the same generic 401. Removing the filter
        "to surface a 403" would create an account-enumeration oracle on the
        login endpoint. See the note in ``AuthService.login``.
        """
        stmt = select(User).where(User.email == normalize_email(email), User.is_active.is_(True))
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: UUID) -> User | None:
        """Get user by ID.

        #874: same reasoning as ``get_by_email`` -- inactive accounts are not
        resolvable, so they cannot mint new tokens via refresh.
        """
        stmt = select(User).where(User.id == user_id, User.is_active.is_(True))
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def update(self, user_id: UUID, **kwargs) -> User | None:
        """Update user."""
        try:
            user = await self.get_by_id(user_id)
            if not user:
                return None

            for key, value in kwargs.items():
                if hasattr(user, key):
                    setattr(user, key, value)

            await self.flush()
            logger.info(f"Updated user: {user_id}")
            return user
        except Exception as e:
            await self.rollback()
            logger.error(f"Error updating user: {e!s}")
            raise

    async def increment_login_attempts(self, user_id: UUID) -> User:
        """Atomically increment failed login attempts (#1122).

        The increment is computed SQL-side (``login_attempts + 1``) in a single
        ``UPDATE ... RETURNING``, so concurrent failed logins cannot lose
        increments and weaken lockout. The returned row is the session's
        identity-mapped ``User``, refreshed with the post-increment count.

        Raises: ValueError: if the user no longer exists (caller already
            validated the id; absence indicates a race deletion).
        """
        stmt = (
            update(User)
            .where(User.id == user_id, User.is_active.is_(True))
            .values(login_attempts=User.login_attempts + 1)
            .returning(User)
            # The default "evaluate" sync would recompute ``+ 1`` in Python on a
            # possibly stale identity-mapped instance; overwrite it with the
            # authoritative RETURNING row instead.
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        result = await self.session.execute(stmt)
        user = result.scalar_one_or_none()
        if user is None:
            raise ValueError(f"user {user_id} not found")
        return user

    async def reset_login_attempts(self, user_id: UUID) -> User:
        """Atomically reset login attempts after successful login (#1122).

        An unconditional ``UPDATE ... RETURNING`` rather than an ORM assignment:
        if this session's copy already reads 0 while a concurrent failed login
        has committed a higher count, the ORM dirty-check emits no UPDATE and the
        reset is silently lost. ``populate_existing`` refreshes the
        identity-mapped ``User`` with the authoritative row.

        Raises: ValueError: if the user no longer exists (race deletion).
        """
        stmt = (
            update(User)
            .where(User.id == user_id, User.is_active.is_(True))
            .values(login_attempts=0, locked_until=None)
            .returning(User)
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        result = await self.session.execute(stmt)
        user = result.scalar_one_or_none()
        if user is None:
            raise ValueError(f"user {user_id} not found")
        return user


class RefreshTokenRepository(BaseRepository):
    """Repository for RefreshToken model operations."""

    async def create(self, user_id: UUID, token_hash: str, expires_at) -> RefreshToken:
        """Create refresh token."""
        try:
            token = RefreshToken(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
            self.session.add(token)
            await self.flush()
            logger.info(f"Created refresh token for user: {user_id}")
            return token
        except Exception as e:
            await self.rollback()
            logger.error(f"Error creating refresh token: {e!s}")
            raise

    async def get_by_token_hash(self, token_hash: str) -> RefreshToken | None:
        """Get refresh token by hash."""
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_user_id(self, user_id: UUID) -> RefreshToken | None:
        """Get latest refresh token for user."""
        stmt = (
            select(RefreshToken)
            .where(RefreshToken.user_id == user_id)
            .order_by(RefreshToken.created_at.desc(), RefreshToken.id.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def consume(self, token_hash: str) -> RefreshToken | None:
        """Atomically consume a refresh token via DELETE ... RETURNING."""
        try:
            stmt = (
                delete(RefreshToken)
                .where(RefreshToken.token_hash == token_hash)
                .returning(RefreshToken)
            )
            result = await self.session.execute(stmt)
            token = result.scalar_one_or_none()
            if token is not None:
                await self.flush()
                logger.info("Consumed refresh token")
            return token
        except Exception as e:
            await self.rollback()
            logger.error(f"Error consuming token: {e!s}")
            raise

    async def revoke(self, token_hash: str) -> bool:
        """Revoke refresh token."""
        try:
            token = await self.consume(token_hash)
            return token is not None
        except Exception as e:
            await self.rollback()
            logger.error(f"Error revoking token: {e!s}")
            raise

    async def delete_expired(self) -> int:
        """Delete expired refresh tokens."""
        from datetime import datetime

        try:
            stmt = select(RefreshToken).where(RefreshToken.expires_at < datetime.now(UTC))
            result = await self.session.execute(stmt)
            tokens = result.scalars().all()

            for token in tokens:
                await self.session.delete(token)

            await self.flush()
            logger.info(f"Deleted {len(tokens)} expired tokens")
            return len(tokens)
        except Exception as e:
            await self.rollback()
            logger.error(f"Error deleting expired tokens: {e!s}")
            raise

    async def revoke_all_for_user(self, user_id: UUID) -> int:
        """Revoke (delete) all refresh tokens for a user."""
        try:
            stmt = select(RefreshToken).where(RefreshToken.user_id == user_id)
            result = await self.session.execute(stmt)
            tokens = result.scalars().all()

            for token in tokens:
                await self.session.delete(token)

            await self.flush()
            logger.info(f"Revoked {len(tokens)} tokens for user: {user_id}")
            return len(tokens)
        except Exception as e:
            await self.rollback()
            logger.error(f"Error revoking tokens for user {user_id}: {e!s}")
            raise


class LoginAuditRepository(BaseRepository):
    """Repository for LoginAudit model operations."""

    async def create(self, user_id: UUID, status: str, ip_address: str) -> LoginAudit:
        """Create login audit record."""
        try:
            audit = LoginAudit(user_id=user_id, status=status, ip_address=ip_address)
            self.session.add(audit)
            await self.flush()
            return audit
        except Exception as e:
            await self.rollback()
            logger.error(f"Error creating audit: {e!s}")
            raise

    async def get_recent_failed_attempts(self, user_id: UUID, minutes: int = 5) -> int:
        """Get count of failed login attempts in last N minutes."""
        from datetime import datetime, timedelta

        cutoff = datetime.now(UTC) - timedelta(minutes=minutes)

        stmt = select(LoginAudit).where(
            (LoginAudit.user_id == user_id)
            & (LoginAudit.status == "failed")
            & (LoginAudit.created_at > cutoff)
        )
        result = await self.session.execute(stmt)
        audits = result.scalars().all()
        return len(audits)


class TokenBlacklistRepository(BaseRepository):
    """Repository for TokenBlacklist model operations."""

    async def create(self, token_hash: str, user_id: UUID, expires_at) -> TokenBlacklist:
        """Add token to blacklist."""
        try:
            entry = TokenBlacklist(token_hash=token_hash, user_id=user_id, expires_at=expires_at)
            self.session.add(entry)
            await self.flush()
            logger.info(f"Blacklisted token for user: {user_id}")
            return entry
        except Exception as e:
            await self.rollback()
            logger.error(f"Error blacklisting token: {e!s}")
            raise

    async def create_if_absent(self, token_hash: str, user_id: UUID, expires_at) -> bool:
        """Blacklist a token with INSERT .. ON CONFLICT DO NOTHING.

        Safe under concurrent logouts of the same token (no check-then-insert
        race). Returns True when this call inserted the row.
        """
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        dialect = self.session.get_bind().dialect.name
        insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert
        stmt = (
            insert_fn(TokenBlacklist)
            .values(
                token_hash=token_hash,
                user_id=user_id,
                expires_at=expires_at,
            )
            .on_conflict_do_nothing(index_elements=["token_hash"])
        )
        result = await self.session.execute(stmt)
        return bool(result.rowcount)

    async def is_blacklisted(self, token_hash: str) -> bool:
        """Check if token is blacklisted."""
        stmt = select(TokenBlacklist).where(TokenBlacklist.token_hash == token_hash)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def delete_expired(self) -> int:
        """Delete expired blacklist entries."""
        from datetime import datetime

        try:
            stmt = select(TokenBlacklist).where(TokenBlacklist.expires_at < datetime.now(UTC))
            result = await self.session.execute(stmt)
            entries = result.scalars().all()

            for entry in entries:
                await self.session.delete(entry)

            await self.flush()
            logger.info(f"Deleted {len(entries)} expired blacklist entries")
            return len(entries)
        except Exception as e:
            await self.rollback()
            logger.error(f"Error deleting expired blacklist entries: {e!s}")
            raise


from app.repositories.privacy_repository import ConsentRecordRepository, PrivacyNoticeRepository

__all__ = [
    "BaseRepository",
    "ConsentRecordRepository",
    "LoginAuditRepository",
    "PrivacyNoticeRepository",
    "RefreshTokenRepository",
    "TokenBlacklistRepository",
    "UserRepository",
]
