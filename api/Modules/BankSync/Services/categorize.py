"""Bank-transaction category assignment — and booking.

Tagging a bank row with a category is one write; the category
decides whether there is a second one:

  * a **daily-book kind** books a `DailyLineItem` on a day's book,
    through the same service path a cashier's entry takes —
    `ensure_daily_report` + `recompute_line_items_total` — so the
    day's rolled-up column (`checks_deposit`, `cash_expense`, …)
    moves at once. Before this, the line was inserted directly and
    the day's total never changed: the operator tagged a batch of
    remote check deposits and the daily book showed nothing.
  * a **`pl_*` category** or a **bank charge** touches nothing here;
    the monthly P&L sums those rows itself (see `charges.py`).
  * everything else is a tag.

Which day a row books on is the operator's to decide. The bank's
posting date is the default, not the truth: a remote check deposit
posts the next morning and a weekend deposit posts on Monday, while
the cash left the drawer earlier. `report_date_override` on the row
(and `post_date_offset_days` on a rule, for the recurring version of
the same thing) moves the line to the day the money actually moved.

A locked day is the kill-switch. Booking onto a locked report is
refused with `DailyBookLockedError`; the rule engine catches that
and keeps the tag without the line (`applier.py`), so a re-sync
never edits a closed day behind the operator's back.

One carve-out (owner, 2026-11-30), with `pl_transactions` on: a kind
paid by check (`NON_CASH_KINDS` — check purchase, check expense,
check payroll) never moves the cash drawer, so the bank row that
clears it may book on — or come off — a locked day. Cash, over/short
and the carry-forward stay exactly as closed.
"""
from datetime import date
from typing import Callable

from sqlalchemy.orm import Session

from api.Modules.BankSync.Models import BankRule, BankTransaction
from api.Modules.BankSync.Services.categories import (
    is_daily_book_kind as _registry_is_daily_book_kind,
)
from api.Modules.DailyBook.Models import DailyLineItem
from api.Modules.DailyBook.Repositories import find_report_by_date
from api.Modules.DailyBook.Services import LINE_ITEM_KINDS
from api.Modules.DailyBook.Services.line_items import (
    recompute_line_items_total,
)
from api.Core.Clock import utc_now


class DailyBookLockedError(Exception):
    """The day this transaction would be booked on — or the day its
    existing line sits on — is locked."""

    def __init__(self, report_date: date, *, unbook: bool = False) -> None:
        self.report_date = report_date
        super().__init__(
            f"The daily book for {report_date.isoformat()} is locked — "
            + (
                "unlock it to change what this transaction booked there."
                if unbook else "unlock it to book this transaction."
            )
        )


class TransactionDismissedError(Exception):
    """An admin dismissed this bank row ("already handled"): it is
    not tagged, booked or matched until someone restores it."""

    def __init__(self) -> None:
        super().__init__(
            "This transaction was dismissed as already handled. "
            "Restore it first."
        )


def lock_applies(db: Session, store_id: int, kind: str) -> bool:
    """Whether a locked day stops the bank feed booking (or removing)
    a `kind` line there. A check kind does not touch the drawer, so
    with `pl_transactions` on the lock does not stop it."""
    from api.Modules.DailyBook.Services.kinds import NON_CASH_KINDS

    if kind not in NON_CASH_KINDS:
        return True
    from api.Modules.Monthly.Services.ledger import pl_transactions_enabled

    return not pl_transactions_enabled(db, store_id)


def _refuse_locked_line(db: Session, line_id: int | None) -> None:
    """A locked day is view only: the line a transaction already
    booked there can't be removed (re-tag or untag) until the day is
    unlocked. Checked BEFORE anything changes so a refusal leaves the
    row exactly as it was."""
    if not line_id:
        return
    old = db.get(DailyLineItem, line_id)
    if old is None:
        return
    rpt = find_report_by_date(db, int(old.store_id), old.report_date)
    if (
        rpt is not None and rpt.locked_at is not None
        and lock_applies(db, int(old.store_id), str(old.kind))
    ):
        raise DailyBookLockedError(old.report_date, unbook=True)


def bank_date_for(txn: BankTransaction) -> date:
    """The day the bank itself posted the transaction — the default
    booking day, and the base a rule's `post_date_offset_days`
    shifts from."""
    when = txn.posted_at or utc_now()
    return when.date()


