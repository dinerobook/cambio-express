"""Account notifications Service.

Per-user boolean toggles plus ``*_applies`` predicates that gate
which toggles render as interactive vs. greyed-out informational
on the SPA — keeps the UI honest about which channels actually
apply to the current role + store state.
"""
from typing import Any, Optional

from sqlalchemy.orm import Session

from api.Modules.Auth.Models import User
from api.Modules.Notifications.Services.new_sign_in import wants_new_sign_in


def holds_at_own_store(user: User, *boxes: tuple[str, str]) -> bool:
    """True when ``user`` is an Admin who holds every one of ``boxes``
    at their own store: the people a store alert is sent to
    (``store_email_recipients``; who else gets alerts is the owner's
    call). The superadmin holds everything."""
    if (user.role or "") == "superadmin":
        return True
    if user.store_id is None or (user.role or "") != "admin":
        return False
    from api.Core.Permissions import resolve_user_grants
    held = resolve_user_grants(int(user.id), str(user.role or ""), int(user.store_id))
    return all(b in held for b in boxes)


# Which box makes each store alert relevant. The same boxes pick its
# recipients (``Notifications/Services/recipients.py``).
TRIAL_ALERT_BOXES = (("billing", "update"),)
LOCKED_DAY_ALERT_BOXES = (("daily_book", "update"), ("day_lock", "update"))
DAILY_SUMMARY_ALERT_BOXES = (("reports", "read"),)
MISSED_SHIFTS_ALERT_BOXES = (("payroll", "update"),)
HIGH_VARIANCE_ALERT_BOXES = (("reports", "read"),)
STORE_OFFLINE_ALERT_BOXES = (("register_connection", "update"),)


def trial_toggle_applies(db: Session, user: User) -> bool:
    """True when this user holds Billing at a store currently in
    trial (``active`` / ``expiring_soon`` / ``grace``)."""
    if user.store_id is None:
        return False
    if not holds_at_own_store(user, *TRIAL_ALERT_BOXES):
        return False
    from api.Modules.Billing.Services import get_trial_status
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, user.store_id)
    if store is None:
        return False
    return get_trial_status(store) in ("active", "expiring_soon", "grace")


def locked_day_digest_applies(user: User) -> bool:
    """True for whoever holds Daily book Edit and Lock / unlock days
    at their store: the people the digest is sent to
    (``store_email_recipients``)."""
    return holds_at_own_store(user, *LOCKED_DAY_ALERT_BOXES)


def daily_summary_applies(user: User) -> bool:
    """True for whoever holds Reports at their store."""
    return holds_at_own_store(user, *DAILY_SUMMARY_ALERT_BOXES)


def get_notifications_payload(db: Session, user: User) -> dict[str, Any]:
    """Return the GET payload for the notifications page."""
    return {
        "notify_trial_reminders":    bool(user.notify_trial_reminders),
        "notify_announcement_email": bool(user.notify_announcement_email),
        "notify_locked_day_digest":  bool(user.notify_locked_day_digest),
        "notify_daily_summary":      bool(user.notify_daily_summary),
        "notify_trial_reminders_push":   bool(
            getattr(user, "notify_trial_reminders_push", True),
        ),
        "notify_announcement_push":      bool(
            getattr(user, "notify_announcement_push", True),
        ),
        "notify_locked_day_digest_push": bool(
            getattr(user, "notify_locked_day_digest_push", True),
        ),
        "notify_daily_summary_push":     bool(
            getattr(user, "notify_daily_summary_push", True),
        ),
        # Support-ticket updates apply to every role — anyone can
        # file a ticket, so the toggle is always interactive.
        "notify_ticket_updates":      bool(
            getattr(user, "notify_ticket_updates", True),
        ),
        "notify_ticket_updates_push": bool(
            getattr(user, "notify_ticket_updates_push", True),
        ),
        "ticket_updates_applies":     True,
        # New sign-in alert: every role can switch it on; off until
        # they do.
        "notify_new_sign_in":         wants_new_sign_in(user, "email"),
        "notify_new_sign_in_push":    wants_new_sign_in(user, "push"),
        "trial_toggle_applies":      trial_toggle_applies(db, user),
        "locked_day_digest_applies": locked_day_digest_applies(user),
        "daily_summary_applies":     daily_summary_applies(user),
        "notify_high_variance":      bool(
            getattr(user, "notify_high_variance", False),
        ),
        "notify_high_variance_push": bool(
            getattr(user, "notify_high_variance_push", False),
        ),
        "notify_store_offline":      bool(
            getattr(user, "notify_store_offline", False),
        ),
        "notify_store_offline_push": bool(
            getattr(user, "notify_store_offline_push", False),
        ),
        "high_variance_applies":     holds_at_own_store(user, *HIGH_VARIANCE_ALERT_BOXES),
        "store_offline_applies":     holds_at_own_store(user, *STORE_OFFLINE_ALERT_BOXES),
        "billing_box":               holds_at_own_store(user, *TRIAL_ALERT_BOXES),
        "role":                      user.role or "",
    }


