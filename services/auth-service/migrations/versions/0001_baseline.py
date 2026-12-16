"""baseline: schema as created by the models before migrations were adopted

On an empty database `alembic upgrade head` builds exactly what
`Base.metadata.create_all` built. Databases created by create_all /
scripts/init_schemas.py already have this schema: `alembic stamp 0001`
(see docs/OPERATIONS.md).

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 04:31:44.816989
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('age_verifications',
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('verification_method', sa.String(length=50), nullable=False),
    sa.Column('declared_age', sa.Integer(), nullable=True),
    sa.Column('verified_age', sa.Integer(), nullable=True),
    sa.Column('is_minor', sa.Boolean(), nullable=False),
    sa.Column('jurisdiction', sa.String(length=10), nullable=False),
    sa.Column('consent_minor_age', sa.Integer(), nullable=False),
    sa.Column('document_type', sa.String(length=50), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('verified_by', sa.String(length=100), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_age_verify_minor', 'age_verifications', ['is_minor'], unique=False)
    op.create_index('idx_age_verify_user', 'age_verifications', ['user_id'], unique=True)
    op.create_index(op.f('ix_age_verifications_jurisdiction'), 'age_verifications', ['jurisdiction'], unique=False)
    op.create_index(op.f('ix_age_verifications_user_id'), 'age_verifications', ['user_id'], unique=False)
    op.create_table('consent_records',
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
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_consent_record_jurisdiction', 'consent_records', ['jurisdiction', 'granted'], unique=False)
    op.create_index('idx_consent_record_user_type', 'consent_records', ['user_id', 'consent_type'], unique=False)
    op.create_index('idx_consent_record_withdrawn', 'consent_records', ['withdrawn_at'], unique=False)
    op.create_index(op.f('ix_consent_records_consent_type'), 'consent_records', ['consent_type'], unique=False)
    op.create_index(op.f('ix_consent_records_jurisdiction'), 'consent_records', ['jurisdiction'], unique=False)
    op.create_index(op.f('ix_consent_records_user_id'), 'consent_records', ['user_id'], unique=False)
    op.create_table('login_audit',
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('email', sa.String(length=255), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('ip_address', sa.String(length=45), nullable=True),
    sa.Column('user_agent', sa.Text(), nullable=True),
    sa.Column('failure_reason', sa.String(length=255), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_login_audit_email_created', 'login_audit', ['email', 'created_at'], unique=False)
    op.create_index('idx_login_audit_user_created', 'login_audit', ['user_id', 'created_at'], unique=False)
    op.create_index(op.f('ix_login_audit_email'), 'login_audit', ['email'], unique=False)
    op.create_index(op.f('ix_login_audit_status'), 'login_audit', ['status'], unique=False)
    op.create_index(op.f('ix_login_audit_user_id'), 'login_audit', ['user_id'], unique=False)
    op.create_table('privacy_notices',
    sa.Column('version', sa.String(length=50), nullable=False),
    sa.Column('jurisdiction', sa.String(length=100), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('language', sa.String(length=10), nullable=False),
    sa.Column('effective_date', sa.DateTime(timezone=True), nullable=False),
    sa.Column('deprecated_date', sa.DateTime(timezone=True), nullable=True),
    sa.Column('is_current', sa.Boolean(), nullable=False),
    sa.Column('notice_metadata', sa.Text(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('version', 'jurisdiction', 'language', name='uq_privacy_notice_version_jurisdiction_lang')
    )
    op.create_index('idx_privacy_notice_current', 'privacy_notices', ['jurisdiction', 'language', 'is_current'], unique=False)
    op.create_index('idx_privacy_notice_effective', 'privacy_notices', ['jurisdiction', 'language', 'effective_date'], unique=False)
    op.create_index(op.f('ix_privacy_notices_effective_date'), 'privacy_notices', ['effective_date'], unique=False)
    op.create_index(op.f('ix_privacy_notices_is_current'), 'privacy_notices', ['is_current'], unique=False)
    op.create_index(op.f('ix_privacy_notices_jurisdiction'), 'privacy_notices', ['jurisdiction'], unique=False)
    op.create_index(op.f('ix_privacy_notices_language'), 'privacy_notices', ['language'], unique=False)
    op.create_index(op.f('ix_privacy_notices_version'), 'privacy_notices', ['version'], unique=False)
    op.create_table('refresh_tokens',
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('token_hash', sa.String(length=255), nullable=False),
    sa.Column('device_id', sa.String(length=255), nullable=True),
    sa.Column('ip_address', sa.String(length=45), nullable=True),
    sa.Column('user_agent', sa.Text(), nullable=True),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_refresh_tokens_device', 'refresh_tokens', ['device_id', 'user_id'], unique=False)
    op.create_index('idx_refresh_tokens_user_expires', 'refresh_tokens', ['user_id', 'expires_at'], unique=False)
    op.create_index(op.f('ix_refresh_tokens_device_id'), 'refresh_tokens', ['device_id'], unique=False)
    op.create_index(op.f('ix_refresh_tokens_expires_at'), 'refresh_tokens', ['expires_at'], unique=False)
    op.create_index(op.f('ix_refresh_tokens_token_hash'), 'refresh_tokens', ['token_hash'], unique=True)
    op.create_index(op.f('ix_refresh_tokens_user_id'), 'refresh_tokens', ['user_id'], unique=False)
    op.create_table('security_audits',
    sa.Column('event_type', sa.String(length=50), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('ip_address', sa.String(length=45), nullable=True),
    sa.Column('details', sa.Text(), nullable=True),
    sa.Column('encrypted', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_security_audits_event_type'), 'security_audits', ['event_type'], unique=False)
    op.create_index(op.f('ix_security_audits_user_id'), 'security_audits', ['user_id'], unique=False)
    op.create_table('token_blacklist',
    sa.Column('token_hash', sa.String(length=255), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_token_blacklist_user_expires', 'token_blacklist', ['user_id', 'expires_at'], unique=False)
    op.create_index(op.f('ix_token_blacklist_expires_at'), 'token_blacklist', ['expires_at'], unique=False)
    op.create_index(op.f('ix_token_blacklist_token_hash'), 'token_blacklist', ['token_hash'], unique=True)
    op.create_index(op.f('ix_token_blacklist_user_id'), 'token_blacklist', ['user_id'], unique=False)
    op.create_table('users',
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('first_name', sa.String(length=100), nullable=True),
    sa.Column('last_name', sa.String(length=100), nullable=True),
    sa.Column('email_verified', sa.Boolean(), nullable=False),
    sa.Column('email_verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_login_ip', sa.String(length=45), nullable=True),
    sa.Column('login_attempts', sa.Integer(), nullable=False),
    sa.Column('last_login_attempt_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('auth_version', sa.Integer(), nullable=False),
    sa.Column('mfa_enabled', sa.Boolean(), nullable=False),
    sa.Column('mfa_secret', sa.String(length=255), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('email', 'is_active', name='uq_users_email_active')
    )
    op.create_index('idx_users_created_at', 'users', ['created_at'], unique=False)
    op.create_index('idx_users_email_active', 'users', ['email', 'is_active'], unique=False)
    op.create_index(op.f('ix_users_email'), 'users', ['email'], unique=True)


def downgrade() -> None:
    op.drop_index(op.f('ix_users_email'), table_name='users')
    op.drop_index('idx_users_email_active', table_name='users')
    op.drop_index('idx_users_created_at', table_name='users')
    op.drop_table('users')
    op.drop_index(op.f('ix_token_blacklist_user_id'), table_name='token_blacklist')
    op.drop_index(op.f('ix_token_blacklist_token_hash'), table_name='token_blacklist')
    op.drop_index(op.f('ix_token_blacklist_expires_at'), table_name='token_blacklist')
    op.drop_index('idx_token_blacklist_user_expires', table_name='token_blacklist')
    op.drop_table('token_blacklist')
    op.drop_index(op.f('ix_security_audits_user_id'), table_name='security_audits')
    op.drop_index(op.f('ix_security_audits_event_type'), table_name='security_audits')
    op.drop_table('security_audits')
    op.drop_index(op.f('ix_refresh_tokens_user_id'), table_name='refresh_tokens')
    op.drop_index(op.f('ix_refresh_tokens_token_hash'), table_name='refresh_tokens')
    op.drop_index(op.f('ix_refresh_tokens_expires_at'), table_name='refresh_tokens')
    op.drop_index(op.f('ix_refresh_tokens_device_id'), table_name='refresh_tokens')
    op.drop_index('idx_refresh_tokens_user_expires', table_name='refresh_tokens')
    op.drop_index('idx_refresh_tokens_device', table_name='refresh_tokens')
    op.drop_table('refresh_tokens')
    op.drop_index(op.f('ix_privacy_notices_version'), table_name='privacy_notices')
    op.drop_index(op.f('ix_privacy_notices_language'), table_name='privacy_notices')
    op.drop_index(op.f('ix_privacy_notices_jurisdiction'), table_name='privacy_notices')
    op.drop_index(op.f('ix_privacy_notices_is_current'), table_name='privacy_notices')
    op.drop_index(op.f('ix_privacy_notices_effective_date'), table_name='privacy_notices')
    op.drop_index('idx_privacy_notice_effective', table_name='privacy_notices')
    op.drop_index('idx_privacy_notice_current', table_name='privacy_notices')
    op.drop_table('privacy_notices')
    op.drop_index(op.f('ix_login_audit_user_id'), table_name='login_audit')
    op.drop_index(op.f('ix_login_audit_status'), table_name='login_audit')
    op.drop_index(op.f('ix_login_audit_email'), table_name='login_audit')
    op.drop_index('idx_login_audit_user_created', table_name='login_audit')
    op.drop_index('idx_login_audit_email_created', table_name='login_audit')
    op.drop_table('login_audit')
    op.drop_index(op.f('ix_consent_records_user_id'), table_name='consent_records')
    op.drop_index(op.f('ix_consent_records_jurisdiction'), table_name='consent_records')
    op.drop_index(op.f('ix_consent_records_consent_type'), table_name='consent_records')
    op.drop_index('idx_consent_record_withdrawn', table_name='consent_records')
    op.drop_index('idx_consent_record_user_type', table_name='consent_records')
    op.drop_index('idx_consent_record_jurisdiction', table_name='consent_records')
    op.drop_table('consent_records')
    op.drop_index(op.f('ix_age_verifications_user_id'), table_name='age_verifications')
    op.drop_index(op.f('ix_age_verifications_jurisdiction'), table_name='age_verifications')
    op.drop_index('idx_age_verify_user', table_name='age_verifications')
    op.drop_index('idx_age_verify_minor', table_name='age_verifications')
    op.drop_table('age_verifications')
