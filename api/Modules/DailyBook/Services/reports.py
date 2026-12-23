"""Daily-book summary + lifecycle services.

Read-side:
  summarize_report — one DailyReport, with the derived
                     receipts/disbursements/net totals.
  summarize_period — list of reports + per-store + grand totals
                     across a date range.

Write-side (lock / unlock / ensure):
  ensure_daily_report — fetch-or-create the (store, date) row.
  lock_report — set locked_at/locked_by; idempotent if already locked.
  unlock_report — clear locked_at/locked_by; no-op if no row exists.
"""
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable

from sqlalchemy.orm import Session

from api.Core.Money import to_cents, to_dollars
from api.Modules.DailyBook.Models import DailyReport
from api.Modules.DailyBook.Repositories import (
    find_report_by_date,
    iter_reports_after,
    iter_reports_before,
    list_reports_in_period,
)
from api.Core.Clock import utc_now
from api.Modules.DailyBook.Services.cash_count import (
    CashCounts, cash_counts, counts_for_new_day,
)


@dataclass
class DailyReportSummary:
    """Wire-shape for one DailyReport. Receipts / disbursements /
    net are derived (Python-side) from the model's @property fields
    so the frontend doesn't have to recompute them.

    Full field set mirrors the SQLAlchemy DailyReport model — the
    React editor needs every input so it can hydrate the form on
    page load + show real-time totals as the cashier types."""
    id: int
    store_id: int
    report_date: str  # ISO YYYY-MM-DD
    # Sales tab
    taxable_sales: float
    non_taxable: float
    sales_tax: float
    # Receipts (operator-editable)
    bill_payment_charge: float
    phone_recargas: float
    boost_mobile: float
    money_transfer: float
    money_order: float
    money_order_fees: float
    check_cashing_fees: float
    return_check_hold_fees: float
    forward_balance: float
    # The carry the chain WOULD produce, recomputed on every read
    # (M-1). Shown beside an override so a diverged chain is visible:
    # fix yesterday and this moves while the pinned value does not.
    # None on the genuine first day, where there is nothing to carry.
    forward_balance_carry: float | None
    # True when the operator has PINNED this day's opening balance.
    # The carry above keeps updating; this value does not.
    forward_balance_overridden: bool
    # True when ``forward_balance`` is auto-carried from the previous
    # logged day (prior.outside_cash_drops + prior.safe_balance) and
    # the editor should render it read-only. False only on the very
    # first logged day, where the operator seeds the opening balance
    # by hand. See ``carry_forward_from`` + INVARIANTS.md.
    forward_balance_auto: bool
    from_bank: float
    rebates_commissions: float
    # Receipts (line-item derived)
    return_check_paid_back: float
    other_cash_in: float
    # Disbursements (operator-editable)
    cash_deposit: float
    safe_balance: float
    payroll_expense: float
    # Check payroll — line-item derived, NOT part of the daily
    # totals (feeds the monthly P&L only).
    payroll_check: float
    # Disbursements (line-item derived)
    cash_purchases: float
    cash_expense: float
    check_purchases: float
    check_expense: float
    outside_cash_drops: float
    checks_deposit: float
    other_cash_out: float
    # Held checks: `checks_held` is in the Out total;
    # `held_checks_deposited` is in no total (INVARIANTS "Held checks").
    checks_held: float
    held_checks_deposited: float
    # Other
    over_short: float
    locked: bool
    notes: str
    locked_at: str  # ISO datetime, or "" when unlocked
    # Derived
    total_receipts: float
    total_disbursements: float
    net: float
    # Services/cash_count.py: the over / short that counts (None while
    # nobody counted the cash) and the earlier days it also covers.
    # `over_short` is the day's own formula alone.
    over_short_counted: float | None = 0.0
    counted_with: list[date] = field(default_factory=list)
    # What those days add to `over_short`, counted already or not: one
    # reading, or two (`cash_count.nearest` picks).
    over_short_brought: list[float] = field(default_factory=list)


