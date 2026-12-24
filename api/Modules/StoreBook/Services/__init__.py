"""StoreBook — Services.

The sheet's arithmetic and its write rules. Three column totals and
the variance between two of them; everything else on the page
exists to explain that variance.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable

from sqlalchemy.orm import Session

from api.Core.Clock import utc_now
from api.Core.Database.one_row import one_row
from api.Modules.StoreBook.Models import (
    COUNT_FIELDS, FIELD_COLUMN, FIELD_COMPANION, GALLONS_FIELD, MONEY_FIELDS,
    NOT_IN_TOTAL_FIELDS, StoreBookLine, StoreDailyEntry, StoreDailyEntryOriginal,
    StoreDailyLineValue, WORKED_SOURCES, line_id_of,
)


class StoreBookError(Exception):
    """User-safe failure (locked day, unknown field…)."""


class DayLockedError(StoreBookError):
    """The day is locked and the caller tried to write to it."""


def find_entry(
    db: Session, store_id: int, day: date,
) -> StoreDailyEntry | None:
    """The stored sheet for one day, or None. Reads only."""
    return (
        db.query(StoreDailyEntry)
        .filter_by(store_id=store_id, entry_date=day)
        .first()
    )


def entry_for_reading(
    db: Session, store_id: int, day: date,
) -> StoreDailyEntry:
    """The sheet for one day to SHOW: the stored row, or an empty one
    built in memory and never added to the session.

    Looking at a day saves nothing (invariant 17: no GET changes
    state). Before 2026-12-17 the day's GET created the row, so every
    future day somebody stepped through showed on the month calendar
    as a $0.00 day. The row is made by the first write (a typed box,
    the register's figures, a lock, a restore: ``get_or_create_entry``).
    """
    entry = find_entry(db, store_id, day)
    if entry is None:
        # Transient on purpose: the money columns read as None, which
        # every reader takes as 0, and its lists are empty.
        entry = StoreDailyEntry(store_id=store_id, entry_date=day)
    return entry


def get_or_create_entry(
    db: Session, store_id: int, day: date,
) -> StoreDailyEntry:
    """The sheet for one day, created empty on its first write.

    Only a write calls this (PATCH, lock, restore, the register's
    figures); a read uses ``entry_for_reading``, which saves nothing.
    """
    entry: StoreDailyEntry = one_row(
        db, StoreDailyEntry, {"store_id": store_id, "entry_date": day},
    )
    return entry


def store_line_ids(db: Session, store_id: int) -> set[int]:
    """The ids of the lines this store added (``line:<id>`` keys)."""
    return {
        int(i) for (i,) in db.query(StoreBookLine.id).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
        )
    }


def worked_line_ids(db: Session, store_id: int) -> set[int]:
    """The store's own lines worked out from others (a formula, a
    carried figure): never typed, never filled by the register."""
    return {
        int(i) for (i,) in db.query(StoreBookLine.id).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
            StoreBookLine.source.in_(tuple(WORKED_SOURCES)),
        )
    }


def is_money_key(db: Session, store_id: int, key: str) -> bool:
    """A built-in money line, or a line this store added."""
    if key in FIELD_COLUMN:
        return True
    line_id = line_id_of(key)
    return line_id is not None and line_id in store_line_ids(db, store_id)


def get_cents(entry: StoreDailyEntry, key: str) -> int:
    """What the box ``key`` holds on this day: a built-in line's
    column, or the day's row for one of the store's own lines."""
    line_id = line_id_of(key)
    if line_id is None:
        return int(getattr(entry, f"{key}_cents", 0) or 0)
    for value in entry.line_values:
        if int(value.line_id) == line_id:
            return int(value.amount_cents or 0)
    return 0


def set_cents(entry: StoreDailyEntry, key: str, cents: int) -> None:
    """Put ``cents`` in the box ``key``. The caller has checked the
    key belongs to the store (``is_money_key``)."""
    line_id = line_id_of(key)
    if line_id is None:
        setattr(entry, f"{key}_cents", int(cents))
        return
    for value in entry.line_values:
        if int(value.line_id) == line_id:
            value.amount_cents = int(cents)
            return
    # Through the relationship, so the next read of the day sees it.
    entry.line_values.append(StoreDailyLineValue(
        store_id=entry.store_id, line_id=line_id, amount_cents=int(cents),
    ))


def column_totals(
    entry: StoreDailyEntry, worked: dict[str, int] | None = None,
) -> dict[str, int]:
    """The three running totals, in cents.

    ``worked`` is what the day's worked-out lines (formulas, carried
    figures) add to each column (``formulas.worked_day(...).totals``):
    they are never stored, so the caller works them out.

    Each column is the plain sum of its own fields, the store's own
    lines included, except the lines shown only for information
    (``NOT_IN_TOTAL_FIELDS``). No field is counted twice and none is signed
    specially: an operator reading the page must be able to add the
    column up by hand and get the same number, or they will stop
    trusting it.
    """
    totals = {"sales": 0, "tenders": 0, "deposit": 0}
    for key in MONEY_FIELDS:
        if key in NOT_IN_TOTAL_FIELDS:
            # Shown only: already taken off Taxable / Non tax.
            continue
        totals[FIELD_COLUMN[key]] += int(
            getattr(entry, f"{key}_cents", 0) or 0,
        )
    for value in entry.line_values:
        line = value.line
        if str(line.source or "entry") in WORKED_SOURCES:
            continue
        if line.in_total is False:
            # A subtotal: shown, never added in.
            continue
        column = str(line.column or "")
        if column in totals:
            totals[column] += int(value.amount_cents or 0)
    for column, cents in (worked or {}).items():
        if column in totals:
            totals[column] += int(cents)
    return totals


def over_short_cents(
    entry: StoreDailyEntry, worked: dict[str, int] | None = None,
) -> int:
    """Tenders minus sales — the number the whole sheet is for.

    Positive means more was accounted for than the register says
    was sold (an overage); negative is a shortage. It is a plain
    subtraction of the two column totals, so it always agrees with
    what the operator can add up on screen.
    """
    totals = column_totals(entry, worked)
    return totals["tenders"] - totals["sales"]


def is_locked(entry: StoreDailyEntry) -> bool:
    return entry.locked_at is not None


def is_day_locked(db: Session, store_id: int, day: date) -> bool:
    """True when the store's sheet for ``day`` exists and is locked.
    A pure read — unlike ``get_or_create_entry`` it never creates
    the row — for modules that write onto the same day (register
    closes) and must refuse a locked one."""
    entry = (
        db.query(StoreDailyEntry)
        .filter_by(store_id=store_id, entry_date=day)
        .first()
    )
    return entry is not None and entry.locked_at is not None


def assert_day_writable(db: Session, store_id: int, day: date) -> None:
    """Raise ``DayLockedError`` when the store's day is locked."""
    if is_day_locked(db, store_id, day):
        raise DayLockedError(
            "This day is locked. Unlock it before making changes.",
        )


