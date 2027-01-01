"""Platform anomaly detector.

Surfaced on the superadmin Overview tab. Returns a list of
`{kind, severity, store, description, href}` dicts ranked by
severity so the most-urgent items float to the top.

Each rule is independent and side-effect free; the entry point
`compute_platform_anomalies(db)` is safe to call on every page
render — the underlying queries are GROUP BYs over `transfer` /
`daily_report`, both indexed on `store_id`.

Severity scale:
  "high"   — money is moving in unusual ways; admin should look now
  "medium" — something has changed; worth asking the operator about
  "low"    — informational; user-facing copy: "FYI"

New rules go here as `_anomaly_*` helpers called from
`compute_platform_anomalies` in priority order.
"""
from datetime import date, datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Core.Clock import day_label, local_today, utc_now

from api.Modules.Billing.Models import Store


# ── Quiet-store rule ───────────────────────────────────────
ANOMALY_QUIET_LOOKBACK_ACTIVE_DAYS = 30   # store was "active" if it had transfers in this window
ANOMALY_QUIET_LOOKBACK_QUIET_DAYS  = 3    # ...but none in the most recent N days
ANOMALY_QUIET_MIN_PRIOR_TRANSFERS  = 5    # ignore tiny stores so we don't yell about idle trials

# ── Over/short rule ────────────────────────────────────────
ANOMALY_OVERSHORT_LOOKBACK_DAYS    = 7
ANOMALY_OVERSHORT_MEDIUM_THRESHOLD = 100.0   # |over_short| >= this = medium
ANOMALY_OVERSHORT_HIGH_THRESHOLD   = 200.0   # |over_short| >= this = high

# ── Cancellation-spike rule ────────────────────────────────
# When the platform sees an unusual burst of paid-store
# cancellations in a short window we surface every store in
# the burst so the operator can reach out individually.
ANOMALY_CANCELLATION_LOOKBACK_HOURS = 24
ANOMALY_CANCELLATION_SPIKE_THRESHOLD = 3

# ── Password-reset-spike rule ──────────────────────────────
# Per-user: more than N reset requests in the lookback window
# is either credential stuffing or a confused operator clicking
# repeatedly — either way it surfaces.
ANOMALY_PASSWORD_RESET_LOOKBACK_HOURS = 24
ANOMALY_PASSWORD_RESET_PER_USER_THRESHOLD = 5

# Cap the result list so the overview card stays scannable.
_MAX_ANOMALIES_RETURNED = 25


def _store_href(store) -> str:
    """The store's page in the SPA, or empty string when called with
    no store."""
    if store is None:
        return ""
    return f"/superadmin/stores/{store.id}/drill"


def _store_today(store, today: date | None) -> date:
    """The day a rule measures from: ``today`` when the caller pins
    one (tests, the CLI), else the store's OWN calendar day — the
    server's UTC day is already tomorrow for a US store after about
    7pm, which made a store look a day quieter than it was."""
    if today is not None:
        return today
    return local_today(getattr(store, "timezone", None))


def _query_from(today: date | None, days: int) -> date:
    """The earliest day a rule's query must read so every store's own
    window fits: a store's day can be one behind the server's UTC
    day (US zones), so the query reaches one day further back and
    each store is then cut to its own window."""
    base = today if today is not None else utc_now().date()
    return base - timedelta(days=days + (0 if today is not None else 1))


