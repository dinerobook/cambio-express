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
short. A pure read except ``save_sheet``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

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


@dataclass
class SheetRow:
    key: str               # a FIELDS key, or "payouts" for the joined row
    receipt_cents: int
    register_cents: int
    over_short_cents: int
    # The register figure was typed by hand (settlements only).
    typed: bool = False


@dataclass
class DaySheet:
    day: date
    saved: bool = False
    values: dict[str, int] = field(default_factory=dict)
    settlements_register_cents: int | None = None
    # What the register's lottery departments took, by type (plus
    # figures; prizes as paid out).
    register: dict[str, int] = field(default_factory=dict)
    rows: list[SheetRow] = field(default_factory=list)
    balance_cents: int = 0
    over_short_cents: int = 0
    updated_at: Any = None


def _lottery_types(db: Session, store_id: int) -> tuple[dict[str, str], set[str]]:
    """({register department number: its lottery type}, {types the store
    has a department of})."""
    from api.Modules.DayClose.Models import Department
    from api.Modules.PosImport.Models import PosMerchandiseMap

    types_by_code: dict[str, str] = {
        str(code): str(kind)
        for code, kind in (
            db.query(PosMerchandiseMap.merchandise_code, Department.department_type)
            .join(Department, Department.id == PosMerchandiseMap.department_id)
            .filter(
                PosMerchandiseMap.store_id == store_id,
                Department.store_id == store_id,
                Department.department_type.in_(LOTTERY_TYPES),
            )
        )
    }
    has = {
        str(kind) for (kind,) in db.query(Department.department_type).filter(
            Department.store_id == store_id,
            Department.department_type.in_(LOTTERY_TYPES),
        ).distinct()
    }
    return types_by_code, has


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


def register_by_type(db: Session, store_id: int, day: date) -> tuple[dict[str, int], set[str]]:
    """({lottery type: plus cents}, {types the store has a department
    of}) from the register's department report filed under ``day``
    (its book date)."""
    from api.Modules.PosImport.Models import PosMerchandiseCodeMovement
    from api.Modules.PosImport.Services.movement_ingest import day_report_rows
    from api.Modules.StoreBook.Services.accounts import day_mcm_is_net

    types_by_code, has = _lottery_types(db, store_id)
    rows = day_report_rows(db, PosMerchandiseCodeMovement, store_id, day)
    net_mcm = day_mcm_is_net(db, store_id, day, rows)
    return _by_type(types_by_code, rows, net_mcm), has


def _sheet_row(db: Session, store_id: int, day: date) -> LotteryDaySheet | None:
    return db.query(LotteryDaySheet).filter_by(store_id=store_id, day=day).first()


def day_sheet(db: Session, store_id: int, day: date) -> DaySheet:
    register, has = register_by_type(db, store_id, day)
    return _sheet(day, _sheet_row(db, store_id, day), register, has)