def booking_date_for(
    txn: BankTransaction, report_date: date | None = None, *,
    explicit: bool = False,
) -> date:
    """The day a transaction lands on, in resolution order:

    1. `report_date` — what this caller chose right now;
    2. `txn.report_date_override` — what someone chose earlier and
       the row still carries;
    3. the bank's own posting date.

    The override exists because the bank's date is not the day the
    money moved: a remote check deposit posts the next morning, and
    a Saturday deposit posts on Monday. Both belong on the earlier
    day's close-out.

    `explicit=True` with `report_date=None` is the operator clearing
    the override — skip step 2 and fall back to the bank's date.
    """
    if report_date is not None:
        return report_date
    if not explicit and txn.report_date_override is not None:
        return txn.report_date_override
    return bank_date_for(txn)


def _remove_line(db: Session, line_id: int | None) -> None:
    """Delete a booked line item and roll its day's total back.
    A line the daily book already deleted is a no-op."""
    if not line_id:
        return
    old = db.get(DailyLineItem, line_id)
    if old is None:
        return
    kind = str(old.kind)
    store_id, report_date = int(old.store_id), old.report_date
    db.delete(old)
    db.flush()
    if kind in LINE_ITEM_KINDS:
        recompute_line_items_total(
            db, store_id, report_date,
            kind=kind, daily_report_field=LINE_ITEM_KINDS[kind][0],
        )


def unbook_from_daily(db: Session, txn: BankTransaction) -> None:
    """Delete the line item this transaction created (if any) and
    roll the day's total back. Safe to call when nothing is booked."""
    line_id = txn.daily_line_item_id
    txn.daily_line_item_id = None
    _remove_line(db, line_id)


def book_to_daily(
    db: Session, txn: BankTransaction, kind: str, *,
    report_date: date | None = None,
) -> DailyLineItem:
    """Post `txn` on the daily book as a `kind` line item and roll
    the day's total up. Raises `DailyBookLockedError` for a locked
    day and `ValueError` for a kind that is not a line-item kind."""
    if not _registry_is_daily_book_kind(kind):
        raise ValueError(f"{kind!r} is not a daily-book line-item kind")
    line_date = booking_date_for(txn, report_date)
    existing = find_report_by_date(db, int(txn.store_id), line_date)
    if (
        existing is not None and existing.locked_at is not None
        and lock_applies(db, int(txn.store_id), kind)
    ):
        raise DailyBookLockedError(line_date)

    when = txn.posted_at or utc_now()
    line = DailyLineItem(
        store_id=txn.store_id,
        report_date=line_date,
        kind=kind,
        at_time=when.time(),
        # Daily-book stores absolute amounts; the kind encodes
        # inflow vs outflow on the report.
        amount=abs(float(txn.amount_cents or 0) / 100.0),
        note=(txn.description or "")[:120],
    )
    db.add(line)
    db.flush()
    txn.daily_line_item_id = line.id
    # Same roll-up a cashier's entry gets: creates the day's report
    # row if this is its first entry, sums the kind, refreshes
    # over/short.
    recompute_line_items_total(
        db, int(txn.store_id), line_date,
        kind=kind, daily_report_field=LINE_ITEM_KINDS[kind][0],
    )
    return line