@dataclass
class PeriodSummary:
    """Roll-up for a date range. `rows` are individual reports; the
    summary fields are sums across them. Empty-period returns zeros
    + an empty list."""
    rows: list[DailyReportSummary]
    total_receipts: float
    total_disbursements: float
    net: float
    days_logged: int


def carry_forward_from(prior: DailyReport) -> float:
    """The forward balance a day inherits from the previous logged
    day = that day's cash left the store overnight: what was dropped
    to the safe / outside (``outside_cash_drops``) plus what stayed
    in the safe (``safe_balance``). This is the opening cash the next
    day starts with. Confirmed with the operator as the carry rule."""
    return float((prior.outside_cash_drops or 0) + (prior.safe_balance or 0))


def is_kept_day(r: DailyReport) -> bool:
    """True when someone counted the cash at this day's close: a safe
    balance, a cash deposit or a drop is on it. The carry reads exactly
    those figures (drops + safe), so only such a day can hand the next
    one its opening cash.

    Any other row is a day nobody closed — made only because something
    landed on that date (a return-check payment dated Sunday, a
    bank-feed entry, a lone entry, an empty closed day that was
    locked). Its zero safe means "never counted", not "the safe is
    empty", so the carry passes through it instead of reading $0 from
    it (INVARIANTS.md "Forward-balance carry")."""
    return any(int(getattr(r, col) or 0) != 0 for col in _KEPT_CENTS_COLUMNS)


def find_kept_prior(
    db: Session, store_id: int, before_date: date,
) -> DailyReport | None:
    """The day ``before_date`` carries its opening cash from: the
    most recent earlier day whose cash was counted (``is_kept_day``). A store
    closed Sunday carries Saturday's close into Monday whether or not
    a row exists for Sunday.

    When no earlier day was counted, the latest earlier row holding an
    opening balance stands in — a store's first day the operator
    seeded before counting anything. ``None`` means ``before_date`` is
    the store's first day: its opening cash is typed by hand."""
    seeded: DailyReport | None = None
    for r in iter_reports_before(db, store_id, before_date):
        if is_kept_day(r):
            return r
        if seeded is None and int(r.forward_balance_cents or 0) != 0:
            seeded = r
    return seeded


def _apply_carry(db: Session, report: DailyReport) -> None:
    """Store the day's opening cash (pinned, carried, or the first
    day's typed seed) and the over/short that follows from it, so
    every reader of the stored columns — the calendar, the Monthly
    P&L's over/short line, the daily email, owner dashboards — sees
    what the day's own page shows."""
    if report.forward_balance_override_cents is not None:
        # setattr: SQLAlchemy 1.x Column typing (see line_items.py).
        setattr(report, "forward_balance_cents",
                int(report.forward_balance_override_cents))
    else:
        prior = find_kept_prior(db, int(report.store_id), report.report_date)
        if prior is not None:
            report.forward_balance = carry_forward_from(prior)
    report.over_short = report.computed_over_short


def refresh_carry(db: Session, store_id: int, report_date: date) -> None:
    """Call after anything on ``report_date`` changes. Re-stores that
    day's opening cash + over/short, then those of the days after it
    up to and including the next kept day — the only days whose carry
    can move (the carry reads drops + safe, never a forward balance,
    so it stops there). A LOCKED day is frozen: it was reconciled, so
    it keeps its numbers (owner's rule, 2026-11-06). Caller commits."""
    report = find_report_by_date(db, store_id, report_date)
    if report is not None and report.locked_at is None:
        _apply_carry(db, report)
    for later in iter_reports_after(db, store_id, report_date):
        if later.locked_at is None:
            _apply_carry(db, later)
        if is_kept_day(later):
            break
    db.flush()