def _sheet(
    day: date, row: LotteryDaySheet | None, register: dict[str, int],
    has: set[str],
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

    for receipt, kind in SALES_IN:
        reg = register[kind]
        typed = False
        if receipt == "settlements" and out.settlements_register_cents is not None:
            reg, typed = out.settlements_register_cents, True
        out.rows.append(SheetRow(
            key=receipt, receipt_cents=v[receipt], register_cents=reg,
            over_short_cents=reg - v[receipt], typed=typed,
        ))
    if all(kind in has for _r, kind in PAYOUTS):
        for receipt, kind in PAYOUTS:
            out.rows.append(SheetRow(
                key=receipt, receipt_cents=v[receipt],
                register_cents=register[kind],
                over_short_cents=v[receipt] - register[kind],
            ))
    else:
        paid = sum(v[r] for r, _k in PAYOUTS)
        rung = sum(register[k] for _r, k in PAYOUTS)
        out.rows.append(SheetRow(
            key="payouts", receipt_cents=paid, register_cents=rung,
            over_short_cents=paid - rung,
        ))
    out.balance_cents = (
        v["online_sales"] - v["net_cashes"] - v["inst_cashes"]
        + v["settlements"] + v["adjustments"] - v["commissions"]
    )
    # Only a day somebody typed has an over / short: with no receipt
    # there is nothing to compare.
    out.over_short_cents = (
        sum(r.over_short_cents for r in out.rows) if out.saved else 0
    )
    return out


def lottery_over_short(db: Session, store_id: int, day: date) -> int | None:
    """The lottery over / short the Daily book adds to its own; None
    when nobody typed the day's receipt."""
    if _sheet_row(db, store_id, day) is None:
        return None
    return day_sheet(db, store_id, day).over_short_cents


def lottery_over_shorts(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, int]:
    """``lottery_over_short`` of every day with a typed receipt, read in
    a few queries however long the period."""
    from api.Modules.PosImport.Models import (
        PosMerchandiseCodeMovement as Mcm, PosMiscSummaryMovement as Msm,
    )
    from api.Modules.PosImport.Services.movement_ingest import is_day_report
    from api.Modules.StoreBook.Services.accounts import mcm_reports_net

    sheets = db.query(LotteryDaySheet).filter(
        LotteryDaySheet.store_id == store_id,
        LotteryDaySheet.day >= start, LotteryDaySheet.day <= end,
    ).all()
    if not sheets:
        return {}

    def by_day(model: Any, *only: Any) -> dict[date, list[Any]]:
        days: dict[date, list[Any]] = {}
        for row in (
            db.query(model)
            .filter(
                model.store_id == store_id, is_day_report(model),
                model.book_date >= start, model.book_date <= end, *only,
            )
            .order_by(model.begin_date, model.begin_time, model.detail_seq)
        ):
            days.setdefault(row.book_date, []).append(row)
        return days

    types_by_code, has = _lottery_types(db, store_id)
    mcm = by_day(Mcm)
    # The one summary figure that says how the departments were sent.
    msm = by_day(Msm, Msm.summary_code == "totalizer")
    return {
        sheet.day: _sheet(sheet.day, sheet, _by_type(
            types_by_code, mcm.get(sheet.day, []),
            mcm_reports_net(mcm.get(sheet.day, []), msm.get(sheet.day, [])),
        ), has).over_short_cents
        for sheet in sheets
    }


def save_sheet(
    db: Session, store_id: int, day: date, values: dict[str, Any], *,
    user_id: int | None,
) -> list[str]:
    """Save the receipt's figures (cents). ``settlements_register``
    None = take the register's. Returns what changed, for the audit
    log. The caller commits."""
    row = _sheet_row(db, store_id, day)
    if row is None:
        row = LotteryDaySheet(store_id=store_id, day=day)
        db.add(row)
    changed: list[str] = []
    for f in FIELDS:
        cents = int(values.get(f) or 0)
        if f not in ("adjustments",) and cents < 0:
            raise LotterySheetError(f"{f.replace('_', ' ').capitalize()} cannot be below zero.")
        before = int(getattr(row, f"{f}_cents") or 0)
        if before != cents:
            changed.append(f"{f} {before} -> {cents}")
        setattr(row, f"{f}_cents", cents)
    typed = values.get("settlements_register")
    typed_cents = None if typed is None else int(typed)
    if typed_cents is not None and typed_cents < 0:
        raise LotterySheetError("The register's settlements cannot be below zero.")
    if row.settlements_register_cents != typed_cents:
        changed.append(f"settlements_register {row.settlements_register_cents} -> {typed_cents}")
    row.settlements_register_cents = typed_cents
    row.updated_by = user_id
    db.flush()
    return changed


__all__ = [
    "FIELDS", "DaySheet", "LotterySheetError", "SheetRow", "day_sheet",
    "lottery_over_short", "lottery_over_shorts", "register_by_type", "save_sheet",
]
