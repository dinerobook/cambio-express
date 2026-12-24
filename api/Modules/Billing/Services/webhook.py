"""Stripe webhook signature verification + event-shape helpers.

The Flask `/webhooks/stripe` route now delegates almost everything
to this module:
  - `verify_webhook_signature` — pure HMAC + JSON parse.
  - `derive_plan_from_price`   — Price ID → (plan, billing_cycle).
  - `known_plan_from_price`    — the same, or None for a price we
                                 don't sell (no fallback guess).
  - `handle_stripe_event`      — dispatch + per-event side-effects
                                 across Billing.Services.

The route keeps the HTTP request/response wiring + the
`WebhookEvent` log-row writes (those are HTTP-facing concerns —
the route owns the response status, the Service owns the
business logic).
"""
import logging

import stripe
from sqlalchemy.orm import Session

from api.Modules.Billing.Models import Store
from api.Modules.Billing.Services.cancellation import (
    clear_comp_state,
    DEFAULT_RETENTION_DAYS,
    apply_subscription_cancelled,
    clear_cancellation_state,
    find_store_by_subscription_id,
)
from api.Modules.Billing.Services.checkout import resolve_price_ids
from api.Modules.Billing.Services.store_state import store_has_paid_plan
from api.Modules.Billing.Services.referrals import (
    apply_pending_referral_credits,
    ensure_referral_code,
)
from typing import Any


logger = logging.getLogger(__name__)


class InvalidWebhookSignatureError(Exception):
    """Stripe rejected the payload signature OR the JSON couldn't
    parse. Caller logs the delivery as `signature_err` and 400s."""


def verify_webhook_signature(
    payload: bytes, sig_header: str, secret: str,
) -> dict[str, Any]:
    """Verify the Stripe-Signature header against `payload` using
    `secret`. Returns the parsed event (dict). Raises
    InvalidWebhookSignatureError when the signature doesn't match
    or the body isn't valid JSON.

    The underlying Stripe / ValueError exception is preserved on
    `__cause__` for logging.
    """
    if not secret:
        raise InvalidWebhookSignatureError("Webhook secret not configured")
    try:
        event: dict[str, Any] = stripe.Webhook.construct_event(  # type: ignore[no-untyped-call]
            payload, sig_header, secret,
        )
        return event
    except (ValueError, stripe.error.SignatureVerificationError) as e:  # type: ignore[attr-defined]
        raise InvalidWebhookSignatureError(str(e)) from e


def known_plan_from_price(price_id: str) -> tuple[str, str] | None:
    """Map a Stripe Price ID to `(plan, billing_cycle)`, or None when
    it is not one of the four Price IDs configured for checkout.

    `basic_yearly` -> `("basic", "yearly")`; `pro` -> `("pro",
    "monthly")`. No guessing: a plan CHANGE must never be made from a
    price we don't recognise.
    """
    if not price_id:
        return None
    for key, configured in resolve_price_ids().items():
        if configured and configured == price_id:
            if key.endswith("_yearly"):
                return key.removesuffix("_yearly"), "yearly"
            return key, "monthly"
    return None


def derive_plan_from_price(
    price_id: str,
) -> tuple[str, str]:
    """Map a Stripe Price ID to `(plan, billing_cycle)`.

    Plan tier:
      basic / basic_yearly → "basic"
      pro / pro_yearly     → "pro"
      anything else        → "pro" (safer fallback than "inactive";
                                    granted features the user paid for)

    Billing cycle:
      basic_yearly / pro_yearly → "yearly"
      everything else            → "monthly"

    Both fields are derived from the same Price ID lookup so they
    can't drift between the plan flip and the cycle flip.
    """
    return known_plan_from_price(price_id) or ("pro", "monthly")


def handle_stripe_event(
    db: Session, event: dict[str, Any], *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
) -> None:
    """Dispatch a verified Stripe event to the right per-event
    flow. Mutates the DB; commits.

    Handled events:
      - `checkout.session.completed`:
          flip the referee store onto its new plan, store Stripe
          customer/subscription IDs, clear any cancellation state,
          mint the store's own referral code, and apply pending
          referee credits if the store was referred.
      - `customer.subscription.updated`:
          the customer switched plan or cadence in the Stripe
          Billing Portal (Pro monthly -> Pro yearly, Basic -> Pro);
          re-read the plan and cycle from the live subscription so
          the store's plan, label and price follow what Stripe
          bills.
      - `customer.subscription.deleted`:
          mark the store inactive + start the retention countdown.
      - `financial_connections.account.refreshed_transactions`:
          Stripe has new bank transactions for a connected account;
          pull them in for its store (BankSync `sync_after_stripe_
          refresh`). The bank feed's only automatic trigger.
      - `financial_connections.account.refreshed_balance`:
          the balance the bank sync asked for is ready; save it on
          its day (BankSync `save_refreshed_balance`).

    Anything else is a no-op (Stripe still gets a 200 from the
    route — that's fine, we log it as "ok" upstream).

    The function deliberately swallows referral-side errors and
    Subscription.retrieve failures so a single non-critical
    Stripe glitch can't roll back the plan flip itself.

    Raises any other exception so the caller can log it as
    `processing_err` on the WebhookEvent row.
    """
    event_type = event.get("type", "")

    if event_type == "checkout.session.completed":
        _handle_checkout_session_completed(db, event)
    elif event_type == "customer.subscription.updated":
        _handle_subscription_updated(db, event)
    elif event_type == "customer.subscription.deleted":
        _handle_subscription_deleted(db, event, retention_days=retention_days)
    elif event_type == "financial_connections.account.refreshed_transactions":
        from api.Modules.BankSync.Services.sync import sync_after_stripe_refresh
        obj = (event.get("data") or {}).get("object") or {}
        if obj.get("id"):
            sync_after_stripe_refresh(db, str(obj["id"]))
    elif event_type == "financial_connections.account.refreshed_balance":
        from api.Modules.BankSync.Services.balances import save_refreshed_balance
        obj = (event.get("data") or {}).get("object") or {}
        if obj.get("id"):
            save_refreshed_balance(db, obj)
    # Other event types: accepted by the route, no-op here.