def _summarize(
    r: DailyReport, *, forward_auto: float | None = None,
) -> DailyReportSummary:
    """Wire-shape one report. When ``forward_auto`` is not None the
    forward balance is auto-carried from the previous logged day —
    we override the stored column with the fresh carry value (so the
    editor reflects a prior-day edit even before this day is re-saved)
    and adjust receipts / net by the delta. ``forward_auto is None``
    means "first logged day" — the operator-seeded stored value
    stands and the field stays editable."""
    stored_forward = float(r.forward_balance or 0)
    # An operator override PINS the opening balance: the carry is
    # still computed (and returned, so the editor can show the two
    # side by side) but no longer decides the number.
    override_cents = r.forward_balance_override_cents
    overridden = override_cents is not None
    carry = None if forward_auto is None else float(forward_auto)
    if overridden:
        forward = to_dollars(int(override_cents))
    elif carry is None or r.locked_at is not None:
        # The first day keeps its typed seed; a locked day keeps the
        # opening cash it was reconciled with, even when an earlier
        # day is corrected later (the carry is still reported).
        forward = stored_forward
    else:
        forward = carry
    forward_delta = forward - stored_forward
    base_receipts = float(r.total_receipts or 0)
    total_receipts = base_receipts + forward_delta
    total_disbursements = float(r.total_disbursements or 0)
    return DailyReportSummary(
        id=int(r.id),
        store_id=int(r.store_id),
        report_date=r.report_date.isoformat() if r.report_date else "",
        taxable_sales=float(r.taxable_sales or 0),
        non_taxable=float(r.non_taxable or 0),
        sales_tax=float(r.sales_tax or 0),
        bill_payment_charge=float(r.bill_payment_charge or 0),
        phone_recargas=float(r.phone_recargas or 0),
        boost_mobile=float(r.boost_mobile or 0),
        money_transfer=float(r.money_transfer or 0),
        money_order=float(r.money_order or 0),
        money_order_fees=float(r.money_order_fees or 0),
        check_cashing_fees=float(r.check_cashing_fees or 0),
        return_check_hold_fees=float(r.return_check_hold_fees or 0),
        forward_balance=forward,
        forward_balance_carry=carry,
        forward_balance_overridden=overridden,
        # "auto" now means "the carry is deciding this number" — an
        # override takes the field back into the operator's hands, so
        # the editor must render it editable again.
        forward_balance_auto=(forward_auto is not None and not overridden),
        from_bank=float(r.from_bank or 0),
        rebates_commissions=float(r.rebates_commissions or 0),
        return_check_paid_back=float(r.return_check_paid_back or 0),
        other_cash_in=float(r.other_cash_in or 0),
        cash_deposit=float(r.cash_deposit or 0),
        safe_balance=float(r.safe_balance or 0),
        payroll_expense=float(r.payroll_expense or 0),
        payroll_check=float(getattr(r, "payroll_check", 0) or 0),
        cash_purchases=float(r.cash_purchases or 0),
        cash_expense=float(r.cash_expense or 0),
        check_purchases=float(r.check_purchases or 0),
        check_expense=float(r.check_expense or 0),
        outside_cash_drops=float(r.outside_cash_drops or 0),
        checks_deposit=float(r.checks_deposit or 0),
        other_cash_out=float(r.other_cash_out or 0),
        checks_held=float(r.checks_held or 0),
        held_checks_deposited=float(r.held_checks_deposited or 0),
        # Over/Short is derived (see DailyReport.computed_over_short),
        # recomputed here from the carry-adjusted totals so the displayed
        # reconciliation tracks a prior-day edit before this day is
        # re-saved — same treatment as `net` above. Equals the stored
        # column except by the forward-carry delta.
        over_short=(
            total_disbursements
            - float(r.check_purchases or 0) - float(r.check_expense or 0)
            + float(r.safe_balance or 0)
            - total_receipts
        ),
        locked=r.locked_at is not None,
        notes=str(r.notes or ""),
        locked_at=r.locked_at.isoformat() if r.locked_at else "",
        total_receipts=total_receipts,
        total_disbursements=total_disbursements,
        net=total_receipts - total_disbursements,
    )


