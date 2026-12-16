"""baseline: schema as created by the models before migrations were adopted

On an empty database `alembic upgrade head` builds exactly what
`Base.metadata.create_all` built. Databases created by create_all /
scripts/init_schemas.py already have this schema: `alembic stamp 0001`
(see docs/OPERATIONS.md).

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 04:32:10.534051
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('creator_accounts',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('display_name', sa.String(length=255), nullable=False),
    sa.Column('bio', sa.String(length=2000), nullable=False),
    sa.Column('region_code', sa.String(length=8), nullable=False),
    sa.Column('currency', sa.String(length=8), nullable=False),
    sa.Column('stripe_connect_account_id', sa.String(length=255), nullable=True),
    sa.Column('kyc_status', sa.Enum('PENDING', 'VERIFIED', 'REJECTED', 'SUSPENDED', name='kycstatus'), nullable=False),
    sa.Column('kyc_verified_at', sa.DateTime(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_creator_accounts_is_active'), 'creator_accounts', ['is_active'], unique=False)
    op.create_index(op.f('ix_creator_accounts_user_id'), 'creator_accounts', ['user_id'], unique=True)
    op.create_table('creator_commerce',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('payout_destination_id', sa.String(length=100), nullable=True),
    sa.Column('stripe_account_id', sa.String(length=100), nullable=True),
    sa.Column('tax_id', sa.String(length=50), nullable=True),
    sa.Column('default_currency', sa.String(length=3), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_commerce_creator', 'creator_commerce', ['creator_id'], unique=False)
    op.create_index(op.f('ix_creator_commerce_creator_id'), 'creator_commerce', ['creator_id'], unique=True)
    op.create_table('creator_onboarding',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('kyc_status', sa.String(length=20), nullable=False),
    sa.Column('kyc_type', sa.String(length=20), nullable=False),
    sa.Column('stripe_account_id', sa.String(length=100), nullable=True),
    sa.Column('tax_form_type', sa.String(length=20), nullable=True),
    sa.Column('tax_form_verified', sa.Boolean(), nullable=False),
    sa.Column('bank_verified', sa.Boolean(), nullable=False),
    sa.Column('contract_version', sa.String(length=20), nullable=False),
    sa.Column('living_wage_cents', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_onboarding_user', 'creator_onboarding', ['user_id'], unique=False)
    op.create_index(op.f('ix_creator_onboarding_user_id'), 'creator_onboarding', ['user_id'], unique=True)
    op.create_table('creator_payouts',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('amount_cents', sa.Integer(), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('schedule', sa.String(length=10), nullable=False),
    sa.Column('stripe_transfer_id', sa.String(length=100), nullable=True),
    sa.Column('tax_withheld_cents', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_payout_creator_schedule', 'creator_payouts', ['creator_id', 'schedule'], unique=False)
    op.create_index(op.f('ix_creator_payouts_creator_id'), 'creator_payouts', ['creator_id'], unique=False)
    op.create_table('creator_pool_balances',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('accrued_cents', sa.Integer(), nullable=False),
    sa.Column('contributed_cents', sa.Integer(), nullable=False),
    sa.Column('last_payout_at', sa.DateTime(), nullable=True),
    sa.CheckConstraint('accrued_cents >= 0', name='ck_pool_accrued_non_negative'),
    sa.CheckConstraint('contributed_cents >= 0', name='ck_pool_contrib_non_negative'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_creator_pool_balances_creator_id'), 'creator_pool_balances', ['creator_id'], unique=True)
    op.create_table('effective_floors',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('per_minute_amount', sa.Numeric(precision=20, scale=8), nullable=False),
    sa.Column('currency', sa.String(length=8), nullable=False),
    sa.Column('effective_from', sa.DateTime(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('last_adjusted_at', sa.DateTime(), nullable=True),
    sa.Column('reason', sa.String(length=500), nullable=True),
    sa.CheckConstraint('per_minute_amount >= 0', name='ck_floor_non_negative'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_effective_floors_creator_id'), 'effective_floors', ['creator_id'], unique=False)
    op.create_table('inbound_events',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('topic', sa.String(length=127), nullable=False),
    sa.Column('event_key', sa.String(length=255), nullable=False),
    sa.Column('payload', postgresql.JSON(astext_type=sa.Text()), nullable=False),
    sa.Column('status', sa.Enum('PENDING', 'PROCESSED', 'FAILED', name='inboundeventstatus'), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('processed_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('event_key')
    )
    op.create_index(op.f('ix_inbound_events_status'), 'inbound_events', ['status'], unique=False)
    op.create_index(op.f('ix_inbound_events_topic'), 'inbound_events', ['topic'], unique=False)
    op.create_index('ix_inbound_status_created', 'inbound_events', ['status', 'created_at'], unique=False)
    op.create_table('milestone_tranches',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('milestone_id', sa.UUID(), nullable=False),
    sa.Column('threshold', sa.Integer(), nullable=False),
    sa.Column('amount_cents', sa.Integer(), nullable=False),
    sa.Column('status', sa.Enum('LOCKED', 'RELEASED', 'ROLLED_BACK', name='tranchestatus'), nullable=False),
    sa.Column('release_condition', sa.String(length=1000), nullable=True),
    sa.Column('released_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('milestone_id', 'threshold', name='uq_tranche_milestone_threshold')
    )
    op.create_index(op.f('ix_milestone_tranches_milestone_id'), 'milestone_tranches', ['milestone_id'], unique=False)
    op.create_table('milestones',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('status', sa.Enum('DRAFT', 'FUNDING', 'COMPLETED', 'KILLED', name='milestonestatus'), nullable=False),
    sa.Column('total_cents', sa.Integer(), nullable=False),
    sa.Column('currency', sa.String(length=8), nullable=False),
    sa.Column('goal', sa.String(length=1000), nullable=True),
    sa.Column('kill_reason', sa.String(length=1000), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_milestones_creator_id'), 'milestones', ['creator_id'], unique=False)
    op.create_table('payout_ledger',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('idempotency_key', sa.String(length=255), nullable=False),
    sa.Column('period_start', sa.DateTime(), nullable=False),
    sa.Column('period_end', sa.DateTime(), nullable=False),
    sa.Column('view_minutes', sa.Integer(), nullable=False),
    sa.Column('floor_cents', sa.Integer(), nullable=False),
    sa.Column('pool_topup_cents', sa.Integer(), nullable=False),
    sa.Column('share_cents', sa.Integer(), nullable=False),
    sa.Column('stripe_fee_cents', sa.Integer(), nullable=False),
    sa.Column('net_cents', sa.Integer(), nullable=False),
    sa.Column('stripe_transfer_id', sa.String(length=255), nullable=True),
    sa.Column('status', sa.Enum('ACCRUED', 'TRANSFERRED', 'FAILED', name='payoutstatus'), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint('floor_cents >= 0', name='ck_ledger_floor_non_negative'),
    sa.CheckConstraint('pool_topup_cents >= 0', name='ck_ledger_pool_non_negative'),
    sa.CheckConstraint('share_cents >= 0', name='ck_ledger_share_non_negative'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('idempotency_key')
    )
    op.create_index('ix_ledger_creator_period', 'payout_ledger', ['creator_id', 'period_start', 'period_end'], unique=True)
    op.create_index(op.f('ix_payout_ledger_creator_id'), 'payout_ledger', ['creator_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_payout_ledger_creator_id'), table_name='payout_ledger')
    op.drop_index('ix_ledger_creator_period', table_name='payout_ledger')
    op.drop_table('payout_ledger')
    op.drop_index(op.f('ix_milestones_creator_id'), table_name='milestones')
    op.drop_table('milestones')
    op.drop_index(op.f('ix_milestone_tranches_milestone_id'), table_name='milestone_tranches')
    op.drop_table('milestone_tranches')
    op.drop_index('ix_inbound_status_created', table_name='inbound_events')
    op.drop_index(op.f('ix_inbound_events_topic'), table_name='inbound_events')
    op.drop_index(op.f('ix_inbound_events_status'), table_name='inbound_events')
    op.drop_table('inbound_events')
    op.drop_index(op.f('ix_effective_floors_creator_id'), table_name='effective_floors')
    op.drop_table('effective_floors')
    op.drop_index(op.f('ix_creator_pool_balances_creator_id'), table_name='creator_pool_balances')
    op.drop_table('creator_pool_balances')
    op.drop_index(op.f('ix_creator_payouts_creator_id'), table_name='creator_payouts')
    op.drop_index('idx_payout_creator_schedule', table_name='creator_payouts')
    op.drop_table('creator_payouts')
    op.drop_index(op.f('ix_creator_onboarding_user_id'), table_name='creator_onboarding')
    op.drop_index('idx_onboarding_user', table_name='creator_onboarding')
    op.drop_table('creator_onboarding')
    op.drop_index(op.f('ix_creator_commerce_creator_id'), table_name='creator_commerce')
    op.drop_index('idx_commerce_creator', table_name='creator_commerce')
    op.drop_table('creator_commerce')
    op.drop_index(op.f('ix_creator_accounts_user_id'), table_name='creator_accounts')
    op.drop_index(op.f('ix_creator_accounts_is_active'), table_name='creator_accounts')
    op.drop_table('creator_accounts')
    # drop_table leaves PostgreSQL enum types behind; drop them so that
    # `downgrade base` followed by `upgrade head` works on the same database.
    op.execute("DROP TYPE IF EXISTS inboundeventstatus")
    op.execute("DROP TYPE IF EXISTS kycstatus")
    op.execute("DROP TYPE IF EXISTS milestonestatus")
    op.execute("DROP TYPE IF EXISTS payoutstatus")
    op.execute("DROP TYPE IF EXISTS tranchestatus")