def _handle_checkout_session_completed(
    db: Session, event: dict[str, Any],
) -> None:
    """Returning customer or first-time checkout completed: flip
    the store onto the paid plan, persist Stripe IDs, clear any
    retention timer, run the referral flow."""
    obj = event["data"]["object"]
    store_id = obj.get("metadata", {}).get("store_id")
    if not store_id:
        return
    store = db.get(Store, int(store_id))
    if store is None:
        return

    sub_id = obj.get("subscription", "")
    customer_id = obj.get("customer", "")

    # Plan + billing-cycle: prefer the Subscription's actual price
    # ID, fall back to "pro / monthly" if Stripe is unreachable so
    # the user isn't locked out for an outage.
    try:
        sub = stripe.Subscription.retrieve(sub_id)
        price_id = sub["items"]["data"][0]["price"]["id"]
        plan_val, cycle_val = derive_plan_from_price(price_id)
        setattr(store, "plan", plan_val)
        setattr(store, "billing_cycle", cycle_val)
    except Exception as e:
        logger.error("Stripe sub retrieve error: %s", e)
        setattr(store, "plan", "pro")
        setattr(store, "billing_cycle", "monthly")

    setattr(store, "stripe_customer_id", customer_id)
    setattr(store, "stripe_subscription_id", sub_id)

    # Returning customer: clear cancellation + retention timer +
    # trial-reminder dedup flag. Idempotent on first-time
    # subscribers. A comped store that checks out is paying now.
    clear_cancellation_state(store)
    clear_comp_state(store)

    # Referral flow: mint the referrer's own code so they get the
    # topbar crown immediately, and apply any pending referee
    # credit from the code they signed up with. Wrapped because a
    # referral hiccup must NEVER block the plan flip.
    try:
        ensure_referral_code(db, store)
        apply_pending_referral_credits(db, store)
    except Exception as e:
        logger.warning("referral hook error for store %s: %s", store.id, e)

    db.commit()


# Subscription states that still bill the customer for its price.
# `canceled` / `incomplete_expired` belong to the deleted event;
# `incomplete` / `unpaid` never (or no longer) pay for the price.
_BILLING_STATUSES = ("active", "trialing", "past_due")


def _handle_subscription_updated(
    db: Session, event: dict[str, Any],
) -> None:
    """Plan or cadence changed in the Billing Portal: follow Stripe.

    Before this handler the event was ignored, so a store that moved
    from Pro monthly to Pro yearly in the portal kept
    `billing_cycle = "monthly"` and its subscription and Subscribe
    pages went on calling it "Pro, $45 / month".

    The LIVE subscription is read rather than the event's snapshot:
    Stripe does not promise delivery order, and an older `updated`
    event arriving late must not put the store back on its old plan.
    Every doubt leaves the store exactly as it is:
      - no store for the subscription (another Stripe mode);
      - a comped store (the superadmin owns its plan, `end_comp`
        re-derives it);
      - a store not on a paid plan (checkout / cancellation own
        those moves);
      - Stripe unreachable, a non-billing status, or a price we
        don't sell (no "pro" guess here, unlike checkout: the
        customer already has access).
    """
    sub_id = (event.get("data") or {}).get("object", {}).get("id", "")
    if not sub_id:
        return
    store = find_store_by_subscription_id(db, sub_id)
    if store is None:
        return
    if store.comped_at is not None or not store_has_paid_plan(store):
        return
    try:
        sub = stripe.Subscription.retrieve(sub_id)
        status = sub["status"]
        price_id = sub["items"]["data"][0]["price"]["id"]
    except Exception as e:
        logger.error("Stripe sub retrieve error on update %s: %s", sub_id, e)
        return
    if status not in _BILLING_STATUSES:
        return
    derived = known_plan_from_price(price_id)
    if derived is None:
        logger.warning(
            "subscription %s moved to unknown price %s; plan left as is",
            sub_id, price_id,
        )
        return
    if (store.plan, store.billing_cycle) == derived:
        return
    store.plan, store.billing_cycle = derived
    db.commit()


def _handle_subscription_deleted(
    db: Session, event: dict[str, Any], *, retention_days: int,
) -> None:
    """Subscription cancellation: mark the store inactive, set the
    retention countdown."""
    sub_id = event["data"]["object"].get("id", "")
    store = find_store_by_subscription_id(db, sub_id)
    if store is None:
        return
    apply_subscription_cancelled(store, retention_days=retention_days)
    db.commit()
