"""Subscription cancellation Service.

Pure-function helpers for the subscription-cancellation +
return-customer reactivation paths.

Two flows:
  - Stripe `customer.subscription.deleted` webhook → mark store
    inactive + start the retention timer.
  - Stripe `checkout.session.completed` webhook (returning
    customer) → clear the retention timer + cancellation timestamp
    so the store reactivates cleanly.

Per CLAUDE.md invariant #4: data retention timer is 180 days.
The store retains its DB rows for that window; the
`flask purge-expired-stores` CLI deletes them when the timer expires.
"""
from datetime import timedelta

from sqlalchemy.orm import Session

from api.Modules.Billing.Models import Store
from api.Core.Clock import utc_now


# Default retention window after a paid subscription is cancelled.
# Mirrors the legacy `DATA_RETENTION_DAYS` module constant.
DEFAULT_RETENTION_DAYS = 180


def find_store_by_subscription_id(
    db: Session, subscription_id: str,
) -> Store | None:
    """Look up the Store that owns a given Stripe subscription_id.
    Returns None when no Store matches (e.g. a webhook for a
    subscription created in a sandbox that hasn't synced)."""
    if not subscription_id:
        return None
    return (
        db.query(Store)
          .filter(Store.stripe_subscription_id == subscription_id)
          .first()
    )


def apply_subscription_cancelled(
    store: Store, *, retention_days: int = DEFAULT_RETENTION_DAYS,
) -> None:
    """Mark `store` as cancelled. Sets:
      - plan = "inactive"
      - billing_cycle = ""
      - stripe_subscription_id = ""
      - canceled_at = now
      - data_retention_until = now + retention_days

    Caller commits.

    Idempotent — and the retention clock counts from the FIRST
    cancellation. Stripe retries `customer.subscription.deleted`
    aggressively (any non-2xx, plus periodic redelivery), so a naive
    re-stamp would push `data_retention_until` forward on every
    duplicate: a store cancelled 170 days ago would get a fresh
    180-day window each time Stripe re-sends, and the purge cron
    would never catch it. We therefore only stamp `canceled_at` +
    `data_retention_until` while the clock isn't already running
    (`data_retention_until is None`). A returning customer runs
    `clear_cancellation_state()` which resets it to None, so a later
    re-cancel stamps a fresh window correctly. The terminal plan /
    billing fields are always re-applied (harmless when repeated).

    A store whose clock the superadmin paused ("Keep this store's
    data", `pause_retention_clock`) keeps `canceled_at` and has no
    `data_retention_until`; a redelivered webhook must not restart
    the clock the superadmin stopped, so the stamp also needs
    `canceled_at` empty.
    """
    if store.comped_at is not None:
        # The superadmin is carrying this store; the Stripe
        # subscription ending (it was paused anyway) changes nothing
        # about what the store may use. Drop the dead id only.
        store.stripe_subscription_id = ""
        return
    store.plan = "inactive"
    store.billing_cycle = ""
    store.stripe_subscription_id = ""
    if store.data_retention_until is None and store.canceled_at is None:
        now = utc_now()
        store.canceled_at = now
        store.data_retention_until = now + timedelta(days=retention_days)


def start_lapsed_trial_clock(
    store: Store, *, retention_days: int = DEFAULT_RETENTION_DAYS,
) -> bool:
    """A trial whose trial and grace both ran out, and that never
    subscribed, is treated as a store that stopped (owner,
    2026-12-18: a lapsed trial gets the data-deletion clock too):
    plan "inactive", ``canceled_at`` now, data deleted
    ``retention_days`` from now. The clock counts from the day it is
    stamped, never from the old grace end, so a trial that lapsed long
    ago still gets the full window. Returns True when it stamped.

    Same guard as a cancellation: only while neither ``canceled_at``
    nor ``data_retention_until`` is set, so a store whose data the
    superadmin keeps ("Keep this store's data") is not restarted, and
    a comped store is never touched. Caller commits."""
    if store.plan != "trial" or store.comped_at is not None:
        return False
    if store.grace_ends_at is None:
        return False
    now = utc_now()
    if store.grace_ends_at > now:
        return False
    if store.data_retention_until is not None or store.canceled_at is not None:
        return False
    store.plan = "inactive"
    store.billing_cycle = ""
    store.canceled_at = now
    store.data_retention_until = now + timedelta(days=retention_days)
    return True


def pause_retention_clock(store: Store) -> None:
    """The superadmin keeps a cancelled store's data: the deletion
    date goes, so the purge leaves the store alone. `canceled_at`
    stays, so the store is still a cancellation (Recent
    cancellations, the cancellation anomaly) and the webhook guard
    above does not restart the clock. Caller commits."""
    store.data_retention_until = None


def restart_retention_clock(
    store: Store, *, retention_days: int = DEFAULT_RETENTION_DAYS,
) -> None:
    """Undo a pause: the store's data is deleted ``retention_days``
    from now (when the clock stopped is not stored, so the remaining
    time cannot be resumed). Only for a store with no plan and no
    deletion date; the caller checks. Caller commits."""
    store.data_retention_until = utc_now() + timedelta(days=retention_days)


def clear_comp_state(store: Store) -> None:
    """The store pays for itself again (a checkout completed): the
    comp marker comes off. The plan and cycle are whatever the
    caller derived from Stripe. Caller commits."""
    store.comped_at = None
    store.comp_reason = ""


def clear_cancellation_state(store: Store) -> None:
    """Returning-customer reset: clear `canceled_at` +
    `data_retention_until` so the purge job ignores the store, and
    reset the trial-reminder dedup flag so future reminders fire
    fresh.

    Called from the `checkout.session.completed` handler after the
    plan + Stripe IDs are stamped. Caller commits.
    """
    store.canceled_at = None
    store.data_retention_until = None
    # Reset the trial-reminder dedup flag too, so if this
    # subscription later lapses and a NEW trial ever begins,
    # the reminder cron sends fresh instead of no-oping.
    store.trial_reminder_sent_at = None
