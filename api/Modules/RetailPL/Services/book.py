"""RetailPL — what the Daily book and the Lottery page say.

A day's over / short counts only when its closing cash was typed. A
lock is not a count: a store that locks its days and never counts its
cash would otherwise see each day's sales as a loss.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from api.Modules.RetailPL.Services.commission import (
    Pair, Sellers, commission_lines, own_lines,
)
from api.Modules.RetailPL.Services.shapes import (
    LeftOut, Line, NamedLine, RetailPL,
)

# ── The Daily book's lines ─────────────────────────────────────


# What a person counts in the drawer, not what the day did.
CASH_COUNTS = ("closing_cash", "opening_balance")
GROUPS = {"revenue": "sales", "cogs": "cost", "expense": "expenses"}


def _sign(category: str, column: str) -> int:
    """What a plus figure on a line does to its half of the statement:
    money earned sits in In, money spent in Out. The other way round
    (loyalty rewards, a refund of an expense) takes it back."""
    if category == "revenue":
        return -1 if column == "tenders" else 1
    return -1 if column == "sales" else 1


@dataclass
class BookPlan:
    """Which of a store's Daily book lines count, and where."""
    # line key → (group, sign)
    counted: dict[str, tuple[str, int]] = field(default_factory=dict)
    # Lines that hold the lottery's commission: worked out, or typed
    # under that name (``commission.own_lines``).
    commission: set[str] = field(default_factory=set)
    # P&L lines that never count → why.
    left_out: dict[str, str] = field(default_factory=dict)


def book_plan(chart: Any) -> BookPlan:
    """Sort the chart's accounts. A worked-out line that is made of
    money the same half already counts (a total, a gross profit, a
    percent of sales) would count it twice, so it is left out; one made
    from lines that do not count (a commission on lottery sales, a fee
    on cards) or from the other half (a royalty on sales) counts."""
    from api.Modules.Lottery.Services.day_sheet import LOTTERY_TYPES
    from api.Modules.StoreBook.Models import BUILTIN_CATEGORY
    from api.Modules.StoreBook.Services.formulas import (
        codes_in, sections_in, types_in,
    )

    plan = BookPlan()
    # code → every code its figure is made of.
    made_of: dict[str, set[str]] = {}
    half: dict[str, str] = {}

    def place(account: Any) -> None:
        group = GROUPS.get(account.category)
        if group is None:
            return
        if account.source == "carry":
            plan.left_out[account.key] = "carried"
        elif not account.in_total:
            # Refunds, discounts: already taken off Taxable / Non tax.
            if account.key not in BUILTIN_CATEGORY:
                plan.left_out[account.key] = "subtotal"
        elif any(half.get(c) == group for c in made_of.get(account.code, ())):
            plan.left_out[account.key] = "derived"
        else:
            plan.counted[account.key] = (
                group, _sign(account.category, account.column),
            )
            half[account.code] = group

    for account in chart.accounts:
        if account.source != "formula":
            place(account)
    for account in chart.order:
        parts = set(codes_in(account.tree))
        for column in sections_in(account.tree):
            parts |= {
                a.code for a in chart.accounts
                if a.column == column and a.in_total and a.code != account.code
            }
        for code in list(parts):
            parts |= made_of.get(code, set())
        made_of[account.code] = parts
        place(account)
        if account.key in plan.counted and account.category == "revenue" and (
            types_in(account.tree) & set(LOTTERY_TYPES)
        ):
            plan.commission.add(account.key)
    return plan


def commission_plan(
    db: Session, store_id: int, chart: Any,
) -> tuple[BookPlan, Sellers, dict[str, set[Pair]]]:
    """The plan, the lines sold for a commission, and the store's own
    lines that hold one already."""
    plan = book_plan(chart)
    sold = commission_lines(db, store_id, {
        key for key, (group, _sign) in plan.counted.items() if group == "sales"
    })
    return plan, sold, own_lines(chart, plan, sold)


def _entries(db: Session, store_id: int, start: date, end: date) -> list[Any]:
    from api.Modules.StoreBook.Models import StoreDailyEntry, StoreDailyLineValue
    return list(
        db.query(StoreDailyEntry)
        .options(
            selectinload(StoreDailyEntry.line_values)
            .selectinload(StoreDailyLineValue.line),
        )
        .filter(
            StoreDailyEntry.store_id == store_id,
            StoreDailyEntry.entry_date >= start,
            StoreDailyEntry.entry_date <= end,
        )
        .order_by(StoreDailyEntry.entry_date)
        .all()
    )


