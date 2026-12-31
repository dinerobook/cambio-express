"""Cash purchases: a vendor paid from the register's cash (owner,
2026-12-29).

The Daily book's built-in line "Cash purchases" (``paid_out_purchases``)
hears that money from two sides: the paid out the cashier rang on the
register, and the vendor's invoice saved as paid in cash from the
register. **They are the same money, so they are never added**: the
larger one goes in the box. Its split into goods and store use is the
Retail P&L's (``RetailPL/Services/invoices.py``).

* An invoice counts on the day it was paid, verified or not: the cash
  left the drawer.
* **The box is a person's or it is not.** The sheet notes that a person
  typed another number in it (``typed_boxes``): that number stays,
  whatever arrives later, 0 too. Every other box holds the automatic
  figure, and follows it.
* The register's figure is the one on record for the day, whether its
  feed is on now or was then.
* A store that switched the line off gets nothing put on it; a day that
  holds money there already still follows its invoices. Switched on
  again, its days take what they missed, but for one where a person
  typed the money on a field of that name, deleted since
  (``lines.typed_on_deleted``): it is there already.
* A locked day does not move, and takes what it missed when it is
  unlocked. The Retail P&L does not wait for that: it reads ``cash_days``,
  what each day comes to, whatever the sheet holds.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable

from sqlalchemy import ColumnElement, and_, func
from sqlalchemy.orm import Session, selectinload

from api.Modules.StoreBook.Models import (
    MONEY_FIELDS, StoreDailyEntry, StoreDailyEntryOriginal,
)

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


# ── What each day comes to ─────────────────────────────────────


@dataclass(frozen=True)
class CashDay:
    """Cash purchases of one day: what the box holds, and what the day
    comes to (``counts``). They differ on a day that could not follow: a
    locked one, or one whose invoices are from before the box did."""
    box: int
    counts: int
    # Nothing but the invoices says so: no person, no register.
    from_invoices: bool
    # The store switched the line off and has nothing on it that day: its
    # invoices are not here.
    off: bool = False


def cash_days(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, CashDay]:
    """Every day with a sheet or an invoice paid from the register."""
    invoices = {
        day: cents for day, (cents, _count) in
        cash_invoices(db, store_id, start, end).items()
    }
    sheets = (
        db.query(StoreDailyEntry).filter(
            StoreDailyEntry.store_id == store_id,
            StoreDailyEntry.entry_date >= start,
            StoreDailyEntry.entry_date <= end,
        )
    )
    register = {
        int(entry): int(cents or 0) for entry, cents in
        sheets.join(StoreDailyEntry.originals).filter(
            StoreDailyEntryOriginal.field_key == LINE,
        ).with_entities(
            StoreDailyEntry.id, StoreDailyEntryOriginal.amount_cents,
        )
    }
    off, typed_there = _is_off(db, store_id), _typed_there(db, store_id, start, end)
    out: dict[date, CashDay] = {}
    for entry, day, cents, noted in sheets.with_entities(
        StoreDailyEntry.id, StoreDailyEntry.entry_date,
        StoreDailyEntry.paid_out_purchases_cents, StoreDailyEntry.typed_zeros,
    ):
        box, papers = int(cents or 0), invoices.pop(day, 0)
        typed = LINE in str(noted or "").split(",")
        rang = register.get(int(entry), 0)
        empty = (off or day in typed_there) and not box
        out[day] = CashDay(
            box=box,
            counts=box if typed or empty else larger(rang, papers),
            from_invoices=not typed and not rang, off=empty,
        )
    for day, cents in invoices.items():     # no sheet
        out[day] = CashDay(
            box=0, counts=0 if off else cents, from_invoices=True, off=off)
    return out


# ── The box ────────────────────────────────────────────────────


def is_typed(entry: StoreDailyEntry) -> bool:
    """A person's own number is in the box."""
    from api.Modules.StoreBook.Services import typed_boxes
    return LINE in typed_boxes(entry)


def automatic(db: Session, entry: StoreDailyEntry) -> int:
    """What the box holds when nobody types in it."""
    from api.Modules.StoreBook.Services import _original
    return larger(
        _original(entry, LINE) or 0,
        cash_on(db, int(entry.store_id), entry.entry_date),
    )


def put_typed(
    db: Session, entry: StoreDailyEntry, cents: int | None, *,
    used: bool = False,
) -> None:
    """A person's word on the box: a number, or None = empty again. The
    automatic figure typed, or taken with "Use" (``used``), is the
    automatic one; a 0 is that only when it was taken."""
    from api.Modules.StoreBook.Services import note_typed, set_cents
    if cents is None:
        _let_go_of_hidden_figure(db, entry)
    by_itself = automatic(db, entry)
    if cents is None and _off_that_day(db, entry):
        by_itself = 0
    typed = cents is not None and (
        cents != by_itself or (not cents and not used)
    )
    set_cents(entry, LINE, cents if typed and cents is not None else by_itself)
    note_typed(entry, LINE, typed)


def _let_go_of_hidden_figure(db: Session, entry: StoreDailyEntry) -> None:
    """A box emptied on a day the register takes no part in (its feed is
    off) is empty: nobody sees its old figure there, so it does not come
    back. The register gives it again when its feed is on."""
    from api.Modules.StoreBook.Services.register_day import register_day_open
    if register_day_open(db, int(entry.store_id), entry.entry_date):
        return
    for row in [r for r in entry.originals if r.field_key == LINE]:
        entry.originals.remove(row)


