"""baseline: schema as created by the models before migrations were adopted

On an empty database `alembic upgrade head` builds exactly what
`Base.metadata.create_all` built. Databases created by create_all /
scripts/init_schemas.py already have this schema: `alembic stamp 0001`
(see docs/OPERATIONS.md).

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 04:32:01.612996
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('child_accounts',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('child_user_id', sa.UUID(), nullable=False),
    sa.Column('parent_user_id', sa.UUID(), nullable=False),
    sa.Column('relationship', sa.String(length=20), nullable=False),
    sa.Column('parental_consent_verified', sa.Boolean(), nullable=False),
    sa.Column('verification_method', sa.String(length=50), nullable=False),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_child_parent', 'child_accounts', ['parent_user_id', 'child_user_id'], unique=False)
    op.create_index(op.f('ix_child_accounts_child_user_id'), 'child_accounts', ['child_user_id'], unique=True)
    op.create_index(op.f('ix_child_accounts_parent_user_id'), 'child_accounts', ['parent_user_id'], unique=False)
    op.create_table('dsar_requests',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('request_type', sa.String(length=50), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('data_categories', sa.Text(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('verification_token', sa.String(length=255), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('sla_deadline', sa.DateTime(timezone=True), nullable=False),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('result_location', sa.Text(), nullable=True),
    sa.Column('rejection_reason', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_dsar_sla', 'dsar_requests', ['sla_deadline'], unique=False)
    op.create_index('idx_dsar_user_status', 'dsar_requests', ['user_id', 'status'], unique=False)
    op.create_index(op.f('ix_dsar_requests_request_type'), 'dsar_requests', ['request_type'], unique=False)
    op.create_index(op.f('ix_dsar_requests_status'), 'dsar_requests', ['status'], unique=False)
    op.create_index(op.f('ix_dsar_requests_user_id'), 'dsar_requests', ['user_id'], unique=False)
    op.create_table('user_consent_records',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('consent_type', sa.String(length=100), nullable=False),
    sa.Column('jurisdiction', sa.String(length=100), nullable=False),
    sa.Column('granted', sa.Boolean(), nullable=False),
    sa.Column('granted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('withdrawn_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('withdrawal_reason', sa.String(length=255), nullable=True),
    sa.Column('version', sa.String(length=50), nullable=False),
    sa.Column('ip_address', sa.String(length=45), nullable=True),
    sa.Column('user_agent', sa.Text(), nullable=True),
    sa.Column('consent_metadata', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_user_consent_jurisdiction', 'user_consent_records', ['jurisdiction', 'granted'], unique=False)
    op.create_index('idx_user_consent_user_type', 'user_consent_records', ['user_id', 'consent_type'], unique=False)
    op.create_index(op.f('ix_user_consent_records_consent_type'), 'user_consent_records', ['consent_type'], unique=False)
    op.create_index(op.f('ix_user_consent_records_jurisdiction'), 'user_consent_records', ['jurisdiction'], unique=False)
    op.create_index(op.f('ix_user_consent_records_user_id'), 'user_consent_records', ['user_id'], unique=False)
    op.create_table('user_devices',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('device_id', sa.String(length=255), nullable=False),
    sa.Column('device_name', sa.String(length=255), nullable=False),
    sa.Column('device_type', sa.String(length=50), nullable=False),
    sa.Column('os_name', sa.String(length=50), nullable=True),
    sa.Column('os_version', sa.String(length=50), nullable=True),
    sa.Column('browser_name', sa.String(length=50), nullable=True),
    sa.Column('browser_version', sa.String(length=50), nullable=True),
    sa.Column('ip_address', sa.String(length=45), nullable=True),
    sa.Column('user_agent', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('is_trusted', sa.Boolean(), nullable=False),
    sa.Column('can_stream', sa.Boolean(), nullable=False),
    sa.Column('can_download', sa.Boolean(), nullable=False),
    sa.Column('last_active_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('registration_date', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('device_id')
    )
    op.create_index('idx_device_id', 'user_devices', ['device_id'], unique=True)
    op.create_index('idx_last_active_at', 'user_devices', ['last_active_at'], unique=False)
    op.create_index('idx_user_devices_user_id', 'user_devices', ['user_id'], unique=False)
    op.create_table('user_preferences',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('theme', sa.String(length=20), nullable=False),
    sa.Column('language', sa.String(length=5), nullable=False),
    sa.Column('subtitle_language', sa.String(length=5), nullable=False),
    sa.Column('subtitle_size', sa.String(length=20), nullable=False),
    sa.Column('closed_captions', sa.Boolean(), nullable=False),
    sa.Column('autoplay', sa.Boolean(), nullable=False),
    sa.Column('autoplay_next_episode', sa.Boolean(), nullable=False),
    sa.Column('default_video_quality', sa.String(length=20), nullable=False),
    sa.Column('default_audio_language', sa.String(length=5), nullable=False),
    sa.Column('content_rating', sa.String(length=20), nullable=False),
    sa.Column('allow_explicit_content', sa.Boolean(), nullable=False),
    sa.Column('share_viewing_activity', sa.Boolean(), nullable=False),
    sa.Column('allow_recommendations', sa.Boolean(), nullable=False),
    sa.Column('data_collection', sa.Boolean(), nullable=False),
    sa.Column('email_new_content', sa.Boolean(), nullable=False),
    sa.Column('email_recommendations', sa.Boolean(), nullable=False),
    sa.Column('push_notifications', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id')
    )
    op.create_index('idx_user_preferences_user_id', 'user_preferences', ['user_id'], unique=True)
    op.create_table('user_profiles',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('avatar_url', sa.String(length=2048), nullable=True),
    sa.Column('bio', sa.Text(), nullable=False),
    sa.Column('phone_number', sa.String(length=20), nullable=True),
    sa.Column('date_of_birth', sa.DateTime(timezone=True), nullable=True),
    sa.Column('country', sa.String(length=2), nullable=True),
    sa.Column('language', sa.String(length=5), nullable=False),
    sa.Column('timezone', sa.String(length=50), nullable=True),
    sa.Column('public_profile', sa.Boolean(), nullable=False),
    sa.Column('newsletter_subscribed', sa.Boolean(), nullable=False),
    sa.Column('marketing_emails', sa.Boolean(), nullable=False),
    sa.Column('completed_onboarding', sa.Boolean(), nullable=False),
    sa.Column('profile_completeness', sa.Integer(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id')
    )
    op.create_index('idx_created_at', 'user_profiles', ['created_at'], unique=False)
    op.create_index('idx_user_profiles_user_id', 'user_profiles', ['user_id'], unique=True)
    op.create_table('user_subscription_profiles',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('subscription_tier', sa.String(length=50), nullable=False),
    sa.Column('subscription_status', sa.String(length=50), nullable=False),
    sa.Column('max_concurrent_streams', sa.Integer(), nullable=False),
    sa.Column('can_download', sa.Boolean(), nullable=False),
    sa.Column('can_use_4k', sa.Boolean(), nullable=False),
    sa.Column('ad_free', sa.Boolean(), nullable=False),
    sa.Column('current_period_start', sa.DateTime(timezone=True), nullable=True),
    sa.Column('current_period_end', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id')
    )
    op.create_index('idx_subscription_tier', 'user_subscription_profiles', ['subscription_tier'], unique=False)
    op.create_index('idx_user_subscription_profiles_user_id', 'user_subscription_profiles', ['user_id'], unique=True)


def downgrade() -> None:
    op.drop_index('idx_user_subscription_profiles_user_id', table_name='user_subscription_profiles')
    op.drop_index('idx_subscription_tier', table_name='user_subscription_profiles')
    op.drop_table('user_subscription_profiles')
    op.drop_index('idx_user_profiles_user_id', table_name='user_profiles')
    op.drop_index('idx_created_at', table_name='user_profiles')
    op.drop_table('user_profiles')
    op.drop_index('idx_user_preferences_user_id', table_name='user_preferences')
    op.drop_table('user_preferences')
    op.drop_index('idx_user_devices_user_id', table_name='user_devices')
    op.drop_index('idx_last_active_at', table_name='user_devices')
    op.drop_index('idx_device_id', table_name='user_devices')
    op.drop_table('user_devices')
    op.drop_index(op.f('ix_user_consent_records_user_id'), table_name='user_consent_records')
    op.drop_index(op.f('ix_user_consent_records_jurisdiction'), table_name='user_consent_records')
    op.drop_index(op.f('ix_user_consent_records_consent_type'), table_name='user_consent_records')
    op.drop_index('idx_user_consent_user_type', table_name='user_consent_records')
    op.drop_index('idx_user_consent_jurisdiction', table_name='user_consent_records')
    op.drop_table('user_consent_records')
    op.drop_index(op.f('ix_dsar_requests_user_id'), table_name='dsar_requests')
    op.drop_index(op.f('ix_dsar_requests_status'), table_name='dsar_requests')
    op.drop_index(op.f('ix_dsar_requests_request_type'), table_name='dsar_requests')
    op.drop_index('idx_dsar_user_status', table_name='dsar_requests')
    op.drop_index('idx_dsar_sla', table_name='dsar_requests')
    op.drop_table('dsar_requests')
    op.drop_index(op.f('ix_child_accounts_parent_user_id'), table_name='child_accounts')
    op.drop_index(op.f('ix_child_accounts_child_user_id'), table_name='child_accounts')
    op.drop_index('idx_child_parent', table_name='child_accounts')
    op.drop_table('child_accounts')
