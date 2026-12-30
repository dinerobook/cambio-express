"""Cash purchases: a vendor paid from the register's cash (owner,
2026-12-29).

The Daily book's built-in line "Cash purchases" (``paid_out_purchases``)
hears that money from two sides: the paid out the cashier rang on the
register, and the vendor's invoice saved as paid in cash from the
register. **They are the same money, so they are never added**: the
larger one goes in the box. Its split into goods and store use is the
Retail P&L's, read from the invoice (``RetailPL/Services/money.py``).

* An invoice counts on the day it was paid, verified or not: the cash
  left the drawer.
* The box stays open. A number a person typed (0 too) stays, whatever
  arrives later; an empty box takes the automatic figure.
* What the box holds by itself is never stored: it is worked out from
  the register's recorded figure and the invoices. The sheet notes only
  that a person typed another number (``typed_boxes``).
* A store that switched the line off gets nothing put on it; a day that
  holds money there already still follows its invoices.
* A locked day does not move. Unlocked, an empty box fills; one that
  holds a number keeps it, the invoices' figure beside it.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.StoreBook.Models import MONEY_FIELDS, StoreDailyEntry

LINE = "paid_out_purchases"

# (the day it was paid, what it came to in cents)
CashPart = tuple[date, int]


def cash_part(invoice: Any) -> CashPart | None:
    """What an invoice took out of the register, and when; None when it
    did not."""
    if not invoice.paid_from_register:
        return None
    return invoice.paid_on or invoice.invoice_date, int(invoice.total_cents)


def cash_invoices(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, tuple[int, int]]:
    """Day → what the invoices paid from the register's cash that day
    come to, and how many they are."""
    from api.Modules.Catalog.Models import PurchaseInvoice as Inv
    day = func.coalesce(Inv.paid_on, Inv.invoice_date)
    return {
        paid: (int(total or 0), int(count))
        for paid, total, count in db.query(
            day, func.sum(Inv.total_cents), func.count(Inv.id),
        ).filter(
            Inv.store_id == store_id, Inv.paid_from_register.is_(True),
            day >= start, day <= end,
        ).group_by(day)
    }


def cash_on(db: Session, store_id: int, day: date) -> int:
    return cash_invoices(db, store_id, day, day).get(day, (0, 0))[0]


def larger(register: int, invoices: int) -> int:
    """The same money said twice: the larger figure. With nothing on one
    side it is the other's, also cash a vendor gave back (a minus)."""
    if not register or not invoices:
        return register or invoices
    return max(register, invoices)


def _register_said(db: Session, entry: StoreDailyEntry) -> int:
    """The register's paid out on record, where the day takes the
    register's figures at all."""
    from api.Modules.StoreBook.Services import _original
    from api.Modules.StoreBook.Services.register_day import register_day_open
    if not register_day_open(db, int(entry.store_id), entry.entry_date):
        return 0
    return _original(entry, LINE) or 0


def automatic(db: Session, entry: StoreDailyEntry) -> int:
    """What the box holds when nobody types in it."""
    return larger(
        _register_said(db, entry),
        cash_on(db, int(entry.store_id), entry.entry_date),
    )


def is_typed(
    entry: StoreDailyEntry, by_itself: int, register: int,
) -> bool:
    """A person's number is in the box. ``by_itself``: what it held by
    itself until now. A day from before 2026-12-29 has no note, only a
    number that is neither that nor the ``register``'s, which alone
    filled the box then."""
    from api.Modules.StoreBook.Services import get_cents, typed_boxes
    return LINE in typed_boxes(entry) or get_cents(entry, LINE) not in (
        0, by_itself, register,
    )


def put_typed(
    db: Session, entry: StoreDailyEntry, cents: int | None, *,
    used: bool = False,
) -> None:
    """A person's word on the box: a number, or None = empty again. The
    automatic figure typed, or taken with "Use" (``used``), is the
    automatic one; a 0 is that only when it was taken."""
    from api.Modules.StoreBook.Services import note_typed, set_cents
    by_itself = automatic(db, entry)
    if cents is None and _is_off(db, int(entry.store_id)):
        by_itself = 0
    typed = cents is not None and (
        cents != by_itself or (not cents and not used)
    )
    set_cents(entry, LINE, cents if typed and cents is not None else by_itself)
    note_typed(entry, LINE, typed)


