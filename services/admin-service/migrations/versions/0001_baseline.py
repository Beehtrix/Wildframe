"""baseline: schema as created by the models before migrations were adopted

On an empty database `alembic upgrade head` builds exactly what
`Base.metadata.create_all` built. Databases created by create_all /
scripts/init_schemas.py already have this schema: `alembic stamp 0001`
(see docs/OPERATIONS.md).

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 04:32:03.635915
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('admin_audit_logs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('admin_id', sa.String(length=255), nullable=False),
    sa.Column('action', sa.String(length=255), nullable=False),
    sa.Column('resource_type', sa.String(length=50), nullable=False),
    sa.Column('resource_id', sa.String(length=255), nullable=False),
    sa.Column('changes', sa.Text(), nullable=True),
    sa.Column('ip_address', sa.String(length=45), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_action', 'admin_audit_logs', ['action'], unique=False)
    op.create_index('idx_admin_id', 'admin_audit_logs', ['admin_id'], unique=False)
    op.create_index('idx_created_at', 'admin_audit_logs', ['created_at'], unique=False)
    op.create_index(op.f('ix_admin_audit_logs_admin_id'), 'admin_audit_logs', ['admin_id'], unique=False)
    op.create_index(op.f('ix_admin_audit_logs_id'), 'admin_audit_logs', ['id'], unique=False)
    op.create_table('content_moderations',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('content_id', sa.String(length=255), nullable=False),
    sa.Column('content_type', sa.String(length=50), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('flagged_by', sa.String(length=255), nullable=True),
    sa.Column('resolved_by', sa.String(length=255), nullable=True),
    sa.Column('flagged_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_content_id', 'content_moderations', ['content_id'], unique=False)
    op.create_index('idx_content_status', 'content_moderations', ['status'], unique=False)
    op.create_index('idx_flagged_at', 'content_moderations', ['flagged_at'], unique=False)
    op.create_index(op.f('ix_content_moderations_content_id'), 'content_moderations', ['content_id'], unique=False)
    op.create_index(op.f('ix_content_moderations_id'), 'content_moderations', ['id'], unique=False)
    op.create_index(op.f('ix_content_moderations_status'), 'content_moderations', ['status'], unique=False)
    op.create_table('system_alerts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('alert_type', sa.String(length=50), nullable=False),
    sa.Column('severity', sa.String(length=50), nullable=False),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('service', sa.String(length=255), nullable=False),
    sa.Column('acknowledged', sa.Boolean(), nullable=False),
    sa.Column('acknowledged_by', sa.String(length=255), nullable=True),
    sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_acknowledged', 'system_alerts', ['acknowledged'], unique=False)
    op.create_index('idx_alert_type', 'system_alerts', ['alert_type'], unique=False)
    op.create_index('idx_severity', 'system_alerts', ['severity'], unique=False)
    op.create_index(op.f('ix_system_alerts_acknowledged'), 'system_alerts', ['acknowledged'], unique=False)
    op.create_index(op.f('ix_system_alerts_alert_type'), 'system_alerts', ['alert_type'], unique=False)
    op.create_index(op.f('ix_system_alerts_id'), 'system_alerts', ['id'], unique=False)
    op.create_table('system_configs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('key', sa.String(length=255), nullable=False),
    sa.Column('value', sa.Text(), nullable=False),
    sa.Column('config_type', sa.String(length=50), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('updated_by', sa.String(length=255), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_key', 'system_configs', ['key'], unique=False)
    op.create_index(op.f('ix_system_configs_id'), 'system_configs', ['id'], unique=False)
    op.create_index(op.f('ix_system_configs_key'), 'system_configs', ['key'], unique=True)
    op.create_table('user_moderations',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.String(length=255), nullable=False),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('moderated_by', sa.String(length=255), nullable=False),
    sa.Column('moderated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_moderated_at', 'user_moderations', ['moderated_at'], unique=False)
    op.create_index('idx_status', 'user_moderations', ['status'], unique=False)
    op.create_index('idx_user_id', 'user_moderations', ['user_id'], unique=False)
    op.create_index(op.f('ix_user_moderations_id'), 'user_moderations', ['id'], unique=False)
    op.create_index(op.f('ix_user_moderations_status'), 'user_moderations', ['status'], unique=False)
    op.create_index(op.f('ix_user_moderations_user_id'), 'user_moderations', ['user_id'], unique=False)
    op.create_table('legal_documents',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('version', sa.String(length=20), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('acceptance_required', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('eu_compliance',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('avms_enabled', sa.Boolean(), nullable=False),
    sa.Column('dsa_enabled', sa.Boolean(), nullable=False),
    sa.Column('dma_enabled', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('india_compliance',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('ott_registered', sa.Boolean(), nullable=False),
    sa.Column('grievance_officer', sa.String(length=255), nullable=False),
    sa.Column('tier', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('processors',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('dpa_url', sa.String(length=500), nullable=True),
    sa.Column('vendor_change_status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('transfer_records',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('source_region', sa.String(length=10), nullable=False),
    sa.Column('target_region', sa.String(length=10), nullable=False),
    sa.Column('mechanism', sa.String(length=20), nullable=False),
    sa.Column('adequacy', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )


def downgrade() -> None:
    op.drop_table('transfer_records')
    op.drop_table('processors')
    op.drop_table('india_compliance')
    op.drop_table('eu_compliance')
    op.drop_table('legal_documents')
    op.drop_index(op.f('ix_user_moderations_user_id'), table_name='user_moderations')
    op.drop_index(op.f('ix_user_moderations_status'), table_name='user_moderations')
    op.drop_index(op.f('ix_user_moderations_id'), table_name='user_moderations')
    op.drop_index('idx_user_id', table_name='user_moderations')
    op.drop_index('idx_status', table_name='user_moderations')
    op.drop_index('idx_moderated_at', table_name='user_moderations')
    op.drop_table('user_moderations')
    op.drop_index(op.f('ix_system_configs_key'), table_name='system_configs')
    op.drop_index(op.f('ix_system_configs_id'), table_name='system_configs')
    op.drop_index('idx_key', table_name='system_configs')
    op.drop_table('system_configs')
    op.drop_index(op.f('ix_system_alerts_id'), table_name='system_alerts')
    op.drop_index(op.f('ix_system_alerts_alert_type'), table_name='system_alerts')
    op.drop_index(op.f('ix_system_alerts_acknowledged'), table_name='system_alerts')
    op.drop_index('idx_severity', table_name='system_alerts')
    op.drop_index('idx_alert_type', table_name='system_alerts')
    op.drop_index('idx_acknowledged', table_name='system_alerts')
    op.drop_table('system_alerts')
    op.drop_index(op.f('ix_content_moderations_status'), table_name='content_moderations')
    op.drop_index(op.f('ix_content_moderations_id'), table_name='content_moderations')
    op.drop_index(op.f('ix_content_moderations_content_id'), table_name='content_moderations')
    op.drop_index('idx_flagged_at', table_name='content_moderations')
    op.drop_index('idx_content_status', table_name='content_moderations')
    op.drop_index('idx_content_id', table_name='content_moderations')
    op.drop_table('content_moderations')
    op.drop_index(op.f('ix_admin_audit_logs_id'), table_name='admin_audit_logs')
    op.drop_index(op.f('ix_admin_audit_logs_admin_id'), table_name='admin_audit_logs')
    op.drop_index('idx_created_at', table_name='admin_audit_logs')
    op.drop_index('idx_admin_id', table_name='admin_audit_logs')
    op.drop_index('idx_action', table_name='admin_audit_logs')
    op.drop_table('admin_audit_logs')
