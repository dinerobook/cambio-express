"""RetailPL — the commission a store says it keeps, worked out.

A department sold for a commission (Lottery, Lotto, phone cards) has its
whole sale in the Daily book's In column, because all of it is in the
drawer. Only the store's share is income (owner, 2026-12-23): each day's
sale on the department's Daily book line × the percent on the department
(``Department.commission_rate``), rounded by its day.

**It is an estimate and comes last.** The real lottery figure replaces
it, never adds to it:

* a day whose lottery receipt has a commission uses that;
* a month a Daily book line works one out in, or one a person typed or
  the bank paid lottery commission in, uses that.

Only money that is on the Daily book counts. A department put on a line
that is store sales already has its whole sale counted, so it earns no
commission on top (the page names it, ``pass_through_in_sales``). When
departments with different percents share a line, the register's own day
report splits it; a day typed by hand takes the lowest, so it never
says too much.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.RetailPL.Services.shapes import LeftOut, Line, RetailPL

LOTTERY_ESTIMATE = "lottery_estimate"
OTHER_ESTIMATE = "commission_estimate"
# Why the lottery's estimate is not counted.
REAL_FIGURE = "real_commission"


@dataclass(frozen=True)
class Seller:
    """One department on a line, and what the store keeps of it."""
    codes: tuple[str, ...]
    rate: Decimal
    key: str                # which of the two estimates


# line key → its departments, and which way their money is on the line
Sellers = dict[str, tuple[int, list[Seller]]]


def commission_lines(
    db: Session, store_id: int, sales_lines: set[str],
) -> Sellers:
    """The Daily book lines that hold a commission department's sales.
    ``sales_lines``: the lines that are store sales already."""
    from api.Modules.DayClose.Models import Department
    from api.Modules.DayClose.Services import pos_codes_by_department
    from api.Modules.DayClose.Services.department_types import (
        list_types, takes_commission,
    )
    from api.Modules.Lottery.Services.day_sheet import LOTTERY_TYPES
    from api.Modules.StoreBook.Services.accounts import targets_for

    rows = db.query(Department).filter_by(
        store_id=store_id,
    ).order_by(Department.id).all()
    if not any(d.commission_rate for d in rows):
        return {}
    keeps = {str(t.key) for t in list_types(db) if takes_commission(t)}
    codes = pos_codes_by_department(db, store_id)
    # A deleted department speaks for its line only when no other one is
    # on it: the days it sold on keep their commission.
    active: Sellers = {}
    deleted: Sellers = {}
    targets = targets_for(db, store_id, rows)
    for dept in rows:
        dept_id, target = int(dept.id), targets[int(dept.id)]
        if not target.is_line or target.line in sales_lines:
            continue
        kind = str(dept.department_type)
        rate = dept.commission_rate if kind in keeps else None
        held = active if dept.is_active else deleted
        held.setdefault(target.line, (target.effect, []))[1].append(Seller(
            codes=tuple(codes.get(dept_id, [])),
            rate=Decimal(str(rate or 0)),
            key=LOTTERY_ESTIMATE if kind in LOTTERY_TYPES else OTHER_ESTIMATE,
        ))
    return {
        line: on_it for line, on_it in {**deleted, **active}.items()
        if any(s.rate for s in on_it[1])
    }


def _sold(
    db: Session, store_id: int, start: date, end: date,
) -> dict[tuple[date, str], int]:
    """(day, register number) → what the register's day report says it
    sold, after refunds."""
    from api.Modules.PosImport.Models import PosMerchandiseCodeMovement as Mcm
    from api.Modules.PosImport.Services.movement_ingest import is_day_report
    out: dict[tuple[date, str], int] = defaultdict(int)
    for day, code, sales, refund in db.query(
        Mcm.book_date, Mcm.merchandise_code,
        Mcm.sales_amount_cents, Mcm.refund_amount_cents,
    ).filter(
        Mcm.store_id == store_id, is_day_report(Mcm),
        Mcm.book_date >= start, Mcm.book_date <= end,
    ):
        out[(day, str(code))] += int(sales or 0) + int(refund or 0)
    return out


def _cents(amount: Decimal) -> int:
    return int(amount.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def day_commissions(
    cents: int, sellers: list[Seller], sold: dict[str, int],
) -> dict[str, int]:
    """What the store keeps of one line's day, by estimate. ``sold``:
    register number → its sales that day."""
    if not cents:
        return {}
    shares = [sum(sold.get(c, 0) for c in s.codes) for s in sellers]
    total = sum(shares)
    out: dict[str, Decimal] = defaultdict(Decimal)
    rates = {s.rate for s in sellers}
    if len({(s.rate, s.key) for s in sellers}) > 1 and (
        total > 0 and all(share >= 0 for share in shares)
    ):
        for seller, share in zip(sellers, shares):
            out[seller.key] += Decimal(cents) * share / total * seller.rate
    else:
        out[sellers[0].key] = Decimal(cents) * min(rates)
    return {key: _cents(amount) for key, amount in out.items() if amount}


@dataclass
class Real:
    """Where the lottery's real commission is known."""
    days: set[date]
    months: set[tuple[int, int]]

    def has(self, day: date) -> bool:
        return day in self.days or (day.year, day.month) in self.months


def add_estimates(
    db: Session, store_id: int, out: RetailPL, lines: Sellers,
    held: list[tuple[date, dict[str, int]]], real: Real,
) -> None:
    """Put the two estimates on the statement. ``held``: each day's
    figure of every Daily book line."""
    if not lines:
        return
    mixed = any(
        len({(s.rate, s.key) for s in sellers}) > 1
        for _effect, sellers in lines.values()
    )
    sold: dict[date, dict[str, int]] = defaultdict(dict)
    if mixed:
        for (day, code), cents in _sold(
            db, store_id, out.d_from, out.d_to,
        ).items():
            sold[day][code] = cents
    counted: dict[str, int] = defaultdict(int)
    left = 0
    for day, figures in held:
        for line, (effect, sellers) in lines.items():
            for key, cents in day_commissions(
                figures.get(line, 0) * effect, sellers, sold.get(day, {}),
            ).items():
                if key == LOTTERY_ESTIMATE and real.has(day):
                    left += cents
                else:
                    counted[key] += cents
    for key in (LOTTERY_ESTIMATE, OTHER_ESTIMATE):
        if counted[key]:
            out.other_income.append(Line(
                key=key, name="", amount_cents=counted[key], source="estimate",
            ))
    if left:
        out.left_out.append(LeftOut(
            key=LOTTERY_ESTIMATE, name="", amount_cents=left,
            reason=REAL_FIGURE,
        ))


__all__ = [
    "LOTTERY_ESTIMATE", "OTHER_ESTIMATE", "REAL_FIGURE", "Real", "Sellers",
    "add_estimates", "commission_lines", "day_commissions",
]