def unlocked(db: Session, entry: StoreDailyEntry) -> None:
    """The invoices left the day alone while it was locked. An empty box
    takes them now; a number it holds is the day's, and stays."""
    from api.Modules.StoreBook.Services import (
        get_cents, note_typed, set_cents, typed_boxes,
    )
    if LINE in typed_boxes(entry):
        return
    by_itself, held = automatic(db, entry), get_cents(entry, LINE)
    if held:
        note_typed(entry, LINE, held != by_itself)
    elif not _is_off(db, int(entry.store_id)):
        set_cents(entry, LINE, by_itself)


def follow_invoices(
    db: Session, store_id: int, *,
    was: Iterable[CashPart | None], now: Iterable[CashPart | None],
) -> list[date]:
    """An invoice was saved, paid, taken back or deleted: ``was`` and
    ``now`` are what it took out of the register before and since. The
    box follows on every day that heard something new. Returns the days
    whose box changed; the caller audits them and commits."""
    from api.Modules.StoreBook.Services import (
        entry_to_change, get_cents, get_or_create_entry, is_locked, set_cents,
    )
    moved: dict[date, int] = {}
    for sign, parts in ((-1, was), (1, now)):
        for part in parts:
            if part is not None:
                day, cents = part
                moved[day] = moved.get(day, 0) + sign * cents
    if not any(moved.values()) or not _has_book(db, store_id):
        return []
    db.flush()
    off = _is_off(db, store_id)
    changed: list[date] = []
    for day, cents in sorted(moved.items()):
        if not cents:
            continue
        invoices = cash_on(db, store_id, day)
        entry = entry_to_change(db, store_id, day)
        if off and (entry is None or not get_cents(entry, LINE)):
            continue
        if entry is None:
            if not invoices:
                continue
            entry = get_or_create_entry(db, store_id, day)
        if is_locked(entry):
            continue
        register = _register_said(db, entry)
        if is_typed(entry, larger(register, invoices - cents), register):
            continue
        cents = larger(register, invoices)
        if cents == get_cents(entry, LINE):
            continue
        set_cents(entry, LINE, cents)
        changed.append(day)
        if not cents and _is_blank(entry):
            # Made by the invoice alone: no $0.00 day stays behind on
            # the calendar.
            db.delete(entry)
        db.flush()
    return changed


def _has_book(db: Session, store_id: int) -> bool:
    """A store with the Daily book switched off gets no sheets."""
    from api.Modules.Billing.Services.feature_flags import (
        store_feature_enabled,
    )
    from api.Modules.Tenancy.Models import Store
    return store_feature_enabled(
        db, db.get(Store, store_id), "module_day_close",
    )


def _is_off(db: Session, store_id: int) -> bool:
    from api.Modules.StoreBook.Services.lines import off_lines
    return LINE in off_lines(db, store_id)


def _is_blank(entry: StoreDailyEntry, but: tuple[str, ...] = ()) -> bool:
    # The sheet's own columns first: its lists are read one day at a time.
    return not (
        any(
            getattr(entry, f"{key}_cents", 0)
            for key in MONEY_FIELDS if key not in but
        )
        or entry.notes or entry.typed_zeros or entry.originals
        or entry.line_values
    )


def only_invoices(db: Session, entry: StoreDailyEntry) -> bool:
    """A sheet the invoices made and nobody opened since: no day the
    store kept, so not "the day before" of the next one."""
    from api.Modules.StoreBook.Services import get_cents
    held = get_cents(entry, LINE)
    return bool(held) and entry.locked_at is None and _is_blank(
        entry, but=(LINE,),
    ) and held == cash_on(db, int(entry.store_id), entry.entry_date)


def followed_words(day: date) -> str:
    """What the audit log says of a day ``follow_invoices`` changed."""
    return (
        "an invoice paid from the register's cash changed Cash purchases "
        f"in the daily book for {day}"
    )


def audit_followed(
    db: Session, claims: dict[str, Any], days: Iterable[date],
) -> None:
    from api.Core.Audit import audit_operator
    for day in days:
        audit_operator(
            db, claims, target_type="store_daily_entry", action="update",
            target_id=day.isoformat(), summary=followed_words(day),
        )


__all__ = [
    "LINE", "audit_followed", "automatic", "cash_invoices", "cash_on",
    "cash_part", "follow_invoices", "is_typed", "larger", "only_invoices",
    "put_typed", "unlocked",
]