def categorize_transaction(
    db: Session, txn: BankTransaction, target_kind: str,
    *,
    rule: BankRule | None = None,
    post_to_daily: bool = True,
    report_date: date | None = None,
    report_date_explicit: bool = False,
    is_daily_book_kind: Callable[[str], bool] | None = None,
    match: bool = True,
) -> BankTransaction:
    """Set the transaction's category, booking a daily-book line
    item when the category is a line-item kind and `post_to_daily`
    is on. Idempotent — re-categorizing unbooks any previously
    created line before adding a fresh one, and both steps roll the
    affected day's total.

    `is_daily_book_kind` defaults to the LINE_ITEM_KINDS registry;
    tests may pass a narrower predicate.

    `report_date` overrides the line-item's day — the RDC case
    where the bank posts the transaction the next morning but the
    cash-handling event belongs on the previous day's book. Pass
    `report_date_explicit=True` for a caller that is SETTING the
    row's stored override (the operator picking a day, or a rule
    with an offset); the value — a date, or None to clear — is then
    written to `txn.report_date_override` so the choice survives the
    next re-tag. Left False, a stored override from an earlier
    choice still applies; see `booking_date_for`.

    With matching on for the store (`reconcile.matching_enabled`), a
    matchable kind first looks for the same money already on the
    daily book: a sure match is LINKED instead of booked, a possible
    one books nothing and waits for a person. See INVARIANTS.md
    "Matching".

    `match=False` is for a caller that links the entries itself (a
    person picking them on the Bank page).

    Raises `TransactionDismissedError` for a dismissed row and
    `DailyBookLockedError` when the target day is locked.
    The category is NOT applied in that case — the caller decides
    whether to retry without booking (the rule engine does) or to
    surface the lock (the manual endpoint does).
    """
    from api.Modules.BankSync.Services import reconcile, return_checks
    from api.Modules.BankSync.Services.categories import counts_on_pl
    from api.Modules.Catalog.Services import bank_rows

    if txn.dismissed_at is not None:
        raise TransactionDismissedError()
    predicate = is_daily_book_kind or _registry_is_daily_book_kind
    wants_booking = bool(post_to_daily and target_kind and predicate(target_kind))

    line_date = booking_date_for(
        txn, report_date, explicit=report_date_explicit,
    )

    # Match first, then post (INVARIANTS.md "Matching"). When the
    # store has matching on and the money is already on the daily
    # book — a sure match links it, a possible one waits for a
    # person — nothing is booked. Decided BEFORE the lock check: a
    # link moves no money, so a locked day does not stop it.
    kind_changes = (txn.category_slug or "") != (target_kind or "")
    if kind_changes and not counts_on_pl(target_kind):
        reconcile.forget_forced(db, txn)
    sure_lines: list[DailyLineItem] = []
    if (
        match
        and target_kind in reconcile.MATCH_RULES
        and reconcile.matching_enabled(db, int(txn.store_id))
    ):
        if not kind_changes and reconcile.matched_lines(db, txn):
            wants_booking = False
        else:
            sure, cands = reconcile.sure_match(db, txn, slug=target_kind)
            if sure is not None:
                sure_lines = sure.lines
            if sure is not None or cands:
                wants_booking = False

    # Check the lock BEFORE touching anything so a refused booking
    # leaves the row exactly as it was — the stored override
    # included.
    if wants_booking:
        existing = find_report_by_date(db, int(txn.store_id), line_date)
        if (
            existing is not None and existing.locked_at is not None
            and lock_applies(db, int(txn.store_id), target_kind)
        ):
            raise DailyBookLockedError(line_date)
    _refuse_locked_line(db, txn.daily_line_item_id)

    old_line_id = txn.daily_line_item_id
    if kind_changes:
        # A paired transfer a person re-tags lets its pair go.
        from api.Modules.BankSync.Services.transfers import release
        release(db, txn)
        # So does a returned check's bank row, and a vendor invoice's.
        return_checks.release(db, txn)
        bank_rows.release(db, txn)
    txn.daily_line_item_id = None
    txn.category_slug = target_kind or ""
    if target_kind == return_checks.SLUG:
        txn.not_returned_check = None
    txn.matched_rule_id = rule.id if rule else None
    if report_date_explicit:
        txn.report_date_override = report_date

    if rule is not None:
        rule.match_count = (rule.match_count or 0) + 1
        rule.last_matched_at = utc_now()

    # Book the new line BEFORE removing the old one: the fresh row
    # then always gets a new id (SQLite reuses a freed max rowid),
    # so a stale `daily_line_item_id` can never point at the
    # replacement by accident.
    if wants_booking:
        book_to_daily(db, txn, target_kind, report_date=line_date)
    _remove_line(db, old_line_id)
    # Matches belong to the kind they were made for.
    if kind_changes:
        reconcile.drop_matches_for_txn(db, txn)
    if sure_lines:
        reconcile.link(db, txn, sure_lines, method="auto")
    return txn


def uncategorize_transaction(
    db: Session, txn: BankTransaction,
) -> BankTransaction:
    """Clear category_slug + unbook any line item (rolling the day's
    total back). The stored booking-day override goes with it — the
    row is back to untouched, so a later tag starts from the bank's
    date again. Raises `DailyBookLockedError` when the booked line
    sits on a locked day. Caller commits."""
    from api.Modules.BankSync.Services import reconcile

    if txn.dismissed_at is not None:
        raise TransactionDismissedError()
    _refuse_locked_line(db, txn.daily_line_item_id)
    unbook_from_daily(db, txn)
    reconcile.drop_matches_for_txn(db, txn)
    reconcile.forget_forced(db, txn)
    # A transfer pair goes with it (the other row back to Needs you).
    from api.Modules.BankSync.Services import return_checks
    from api.Modules.BankSync.Services.transfers import release
    from api.Modules.Catalog.Services import bank_rows
    release(db, txn)
    return_checks.release(db, txn)
    bank_rows.release(db, txn)
    txn.category_slug = ""
    txn.matched_rule_id = None
    txn.report_date_override = None
    return txn
