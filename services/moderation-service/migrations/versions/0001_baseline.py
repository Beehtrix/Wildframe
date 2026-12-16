"""baseline: schema as created by the models before migrations were adopted

On an empty database `alembic upgrade head` builds exactly what
`Base.metadata.create_all` built. Databases created by create_all /
scripts/init_schemas.py already have this schema: `alembic stamp 0001`
(see docs/OPERATIONS.md).

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 04:32:13.639168
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('content_flags',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('flag_reason', sa.Enum('SPAM', 'INAPPROPRIATE', 'COPYRIGHT', 'OTHER', name='flagreason'), nullable=False),
    sa.Column('reported_by', sa.UUID(), nullable=False),
    sa.Column('content_creator_id', sa.UUID(), nullable=True, comment='Authoritative creator UUID owning content_id (resolved upstream by content-service).'),
    sa.Column('status', sa.Enum('PENDING', 'REVIEWING', 'RESOLVED', 'ESCALATED', name='flagstatus'), nullable=False),
    sa.Column('reviewed_by', sa.UUID(), nullable=True),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('resolution_notes', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('content_id', 'reported_by', name='uq_content_flag_content_reporter')
    )
    op.create_index('idx_content_flag_status_created', 'content_flags', ['status', 'created_at'], unique=False)
    op.create_index(op.f('ix_content_flags_content_creator_id'), 'content_flags', ['content_creator_id'], unique=False)
    op.create_index(op.f('ix_content_flags_content_id'), 'content_flags', ['content_id'], unique=False)
    op.create_index(op.f('ix_content_flags_reported_by'), 'content_flags', ['reported_by'], unique=False)
    op.create_index(op.f('ix_content_flags_status'), 'content_flags', ['status'], unique=False)
    op.create_table('outbox_events',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('topic', sa.Text(), nullable=False),
    sa.Column('event_key', sa.Text(), nullable=True),
    sa.Column('payload', sa.JSON(), nullable=False),
    sa.Column('status', sa.Enum('PENDING', 'DISPATCHED', name='outboxeventstatus'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('dispatched_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('claimed_by', sa.Text(), nullable=True),
    sa.Column('claimed_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_outbox_status_created', 'outbox_events', ['status', 'created_at'], unique=False)
    op.create_index(op.f('ix_outbox_events_status'), 'outbox_events', ['status'], unique=False)
    op.create_table('creator_strikes',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('strike_reason', sa.Enum('CONTENT_VIOLATION', 'COPYRIGHT', 'REPEATED_FLAGS', name='strikereason'), nullable=False),
    sa.Column('related_flag_id', sa.UUID(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['related_flag_id'], ['content_flags.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_strike_creator_active', 'creator_strikes', ['creator_id', 'is_active'], unique=False)
    op.create_index(op.f('ix_creator_strikes_creator_id'), 'creator_strikes', ['creator_id'], unique=False)
    op.create_index(op.f('ix_creator_strikes_is_active'), 'creator_strikes', ['is_active'], unique=False)
    op.create_table('moderation_decisions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('flag_id', sa.UUID(), nullable=False),
    sa.Column('moderator_id', sa.UUID(), nullable=False),
    sa.Column('decision', sa.Enum('APPROVE', 'REJECT', 'ESCALATE', name='decisiontype'), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['flag_id'], ['content_flags.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_decision_flag_created', 'moderation_decisions', ['flag_id', 'created_at'], unique=False)
    op.create_index(op.f('ix_moderation_decisions_flag_id'), 'moderation_decisions', ['flag_id'], unique=False)
    op.create_index(op.f('ix_moderation_decisions_moderator_id'), 'moderation_decisions', ['moderator_id'], unique=False)
    op.create_index('uq_moderation_decision_escalation', 'moderation_decisions', ['flag_id'], unique=True, postgresql_where=sa.text("decision = 'ESCALATE'"))
    op.create_index('uq_moderation_decision_terminal', 'moderation_decisions', ['flag_id'], unique=True, postgresql_where=sa.text("decision <> 'ESCALATE'"))
    op.create_table('dmca_takedowns',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('reporter_email', sa.String(length=255), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('counter_notice', sa.Text(), nullable=True),
    sa.Column('repeat_infringer_count', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_dmca_content', 'dmca_takedowns', ['content_id'], unique=False)
    op.create_index('idx_dmca_status', 'dmca_takedowns', ['status'], unique=False)
    op.create_index(op.f('ix_dmca_takedowns_content_id'), 'dmca_takedowns', ['content_id'], unique=False)
    op.create_table('review_moderation',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('review_id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('auto_flagged', sa.Boolean(), nullable=False),
    sa.Column('moderator_id', sa.UUID(), nullable=True),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_review_mod_status', 'review_moderation', ['status'], unique=False)
    op.create_index(op.f('ix_review_moderation_content_id'), 'review_moderation', ['content_id'], unique=False)
    op.create_index(op.f('ix_review_moderation_review_id'), 'review_moderation', ['review_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_review_moderation_review_id'), table_name='review_moderation')
    op.drop_index(op.f('ix_review_moderation_content_id'), table_name='review_moderation')
    op.drop_index('idx_review_mod_status', table_name='review_moderation')
    op.drop_table('review_moderation')
    op.drop_index(op.f('ix_dmca_takedowns_content_id'), table_name='dmca_takedowns')
    op.drop_index('idx_dmca_status', table_name='dmca_takedowns')
    op.drop_index('idx_dmca_content', table_name='dmca_takedowns')
    op.drop_table('dmca_takedowns')
    op.drop_index('uq_moderation_decision_terminal', table_name='moderation_decisions', postgresql_where=sa.text("decision <> 'ESCALATE'"))
    op.drop_index('uq_moderation_decision_escalation', table_name='moderation_decisions', postgresql_where=sa.text("decision = 'ESCALATE'"))
    op.drop_index(op.f('ix_moderation_decisions_moderator_id'), table_name='moderation_decisions')
    op.drop_index(op.f('ix_moderation_decisions_flag_id'), table_name='moderation_decisions')
    op.drop_index('idx_decision_flag_created', table_name='moderation_decisions')
    op.drop_table('moderation_decisions')
    op.drop_index(op.f('ix_creator_strikes_is_active'), table_name='creator_strikes')
    op.drop_index(op.f('ix_creator_strikes_creator_id'), table_name='creator_strikes')
    op.drop_index('idx_strike_creator_active', table_name='creator_strikes')
    op.drop_table('creator_strikes')
    op.drop_index(op.f('ix_outbox_events_status'), table_name='outbox_events')
    op.drop_index('idx_outbox_status_created', table_name='outbox_events')
    op.drop_table('outbox_events')
    op.drop_index(op.f('ix_content_flags_status'), table_name='content_flags')
    op.drop_index(op.f('ix_content_flags_reported_by'), table_name='content_flags')
    op.drop_index(op.f('ix_content_flags_content_id'), table_name='content_flags')
    op.drop_index(op.f('ix_content_flags_content_creator_id'), table_name='content_flags')
    op.drop_index('idx_content_flag_status_created', table_name='content_flags')
    op.drop_table('content_flags')
    # drop_table leaves PostgreSQL enum types behind; drop them so that
    # `downgrade base` followed by `upgrade head` works on the same database.
    op.execute("DROP TYPE IF EXISTS decisiontype")
    op.execute("DROP TYPE IF EXISTS flagreason")
    op.execute("DROP TYPE IF EXISTS flagstatus")
    op.execute("DROP TYPE IF EXISTS outboxeventstatus")
    op.execute("DROP TYPE IF EXISTS strikereason")
