"""Lottery — the day sheet: the lottery terminal's receipt against the
register (owner, 2026-12-15).

Every day the store prints the lottery terminal's report and types it
here (Modisoft's "Lotto Ticket Sales" screen). The balance is what the
receipt says the store owes the lottery::

    balance = online sales − net cashes − inst cashes
              + settlements + adjustments − commissions

The owner: "hum ko sirf over/short dikhana hai" — the receipt is matched
against the register's lottery departments (Gilbarco departments by
their type) and the difference is the lottery over / short, which joins
the Daily book's (8j). Scratch-off stock (packs, bins) is not used here.

Each row compares one receipt figure with the register's:

* online sales ↔ ``lotto_sell`` departments, settlements ↔
  ``lottery_sell`` (or the figure typed in its place,
  ``settlements_register``): money IN. Over / short = register −
  receipt: a ticket the terminal sold but the register never rang left
  its cash in the drawer, which the Daily book shows as over; this row
  takes it back.
* net cashes ↔ ``lotto_cash``, inst cashes ↔ ``lottery_cash``: prizes
  paid OUT. Over / short = receipt − register: a prize paid but not
  rung took cash the Daily book shows as short; this row gives it back.
  A store that rings both kinds of prize under one payout department
  (owner 8f/8h: the store's choice) gets one "Payouts" row comparing
  the two receipt figures together.

So the Daily book's over / short plus this one is what is really over or
short. A pure read except ``save_sheet``, ``clear_sheet`` and
``keep_setup``.

**Nothing to compare, no over / short** (2026-12-23). A day the register
sent no department report for, or a type the store has no department
of, has no register figure: the receipt alone is no short. A row is
then compared only with a register figure typed by hand.

**A past day keeps its departments.** The numbers that were lottery when
the sheet was saved (or the day locked) stay lottery for that day, so
deleting or changing a department never moves it. An open day takes a
number's new type; a locked one does not.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from api.Core.Database.one_row import one_row
from api.Modules.Lottery.Models import LotteryDaySheet

# The receipt's figures, in the order the screen shows them.
FIELDS: tuple[str, ...] = (
    "online_sales", "net_cashes", "inst_cashes", "settlements",
    "adjustments", "commissions",
)
SALES_IN = (("online_sales", "lotto_sell"), ("settlements", "lottery_sell"))
PAYOUTS = (("net_cashes", "lotto_cash"), ("inst_cashes", "lottery_cash"))
LOTTERY_TYPES = ("lotto_sell", "lottery_sell", "lotto_cash", "lottery_cash")


class LotterySheetError(ValueError):
    """A save the sheet cannot take."""


class LotteryDayLocked(LotterySheetError):
    """The day's Daily book is locked."""


@dataclass
class SheetRow:
    key: str               # a FIELDS key, or "payouts" for the joined row
    receipt_cents: int
    # None: the register said nothing for the day.
    register_cents: int | None
    over_short_cents: int | None
    # The register figure was typed by hand (settlements only).
    typed: bool = False
    # What the register itself says, whatever is typed in its place.
    own_cents: int | None = None


@dataclass
class DaySheet:
    day: date
    saved: bool = False
    values: dict[str, int] = field(default_factory=dict)
    settlements_register_cents: int | None = None
    # What the register's lottery departments took, by type (plus
    # figures; prizes as paid out). None: nothing to compare with.
    register: dict[str, int] | None = None
    rows: list[SheetRow] = field(default_factory=list)
    balance_cents: int = 0
    over_short_cents: int | None = None
    is_locked: bool = False
    updated_at: Any = None


def _current_types(db: Session, store_id: int) -> dict[str, str]:
    """{register department number: its type} as set up now, every
    type."""
    from api.Modules.DayClose.Models import Department
    from api.Modules.PosImport.Models import PosMerchandiseMap
    return {
        str(code): str(kind)
        for code, kind in (
            db.query(PosMerchandiseMap.merchandise_code, Department.department_type)
            .join(Department, Department.id == PosMerchandiseMap.department_id)
            .filter(
                PosMerchandiseMap.store_id == store_id,
                Department.store_id == store_id,
            )
        )
    }


def _codes(
    row: LotteryDaySheet | None, current: dict[str, str], locked: bool,
) -> dict[str, str]:
    """The lottery numbers of one day (see "A past day keeps its
    departments")."""
    # "{}": written down, and there was none.
    said = row is not None and row.register_codes is not None
    kept: dict[str, str] = (
        dict(json.loads(str(row.register_codes))) if row is not None and said else {}
    )
    if said and locked:
        return kept
    return {
        code: kind for code, kind in {**kept, **current}.items()
        if kind in LOTTERY_TYPES
    }