def _held_by_day(
    db: Session, store_id: int, chart: Any, entries: list[Any],
) -> list[tuple[Any, Any, dict[str, int]]]:
    """Each day's sheet, its worked-out part and every line's figure."""
    from api.Modules.StoreBook.Models import WORKED_SOURCES
    from api.Modules.StoreBook.Services import get_cents
    from api.Modules.StoreBook.Services.formulas import worked_days
    return [
        (entry, worked, {
            a.key: (
                worked.values.get(a.key, 0) if a.source in WORKED_SOURCES
                else get_cents(entry, a.key)
            )
            for a in chart.accounts
        })
        for entry, worked in zip(
            entries, worked_days(db, store_id, entries, chart),
        )
    ]


Months = set[tuple[int, int]]


def line_months(
    db: Session, store_id: int, chart: Any, sets: dict[str, set[str]],
    start: date, end: date,
) -> dict[str, Months]:
    """The months each set of Daily book lines comes to something. A
    line that comes to nothing (no percent, nothing sold) says nothing,
    so what a person typed or the bank paid counts."""
    if not any(sets.values()):
        return {name: set() for name in sets}
    sums: dict[str, dict[tuple[int, int], int]] = {name: {} for name in sets}
    entries = _entries(db, store_id, start, end)
    for entry, _worked, held in _held_by_day(db, store_id, chart, entries):
        month = (entry.entry_date.year, entry.entry_date.month)
        for name, keys in sets.items():
            sums[name][month] = sums[name].get(month, 0) + sum(
                held[key] for key in keys
            )
    return {
        name: {month for month, cents in by_month.items() if cents}
        for name, by_month in sums.items()
    }


def add_book(
    db: Session, store_id: int, out: RetailPL, plan: BookPlan, chart: Any,
    *, counting: bool = True,
) -> tuple[dict[date, int], list[tuple[date, dict[str, int]]]]:
    """The Daily book's lines, its over / short (``counting``) and the
    lottery's. Returns day → its fuel sales, and each day with every
    line's figure."""
    from api.Modules.StoreBook.Services import over_short_cents

    entries = _entries(db, store_id, out.d_from, out.d_to)
    typed = sheet_commissions(db, store_id, out.d_from, out.d_to)
    sums: dict[str, int] = {}
    left: dict[tuple[str, str], int] = {}
    fuel: dict[date, int] = {}
    lottery_over = _lottery_over_short(db, store_id, out) if counting else {}
    not_closed: list[date] = []
    days = _held_by_day(db, store_id, chart, entries)
    for entry, worked, held in days:
        if any(held.values()):
            out.days_in_book += 1
        if held["fuel_amount"]:
            fuel[entry.entry_date] = held["fuel_amount"]
        for key, (_group, sign) in plan.counted.items():
            cents = held[key] * sign
            if key in plan.commission and typed.get(entry.entry_date):
                # The terminal's own figure for the day is typed.
                left[(key, "commission")] = (
                    left.get((key, "commission"), 0) + cents
                )
                continue
            sums[key] = sums.get(key, 0) + cents
        for key, reason in plan.left_out.items():
            left[(key, reason)] = left.get((key, reason), 0) + held[key]
        if not counting:
            continue
        # Cash counted on a sheet with nothing else on it (the day's
        # sales not there yet) is no gain.
        if held["closing_cash"] and any(
            cents for key, cents in held.items() if key not in CASH_COUNTS
        ):
            out.cash_counted = True
            out.cash_over_short_cents += over_short_cents(entry, worked.totals)
            out.lottery_over_short_cents += lottery_over.get(entry.entry_date, 0)
        elif any(
            held[k] for k in ("taxable_sales", "non_taxable_sales", "fuel_amount")
        ):
            not_closed.append(entry.entry_date)
    if out.cash_counted:
        # A store that never counts its cash is not told so 30 times.
        out.checks.days_not_closed = not_closed

    names = {a.key: a.name for a in chart.accounts}
    for key, (group, _sign_) in plan.counted.items():
        if key == "fuel_amount":
            continue                    # its own part of the statement
        cents = sums.get(key, 0)
        if not cents:
            continue
        line = Line(key=key, name=names[key], amount_cents=cents, source="book")
        if key in plan.commission:
            out.other_income.append(line)
        else:
            getattr(out, group).append(line)
    out.left_out += [
        LeftOut(key=key, name=names[key], amount_cents=cents, reason=reason)
        for (key, reason), cents in left.items() if cents
    ]
    commission = sum(typed.values())
    if commission:
        out.other_income.insert(0, Line(
            key="lottery_commission", name="", amount_cents=commission,
            source="lottery", count=sum(1 for c in typed.values() if c),
        ))
    return fuel, [(entry.entry_date, held) for entry, _worked, held in days]


# ── The lottery ────────────────────────────────────────────────


