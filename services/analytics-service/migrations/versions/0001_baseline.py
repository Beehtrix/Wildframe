"""baseline: schema as created by the models before migrations were adopted

On an empty database `alembic upgrade head` builds exactly what
`Base.metadata.create_all` built. Databases created by create_all /
scripts/init_schemas.py already have this schema: `alembic stamp 0001`
(see docs/OPERATIONS.md).

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 04:32:05.008982
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('content_performance_metrics',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('views_7d', sa.Integer(), nullable=False),
    sa.Column('views_30d', sa.Integer(), nullable=False),
    sa.Column('avg_completion_pct', sa.Float(), nullable=False),
    sa.Column('revenue_7d', sa.Float(), nullable=False),
    sa.Column('revenue_30d', sa.Float(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_content_perf_views_30d', 'content_performance_metrics', ['views_30d'], unique=False)
    op.create_index('idx_content_perf_views_7d', 'content_performance_metrics', ['views_7d'], unique=False)
    op.create_index(op.f('ix_content_performance_metrics_content_id'), 'content_performance_metrics', ['content_id'], unique=True)
    op.create_table('content_view_events',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('viewer_id', sa.UUID(), nullable=False),
    sa.Column('watch_duration_seconds', sa.Integer(), nullable=False),
    sa.Column('content_duration_seconds', sa.Integer(), nullable=False),
    sa.Column('completion_pct', sa.Float(), nullable=False),
    sa.Column('playback_quality', sa.String(length=20), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('completed_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('client_event_key', sa.String(length=64), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('client_event_key')
    )
    op.create_index('idx_view_events_content', 'content_view_events', ['content_id', 'created_at'], unique=False)
    op.create_index('idx_view_events_viewer', 'content_view_events', ['viewer_id', 'created_at'], unique=False)
    op.create_index(op.f('ix_content_view_events_content_id'), 'content_view_events', ['content_id'], unique=False)
    op.create_index(op.f('ix_content_view_events_viewer_id'), 'content_view_events', ['viewer_id'], unique=False)
    op.create_table('creator_analytics_snapshots',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('total_views', sa.Integer(), nullable=False),
    sa.Column('total_watch_hours', sa.Float(), nullable=False),
    sa.Column('avg_completion_rate', sa.Float(), nullable=False),
    sa.Column('unique_viewers', sa.Integer(), nullable=False),
    sa.Column('revenue_earned', sa.Float(), nullable=False),
    sa.Column('period_start', sa.DateTime(), nullable=False),
    sa.Column('period_end', sa.DateTime(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_creator_analytics_creator', 'creator_analytics_snapshots', ['creator_id', 'period_end'], unique=False)
    op.create_index(op.f('ix_creator_analytics_snapshots_creator_id'), 'creator_analytics_snapshots', ['creator_id'], unique=False)
    op.create_table('events',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('event_type', sa.String(length=100), nullable=False),
    sa.Column('event_data', sa.JSON(), nullable=True),
    sa.Column('content_id', sa.UUID(), nullable=True),
    sa.Column('timestamp', sa.DateTime(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('client_event_key', sa.String(length=64), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('client_event_key')
    )
    op.create_index('idx_events_user_type', 'events', ['user_id', 'event_type'], unique=False)
    op.create_index(op.f('ix_events_timestamp'), 'events', ['timestamp'], unique=False)
    op.create_index(op.f('ix_events_user_id'), 'events', ['user_id'], unique=False)
    op.create_table('analytics_dsar_exports',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('dsar_id', sa.UUID(), nullable=False),
    sa.Column('export_format', sa.String(length=10), nullable=False),
    sa.Column('retention_days', sa.Integer(), nullable=False),
    sa.Column('sla_compliant', sa.Boolean(), nullable=False),
    sa.Column('data', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_analytics_dsar_user', 'analytics_dsar_exports', ['user_id'], unique=False)
    op.create_index(op.f('ix_analytics_dsar_exports_dsar_id'), 'analytics_dsar_exports', ['dsar_id'], unique=False)
    op.create_index(op.f('ix_analytics_dsar_exports_user_id'), 'analytics_dsar_exports', ['user_id'], unique=False)
    op.create_table('tracking_consents',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('cookie_consent', sa.String(length=20), nullable=False),
    sa.Column('sdk_governed', sa.Boolean(), nullable=False),
    sa.Column('consent_mode', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_tracking_consents_user_id'), 'tracking_consents', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_tracking_consents_user_id'), table_name='tracking_consents')
    op.drop_table('tracking_consents')
    op.drop_index(op.f('ix_analytics_dsar_exports_user_id'), table_name='analytics_dsar_exports')
    op.drop_index(op.f('ix_analytics_dsar_exports_dsar_id'), table_name='analytics_dsar_exports')
    op.drop_index('idx_analytics_dsar_user', table_name='analytics_dsar_exports')
    op.drop_table('analytics_dsar_exports')
    op.drop_index(op.f('ix_events_user_id'), table_name='events')
    op.drop_index(op.f('ix_events_timestamp'), table_name='events')
    op.drop_index('idx_events_user_type', table_name='events')
    op.drop_table('events')
    op.drop_index(op.f('ix_creator_analytics_snapshots_creator_id'), table_name='creator_analytics_snapshots')
    op.drop_index('idx_creator_analytics_creator', table_name='creator_analytics_snapshots')
    op.drop_table('creator_analytics_snapshots')
    op.drop_index(op.f('ix_content_view_events_viewer_id'), table_name='content_view_events')
    op.drop_index(op.f('ix_content_view_events_content_id'), table_name='content_view_events')
    op.drop_index('idx_view_events_viewer', table_name='content_view_events')
    op.drop_index('idx_view_events_content', table_name='content_view_events')
    op.drop_table('content_view_events')
    op.drop_index(op.f('ix_content_performance_metrics_content_id'), table_name='content_performance_metrics')
    op.drop_index('idx_content_perf_views_7d', table_name='content_performance_metrics')
    op.drop_index('idx_content_perf_views_30d', table_name='content_performance_metrics')
    op.drop_table('content_performance_metrics')