def _carry_only_summary(
    store_id: int, report_date: date, forward: float,
) -> DailyReportSummary:
    """A virtual, not-yet-saved day that carries only the forward
    balance from the previous logged day. Every other field is zero.
    Returned by ``summarize_report`` when the operator opens a fresh
    day (no row saved yet) that nonetheless has a prior day to carry
    from — so the forward-balance box shows the carried value
    read-only *before* the first save, instead of a blank editable
    field. ``id=0`` flags "not persisted"; the editor keys every
    write off (store, date), never the id, so this is safe."""
    return DailyReportSummary(
        id=0, store_id=store_id, report_date=report_date.isoformat(),
        taxable_sales=0.0, non_taxable=0.0, sales_tax=0.0,
        bill_payment_charge=0.0, phone_recargas=0.0, boost_mobile=0.0,
        money_transfer=0.0, money_order=0.0, money_order_fees=0.0,
        check_cashing_fees=0.0, return_check_hold_fees=0.0,
        forward_balance=forward, forward_balance_carry=forward,
        forward_balance_overridden=False, forward_balance_auto=True,
        from_bank=0.0, rebates_commissions=0.0,
        return_check_paid_back=0.0, other_cash_in=0.0,
        cash_deposit=0.0, safe_balance=0.0, payroll_expense=0.0,
        payroll_check=0.0,
        cash_purchases=0.0, cash_expense=0.0, check_purchases=0.0,
        check_expense=0.0, outside_cash_drops=0.0, checks_deposit=0.0,
        other_cash_out=0.0, checks_held=0.0, held_checks_deposited=0.0,
        # Nothing paid out or kept yet against the carried-in cash —
        # the same figure the day stores once its first entry lands.
        over_short=0.0 - forward,
        locked=False, notes="", locked_at="",
        total_receipts=forward, total_disbursements=0.0, net=forward,
    )


def summarize_report(
    db: Session, store_id: int, report_date: date,
) -> DailyReportSummary | None:
    """Single-report summary by `(store, date)`.

    Forward balance is auto-carried from the most recent prior logged
    day whenever one exists — including on a **fresh, not-yet-saved
    day**: if no row exists here yet but a prior day does, we return a
    virtual carry-only summary so the forward-balance box shows the
    carried value read-only before the operator saves anything.

    Returns `None` only when the store has NO prior report at all —
    the genuine first day, where the operator seeds the opening
    balance by hand (``forward_balance_auto=False`` once saved)."""
    r = find_report_by_date(db, store_id, report_date)
    prior = find_kept_prior(db, store_id, report_date)
    if r is None:
        if prior is None:
            return None
        forward = carry_forward_from(prior)
        fresh = _carry_only_summary(store_id, report_date, forward)
        _say_counted(fresh, counts_for_new_day(
            db, store_id, report_date, to_cents(forward)))
        return fresh
    forward_auto = carry_forward_from(prior) if prior is not None else None
    summary = _summarize(r, forward_auto=forward_auto)
    _say_counted(summary, cash_counts(db, store_id, report_date, report_date))
    return summary


def _say_counted(s: DailyReportSummary, counts: CashCounts) -> None:
    day = date.fromisoformat(s.report_date)
    s.over_short_counted = counts.dollars(day)
    s.counted_with = counts.together.get(day, [])
    # Beside the figure on screen, which follows today's carry.
    s.over_short_brought = [
        round(c / 100.0 - s.over_short, 2) for c in counts.brought.get(day, [])]