def sheet_commissions(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, int]:
    """Day → the commission on the lottery terminal's receipt."""
    from api.Modules.Lottery.Models import LotteryDaySheet
    return {
        day: int(cents)
        for day, cents in db.query(
            LotteryDaySheet.day, LotteryDaySheet.commissions_cents,
        ).filter(
            LotteryDaySheet.store_id == store_id,
            LotteryDaySheet.day >= start, LotteryDaySheet.day <= end,
        )
        if cents
    }


def modules_on(db: Session, store_id: int) -> set[str]:
    from api.Modules.Billing.Services.feature_flags import enabled_module_flags
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    return set(enabled_module_flags(db, store)) if store is not None else set()


def _lottery_over_short(
    db: Session, store_id: int, out: RetailPL,
) -> dict[date, int]:
    """The lottery over / short of each day, as the Daily book adds it to
    its own: only with the Lottery module and a typed receipt."""
    from api.Modules.Lottery.Services.day_sheet import lottery_over_shorts
    if "module_lottery" not in modules_on(db, store_id):
        return {}
    return lottery_over_shorts(db, store_id, out.d_from, out.d_to)


# ── Days nobody opened ─────────────────────────────────────────


def register_days(
    db: Session, store_id: int, start: date, end: date,
) -> set[date]:
    """The days the register sent its sales for, with the register feed
    on (none before it was switched on)."""
    from api.Modules.PosImport.Models import PosMerchandiseCodeMovement as Mcm
    from api.Modules.PosImport.Services.movement_ingest import is_day_report
    from api.Modules.StoreBook.Services.register_day import (
        register_day_enabled, register_from_date,
    )
    if not register_day_enabled(db, store_id):
        return set()
    first = register_from_date(db, store_id)
    return {
        day for (day,) in db.query(Mcm.book_date).filter(
            Mcm.store_id == store_id, is_day_report(Mcm),
            Mcm.book_date >= (max(start, first) if first else start),
            Mcm.book_date <= end,
        ).distinct()
    }


def days_with_sales(
    db: Session, store_id: int, start: date, end: date,
) -> set[date]:
    from api.Modules.StoreBook.Models import StoreDailyEntry as Entry
    return {
        day for (day,) in db.query(Entry.entry_date).filter(
            Entry.store_id == store_id,
            Entry.entry_date >= start, Entry.entry_date <= end,
            or_(
                Entry.taxable_sales_cents != 0,
                Entry.non_taxable_sales_cents != 0,
                Entry.fuel_amount_cents != 0,
            ),
        )
    }


def pass_through_in_sales(
    db: Session, store_id: int, chart: Any, plan: BookPlan,
) -> list[NamedLine]:
    """Lines counted as sales that hold money the store only passes on:
    a lottery or money order department put on Taxable, or its line
    called revenue. The P&L would show it as earned; the page says so."""
    from api.Modules.DayClose.Models import Department, DepartmentType
    from api.Modules.StoreBook.Models import (
        StoreBookAccount, StoreBookLine, line_key,
    )
    from api.Modules.StoreBook.Services.accounts import (
        MERCHANDISE, targets_for,
    )
    from api.Modules.StoreBook.Services.type_lines import split_type_key
    passing = {
        str(key) for (key,) in db.query(DepartmentType.key).filter(
            DepartmentType.revenue_mode.in_(("commission_only", "pass_through")),
        )
    }
    held = {
        str(line) for line, kind in db.query(
            StoreBookAccount.line, Department.department_type,
        ).join(Department, Department.id == StoreBookAccount.department_id)
        .filter(StoreBookAccount.store_id == store_id)
        if str(kind or "") in passing
    } | {
        line_key(int(i)) for i, kind in db.query(
            StoreBookLine.id, StoreBookLine.type_key,
        ).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.type_key.isnot(None),
        ) if split_type_key(str(kind))[0] in passing
    }
    # Left on the tax report's split: its whole sale is on one of the two.
    left = db.query(Department).filter(
        Department.store_id == store_id, Department.is_active.is_(True),
        Department.department_type.in_(passing),
    ).all()
    where = targets_for(db, store_id, left) if left else {}
    held |= {
        "taxable_sales" if dept.is_taxable else "non_taxable_sales"
        for dept in left if where[int(dept.id)].line == MERCHANDISE
    }
    return [
        NamedLine(a.key, a.name) for a in chart.accounts
        if a.key in held and plan.counted.get(a.key, ("",))[0] == "sales"
    ]


__all__ = [
    "BookPlan", "add_book", "book_plan", "commission_plan", "days_with_sales", "line_months",
    "modules_on",
    "pass_through_in_sales", "register_days", "sheet_commissions",
]
