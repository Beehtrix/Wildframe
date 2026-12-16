"""Billing service business logic — the Sustenance Engine core.

This module implements the economic model from PRODUCT_VISION.md:
  1. Revenue tiers: AVOD (free), SVOD ($7.99/mo), TVOD (per-title)
  2. >=55% creator share on SVOD revenue (contractual floor)
  3. Living-wage floor per region (guaranteed minimum per minute)
  4. Creator Pool redistribution (15% of net, pro-rata to below-floor)
  5. Milestone-Tranched funding (10/20/30/40 with kill clauses)
  6. Idempotent payout ledger (Stripe Connect transfers)

Invariant: the 55% creator share is calculated BEFORE platform costs.
A creator's *effective floor* is a minimum guarantee, not a cap — top
performers always earn their full pro-rata share above the floor.

State machine invariants (#190/#220/#482):
  - Subscription transitions: ACTIVE <-> CANCELLED (monotonic
    last_stripe_event_ts prevents stale events from regressing state).
  - Invoice transitions: PENDING -> {PAID, FAILED}; FAILED -> {PAID,
    PENDING}; PAID -> REFUNDED; REFUNDED is terminal.
  - Tranche transitions: LOCKED -> {RELEASED, REVERTED}; RELEASED and
    REVERTED are terminal.
  - Payout transitions: ACCRUED -> {TRANSFERRING, FAILED}; TRANSFERRING ->
    {COMPLETED, FAILED}; FAILED -> TRANSFERRING (retry); COMPLETED is
    terminal. Keyed by the persisted ``PayoutStatus`` enum.
  All mutations go through ``validate_transition``, so every table must be
  keyed by the enum its rows actually persist.

Monetary invariants (#477/#478):
  - All amounts stored as Decimal (exact). Provider boundaries use
    integer minor units via ``to_minor_units`` / ``from_minor_units``.
  - Currency codes validated against ISO-4217 allowlist at financial
    boundaries (stripe_client, service methods, settings validator).
"""

import logging
from datetime import datetime
from decimal import Decimal
import httpx
from typing import Mapping
from uuid import UUID

from app.core.datetime_utils import naive_utc_now
from app.core.money import from_minor_units, validate_currency
from app.core.stripe_client import StripeClient, StripeError
from app.models import (
    CreatorPoolEntry,
    InvoiceStatus,
    Milestone,
    MilestoneStatus,
    MilestoneTranche,
    PayoutLedger,
    PayoutStatus,
    Purchase,
    Refund,
    RefundStatus,
    RevenueTier,
    Subscription,
    SubscriptionStatus,
    TrancheStatus,
)
from app.repositories import (
    CreatorPoolRepository,
    InvoiceRepository,
    MilestoneRepository,
    PayoutLedgerRepository,
    PurchaseRepository,
    RegionFloorRepository,
    RefundRepository,
    SubscriptionRepository,
    WebhookEventRepository,
)

# ---------------------------------------------------------------------------
# Price table (§3 of PRODUCT_VISION.md)
# ---------------------------------------------------------------------------

TIER_PRICES: dict[RevenueTier, Decimal] = {
    RevenueTier.AVOD: Decimal("0.00"),
    RevenueTier.SVOD: Decimal("7.99"),
    RevenueTier.TVOD: Decimal("0.00"),  # per-title, set at purchase time
}

# ≥55% of net SVOD revenue goes to creators. This is the contractual floor.
CREATOR_SHARE_PERCENTAGE = Decimal("0.55")

# Default Creator Pool percentage of net revenue (§2.2).
CREATOR_POOL_PERCENTAGE = Decimal("0.15")


class BillingError(Exception):
    """Base for billing-domain errors."""


class InvalidStateTransitionError(BillingError):
    """Raised when a state machine transition is not allowed."""


class TierInvalidError(BillingError):
    """Raised when an invalid tier is requested."""


class DuplicatePurchaseError(BillingError):
    """Raised on duplicate TVOD purchase (same user + content)."""