def summarize_period(
    db: Session, store_ids: Iterable[int],
    d_from: date, d_to: date,
) -> PeriodSummary:
    """Date-range summary. Same row order as
    `list_reports_in_period`: report_date asc + id tie-break."""
    rows = list_reports_in_period(db, store_ids, d_from, d_to)
    # Same opening cash as each day's own page: carried from the kept
    # day before it (walked forward through the range, one look-up
    # per store for the day before the range).
    kept_before: dict[int, DailyReport | None] = {}
    summaries = []
    for r in rows:
        sid = int(r.store_id)
        if sid not in kept_before:
            kept_before[sid] = find_kept_prior(db, sid, d_from)
        prior = kept_before[sid]
        summaries.append(_summarize(
            r,
            forward_auto=None if prior is None else carry_forward_from(prior),
        ))
        if is_kept_day(r) or (
            prior is None and int(r.forward_balance_cents or 0) != 0
        ):
            kept_before[sid] = r
    counts = {sid: cash_counts(db, sid, d_from, d_to) for sid in kept_before}
    for s in summaries:
        _say_counted(s, counts[s.store_id])
    total_receipts = sum(s.total_receipts for s in summaries)
    total_disbursements = sum(s.total_disbursements for s in summaries)
    return PeriodSummary(
        rows=summaries,
        total_receipts=total_receipts,
        total_disbursements=total_disbursements,
        net=total_receipts - total_disbursements,
        days_logged=len(summaries),
    )


# ── Write-side lifecycle ─────────────────────────────────────


def ensure_daily_report(
    db: Session, store_id: int, report_date: date,
) -> DailyReport:
    """Return the DailyReport for `(store, date)`, creating an empty
    one with all zero-default fields if it doesn't exist yet. Same
    contract as the legacy `_ensure_daily_report`. The caller is
    responsible for committing — we flush so the new row gets an id."""
    report = find_report_by_date(db, store_id, report_date)
    if report is None:
        report = DailyReport(store_id=store_id, report_date=report_date)
        db.add(report)
        db.flush()
    return report


# Editable totals on the daily report. Subset of the legacy
# `_DAILY_REPORT_FIELDS` constant in app.py — the SPA's first
# write-side cut intentionally limits to top-level totals; line
# items (drops, check deposits) and per-MT-company breakdowns
# are derived from their own tables and migrate in follow-up PRs.
# `over_short` is deliberately NOT here — it's a derived cash-drawer
# reconciliation, computed server-side (DailyReport.computed_over_short)
# and never typed. Sending it would 422 (the request schema forbids
# extras). See INVARIANTS.md → "Over/Short is derived".
EDITABLE_REPORT_FIELDS: tuple[str, ...] = (
    "taxable_sales", "non_taxable", "sales_tax",
    "bill_payment_charge", "phone_recargas", "boost_mobile",
    "money_order_fees",
    "check_cashing_fees", "return_check_hold_fees",
    "forward_balance", "rebates_commissions",
    "cash_deposit", "safe_balance",
)

# What makes a day "kept" (``is_kept_day``): the cash counted at its
# close — what stayed in the safe, went to the bank, or was dropped.
_KEPT_CENTS_COLUMNS: tuple[str, ...] = (
    "safe_balance_cents", "cash_deposit_cents", "outside_cash_drops_cents",
)


class DailyReportLockedError(Exception):
    """Raised when a write touches a locked DailyReport. The
    SPA shows this as a 403 with a clear "unlock first" message
    — same UX as the legacy template's locked-banner."""