def _locked_days(
    db: Session, store_id: int, start: date, end: date,
) -> set[date]:
    from api.Modules.StoreBook.Models import StoreDailyEntry as Entry
    return {
        day for (day,) in db.query(Entry.entry_date).filter(
            Entry.store_id == store_id, Entry.locked_at.isnot(None),
            Entry.entry_date >= start, Entry.entry_date <= end,
        )
    }


def _by_type(
    types_by_code: dict[str, str], rows: list[Any], net_mcm: bool,
) -> dict[str, int]:
    """One day's department rows as plus cents by lottery type."""
    from api.Modules.StoreBook.Services.accounts import department_net_cents
    out = {kind: 0 for kind in LOTTERY_TYPES}
    for row in rows:
        kind = types_by_code.get(str(row.merchandise_code))
        if kind is not None:
            out[kind] += department_net_cents(row, net_mcm=net_mcm)
    # Prizes come as minus sales; the sheet shows what was paid out.
    for _receipt, kind in PAYOUTS:
        out[kind] = abs(out[kind])
    return out


def _sheet_row(db: Session, store_id: int, day: date) -> LotteryDaySheet | None:
    return db.query(LotteryDaySheet).filter_by(store_id=store_id, day=day).first()


def day_sheet(db: Session, store_id: int, day: date) -> DaySheet:
    return _sheets(db, store_id, day, day, [day])[day]


def _sheets(
    db: Session, store_id: int, start: date, end: date,
    days: list[date] | None = None,
) -> dict[date, DaySheet]:
    """The sheets of ``days`` (None: every day with a saved one), read in
    a few queries however long the period."""
    from api.Modules.PosImport.Models import (
        PosMerchandiseCodeMovement as Mcm, PosMiscSummaryMovement as Msm,
    )
    from api.Modules.PosImport.Services.movement_ingest import is_day_report
    from api.Modules.StoreBook.Services.accounts import mcm_reports_net

    saved = {
        row.day: row for row in db.query(LotteryDaySheet).filter(
            LotteryDaySheet.store_id == store_id,
            LotteryDaySheet.day >= start, LotteryDaySheet.day <= end,
        )
    }
    wanted = sorted(saved) if days is None else days
    if not wanted:
        return {}

    def by_day(model: Any, *only: Any) -> dict[date, list[Any]]:
        found: dict[date, list[Any]] = {}
        for row in (
            db.query(model)
            .filter(
                model.store_id == store_id, is_day_report(model),
                model.book_date >= start, model.book_date <= end, *only,
            )
            .order_by(model.begin_date, model.begin_time, model.detail_seq)
        ):
            found.setdefault(row.book_date, []).append(row)
        return found

    current = _current_types(db, store_id)
    locked = _locked_days(db, store_id, start, end)
    mcm = by_day(Mcm)
    # The one summary figure that says how the departments were sent.
    msm = by_day(Msm, Msm.summary_code == "totalizer")
    out: dict[date, DaySheet] = {}
    for day in wanted:
        codes = _codes(saved.get(day), current, day in locked)
        rows = mcm.get(day, [])
        register = _by_type(
            codes, rows, mcm_reports_net(rows, msm.get(day, [])),
        ) if rows and codes else None
        out[day] = _sheet(day, saved.get(day), register, set(codes.values()))
        out[day].is_locked = day in locked
    return out