def take_missed(db: Session, entry: StoreDailyEntry) -> bool:
    """A box nobody typed in takes what its day comes to now. True when
    it changed."""
    store_id = int(entry.store_id)
    return _take(
        entry, cash_on(db, store_id, entry.entry_date),
        off=_off_that_day(db, entry),
    )


def _take(entry: StoreDailyEntry, papers: int, *, off: bool) -> bool:
    from api.Modules.StoreBook.Services import (
        _original, get_cents, is_locked, set_cents,
    )
    held = get_cents(entry, LINE)
    if is_locked(entry) or is_typed(entry) or (off and not held):
        return False
    cents = larger(_original(entry, LINE) or 0, papers)
    set_cents(entry, LINE, cents)
    return cents != held


def follow_invoices(
    db: Session, store_id: int, *,
    was: Iterable[CashPart | None], now: Iterable[CashPart | None],
) -> list[date]:
    """An invoice was saved, paid, taken back or deleted: ``was`` and
    ``now`` are what it took out of the register before and since. The
    box follows on every day that heard something new. Returns the days
    whose box changed; the caller audits them and commits."""
    moved: dict[date, int] = {}
    for sign, parts in ((-1, was), (1, now)):
        for part in parts:
            if part is not None:
                day, cents = part
                moved[day] = moved.get(day, 0) + sign * cents
    if not any(moved.values()) or not _has_book(db, store_id):
        return []
    return _follow(db, store_id, [day for day, cents in moved.items() if cents])


def line_is_back(db: Session, store_id: int) -> list[date]:
    """The store switched the line on again: every day takes what it
    missed. Returns the days whose box changed."""
    return _follow(db, store_id, [
        day for day, x in
        cash_days(db, store_id, date.min, date.max).items()
        if x.box != x.counts
    ])


def _follow(db: Session, store_id: int, days: list[date]) -> list[date]:
    from api.Modules.StoreBook.Services import get_cents, get_or_create_entry
    if not days:
        return []
    db.flush()
    off = _is_off(db, store_id)
    typed_there = _typed_there(db, store_id, min(days), max(days))
    # Held first, read after: two invoices saved on one day wait for each
    # other, and the second sees both.
    sheets = {x.entry_date: x for x in db.query(StoreDailyEntry).filter(
        StoreDailyEntry.store_id == store_id,
        StoreDailyEntry.entry_date.in_(days),
    ).options(selectinload(StoreDailyEntry.originals)).order_by(
        StoreDailyEntry.entry_date,
    ).populate_existing().with_for_update()}
    invoices = cash_invoices(db, store_id, min(days), max(days))
    changed: list[date] = []
    for day in sorted(days):
        papers, _count = invoices.get(day, (0, 0))
        entry = sheets.get(day)
        if entry is None:
            if off or not papers:
                continue
            entry = get_or_create_entry(db, store_id, day)
            papers = cash_on(db, store_id, day)
        if not _take(entry, papers, off=off or day in typed_there):
            continue
        changed.append(day)
        if get_cents(entry, LINE):
            continue
        db.flush()
        if db.query(StoreDailyEntry.id).filter(
            StoreDailyEntry.id == entry.id, _nothing_else(),
        ).first():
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


def _typed_there(
    db: Session, store_id: int, start: date, end: date,
) -> set[date]:
    """The days a person typed this money on a field of the store's own of
    that name, deleted since."""
    from api.Modules.StoreBook.Services.lines import typed_on_deleted
    return {
        day for day, lines in typed_on_deleted(db, store_id, start, end).items()
        if LINE in lines
    }


def _off_that_day(db: Session, entry: StoreDailyEntry) -> bool:
    store_id, day = int(entry.store_id), entry.entry_date
    return _is_off(db, store_id) or day in _typed_there(db, store_id, day, day)


# ── A sheet nobody opened ──────────────────────────────────────


def _nothing_else() -> ColumnElement[bool]:
    """Nothing on the sheet but what Cash purchases holds by itself."""
    entry = StoreDailyEntry
    return and_(
        entry.locked_at.is_(None),
        func.coalesce(entry.notes, "") == "",
        func.coalesce(entry.typed_zeros, "") == "",
        *(
            getattr(entry, f"{key}_cents") == 0
            for key in MONEY_FIELDS if key != LINE
        ),
        ~entry.originals.any(), ~entry.line_values.any(),
    )


def made_by_invoices() -> ColumnElement[bool]:
    """A sheet the invoices made and nobody opened since: no day the
    store kept. So it is not "the day before" of the next one, and no
    day entered on a statement."""
    return and_(
        StoreDailyEntry.paid_out_purchases_cents != 0, _nothing_else(),
    )


# ── The audit log ──────────────────────────────────────────────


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
    "LINE", "CashDay", "audit_followed", "automatic", "cash_days",
    "cash_invoices", "cash_on", "cash_part", "follow_invoices", "is_typed",
    "larger", "line_is_back", "made_by_invoices", "put_typed", "take_missed",
]