def _assert_writable(entry: StoreDailyEntry) -> None:
    if is_locked(entry):
        raise DayLockedError(
            "This day is locked. Unlock it before making changes.",
        )


def update_entry(
    db: Session, entry: StoreDailyEntry, values: dict[str, Any],
) -> StoreDailyEntry:
    """Apply an operator edit. Money arrives in CENTS.

    Unknown keys are rejected rather than ignored: a typo in a
    field name would otherwise look like a successful save that
    silently dropped the number.
    """
    _assert_writable(entry)
    money = set(MONEY_FIELDS)
    counts = set(COUNT_FIELDS)
    own = store_line_ids(db, int(entry.store_id))
    worked = worked_line_ids(db, int(entry.store_id))
    for key, raw in values.items():
        if line_id_of(key) in worked:
            raise StoreBookError(
                "That line is worked out by its formula; it cannot be typed.",
            )
        if key in money:
            setattr(entry, f"{key}_cents", int(raw or 0))
        elif line_id_of(key) in own:
            set_cents(entry, key, int(raw or 0))
        elif key in counts:
            # fuel_gallons is volume; the rest are integer counts.
            setattr(
                entry, key,
                float(raw or 0) if key.endswith("gallons") else int(raw or 0),
            )
        elif key == "notes":
            entry.notes = str(raw or "")[:2000]
        else:
            raise StoreBookError(f"Unknown field {key!r}.")
    entry.updated_at = utc_now()
    db.flush()
    return entry


def set_lock(
    db: Session, entry: StoreDailyEntry, *, locked: bool, user_id: int | None,
) -> StoreDailyEntry:
    """Lock or unlock the day. Idempotent. Locking writes the
    worked-out lines' figures down, so nothing set up later moves the
    day; unlocking lets them be worked out again."""
    if locked:
        if entry.locked_at is None:
            _keep_worked(db, entry)
            entry.locked_at = utc_now()
            entry.locked_by = user_id
    else:
        if entry.worked_kept:
            worked = worked_line_ids(db, int(entry.store_id))
            entry.line_values[:] = [
                v for v in entry.line_values if int(v.line_id) not in worked
            ]
        entry.worked_kept = None
        entry.locked_at = None
        entry.locked_by = None
    db.flush()
    return entry