class DuplicatePayoutError(BillingError):
    """Raised when a payout with the same idempotency_key already exists
    with a different amount (real conflict). If same amount, it's a safe
    retry and the accrue is idempotent."""


class MilestoneKillError(BillingError):
    """Raised when trying to release a tranche on a killed milestone."""


class MilestoneAuthorizationError(BillingError):
    pass


# ---------------------------------------------------------------------------
# FSM transition tables (#190/#220)
# ---------------------------------------------------------------------------

SUBSCRIPTION_TRANSITIONS: Mapping[SubscriptionStatus, tuple[SubscriptionStatus, ...]] = {
    SubscriptionStatus.ACTIVE: (SubscriptionStatus.ACTIVE, SubscriptionStatus.CANCELLED),
    SubscriptionStatus.CANCELLED: (SubscriptionStatus.ACTIVE, SubscriptionStatus.CANCELLED),
}

INVOICE_TRANSITIONS: Mapping[InvoiceStatus, tuple[InvoiceStatus, ...]] = {
    InvoiceStatus.PENDING: (InvoiceStatus.PENDING, InvoiceStatus.PAID, InvoiceStatus.FAILED),
    InvoiceStatus.FAILED: (InvoiceStatus.FAILED, InvoiceStatus.PAID, InvoiceStatus.PENDING),
    InvoiceStatus.PAID: (InvoiceStatus.PAID, InvoiceStatus.REFUNDED),
    InvoiceStatus.REFUNDED: (InvoiceStatus.REFUNDED,),
}

TRANCHE_TRANSITIONS: Mapping[TrancheStatus, tuple[TrancheStatus, ...]] = {
    TrancheStatus.LOCKED: (TrancheStatus.LOCKED, TrancheStatus.RELEASED, TrancheStatus.REVERTED),
    TrancheStatus.RELEASED: (TrancheStatus.RELEASED,),
    TrancheStatus.REVERTED: (TrancheStatus.REVERTED,),
}

PAYOUT_TRANSITIONS: Mapping[PayoutStatus, tuple[PayoutStatus, ...]] = {
    PayoutStatus.ACCRUED: (
        PayoutStatus.ACCRUED,
        PayoutStatus.TRANSFERRING,
        PayoutStatus.FAILED,
    ),
    PayoutStatus.TRANSFERRING: (
        PayoutStatus.TRANSFERRING,
        PayoutStatus.COMPLETED,
        PayoutStatus.FAILED,
    ),
    # COMPLETED is terminal: funds moved, nothing further may change the row.
    PayoutStatus.COMPLETED: (PayoutStatus.COMPLETED,),
    # FAILED retries by re-attempting the transfer, not by re-accruing.
    PayoutStatus.FAILED: (PayoutStatus.FAILED, PayoutStatus.TRANSFERRING),
}


def validate_transition(
    current: str | SubscriptionStatus | InvoiceStatus | TrancheStatus,
    target: str | SubscriptionStatus | InvoiceStatus | TrancheStatus,
    allowed: Mapping,
    *,
    context: str = "transition",
) -> None:
    """Raise InvalidStateTransitionError if (current -> target) is not allowed."""
    cur_key = current.value if hasattr(current, "value") else current
    tgt_key = target.value if hasattr(target, "value") else target
    if cur_key not in allowed or tgt_key not in allowed[cur_key]:
        raise InvalidStateTransitionError(
            f"Invalid {context}: {cur_key} -> {tgt_key} not in {list(allowed.keys())}"
        )


# ---------------------------------------------------------------------------
# BillingService
# ---------------------------------------------------------------------------


