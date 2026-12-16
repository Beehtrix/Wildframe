"""baseline: schema as created by the models before migrations were adopted

On an empty database `alembic upgrade head` builds exactly what
`Base.metadata.create_all` built. Databases created by create_all /
scripts/init_schemas.py already have this schema: `alembic stamp 0001`
(see docs/OPERATIONS.md).

Revision ID: 0001
Revises: 
Create Date: 2026-12-11 04:32:06.246268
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
    op.create_table('creator_pool_entries',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('cycle_start', sa.DateTime(), nullable=False),
    sa.Column('cycle_end', sa.DateTime(), nullable=False),
    sa.Column('net_revenue', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('pool_percentage', sa.Numeric(precision=5, scale=4), nullable=True, comment='Default 15%'),
    sa.Column('pool_amount', sa.Numeric(precision=12, scale=2), nullable=False, comment='= net_revenue * pool_percentage'),
    sa.Column('redistributed_amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('milestones',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('project_title', sa.String(length=255), nullable=False),
    sa.Column('total_commitment', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('status', sa.Enum('PENDING', 'VERIFIED', 'MISSED', 'KILLED', name='milestonestatus'), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_milestones_creator_id'), 'milestones', ['creator_id'], unique=False)
    op.create_table('payout_ledger',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('idempotency_key', sa.String(length=128), nullable=False),
    sa.Column('status', sa.Enum('ACCRUED', 'TRANSFERRING', 'COMPLETED', 'FAILED', name='payoutstatus'), nullable=False),
    sa.Column('breakdown', postgresql.JSONB(astext_type=sa.Text()), nullable=False, comment='JSON breakdown: {floor_payment, svod_share, avod_share, pool_top_up, tvod_share}'),
    sa.Column('stripe_transfer_id', sa.String(length=255), nullable=True),
    sa.Column('stripe_account_id', sa.String(length=255), nullable=True, comment="Creator's Stripe Connect account"),
    sa.Column('cycle_start', sa.DateTime(), nullable=False),
    sa.Column('cycle_end', sa.DateTime(), nullable=False),
    sa.Column('accrued_at', sa.DateTime(), nullable=False),
    sa.Column('transferred_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('idempotency_key')
    )
    op.create_index('idx_payout_creator_cycle', 'payout_ledger', ['creator_id', 'cycle_start', 'cycle_end'], unique=False)
    op.create_index(op.f('ix_payout_ledger_creator_id'), 'payout_ledger', ['creator_id'], unique=False)
    op.create_table('purchases',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('content_id', sa.UUID(), nullable=False),
    sa.Column('price', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False, comment='ISO 4217; immutable once set'),
    sa.Column('idempotency_key', sa.String(length=128), nullable=False, comment='Prevents duplicate charges from retried requests.'),
    sa.Column('stripe_payment_intent_id', sa.String(length=255), nullable=True, comment='Prevents duplicate entitlements from replayed payment events (#481).'),
    sa.Column('refunded_at', sa.DateTime(), nullable=True, comment='Set exactly once when a TVOD refund is applied.'),
    sa.Column('purchased_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('idempotency_key'),
    sa.UniqueConstraint('stripe_payment_intent_id')
    )
    op.create_index('idx_purchase_user_content', 'purchases', ['user_id', 'content_id'], unique=True)
    op.create_index(op.f('ix_purchases_content_id'), 'purchases', ['content_id'], unique=False)
    op.create_index(op.f('ix_purchases_user_id'), 'purchases', ['user_id'], unique=False)
    op.create_table('region_floors',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('region_code', sa.String(length=10), nullable=False, comment='ISO 3166-1 alpha-2 or custom code'),
    sa.Column('currency', sa.String(length=3), nullable=False, comment='ISO 4217'),
    sa.Column('floor_low', sa.Numeric(precision=10, scale=4), nullable=False, comment='Minimum per finished minute'),
    sa.Column('floor_high', sa.Numeric(precision=10, scale=4), nullable=False, comment='Maximum per finished minute'),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('region_code')
    )
    op.create_table('stripe_webhook_events',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('event_id', sa.String(length=255), nullable=False),
    sa.Column('event_type', sa.String(length=100), nullable=False),
    sa.Column('status', sa.Enum('PROCESSING', 'PROCESSED', 'FAILED', name='webhookeventstatus'), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('claimed_at', sa.DateTime(), nullable=True),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('processed_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_stripe_webhook_events_event_id'), 'stripe_webhook_events', ['event_id'], unique=True)
    op.create_table('subscriptions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('tier', sa.Enum('AVOD', 'SVOD', 'TVOD', name='revenuetier'), nullable=False),
    sa.Column('monthly_price', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False, comment='ISO 4217; immutable once set'),
    sa.Column('status', sa.Enum('ACTIVE', 'CANCELLED', name='subscriptionstatus'), nullable=False),
    sa.Column('last_stripe_event_ts', sa.BigInteger(), nullable=True, comment='Epoch seconds of the newest Stripe event applied; monotonic guard (#482).'),
    sa.Column('started_at', sa.DateTime(), nullable=False),
    sa.Column('renewal_date', sa.DateTime(), nullable=True),
    sa.Column('cancelled_at', sa.DateTime(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_subscriptions_is_active'), 'subscriptions', ['is_active'], unique=False)
    op.create_index(op.f('ix_subscriptions_status'), 'subscriptions', ['status'], unique=False)
    op.create_index(op.f('ix_subscriptions_user_id'), 'subscriptions', ['user_id'], unique=True)
    op.create_table('creator_pool_distributions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('pool_entry_id', sa.UUID(), nullable=False),
    sa.Column('creator_id', sa.UUID(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('floor_deficit', sa.Numeric(precision=10, scale=2), nullable=False, comment='How far below floor before this distribution'),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['pool_entry_id'], ['creator_pool_entries.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_creator_pool_distributions_creator_id'), 'creator_pool_distributions', ['creator_id'], unique=False)
    op.create_index(op.f('ix_creator_pool_distributions_pool_entry_id'), 'creator_pool_distributions', ['pool_entry_id'], unique=False)
    op.create_table('invoices',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('subscription_id', sa.UUID(), nullable=True),
    sa.Column('purchase_id', sa.UUID(), nullable=True),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=10, scale=2), nullable=False, comment='Immutable after creation (#191).'),
    sa.Column('currency', sa.String(length=3), nullable=False, comment='ISO 4217; immutable once set'),
    sa.Column('creator_share_amount', sa.Numeric(precision=10, scale=2), nullable=False, comment='Portion of this invoice allocated to creators (>=55% of net for SVOD).'),
    sa.Column('status', sa.Enum('PENDING', 'PAID', 'FAILED', 'REFUNDED', name='invoicestatus'), nullable=False),
    sa.Column('stripe_invoice_id', sa.String(length=255), nullable=True, comment='Stripe invoice id; unique so invoice.paid replays cannot duplicate rows (#191).'),
    sa.Column('refunded_amount', sa.Numeric(precision=10, scale=2), nullable=False, comment='Cumulative refunds applied; bounded by amount via check constraint.'),
    sa.Column('issued_at', sa.DateTime(), nullable=False),
    sa.Column('due_at', sa.DateTime(), nullable=True),
    sa.Column('paid_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint('refunded_amount >= 0 AND refunded_amount <= amount', name='ck_invoice_refund_bounds'),
    sa.ForeignKeyConstraint(['purchase_id'], ['purchases.id'], ),
    sa.ForeignKeyConstraint(['subscription_id'], ['subscriptions.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('stripe_invoice_id')
    )
    op.create_index(op.f('ix_invoices_purchase_id'), 'invoices', ['purchase_id'], unique=False)
    op.create_index(op.f('ix_invoices_subscription_id'), 'invoices', ['subscription_id'], unique=False)
    op.create_index(op.f('ix_invoices_user_id'), 'invoices', ['user_id'], unique=False)
    op.create_table('milestone_tranches',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('milestone_id', sa.UUID(), nullable=False),
    sa.Column('tranche_number', sa.Integer(), nullable=False, comment='1-4, representing 10/20/30/40%'),
    sa.Column('percentage', sa.Numeric(precision=5, scale=2), nullable=False, comment='10.00, 20.00, 30.00, or 40.00'),
    sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False, comment='= milestone.total_commitment * percentage'),
    sa.Column('status', sa.Enum('LOCKED', 'RELEASED', 'REVERTED', name='tranchestatus'), nullable=False),
    sa.Column('released_at', sa.DateTime(), nullable=True),
    sa.Column('reverted_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint('tranche_number >= 1 AND tranche_number <= 4', name='ck_tranche_number_range'),
    sa.ForeignKeyConstraint(['milestone_id'], ['milestones.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_tranche_milestone_number', 'milestone_tranches', ['milestone_id', 'tranche_number'], unique=True)
    op.create_index(op.f('ix_milestone_tranches_milestone_id'), 'milestone_tranches', ['milestone_id'], unique=False)
    op.create_table('refunds',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('refund_id', sa.String(length=255), nullable=False),
    sa.Column('charge_id', sa.String(length=255), nullable=True),
    sa.Column('invoice_id', sa.UUID(), nullable=True),
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('amount', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('status', sa.Enum('PROCESSED', 'REJECTED', 'PENDING_REVIEW', name='refundstatus'), nullable=False),
    sa.Column('reason', sa.String(length=255), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_refunds_charge_id'), 'refunds', ['charge_id'], unique=False)
    op.create_index(op.f('ix_refunds_invoice_id'), 'refunds', ['invoice_id'], unique=False)
    op.create_index(op.f('ix_refunds_refund_id'), 'refunds', ['refund_id'], unique=True)
    op.create_index(op.f('ix_refunds_user_id'), 'refunds', ['user_id'], unique=False)
    op.create_table('billing_audits',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('event_type', sa.String(length=50), nullable=False),
    sa.Column('details', sa.Text(), nullable=True),
    sa.Column('encrypted', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_billing_audits_event_type'), 'billing_audits', ['event_type'], unique=False)
    op.create_table('commerce_records',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('invoice_id', sa.String(length=50), nullable=False),
    sa.Column('amount_cents', sa.Integer(), nullable=False),
    sa.Column('tax_cents', sa.Integer(), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('invoice_id')
    )
    op.create_table('subscription_tiers',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('jurisdiction', sa.String(length=10), nullable=False),
    sa.Column('price_cents', sa.Integer(), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('tax_rate', sa.Float(), nullable=False),
    sa.Column('trial_days', sa.Integer(), nullable=False),
    sa.Column('cooling_off_days', sa.Integer(), nullable=False),
    sa.Column('cancellation_policy', sa.String(length=20), nullable=False),
    sa.Column('refund_days', sa.Integer(), nullable=False),
    sa.Column('price_change_notice_days', sa.Integer(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_tier_jurisdiction', 'subscription_tiers', ['jurisdiction', 'name'], unique=True)
    op.create_index(op.f('ix_subscription_tiers_jurisdiction'), 'subscription_tiers', ['jurisdiction'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_subscription_tiers_jurisdiction'), table_name='subscription_tiers')
    op.drop_index('idx_tier_jurisdiction', table_name='subscription_tiers')
    op.drop_table('subscription_tiers')
    op.drop_table('commerce_records')
    op.drop_index(op.f('ix_billing_audits_event_type'), table_name='billing_audits')
    op.drop_table('billing_audits')
    op.drop_index(op.f('ix_refunds_user_id'), table_name='refunds')
    op.drop_index(op.f('ix_refunds_refund_id'), table_name='refunds')
    op.drop_index(op.f('ix_refunds_invoice_id'), table_name='refunds')
    op.drop_index(op.f('ix_refunds_charge_id'), table_name='refunds')
    op.drop_table('refunds')
    op.drop_index(op.f('ix_milestone_tranches_milestone_id'), table_name='milestone_tranches')
    op.drop_index('idx_tranche_milestone_number', table_name='milestone_tranches')
    op.drop_table('milestone_tranches')
    op.drop_index(op.f('ix_invoices_user_id'), table_name='invoices')
    op.drop_index(op.f('ix_invoices_subscription_id'), table_name='invoices')
    op.drop_index(op.f('ix_invoices_purchase_id'), table_name='invoices')
    op.drop_table('invoices')
    op.drop_index(op.f('ix_creator_pool_distributions_pool_entry_id'), table_name='creator_pool_distributions')
    op.drop_index(op.f('ix_creator_pool_distributions_creator_id'), table_name='creator_pool_distributions')
    op.drop_table('creator_pool_distributions')
    op.drop_index(op.f('ix_subscriptions_user_id'), table_name='subscriptions')
    op.drop_index(op.f('ix_subscriptions_status'), table_name='subscriptions')
    op.drop_index(op.f('ix_subscriptions_is_active'), table_name='subscriptions')
    op.drop_table('subscriptions')
    op.drop_index(op.f('ix_stripe_webhook_events_event_id'), table_name='stripe_webhook_events')
    op.drop_table('stripe_webhook_events')
    op.drop_table('region_floors')
    op.drop_index(op.f('ix_purchases_user_id'), table_name='purchases')
    op.drop_index(op.f('ix_purchases_content_id'), table_name='purchases')
    op.drop_index('idx_purchase_user_content', table_name='purchases')
    op.drop_table('purchases')
    op.drop_index(op.f('ix_payout_ledger_creator_id'), table_name='payout_ledger')
    op.drop_index('idx_payout_creator_cycle', table_name='payout_ledger')
    op.drop_table('payout_ledger')
    op.drop_index(op.f('ix_milestones_creator_id'), table_name='milestones')
    op.drop_table('milestones')
    op.drop_table('creator_pool_entries')
    # drop_table leaves PostgreSQL enum types behind; drop them so that
    # `downgrade base` followed by `upgrade head` works on the same database.
    op.execute("DROP TYPE IF EXISTS invoicestatus")
    op.execute("DROP TYPE IF EXISTS milestonestatus")
    op.execute("DROP TYPE IF EXISTS payoutstatus")
    op.execute("DROP TYPE IF EXISTS refundstatus")
    op.execute("DROP TYPE IF EXISTS revenuetier")
    op.execute("DROP TYPE IF EXISTS subscriptionstatus")
    op.execute("DROP TYPE IF EXISTS tranchestatus")
    op.execute("DROP TYPE IF EXISTS webhookeventstatus")