def _keep_worked(db: Session, entry: StoreDailyEntry) -> None:
    from api.Modules.Lottery.Services.day_sheet import keep_setup
    from api.Modules.StoreBook.Services.formulas import worked_day
    db.flush()
    keep_setup(db, int(entry.store_id), entry.entry_date)
    for key, cents in worked_day(db, int(entry.store_id), entry).values.items():
        if cents:
            set_cents(entry, key, cents)
    entry.worked_kept = True


def originals_for(entry: StoreDailyEntry) -> dict[str, int]:
    """``{field_key: cents}`` of what the POS reported, for the
    "Orig. Val" caption under each imported field. Money only: the
    gallons are ``original_gallons``."""
    return {
        row.field_key: int(row.amount_cents or 0)
        for row in entry.originals if row.field_key != GALLONS_FIELD
    }


def original_gallons(entry: StoreDailyEntry) -> float | None:
    """The gallons the POS reported, None when it sent none. Kept with
    the originals as thousandths of a gallon."""
    return next(
        (
            int(row.amount_cents or 0) / 1000 for row in entry.originals
            if row.field_key == GALLONS_FIELD
        ), None,
    )


def apply_import(
    db: Session, entry: StoreDailyEntry, values: dict[str, int], *,
    source: str, counts: dict[str, float] | None = None,
    complete: bool = False, keep: Iterable[str] = (),
) -> StoreDailyEntry:
    """Write POS-derived values onto the sheet, recording each as
    the field's original.

    **A locked day still accepts imports.** The lock protects the
    operator's numbers from being edited, not the store's record
    from receiving what the register actually did — silently
    dropping a day's POS data because someone locked the sheet
    early would lose money data with no trace. The import lands,
    the original is recorded, and the operator sees their value and
    the register's side by side.

    Fields the operator has already overridden keep the operator's
    value; only the recorded original is refreshed. Deciding to
    take the register's number back is an explicit act (the refresh
    control on the field), never something an import does behind
    them. A number typed BEFORE the register's first figure arrived
    is the operator's too: the first import fills an empty box and
    leaves a filled one alone.

    ``counts`` are the count / gallons boxes beside a money box
    (``FIELD_COMPANION``). One is written only together with its
    money box, so a count never changes under a number the operator
    kept, and only over what the source itself put there: typed
    gallons are the operator's too.

    ``complete`` says ``values`` is everything the source has for
    the day. A line the same source filled before and does not
    report any more (its department was put on another line on the
    Chart of accounts page) is then taken back, or the money would
    sit on both lines: the box is emptied when it still holds the
    source's figure, a number the operator typed stays, and the
    recorded original goes either way. ``keep`` names lines that are
    missing only because the store switched them off: a day already
    filled keeps their money and their original.
    """
    known = set(MONEY_FIELDS)
    own = store_line_ids(db, int(entry.store_id))
    existing = {row.field_key: row for row in entry.originals}
    for key, cents in values.items():
        if key not in known and line_id_of(key) not in own:
            raise StoreBookError(f"Unknown field {key!r}.")
        cents = int(cents or 0)
        prior = existing.get(key)
        # What the box held the last time the register filled it: its
        # recorded original, or empty when it never has.
        baseline = int(prior.amount_cents or 0) if prior is not None else 0
        operator_edited = get_cents(entry, key) != baseline
        if prior is None:
            # Append through the relationship rather than db.add():
            # a bare add leaves `entry.originals` stale in this
            # session, so the very next read of the "Orig. Val"
            # captions would come back empty.
            entry.originals.append(StoreDailyEntryOriginal(
                store_id=entry.store_id,
                field_key=key, amount_cents=cents, source=source,
                imported_at=utc_now(),
            ))
        else:
            prior.amount_cents = cents
            prior.source = source
            prior.imported_at = utc_now()
        if not operator_edited:
            set_cents(entry, key, cents)
        companion = FIELD_COMPANION.get(key)
        if companion and counts and companion in counts:
            _import_gallons(
                entry, companion, float(counts[companion] or 0),
                source=source, fill=not operator_edited,
            )
    if complete:
        kept = {*keep, *(
            c for key in keep if (c := FIELD_COMPANION.get(key))
        )}
        for key, prior in existing.items():
            if key in values or prior.source != source or key in kept:
                continue
            if key == GALLONS_FIELD:
                # Its money box is gone from the register (below), or
                # the fuel report is: only the record goes.
                if not (counts and key in counts):
                    entry.originals.remove(prior)
                continue
            held = int(prior.amount_cents or 0)
            if get_cents(entry, key) == held and is_money_key(
                db, int(entry.store_id), key,
            ):
                set_cents(entry, key, 0)
                companion = FIELD_COMPANION.get(key)
                taken = existing.get(companion) if companion else None
                if companion and (taken is None or int(
                    taken.amount_cents or 0
                ) == round(float(getattr(entry, companion) or 0) * 1000)):
                    setattr(entry, companion, 0.0)
            entry.originals.remove(prior)
    entry.updated_at = utc_now()
    db.flush()
    return entry