def update_notifications(
    db: Session, user: User, *,
    notify_trial_reminders:        Optional[bool] = None,
    notify_announcement_email:     Optional[bool] = None,
    notify_locked_day_digest:      Optional[bool] = None,
    notify_daily_summary:          Optional[bool] = None,
    notify_trial_reminders_push:   Optional[bool] = None,
    notify_announcement_push:      Optional[bool] = None,
    notify_locked_day_digest_push: Optional[bool] = None,
    notify_daily_summary_push:     Optional[bool] = None,
    notify_high_variance:          Optional[bool] = None,
    notify_high_variance_push:     Optional[bool] = None,
    notify_store_offline:          Optional[bool] = None,
    notify_store_offline_push:     Optional[bool] = None,
    notify_ticket_updates:         Optional[bool] = None,
    notify_ticket_updates_push:    Optional[bool] = None,
    notify_new_sign_in:            Optional[bool] = None,
    notify_new_sign_in_push:       Optional[bool] = None,
) -> None:
    """Apply changes. None = don't touch. Caller commits.

    No validation — booleans only. Pydantic enforces type at the
    boundary; a non-bool gets rejected with 422 before reaching
    this layer."""
    if notify_trial_reminders is not None:
        setattr(user, "notify_trial_reminders", bool(notify_trial_reminders))
    if notify_announcement_email is not None:
        setattr(user, "notify_announcement_email", bool(notify_announcement_email))
    if notify_locked_day_digest is not None:
        setattr(user, "notify_locked_day_digest", bool(notify_locked_day_digest))
    if notify_daily_summary is not None:
        setattr(user, "notify_daily_summary", bool(notify_daily_summary))
    if notify_trial_reminders_push is not None:
        setattr(user, "notify_trial_reminders_push", bool(notify_trial_reminders_push))
    if notify_announcement_push is not None:
        setattr(user, "notify_announcement_push", bool(notify_announcement_push))
    if notify_locked_day_digest_push is not None:
        setattr(user, "notify_locked_day_digest_push", bool(notify_locked_day_digest_push))
    if notify_daily_summary_push is not None:
        setattr(user, "notify_daily_summary_push", bool(notify_daily_summary_push))
    if notify_high_variance is not None:
        setattr(user, "notify_high_variance", bool(notify_high_variance))
    if notify_high_variance_push is not None:
        setattr(user, "notify_high_variance_push", bool(notify_high_variance_push))
    if notify_store_offline is not None:
        setattr(user, "notify_store_offline", bool(notify_store_offline))
    if notify_store_offline_push is not None:
        setattr(user, "notify_store_offline_push", bool(notify_store_offline_push))
    if notify_ticket_updates is not None:
        setattr(user, "notify_ticket_updates", bool(notify_ticket_updates))
    if notify_ticket_updates_push is not None:
        setattr(user, "notify_ticket_updates_push", bool(notify_ticket_updates_push))
    if notify_new_sign_in is not None:
        setattr(user, "notify_new_sign_in", bool(notify_new_sign_in))
    if notify_new_sign_in_push is not None:
        setattr(user, "notify_new_sign_in_push", bool(notify_new_sign_in_push))
    db.flush()