def update_daily_report(
    db: Session, *,
    store_id: int, report_date: date,
    fields: dict[str, float], notes: str = "",
) -> DailyReport:
    """Save the editable totals for one DailyReport.

    Auto-creates the row when it doesn't exist (matches the legacy
    `daily_report` route's POST behavior).

    Refuses to save when `locked_at` is set — raises
    `DailyReportLockedError`. Caller maps that to HTTP 403.

    Only fields in `EDITABLE_REPORT_FIELDS` are written; the body
    can carry only the subset the form actually edited.
    Line-item-derived fields (cash_purchases, cash_expense, etc.)
    are not in this set — they roll up from DailyLineItem rows
    and stay on the legacy /daily-book write path until that
    migration lands.

    Caller commits.
    """
    report = ensure_daily_report(db, store_id, report_date)
    if report.locked_at is not None:
        raise DailyReportLockedError(
            "Daily report is locked — unlock it before editing."
        )
    # Forward balance auto-carries from the previous logged day when
    # one exists. A bare `forward_balance` in the payload is still
    # IGNORED — that is the stale-form guard, and it stays: a form
    # rendered an hour ago must not silently clobber the carry.
    #
    # An override is a different thing and is explicit (M-1). The
    # caller sends `forward_balance_override` to pin the day's
    # opening cash, or `None` to release it back to the carry. Only
    # the very first logged day (no prior report) still honours a
    # plain operator-entered seed.
    prior = find_kept_prior(db, store_id, report_date)
    # Saving a day BEFORE the store's first day makes it the new first
    # day. The old first day's opening cash was typed by hand, not
    # carried — pin it so the carry doesn't silently replace it
    # (INVARIANTS.md "Forward-balance carry").
    old_first = _first_day_after(db, store_id, report_date)
    for field in EDITABLE_REPORT_FIELDS:
        if field == "forward_balance" and prior is not None:
            continue
        if field in fields:
            setattr(report, field, float(fields[field] or 0))

    if "forward_balance_override" in fields:
        raw = fields["forward_balance_override"]
        report.forward_balance_override_cents = (
            None if raw is None else to_cents(raw)
        )
    report.notes = notes or ""
    if old_first is not None and is_kept_day(report):
        old_first.forward_balance_override_cents = int(
            old_first.forward_balance_cents or 0,
        )
    # Store the opening cash (pinned → the operator's number, so every
    # downstream reader sees what the editor shows; otherwise the
    # carry, or the first day's typed seed) and the derived Over/Short
    # — for this day and the days after it whose carry just moved.
    refresh_carry(db, store_id, report_date)
    report.updated_at = utc_now()
    db.flush()
    return report


def _first_day_after(
    db: Session, store_id: int, report_date: date,
) -> DailyReport | None:
    """The store's first day when it comes after ``report_date``: the
    next row after it that holds a typed opening balance, has no
    kept day before it and is not pinned. ``None`` otherwise."""
    for later in iter_reports_after(db, store_id, report_date):
        if is_kept_day(later) or int(later.forward_balance_cents or 0) != 0:
            if (
                later.forward_balance_override_cents is None
                and find_kept_prior(db, store_id, later.report_date) is None
            ):
                return later
            return None
    return None


def lock_report(
    db: Session, store_id: int, report_date: date,
    locked_by_user_id: int | None = None,
) -> DailyReport:
    """Mark a daily report as locked. Idempotent — already-locked
    reports keep their original locked_at/locked_by; we don't bump
    updated_at in that case so re-clicking the lock button doesn't
    look like an edit. Auto-creates an empty DailyReport if missing
    so the user can lock an empty day on purpose."""
    report = ensure_daily_report(db, store_id, report_date)
    if report.locked_at is None:
        # Freeze the numbers as they stand right now.
        _apply_carry(db, report)
        now = utc_now()
        report.locked_at = now
        report.locked_by = locked_by_user_id
        report.updated_at = now
        db.flush()
    return report


def unlock_report(
    db: Session, store_id: int, report_date: date,
) -> DailyReport | None:
    """Clear the lock on a daily report. Returns the unlocked row or
    None when no report exists for the date (no-op)."""
    report = find_report_by_date(db, store_id, report_date)
    if report is None or report.locked_at is None:
        return report
    setattr(report, "locked_at", None)
    setattr(report, "locked_by", None)
    setattr(report, "updated_at", utc_now())
    db.flush()
    return report