def restore_original(
    db: Session, entry: StoreDailyEntry, field_key: str,
) -> StoreDailyEntry:
    """Take the register's number back for one field — the refresh
    control next to an overridden value."""
    _assert_writable(entry)
    if not is_money_key(db, int(entry.store_id), field_key):
        raise StoreBookError(f"Unknown field {field_key!r}.")
    original = next(
        (r for r in entry.originals if r.field_key == field_key), None,
    )
    if original is None:
        raise StoreBookError(
            "That field has no imported value to restore.",
        )
    set_cents(entry, field_key, int(original.amount_cents or 0))
    gallons = original_gallons(entry)
    if FIELD_COMPANION.get(field_key) == GALLONS_FIELD and gallons is not None:
        setattr(entry, GALLONS_FIELD, gallons)
    entry.updated_at = utc_now()
    db.flush()
    return entry


def _import_gallons(
    entry: StoreDailyEntry, key: str, gallons: float, *, source: str,
    fill: bool,
) -> None:
    """The gallons beside a money box: recorded like its original, and
    put in the box (``fill``) unless a person typed there."""
    prior = next((r for r in entry.originals if r.field_key == key), None)
    held = round(float(getattr(entry, key) or 0) * 1000)
    # A day filled before its gallons were recorded (2026-12-23) holds
    # the register's own figure, or a typed one: only the same or an
    # empty box is known to be the register's.
    before = int(prior.amount_cents or 0) if prior is not None else 0
    thousandths = round(gallons * 1000)
    if prior is None:
        entry.originals.append(StoreDailyEntryOriginal(
            store_id=entry.store_id, field_key=key,
            amount_cents=thousandths, source=source, imported_at=utc_now(),
        ))
    else:
        prior.amount_cents = thousandths
        prior.source = source
        prior.imported_at = utc_now()
    if fill and held == before:
        setattr(entry, key, gallons)


def month_summary(
    db: Session, store_id: int, year: int, month: int,
) -> list[dict[str, Any]]:
    """One row per day that has a sheet, for the month calendar:
    the day, its sales (the lines the Retail P&L counts as sales: no
    opening cash, no sales tax, no lottery), its In and Out totals and
    whether it is locked."""
    from calendar import monthrange
    start = date(year, month, 1)
    end = date(year, month, monthrange(year, month)[1])
    rows = (
        db.query(StoreDailyEntry)
        .filter(
            StoreDailyEntry.store_id == store_id,
            StoreDailyEntry.entry_date >= start,
            StoreDailyEntry.entry_date <= end,
        )
        .order_by(StoreDailyEntry.entry_date.asc())
        .all()
    )
    # Imported here: ``formulas`` reads this module.
    from api.Modules.RetailPL.Services.day_sales import book_sales_by_day
    from api.Modules.StoreBook.Services.formulas import worked_days
    sales = book_sales_by_day(db, store_id, start, end)
    out = []
    for entry, worked in zip(rows, worked_days(db, store_id, rows)):
        totals = column_totals(entry, worked.totals)
        out.append({
            "entry_date": entry.entry_date.isoformat(),
            "sales_cents": sales.get(entry.entry_date, 0),
            "in_cents": totals["sales"],
            "tenders_cents": totals["tenders"],
            "deposit_cents": totals["deposit"],
            "over_short_cents": totals["tenders"] - totals["sales"],
            "is_locked": entry.locked_at is not None,
            # Nobody counted the cash: the day only looks short.
            "cash_counted": bool(get_cents(entry, "closing_cash")),
        })
    return out


__all__ = [
    "COUNT_FIELDS",
    "DayLockedError", "StoreBookError", "apply_import",
    "assert_day_writable", "column_totals", "get_cents",
    "entry_for_reading", "find_entry",
    "get_or_create_entry", "is_day_locked", "is_locked", "is_money_key",
    "set_cents", "store_line_ids", "worked_line_ids",
    "month_summary", "original_gallons", "originals_for", "over_short_cents",
    "restore_original", "set_lock", "update_entry",
]
