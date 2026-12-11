from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, case, desc, or_, select, update
from sqlalchemy.orm import aliased
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.secrets import redact_secrets
from app.models.admin import (
    AdminAuditLog,
    AuditLogAppendOnlyError,
    ContentModeration,
    OutboxEvent,
    SystemAlert,
    SystemConfig,
    UserModeration,
)


class UserModerationRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self, user_id: str, status: str, reason: str | None, moderated_by: str
    ) -> UserModeration:
        moderation = UserModeration(
            user_id=user_id, status=status, reason=reason, moderated_by=moderated_by
        )
        self.db.add(moderation)
        await self.db.flush()
        await self.db.refresh(moderation)
        return moderation

    async def get_by_user_id(self, user_id: str, for_update: bool = False) -> UserModeration | None:
        query = (
            select(UserModeration)
            .where(UserModeration.user_id == user_id)
            .order_by(desc(UserModeration.created_at), UserModeration.id.desc())
        )
        if for_update:
            query = query.with_for_update()
        result = await self.db.execute(query)
        return result.scalars().first()

    async def list_moderated_users(
        self, status: str | None = None, limit: int = 50, offset: int = 0
    ) -> list[UserModeration]:
        query = select(UserModeration).where(UserModeration.is_active.is_(True))
        if status:
            query = query.where(UserModeration.status == status)
        query = (
            query.order_by(desc(UserModeration.created_at), desc(UserModeration.id))
            .limit(limit)
            .offset(offset)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update_status(
        self, user_id: str, status: str, reason: str | None, moderated_by: str
    ) -> UserModeration | None:
        moderation = await self.get_by_user_id(user_id, for_update=True)
        if moderation:
            moderation.status = status
            moderation.reason = reason
            moderation.moderated_by = moderated_by
            moderation.moderated_at = datetime.now(UTC)
            await self.db.flush()
            await self.db.refresh(moderation)
        return moderation


class ContentModerationRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self,
        content_id: str,
        content_type: str,
        status: str,
        reason: str | None,
        flagged_by: str | None = None,
    ) -> ContentModeration:
        moderation = ContentModeration(
            content_id=content_id,
            content_type=content_type,
            status=status,
            reason=reason,
            flagged_by=flagged_by,
        )
        self.db.add(moderation)
        await self.db.flush()
        await self.db.refresh(moderation)
        return moderation

    async def get_by_id(self, moderation_id: int) -> ContentModeration | None:
        return await self.db.get(ContentModeration, moderation_id)

    async def get_by_content_id(
        self, content_id: str, for_update: bool = False
    ) -> ContentModeration | None:
        query = (
            select(ContentModeration)
            .where(ContentModeration.content_id == content_id)
            .order_by(desc(ContentModeration.created_at), ContentModeration.id.desc())
        )
        if for_update:
            query = query.with_for_update()
        result = await self.db.execute(query)
        return result.scalars().first()

    async def get_active_flag(self, content_id: str, flagged_by: str) -> ContentModeration | None:
        """Latest still-open flag of ``content_id`` raised by ``flagged_by``."""
        result = await self.db.execute(
            select(ContentModeration)
            .where(
                and_(
                    ContentModeration.content_id == content_id,
                    ContentModeration.flagged_by == flagged_by,
                    ContentModeration.is_active.is_(True),
                    ContentModeration.status == "flagged",
                )
            )
            .order_by(desc(ContentModeration.created_at), ContentModeration.id.desc())
        )
        return result.scalars().first()

    async def list_by_status(
        self, status: str, limit: int = 50, offset: int = 0
    ) -> list[ContentModeration]:
        query = (
            select(ContentModeration)
            .where(and_(ContentModeration.is_active.is_(True), ContentModeration.status == status))
            .order_by(desc(ContentModeration.flagged_at), desc(ContentModeration.id))
            .limit(limit)
            .offset(offset)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update_status(
        self, content_id: str, status: str, resolved_by: str
    ) -> ContentModeration | None:
        result = await self.db.execute(
            select(ContentModeration)
            .where(
                ContentModeration.content_id == content_id,
                ContentModeration.is_active.is_(True),
                ContentModeration.status == "flagged",
            )
            .order_by(desc(ContentModeration.created_at), ContentModeration.id.desc())
            .with_for_update()
        )
        flags = list(result.scalars().all())
        resolved_at = datetime.now(UTC)
        for moderation in flags:
            moderation.status = status
            moderation.resolved_by = resolved_by
            moderation.resolved_at = resolved_at
        await self.db.flush()
        return flags[0] if flags else None


class SystemAlertRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self, alert_type: str, severity: str, message: str, service: str
    ) -> SystemAlert:
        alert = SystemAlert(
            alert_type=alert_type, severity=severity, message=message, service=service
        )
        self.db.add(alert)
        await self.db.flush()
        await self.db.refresh(alert)
        return alert

    async def get_by_id(self, alert_id: int) -> SystemAlert | None:
        return await self.db.get(SystemAlert, alert_id)

    async def list_unacknowledged(self, limit: int = 50) -> list[SystemAlert]:
        query = (
            select(SystemAlert)
            .where(and_(SystemAlert.is_active.is_(True), SystemAlert.acknowledged.is_(False)))
            .order_by(desc(SystemAlert.created_at), desc(SystemAlert.id))
            .limit(limit)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def list_by_severity(self, severity: str, limit: int = 50) -> list[SystemAlert]:
        query = (
            select(SystemAlert)
            .where(and_(SystemAlert.is_active.is_(True), SystemAlert.severity == severity))
            .order_by(desc(SystemAlert.created_at), desc(SystemAlert.id))
            .limit(limit)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def acknowledge(self, alert_id: int, admin_id: str) -> SystemAlert | None:
        alert = await self.get_by_id(alert_id)
        if alert and not alert.acknowledged:
            alert.acknowledged = True
            alert.acknowledged_by = admin_id
            alert.acknowledged_at = datetime.now(UTC)
            await self.db.flush()
            await self.db.refresh(alert)
        return alert


class SystemConfigRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self, key: str, value: str, config_type: str, description: str | None, updated_by: str
    ) -> SystemConfig:
        config = SystemConfig(
            key=key,
            value=value,
            config_type=config_type,
            description=description,
            updated_by=updated_by,
        )
        self.db.add(config)
        await self.db.flush()
        await self.db.refresh(config)
        return config

    async def get_by_key(self, key: str) -> SystemConfig | None:
        result = await self.db.execute(select(SystemConfig).where(SystemConfig.key == key))
        return result.scalars().first()

    async def list_all(self, limit: int = 100) -> list[SystemConfig]:
        query = (
            select(SystemConfig)
            .where(SystemConfig.is_active.is_(True))
            .order_by(SystemConfig.key)
            .limit(limit)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update(
        self, key: str, value: str, updated_by: str, config_type: str, description: str | None
    ) -> SystemConfig | None:
        config = await self.get_by_key(key)
        if config:
            config.value = value
            config.updated_by = updated_by
            config.config_type = config_type
            config.description = description
            await self.db.flush()
            await self.db.refresh(config)
        return config


class AdminAuditLogRepository:
    """Append-only audit persistence.

    Records can only be created and read. Any update or delete attempt is
    rejected (see also the ORM-level guards on ``AdminAuditLog``); corrections
    must be recorded as new events.
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(
        self,
        admin_id: str,
        action: str,
        resource_type: str,
        resource_id: str,
        changes: str | None,
        ip_address: str,
    ) -> AdminAuditLog:
        log = AdminAuditLog(
            admin_id=admin_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            changes=redact_secrets(changes),
            ip_address=ip_address,
        )
        self.db.add(log)
        await self.db.flush()
        await self.db.refresh(log)
        return log

    async def update(self, *args, **kwargs) -> AdminAuditLog:
        raise AuditLogAppendOnlyError(
            "admin audit logs are append-only: corrections must be recorded as new events"
        )

    async def delete(self, *args, **kwargs) -> None:
        raise AuditLogAppendOnlyError("admin audit logs are append-only: deletion is not permitted")

    async def list_recent(self, limit: int = 50, offset: int = 0) -> list[AdminAuditLog]:
        query = (
            select(AdminAuditLog)
            .order_by(desc(AdminAuditLog.created_at), desc(AdminAuditLog.id))
            .limit(limit)
            .offset(offset)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def list_by_admin(self, admin_id: str, limit: int = 50) -> list[AdminAuditLog]:
        query = (
            select(AdminAuditLog)
            .where(AdminAuditLog.admin_id == admin_id)
            .order_by(desc(AdminAuditLog.created_at), desc(AdminAuditLog.id))
            .limit(limit)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def list_by_resource(
        self, resource_type: str, resource_id: str, limit: int = 50
    ) -> list[AdminAuditLog]:
        query = (
            select(AdminAuditLog)
            .where(
                and_(
                    AdminAuditLog.resource_type == resource_type,
                    AdminAuditLog.resource_id == resource_id,
                )
            )
            .order_by(desc(AdminAuditLog.created_at), desc(AdminAuditLog.id))
            .limit(limit)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())


class OutboxRepository:
    """Events that must survive the gap between a DB commit and the broker."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def enqueue(
        self, topic: str, event_key: str | None, event_id: str, payload: dict
    ) -> OutboxEvent:
        event = OutboxEvent(
            topic=topic,
            event_key=event_key,
            event_id=event_id,
            payload=payload,
            status="pending",
        )
        self.db.add(event)
        await self.db.flush()
        return event

    async def claim_pending(
        self, claimed_by: str, limit: int, claim_ttl: timedelta
    ) -> list[OutboxEvent]:
        """Claim up to ``limit`` publishable rows for ``claimed_by`` (#1145 pattern).

        One ``UPDATE ... WHERE id IN (SELECT ... FOR UPDATE SKIP LOCKED)
        RETURNING`` stamps ``claimed_by``/``claimed_at`` on rows that are
        unclaimed or whose claim is older than ``claim_ttl``. The caller must
        commit right away: the claim, not a held row lock, keeps other drains
        off the rows while they publish with no transaction open.

        A Kafka key determines a partition, so only the oldest pending event
        for each (topic, key) is released; a newer event never overtakes an
        older one that is claimed elsewhere or awaiting retry. ``failed`` rows
        are not pending, so they do not block their key.
        """
        earlier = aliased(OutboxEvent)
        same_partition = and_(
            earlier.topic == OutboxEvent.topic,
            or_(
                earlier.event_key == OutboxEvent.event_key,
                and_(earlier.event_key.is_(None), OutboxEvent.event_key.is_(None)),
            ),
        )
        precedes = or_(
            earlier.created_at < OutboxEvent.created_at,
            and_(
                earlier.created_at == OutboxEvent.created_at,
                earlier.id < OutboxEvent.id,
            ),
        )
        has_earlier_pending = (
            select(earlier.id).where(earlier.status == "pending", same_partition, precedes).exists()
        )
        now = datetime.now(UTC)
        claimable = (
            select(OutboxEvent.id)
            .where(
                OutboxEvent.status == "pending",
                or_(OutboxEvent.claimed_at.is_(None), OutboxEvent.claimed_at < now - claim_ttl),
                ~has_earlier_pending,
            )
            .order_by(OutboxEvent.created_at, OutboxEvent.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        result = await self.db.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id.in_(claimable))
            .values(claimed_by=claimed_by, claimed_at=now)
            .returning(OutboxEvent),
            execution_options={"synchronize_session": False, "populate_existing": True},
        )
        # RETURNING carries no order; restore the FIFO the subquery picked by.
        return sorted(result.scalars().all(), key=lambda row: (row.created_at, row.id))

    async def mark_dispatched(self, event_id: int, claimed_by: str) -> bool:
        """Retire a row this drain still holds the claim on."""
        result = await self.db.execute(
            update(OutboxEvent)
            .where(
                OutboxEvent.id == event_id,
                OutboxEvent.claimed_by == claimed_by,
                OutboxEvent.status == "pending",
            )
            .values(status="dispatched", dispatched_at=datetime.now(UTC))
            .returning(OutboxEvent.id)
        )
        return result.scalar_one_or_none() is not None

    async def release_claim(
        self, event_id: int, claimed_by: str, *, error: str | None, max_attempts: int
    ) -> bool:
        """Hand a row this drain failed to publish back, counting the failure.

        The row is claimable again at once. At ``max_attempts`` failures it
        becomes ``failed`` instead. Returns True when it just became failed.
        """
        result = await self.db.execute(
            update(OutboxEvent)
            .where(
                OutboxEvent.id == event_id,
                OutboxEvent.claimed_by == claimed_by,
                OutboxEvent.status == "pending",
            )
            .values(
                attempts=OutboxEvent.attempts + 1,
                last_error=(error or "")[:500] or None,
                claimed_by=None,
                claimed_at=None,
                status=case((OutboxEvent.attempts + 1 >= max_attempts, "failed"), else_="pending"),
            )
            .returning(OutboxEvent.status)
        )
        return result.scalar_one_or_none() == "failed"

    async def release_unattempted(self, event_id: int, claimed_by: str) -> None:
        """Drop a claim without counting a failure (the drain ran out of time)."""
        await self.db.execute(
            update(OutboxEvent)
            .where(
                OutboxEvent.id == event_id,
                OutboxEvent.claimed_by == claimed_by,
                OutboxEvent.status == "pending",
            )
            .values(claimed_by=None, claimed_at=None)
        )