class BillingService:
    """Orchestrates all billing-domain operations.

    Depends on repositories (injected) and never accesses the DB session
    directly. Event publishing is delegated to an EventPublisher port so
    the core domain stays free of infrastructure concerns.
    """

    def __init__(
        self,
        sub_repo: SubscriptionRepository,
        purchase_repo: PurchaseRepository,
        inv_repo: InvoiceRepository,
        floor_repo: RegionFloorRepository,
        pool_repo: CreatorPoolRepository,
        milestone_repo: MilestoneRepository,
        payout_repo: PayoutLedgerRepository,
        refund_repo: RefundRepository,
        webhook_events_repo: WebhookEventRepository,
    ):
        self.sub_repo = sub_repo
        self.purchase_repo = purchase_repo
        self.inv_repo = inv_repo
        self.floor_repo = floor_repo
        self.pool_repo = pool_repo
        self.milestone_repo = milestone_repo
        self.payout_repo = payout_repo
        self.refund_repo = refund_repo
        self.webhook_events_repo = webhook_events_repo
        self._logger = logging.getLogger(__name__)

    # -----------------------------------------------------------------------
    # Subscription management
    # -----------------------------------------------------------------------

    async def get_subscription(self, user_id: UUID) -> Subscription | None:
        """Get a user's current subscription tier and details."""
        return await self.sub_repo.get_by_user(user_id)

    async def subscribe(self, user_id: UUID, tier_str: str) -> Subscription:
        """Create or upgrade a subscription to the given tier.

        Validates that the tier is one of AVOD/SVOD/TVOD and applies the
        correct monthly price. TVOD is handled through purchases, not
        subscriptions — but the tier enum is kept for analytics.

        Idempotent: calling with the same tier is a no-op (returns current).
        Reactivates a CANCELLED subscription to ACTIVE on upgrade.
        """
        try:
            tier = RevenueTier(tier_str.lower())
        except ValueError:
            raise TierInvalidError(f"Invalid tier '{tier_str}'. Must be one of: avod, svod, tvod")

        price = TIER_PRICES[tier]
        existing = await self.sub_repo.get_by_user(user_id)
        if existing:
            if existing.tier == tier:
                return existing  # Idempotent no-op.
            # FSM transition on tier change.
            validate_transition(
                existing.status,
                SubscriptionStatus.ACTIVE,
                SUBSCRIPTION_TRANSITIONS,
                context="subscribe",
            )
            existing.tier = tier
            existing.monthly_price = price
            existing.status = SubscriptionStatus.ACTIVE
            existing.is_active = True
            existing.cancelled_at = None
            existing.renewal_date = naive_utc_now()
            await self.sub_repo.session.flush()
            return existing
        return await self.sub_repo.create(user_id, tier, price)

    async def cancel_subscription(self, user_id: UUID) -> Subscription | None:
        """Cancel a subscription (reverts to AVOD).

        Idempotent: already CANCELLED is a no-op (returns current).
        """
        sub = await self.sub_repo.get_by_user(user_id)
        if not sub:
            return None
        if sub.status == SubscriptionStatus.CANCELLED:
            return sub  # Idempotent no-op.
        validate_transition(
            sub.status, SubscriptionStatus.CANCELLED, SUBSCRIPTION_TRANSITIONS, context="cancel"
        )
        sub.tier = RevenueTier.AVOD
        sub.monthly_price = Decimal("0.00")
        sub.cancelled_at = naive_utc_now()
        sub.is_active = False
        sub.status = SubscriptionStatus.CANCELLED
        return sub

    # -----------------------------------------------------------------------
    # TVOD purchases
    # -----------------------------------------------------------------------

    async def get_purchase_price(self, content_id: UUID) -> Decimal:
        """Canonical server-side price for a title.

        content-service is the single source of truth for TVOD pricing; the
        client never supplies an amount. Used by the checkout route so the
        Stripe session is priced from the same value the purchase records.
        """
        return await self._fetch_content_price(content_id)

    async def _fetch_content_details(self, content_id: UUID) -> tuple[Decimal, UUID]:
        content_service_url = "http://content-service:8000"
        async with httpx.AsyncClient(timeout=5.0) as client:
            try:
                response = await client.get(f"{content_service_url}/api/v1/content/{content_id}")
                response.raise_for_status()
                data = response.json()
                price = data.get("price_usd")
                if price is None:
                    raise ValueError(f"Content {content_id} does not have a TVOD price set")
                creator_raw = data.get("creator_id") or data.get("creatorId") or data.get("creator")
                if not creator_raw:
                    raise ValueError(f"Content {content_id} has no creator_id")
                try:
                    creator_id = UUID(str(creator_raw))
                except ValueError:
                    raise ValueError(f"Invalid creator_id for content {content_id}")
                return Decimal(str(price)), creator_id
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 404:
                    raise ValueError(f"Content {content_id} not found")
                raise ValueError(f"Failed to fetch content details: {e}")
            except Exception as e:
                if isinstance(e, ValueError):
                    raise
                raise ValueError(f"Failed to fetch content details: {e}")

    async def _fetch_content_price(self, content_id: UUID) -> Decimal:
        price, _ = await self._fetch_content_details(content_id)
        return price

    async def purchase_title(
        self,
        user_id: UUID,
        content_id: UUID,
        currency: str = "USD",
        stripe_payment_intent_id: str | None = None,
    ) -> Purchase:
        """Record a one-off TVOD purchase (pay-per-view).

        Uses a deterministic idempotency key derived from user+content
        so duplicate requests are safe. Currency validated against ISO-4217.
        Price is fetched from the content service (canonical source).
        """
        validate_currency(currency)

        # Fetch canonical price from content service
        price = await self._fetch_content_price(content_id)

        idem_key = f"tvod:{user_id}:{content_id}"
        existing = await self.purchase_repo.get_by_user_and_content(user_id, content_id)
        if existing:
            return existing

        purchase = await self.purchase_repo.create(
            user_id=user_id,
            content_id=content_id,
            price=price,
            idempotency_key=idem_key,
            currency=currency,
            stripe_payment_intent_id=stripe_payment_intent_id,
        )
        # Also create an invoice for the purchase.
        await self.inv_repo.create(
            user_id=user_id,
            amount=price,
            currency=currency,
            purchase_id=purchase.id,
        )
        return purchase

    # -----------------------------------------------------------------------
    # Stripe webhook reconciliation
    # -----------------------------------------------------------------------

    async def sync_subscription_from_stripe(
        self,
        user_id: UUID,
        stripe_status: str,
        event_created: int,
        *,
        tier: RevenueTier | None = None,
        monthly_price: Decimal | None = None,
    ) -> Subscription | None:
        """Reconcile local subscription from a Stripe event (#482).

        Monotonic guard: events with ``created`` older than the last
        applied event are ignored (stale retries). ``stripe_status`` maps
        to our FSM:
          - "active" -> ACTIVE
          - "canceled" / "unpaid" / "incomplete_expired" -> CANCELLED

        On a transition to ACTIVE the tier and price are restored from the
        Stripe subscription item (``tier`` / ``monthly_price``), defaulting to
        SVOD at its list price, the only paid subscription tier. Without this a
        re-activated subscriber stayed on the AVOD/0.00 a cancel had set (#1343).
        """
        # Lock the row so the guard below and the write are one atomic step:
        # a concurrent event for the same user waits here, then re-reads the
        # committed timestamp, so an older event can never overwrite a newer one.
        sub = await self.sub_repo.get_by_user_for_update(user_id)
        if not sub:
            return None
        if sub.last_stripe_event_ts is not None and event_created < sub.last_stripe_event_ts:
            self._logger.warning(
                "Ignoring stale Stripe event for user %s: event_created=%d < last_applied=%d",
                user_id,
                event_created,
                sub.last_stripe_event_ts,
            )
            return sub

        target: SubscriptionStatus | None = None
        if stripe_status == "active":
            target = SubscriptionStatus.ACTIVE
        elif stripe_status in {"canceled", "unpaid", "incomplete_expired"}:
            target = SubscriptionStatus.CANCELLED
        if target is None:
            return sub

        if sub.status != target:
            validate_transition(sub.status, target, SUBSCRIPTION_TRANSITIONS, context="stripe_sync")
            sub.status = target
            sub.is_active = target == SubscriptionStatus.ACTIVE
            if target == SubscriptionStatus.ACTIVE:
                restored = tier if tier is not None else RevenueTier.SVOD
                sub.tier = restored
                sub.monthly_price = (
                    monthly_price if monthly_price is not None else TIER_PRICES[restored]
                )
                sub.cancelled_at = None
            if target == SubscriptionStatus.CANCELLED:
                sub.cancelled_at = naive_utc_now()
                sub.tier = RevenueTier.AVOD
                sub.monthly_price = Decimal("0.00")
        sub.last_stripe_event_ts = event_created
        await self.sub_repo.session.flush()
        return sub

    async def process_refund(
        self,
        refund_id: str,
        charge_id: str,
        amount: Decimal,
        currency: str,
        *,
        invoice_id: UUID | None = None,
        user_id: UUID | None = None,
        reason: str | None = None,
        payment_intent_id: str | None = None,
        stripe_invoice_id: str | None = None,
    ) -> Refund:
        validate_currency(currency)
        # Held until this transaction ends, so a concurrent delivery of the same
        # refund waits here and then sees the committed row below instead of
        # applying the refund to the invoice a second time.
        await self.refund_repo.lock_refund_id(refund_id)
        existing = await self.refund_repo.get_by_refund_id(refund_id)
        if existing:
            return existing
        authoritative_amount = None
        authoritative_currency = None
        authoritative_charge = charge_id or None
        authoritative_pi = payment_intent_id
        authoritative_stripe_invoice = stripe_invoice_id
        try:
            stripe_refund = StripeClient.retrieve_refund(refund_id)
            if stripe_refund:
                amt = stripe_refund.get("amount")
                cur = stripe_refund.get("currency")
                if amt is not None and cur:
                    acur = str(cur).upper()
                    try:
                        validate_currency(acur)
                        authoritative_currency = acur
                        authoritative_amount = from_minor_units(int(amt), acur)
                    except Exception:
                        pass
                if stripe_refund.get("charge"):
                    authoritative_charge = str(stripe_refund.get("charge"))
                if stripe_refund.get("payment_intent"):
                    authoritative_pi = str(stripe_refund.get("payment_intent"))
                if authoritative_amount is not None and authoritative_currency is not None:
                    if authoritative_amount != amount or authoritative_currency != currency.upper():
                        self._logger.warning(
                            "Refund %s amount mismatch webhook %s %s vs stripe %s %s",
                            refund_id,
                            amount,
                            currency,
                            authoritative_amount,
                            authoritative_currency,
                        )
                        refund = await self.refund_repo.create(
                            refund_id=refund_id,
                            charge_id=authoritative_charge or charge_id,
                            amount=amount,
                            currency=currency,
                            invoice_id=None,
                            user_id=user_id,
                            reason=reason,
                            status=RefundStatus.PENDING_REVIEW,
                        )
                        return refund
                    amount = authoritative_amount
                    currency = authoritative_currency
        except StripeError:
            pass
        except Exception:
            pass
        resolved_invoice = None
        resolved_invoice_id = None
        if resolved_invoice_id is None:
            if authoritative_stripe_invoice:
                try:
                    inv = await self.inv_repo.get_by_stripe_invoice_id(authoritative_stripe_invoice)
                    if inv:
                        resolved_invoice = inv
                        resolved_invoice_id = inv.id
                except Exception:
                    pass
            if resolved_invoice_id is None and authoritative_pi:
                try:
                    pur = await self.purchase_repo.get_by_stripe_payment_intent_id(authoritative_pi)
                    if pur:
                        inv = await self.inv_repo.get_by_purchase_id(pur.id)
                        if inv:
                            resolved_invoice = inv
                            resolved_invoice_id = inv.id
                except Exception:
                    pass
            if resolved_invoice_id is None and authoritative_charge:
                try:
                    charge_obj = StripeClient.retrieve_charge(authoritative_charge)
                    if charge_obj:
                        ci = charge_obj.get("invoice")
                        cpi = charge_obj.get("payment_intent")
                        if ci and resolved_invoice_id is None:
                            try:
                                inv = await self.inv_repo.get_by_stripe_invoice_id(str(ci))
                                if inv:
                                    resolved_invoice = inv
                                    resolved_invoice_id = inv.id
                            except Exception:
                                pass
                            if ci:
                                authoritative_stripe_invoice = str(ci)
                        if cpi:
                            authoritative_pi = str(cpi)
                            if resolved_invoice_id is None:
                                try:
                                    pur = await self.purchase_repo.get_by_stripe_payment_intent_id(
                                        str(cpi)
                                    )
                                    if pur:
                                        inv = await self.inv_repo.get_by_purchase_id(pur.id)
                                        if inv:
                                            resolved_invoice = inv
                                            resolved_invoice_id = inv.id
                                except Exception:
                                    pass
                except StripeError:
                    pass
                except Exception:
                    pass
            if resolved_invoice_id is None and authoritative_pi:
                try:
                    pur = await self.purchase_repo.get_by_stripe_payment_intent_id(authoritative_pi)
                    if pur:
                        inv = await self.inv_repo.get_by_purchase_id(pur.id)
                        if inv:
                            resolved_invoice = inv
                            resolved_invoice_id = inv.id
                except Exception:
                    pass
        if resolved_invoice_id is None and invoice_id is not None:
            # Stripe linkage unavailable (a routine Stripe degradation) — fall
            # back to the caller-supplied local invoice rather than stranding a
            # settled refund in PENDING_REVIEW with no invoice to apply against.
            resolved_invoice = await self.inv_repo.get(invoice_id)
            if resolved_invoice is not None:
                resolved_invoice_id = resolved_invoice.id
        if resolved_invoice is None:
            refund = await self.refund_repo.create(
                refund_id=refund_id,
                charge_id=authoritative_charge or charge_id,
                amount=amount,
                currency=currency,
                invoice_id=None,
                user_id=user_id,
                reason=reason,
                status=RefundStatus.PENDING_REVIEW,
            )
            self._logger.warning(
                "Refund %s pending review: unresolved invoice charge=%s pi=%s",
                refund_id,
                authoritative_charge,
                authoritative_pi,
            )
            return refund
        if invoice_id is not None and invoice_id != resolved_invoice_id:
            refund = await self.refund_repo.create(
                refund_id=refund_id,
                charge_id=authoritative_charge or charge_id,
                amount=amount,
                currency=currency,
                invoice_id=None,
                user_id=user_id,
                reason=reason,
                status=RefundStatus.PENDING_REVIEW,
            )
            self._logger.warning(
                "Refund %s pending review: supplied invoice %s does not match"
                " Stripe-linked invoice %s",
                refund_id,
                invoice_id,
                resolved_invoice_id,
            )
            return refund
        if resolved_invoice.currency.upper() != currency.upper():
            refund = await self.refund_repo.create(
                refund_id=refund_id,
                charge_id=authoritative_charge or charge_id,
                amount=amount,
                currency=currency,
                invoice_id=resolved_invoice_id,
                user_id=user_id,
                reason=reason,
                status=RefundStatus.PENDING_REVIEW,
            )
            self._logger.warning(
                "Refund %s pending review: currency mismatch invoice=%s refund=%s",
                refund_id,
                resolved_invoice.currency,
                currency,
            )
            return refund
        # ``resolved_invoice`` is non-None from the guard above, and every branch
        # that sets it also sets ``resolved_invoice_id`` to its id. Reading the id
        # off the invoice keeps the two from drifting apart and needs no extra
        # narrowing of the parallel optional.
        applied = await self.refund_repo.apply_to_invoice(resolved_invoice.id, amount)
        status = RefundStatus.PROCESSED if applied else RefundStatus.REJECTED
        if status == RefundStatus.REJECTED:
            self._logger.warning(
                "Refund %s rejected: would exceed invoice %s amount %s",
                refund_id,
                resolved_invoice_id,
                amount,
            )
        refund = await self.refund_repo.create(
            refund_id=refund_id,
            charge_id=authoritative_charge or charge_id,
            amount=amount,
            currency=currency,
            invoice_id=resolved_invoice_id,
            user_id=user_id,
            reason=reason,
            status=status,
        )
        return refund

    # -----------------------------------------------------------------------
    # Sustenance Engine — Floor
    # -----------------------------------------------------------------------

    async def get_floor(self, region_code: str):
        """Fetch the living-wage floor for a region (admin-editable)."""
        return await self.floor_repo.get_by_region(region_code)

    async def list_floors(self):
        """List all regional floor configurations."""
        return await self.floor_repo.list_all()

    # -----------------------------------------------------------------------
    # Sustenance Engine — Creator Pool
    # -----------------------------------------------------------------------

    async def get_pool_status(self):
        """Get the latest Creator Pool entry (balance / redistribution status)."""
        return await self.pool_repo.get_latest()

    async def accrue_pool(
        self,
        cycle_start: datetime,
        cycle_end: datetime,
        net_revenue: Decimal,
    ) -> CreatorPoolEntry:
        """Accrue a Creator Pool entry for a payout cycle.

        15% of net revenue flows into the pool. Actual redistribution to
        below-floor creators happens in the creators-service; this method
        just records the pool contribution.
        """
        pool_pct = CREATOR_POOL_PERCENTAGE
        entry = await self.pool_repo.create_entry(
            cycle_start,
            cycle_end,
            net_revenue,
            pool_pct,
        )
        return entry

    # -----------------------------------------------------------------------
    # Sustenance Engine — Milestone-Tranched Funding
    # -----------------------------------------------------------------------

    async def create_milestone(
        self,
        creator_id: UUID,
        project_title: str,
        total_commitment: Decimal,
        caller_id: UUID | None = None,
        caller_is_admin: bool = False,
    ) -> Milestone:
        """Create a milestone commitment with 4 tranches (10/20/30/40%).

        All tranches start as LOCKED. They are released one at a time as
        milestones are verified.
        """
        if caller_id is None:
            raise MilestoneAuthorizationError("caller identity required")
        if caller_id != creator_id and not caller_is_admin:
            raise MilestoneAuthorizationError(
                "not authorized to create milestone for another creator"
            )
        return await self.milestone_repo.create(creator_id, project_title, total_commitment)

    async def release_tranche(
        self,
        milestone_id: UUID,
        tranche_number: int,
        caller_id: UUID | None = None,
        caller_is_admin: bool = False,
    ) -> MilestoneTranche:
        """Release a specific tranche after its milestone has been verified.

        Tranche must be in LOCKED status and the milestone must not be
        KILLED. On release, a corresponding payout accrual is created.
        """
        if caller_id is None or not caller_is_admin:
            raise MilestoneAuthorizationError("admin privileges required")
        # Lock the parent row before checking any status (#1142): a concurrent
        # kill_milestone must either finish first (and be seen here) or wait.
        milestone = await self.milestone_repo.get_for_update(milestone_id)
        if not milestone:
            raise BillingError(f"Milestone {milestone_id} not found")
        if milestone.status == MilestoneStatus.KILLED:
            raise MilestoneKillError("Cannot release tranches on a killed milestone")

        tranches = await self.milestone_repo.get_tranches_for_update(milestone_id)
        tranche = next((t for t in tranches if t.tranche_number == tranche_number), None)
        if not tranche:
            raise BillingError(f"Tranche {tranche_number} not found for milestone {milestone_id}")

        validate_transition(
            tranche.status, TrancheStatus.RELEASED, TRANCHE_TRANSITIONS, context="release_tranche"
        )
        tranche.status = TrancheStatus.RELEASED
        tranche.released_at = naive_utc_now()

        idem_key = f"tranche:{milestone_id}:{tranche_number}"
        validate_currency("USD")
        await self.payout_repo.accrue(
            creator_id=milestone.creator_id,
            amount=tranche.amount,
            currency="USD",
            idempotency_key=idem_key,
            cycle_start=milestone.created_at,
            cycle_end=naive_utc_now(),
            breakdown={"type": "milestone_tranche", "tranche_number": tranche_number},
        )
        return tranche

    async def kill_milestone(
        self,
        milestone_id: UUID,
        caller_id: UUID | None = None,
        caller_is_admin: bool = False,
    ) -> Milestone:
        """Kill a milestone: revert all unreleased tranches to the Creator Pool.

        Already-released tranches are NOT clawed back — only LOCKED ones
        revert. The reverted funds become available for redistribution in
        the next pool cycle.
        """
        if caller_id is None or not caller_is_admin:
            raise MilestoneAuthorizationError("admin privileges required")
        milestone = await self.milestone_repo.get_for_update(milestone_id)
        if not milestone:
            raise BillingError(f"Milestone {milestone_id} not found")

        milestone.status = MilestoneStatus.KILLED

        tranches = await self.milestone_repo.get_tranches_for_update(milestone_id)
        now = naive_utc_now()
        for tranche in tranches:
            if tranche.status == TrancheStatus.LOCKED:
                tranche.status = TrancheStatus.REVERTED
                tranche.reverted_at = now

        return milestone

    # -----------------------------------------------------------------------
    # Payout Ledger
    # -----------------------------------------------------------------------

    async def get_payout_history(self, creator_id: UUID):
        """Get all payout ledger entries for a creator."""
        return await self.payout_repo.get_by_creator(creator_id)

    async def accrue_payout(
        self,
        creator_id: UUID,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        cycle_start: datetime,
        cycle_end: datetime,
        breakdown: dict | None = None,
    ) -> PayoutLedger:
        """Accrue a creator payout, idempotently.

        If a payout with the same idempotency_key already exists with
        the same amount, the existing entry is returned (safe retry).
        If it exists with a DIFFERENT amount, that's a conflict.
        Currency validated against ISO-4217 allowlist.
        """
        validate_currency(currency)
        existing = await self.payout_repo.get_by_idempotency_key(idempotency_key)
        if existing:
            if existing.amount != amount:
                raise DuplicatePayoutError(
                    f"Payout {idempotency_key} already exists with amount "
                    f"{existing.amount}, cannot re-accrue as {amount}"
                )
            return existing  # Idempotent retry — safe.

        return await self.payout_repo.accrue(
            creator_id=creator_id,
            amount=amount,
            currency=currency,
            idempotency_key=idempotency_key,
            cycle_start=cycle_start,
            cycle_end=cycle_end,
            breakdown=breakdown,
        )

    # -----------------------------------------------------------------------
    # Transaction management (single commit per operation, #211)
    # -----------------------------------------------------------------------

    async def commit(self) -> None:
        """Commit the current transaction."""
        await self.webhook_events_repo.session.commit()

    async def rollback(self) -> None:
        """Rollback the current transaction."""
        await self.webhook_events_repo.session.rollback()

    # -----------------------------------------------------------------------
    # Creator share calculation
    # -----------------------------------------------------------------------

    @staticmethod
    def calculate_creator_share(svod_revenue: Decimal) -> Decimal:
        """Calculate the minimum creator share from SVOD revenue.

        The >=55% creator share is a contractual floor, not a cap.
        This method computes the floor; actual payouts may be higher
        when the Creator Pool top-up is applied.
        """
        return svod_revenue * CREATOR_SHARE_PERCENTAGE