def quiet_store_anomalies(db: Session, today: date | None = None) -> list[dict]:
    """Stores that USED to be active but have gone silent.

    Only flags stores on a paid plan or active trial — inactive /
    cancelled stores aren't anomalies. Each store is measured from
    its own day (``_store_today``).
    """
    from api.Modules.Transfers.Models import Transfer

    per_day = (
        db.query(
            Transfer.store_id,
            Transfer.send_date,
            func.count(Transfer.id),
        )
        .filter(Transfer.send_date >= _query_from(
            today, ANOMALY_QUIET_LOOKBACK_ACTIVE_DAYS,
        ))
        .group_by(Transfer.store_id, Transfer.send_date)
        .all()
    )
    if not per_day:
        return []
    days_by_store: dict[int, list[tuple[date, int]]] = {}
    for sid, day, n in per_day:
        if day is not None:
            days_by_store.setdefault(sid, []).append((day, int(n or 0)))
    stores = {
        s.id: s for s in
        db.query(Store).filter(Store.id.in_(list(days_by_store))).all()
    }
    out: list[dict] = []
    for sid, days in days_by_store.items():
        store = stores.get(sid)
        if not store or not store.is_active:
            continue
        if store.plan == "inactive":
            continue
        store_today = _store_today(store, today)
        cutoff_active = store_today - timedelta(days=ANOMALY_QUIET_LOOKBACK_ACTIVE_DAYS)
        cutoff_quiet = store_today - timedelta(days=ANOMALY_QUIET_LOOKBACK_QUIET_DAYS)
        window = [(d, n) for d, n in days if d >= cutoff_active]
        count = sum(n for _, n in window)
        if count < ANOMALY_QUIET_MIN_PRIOR_TRANSFERS:
            continue
        last_date = max(d for d, _ in window)
        if last_date >= cutoff_quiet:
            continue
        days_silent = (store_today - last_date).days
        out.append({
            "kind":        "quiet_store",
            "severity":    "medium",
            "store":       store,
            "description": (
                f"{count} transfers in the last 30 days but "
                f"none in {days_silent} days — last on "
                f"{day_label(last_date, year=False)}."
            ),
            "href":        _store_href(store),
        })
    return out


def big_over_short_anomalies(db: Session, today: date | None = None) -> list[dict]:
    """Daily reports in the last week (of the store's own days) with
    |over / short| over the threshold. Big variance = either a counting
    mistake or something worse; either way superadmin should know.
    The figure is the counted one (DailyBook `cash_counts`): a day
    still open reads as the whole drawer missing.
    """
    from api.Core.Money import to_cents
    from api.Modules.DailyBook.Models import DailyReport
    from api.Modules.DailyBook.Services import cash_counts

    since = _query_from(today, ANOMALY_OVERSHORT_LOOKBACK_DAYS)
    threshold = to_cents(ANOMALY_OVERSHORT_MEDIUM_THRESHOLD)
    stores = (
        db.query(Store)
          .filter(
              Store.is_active.is_(True),
              Store.id.in_(
                  db.query(DailyReport.store_id)
                    .filter(DailyReport.report_date >= since)
              ),
          )
          .all()
    )
    found: list[tuple[int, date, Store]] = []
    for store in stores:
        last = _store_today(store, today)
        cutoff = last - timedelta(days=ANOMALY_OVERSHORT_LOOKBACK_DAYS)
        # A day ahead of the store's own today is still listed.
        counts = cash_counts(db, store.id, cutoff, last + timedelta(days=2))
        found += [
            (cents, day, store) for day, cents in counts.figures.items()
            if abs(cents) >= threshold
        ]
    found.sort(key=lambda f: (-abs(f[0]), f[1], f[2].id))
    out: list[dict] = []
    for cents, day, store in found[:20]:
        magnitude = abs(cents) / 100.0
        out.append({
            "kind":        "big_over_short",
            "severity":    (
                "high"
                if magnitude >= ANOMALY_OVERSHORT_HIGH_THRESHOLD
                else "medium"
            ),
            "store":       store,
            "description": (
                f"Daily book on {day_label(day, year=False)}"
                f" closed ${magnitude:,.2f} {'over' if cents > 0 else 'short'}."
            ),
            "href":        _store_href(store),
        })
    return out