def _sheet(
    day: date, row: LotteryDaySheet | None,
    register: dict[str, int] | None, has: set[str],
) -> DaySheet:
    out = DaySheet(day=day, saved=row is not None)
    out.values = {
        f: int(getattr(row, f"{f}_cents") or 0) if row is not None else 0
        for f in FIELDS
    }
    out.settlements_register_cents = (
        int(row.settlements_register_cents)
        if row is not None and row.settlements_register_cents is not None
        else None
    )
    out.updated_at = row.updated_at if row is not None else None
    out.register = register
    v = out.values

    def own(kind: str) -> int | None:
        """0 only for a type that has a department and sold nothing: one
        with no department at all leaves nothing to compare with."""
        return register[kind] if register and kind in has else None

    def add(key: str, paid: int, rang: int | None, sign: int) -> None:
        reg, typed = rang, False
        if key == "settlements" and out.settlements_register_cents is not None:
            reg, typed = out.settlements_register_cents, True
        out.rows.append(SheetRow(
            key=key, receipt_cents=paid, register_cents=reg,
            over_short_cents=None if reg is None else sign * (reg - paid),
            typed=typed, own_cents=rang,
        ))

    for receipt, kind in SALES_IN:
        add(receipt, v[receipt], own(kind), 1)
    if all(kind in has for _r, kind in PAYOUTS):
        for receipt, kind in PAYOUTS:
            add(receipt, v[receipt], own(kind), -1)
    else:
        paid_out = [c for c in (own(k) for _r, k in PAYOUTS) if c is not None]
        add(
            "payouts", sum(v[r] for r, _k in PAYOUTS),
            sum(paid_out) if paid_out else None, -1,
        )
    out.balance_cents = (
        v["online_sales"] - v["net_cashes"] - v["inst_cashes"]
        + v["settlements"] + v["adjustments"] - v["commissions"]
    )
    # Only a day somebody typed has an over / short: with no receipt
    # there is nothing to compare.
    compared = [r.over_short_cents for r in out.rows if r.over_short_cents is not None]
    out.over_short_cents = sum(compared) if out.saved and compared else None
    return out


def lottery_over_short(db: Session, store_id: int, day: date) -> int | None:
    """The lottery over / short the Daily book adds to its own; None
    when nobody typed the day's receipt or the register has nothing to
    compare it with."""
    return lottery_over_shorts(db, store_id, day, day).get(day)


def lottery_over_shorts(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, int]:
    """``lottery_over_short`` of every day that has one."""
    return {
        day: sheet.over_short_cents
        for day, sheet in _sheets(db, store_id, start, end).items()
        if sheet.over_short_cents is not None
    }


def _refuse_locked(db: Session, store_id: int, day: date) -> None:
    """The lottery over / short is part of the Daily book's, so a locked
    day refuses it like any other edit."""
    if _locked_days(db, store_id, day, day):
        raise LotteryDayLocked(
            "This day's Daily book is locked. Unlock it to change the "
            "lottery receipt.",
        )


def keep_setup(db: Session, store_id: int, day: date) -> None:
    """Write down which register numbers are lottery on this day; the
    Daily book calls it as it locks one."""
    row = _sheet_row(db, store_id, day)
    if row is None:
        return
    codes = _codes(row, _current_types(db, store_id), False)
    row.register_codes = json.dumps(codes, sort_keys=True)


def clear_sheet(db: Session, store_id: int, day: date) -> bool:
    """Take the day's receipt off again (typed on the wrong day). True
    when there was one. The caller commits."""
    _refuse_locked(db, store_id, day)
    row = _sheet_row(db, store_id, day)
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True


def save_sheet(
    db: Session, store_id: int, day: date, values: dict[str, Any], *,
    user_id: int | None,
) -> list[str]:
    """Save the receipt's figures (cents). A figure not in ``values``
    stays as it is; ``settlements_register`` None = take the register's.
    Returns what changed, for the audit log. The caller commits. Saving
    nothing on a day with no receipt starts none."""
    _refuse_locked(db, store_id, day)
    new = _sheet_row(db, store_id, day) is None
    if new and all(v is None for v in values.values()):
        return []
    row: LotteryDaySheet = one_row(
        db, LotteryDaySheet, {"store_id": store_id, "day": day},
    )
    changed: list[str] = ["started"] if new else []
    for f in FIELDS:
        if f not in values:
            continue
        cents = int(values[f] or 0)
        if f not in ("adjustments",) and cents < 0:
            raise LotterySheetError(f"{f.replace('_', ' ').capitalize()} cannot be below zero.")
        before = int(getattr(row, f"{f}_cents") or 0)
        if before != cents:
            changed.append(f"{f} {before} -> {cents}")
        setattr(row, f"{f}_cents", cents)
    if "settlements_register" in values:
        typed = values["settlements_register"]
        typed_cents = None if typed is None else int(typed)
        if typed_cents is not None and typed_cents < 0:
            raise LotterySheetError("The register's settlements cannot be below zero.")
        if row.settlements_register_cents != typed_cents:
            changed.append(f"settlements_register {row.settlements_register_cents} -> {typed_cents}")
        row.settlements_register_cents = typed_cents
    row.updated_by = user_id
    keep_setup(db, store_id, day)
    db.flush()
    return changed


__all__ = [
    "FIELDS", "DaySheet", "LotteryDayLocked", "LotterySheetError", "SheetRow",
    "clear_sheet", "day_sheet", "keep_setup", "lottery_over_short",
    "lottery_over_shorts", "save_sheet",
]