def cancellation_spike_anomalies(
    db: Session, now: datetime,
) -> list[dict]:
    """Stores cancelled in the last ``ANOMALY_CANCELLATION_LOOKBACK_HOURS``
    window — surfaced together when the platform count crosses the
    spike threshold.

    Three cancellations in a single day is unusual for a small SaaS
    and warrants a personal reach-out per store. Below threshold
    this rule is silent (single cancellations are normal noise).
    Returns one anomaly row per store in the burst so each name
    shows up in the operator's feed.
    """
    cutoff = now - timedelta(hours=ANOMALY_CANCELLATION_LOOKBACK_HOURS)
    recent = (
        db.query(Store)
          .filter(Store.canceled_at.isnot(None))
          .filter(Store.canceled_at >= cutoff)
          .order_by(Store.canceled_at.desc())
          .limit(50)
          .all()
    )
    total = len(recent)
    if total < ANOMALY_CANCELLATION_SPIKE_THRESHOLD:
        return []
    out: list[dict] = []
    for s in recent:
        when = f"{day_label(s.canceled_at, year=False)} {s.canceled_at:%H:%M} UTC"
        out.append({
            "kind":        "cancellation_spike",
            "severity":    "high",
            "store":       s,
            "description": (
                f"Cancelled {when} — platform saw {total} "
                f"cancellations in the last "
                f"{ANOMALY_CANCELLATION_LOOKBACK_HOURS}h."
            ),
            "href":        _store_href(s),
        })
    return out


def password_reset_spike_anomalies(
    db: Session, now: datetime,
) -> list[dict]:
    """Users with an unusually large number of password-reset
    requests in the lookback window.

    Could be credential stuffing, an account-takeover attempt, a
    failing-email-deliverability issue, or a confused operator. The
    superadmin should see the username so they can investigate.
    Returns one anomaly row per affected user, attached to that
    user's store so the standard impersonation / drill links work.
    """
    from api.Modules.Auth.Models import PasswordResetToken
    from api.Modules.Tenancy.Models import User

    cutoff = now - timedelta(hours=ANOMALY_PASSWORD_RESET_LOOKBACK_HOURS)
    rows = (
        db.query(
            PasswordResetToken.user_id,
            func.count(PasswordResetToken.id),
        )
        .filter(PasswordResetToken.created_at >= cutoff)
        .group_by(PasswordResetToken.user_id)
        .having(
            func.count(PasswordResetToken.id)
            >= ANOMALY_PASSWORD_RESET_PER_USER_THRESHOLD
        )
        .all()
    )
    if not rows:
        return []
    user_ids = [r[0] for r in rows]
    users = {
        u.id: u for u in
        db.query(User).filter(User.id.in_(user_ids)).all()
    }
    store_ids = [u.store_id for u in users.values() if u.store_id]
    stores = (
        {
            s.id: s for s in
            db.query(Store).filter(Store.id.in_(store_ids)).all()
        }
        if store_ids else {}
    )
    out: list[dict] = []
    for uid, count in rows:
        user = users.get(uid)
        if user is None:
            continue
        store = stores.get(user.store_id) if user.store_id else None
        out.append({
            "kind":        "password_reset_spike",
            "severity":    "medium",
            "store":       store,
            "description": (
                f"User {user.username} requested {count} password "
                f"resets in the last "
                f"{ANOMALY_PASSWORD_RESET_LOOKBACK_HOURS}h."
            ),
            "href":        _store_href(store),
        })
    return out


def compute_platform_anomalies(db: Session) -> list[dict]:
    """Aggregate every anomaly rule into a single ranked list.

    Highest severity first; within a severity tier, source order
    is preserved (the detector returns most-recent-first inside
    each rule). Capped at 25 to keep the overview card scannable
    — if the queue runs over, the truncation is a signal in
    itself.
    """
    now = utc_now()
    anomalies: list[dict] = []
    anomalies.extend(cancellation_spike_anomalies(db, now))
    # Each store measured from its own day, never the server's.
    anomalies.extend(big_over_short_anomalies(db))
    anomalies.extend(quiet_store_anomalies(db))
    anomalies.extend(password_reset_spike_anomalies(db, now))
    severity_rank = {"high": 0, "medium": 1, "low": 2}
    anomalies.sort(key=lambda a: severity_rank.get(a["severity"], 99))
    return anomalies[:_MAX_ANOMALIES_RETURNED]
