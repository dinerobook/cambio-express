"""RetailPL — the fuel half: the Daily book's fuel sales against what
the fuel cost.

Two ways, chosen month by month (never by the dates asked for):

* a month with money paid for fuel, at a store with no fuel invoice
  then or lately (it only types its fuel bills): sales less what was
  paid;
* any other: the gallons sold at each tank's average cost
  (``Fuel/Services/cost.py``), the tanks' over / short at that cost.

Fuel sold with neither (or on the Daily book and not in the Fuel book) is taken off the profit and named. A sale with
no cost is never called profit.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.Fuel.Services.cost import FuelCosts
from api.Modules.RetailPL.Services.money import Month, month_of
from api.Modules.RetailPL.Services.shapes import (
    DayAmount, FuelGradeTotal, FuelPart, Line, RetailPL,
)


def add_fuel(
    out: RetailPL, sales: dict[date, int],
    bought: dict[date, int], fuel_months: set[Month], costs: FuelCosts,
) -> None:
    costs = costs.between(out.d_from, out.d_to)
    paid = {d: c for d, c in bought.items() if out.d_from <= d <= out.d_to}
    for day, rows in sorted(costs.sales.items()):
        # Two pages, one day: named when they disagree, the Daily book's
        # empty box too.
        known = sum(r.sales_cents for r in rows)
        if known and known != sales.get(day, 0):
            out.checks.fuel_days_differ.append(DayAmount(
                day=day, name="", amount_cents=sales.get(day, 0) - known,
            ))
    if not sales and not paid and not costs.over_short:
        return
    # A month is worked out by its fuel bills when it has any: a refund
    # alone is money back, not what the month's fuel cost.
    months: dict[Month, int] = {}
    for d, c in bought.items():
        months[month_of(d)] = months.get(month_of(d), 0) + c
    by_bills = {m for m, c in months.items() if c > 0}
    part = FuelPart(
        sales_cents=sum(sales.values()), bought_cents=sum(paid.values()),
        has_invoices=any(
            _month_shows(m, out.d_from, out.d_to) for m in fuel_months
        ),
    )
    grades: dict[str, FuelGradeTotal] = {}
    for day in sorted({*sales, *costs.sales}):
        cents = sales.get(day, 0)
        rows = costs.sales.get(day, [])
        if not cents:
            continue
        billed = month_of(day) in by_bills
        if not billed:
            part.no_cost_sales_cents += _no_cost_share(cents, rows)
        for r in rows:
            g = grades.setdefault(r.name, FuelGradeTotal(r.name))
            g.gallons = round(g.gallons + r.gallons, 3)
            g.sales_cents += r.sales_cents
            if billed:
                continue
            if r.cost_cents is None:
                g.no_cost_gallons = round(g.no_cost_gallons + r.gallons, 3)
            else:
                g.cost_cents += r.cost_cents
                part.cost_cents += r.cost_cents
    for stick in costs.over_short:
        if stick.sold_missing is not None:
            if month_of(stick.day) not in by_bills:
                out.checks.fuel_sold_missing.append(DayAmount(
                    day=stick.sold_missing, name=stick.name,
                ))
        elif stick.sold_no_tank is not None:
            if (
                month_of(stick.day) not in by_bills
                and stick.sold_no_tank not in out.checks.fuel_not_set_up
            ):
                out.checks.fuel_not_set_up.append(stick.sold_no_tank)
        elif not stick.real:
            out.checks.fuel_big_sticks.append(DayAmount(
                day=stick.day, name=stick.name, gallons=stick.gallons,
            ))
        elif stick.cost_cents is not None and month_of(stick.day) not in by_bills:
            part.over_short_gallons = round(
                part.over_short_gallons + stick.gallons, 3,
            )
            part.over_short_cents += stick.cost_cents
    part.grades = list(grades.values())
    part.gallons = round(sum(g.gallons for g in part.grades), 3)
    part.no_cost_gallons = round(
        sum(g.no_cost_gallons for g in part.grades), 3,
    )
    out.fuel = part
    out.checks.fuel_below_empty = costs.below_empty


def _month_shows(month: Month, start: date, end: date) -> bool:
    return month_of(start) <= month <= month_of(end)


def _no_cost_share(cents: int, rows: list[Any]) -> int:
    """The part of a day's fuel sales sold with no known cost: by the
    grades' own amounts, by gallons when those are not known. What the
    Daily book has beyond the grades' amounts has no gallons, so no
    cost either; a difference of 1% or less is rounding, not fuel."""
    costed = [r for r in rows if r.cost_cents is not None]
    whole = float(sum(r.sales_cents for r in rows))
    part = float(sum(r.sales_cents for r in costed))
    # A grade typed with its gallons and no amount: what the Daily book
    # has beyond the other grades is that grade's.
    blank = sum(r.gallons for r in rows if not r.sales_cents)
    if cents > whole and blank > 0:
        part += (cents - whole) * sum(
            r.gallons for r in costed if not r.sales_cents
        ) / blank
        whole = float(cents)
    if whole <= 0:
        whole = float(sum(r.gallons for r in rows))
        part = float(sum(r.gallons for r in costed))
    elif (cents - whole) * 100 > cents:
        whole = float(cents)
    return cents - round(cents * part / whole) if whole > 0 else cents


def add_card_fees(db: Session, store_id: int, out: RetailPL) -> None:
    """What the fuel company keeps of the card money it holds."""
    from api.Modules.Fuel.Models import FuelCardFee
    from api.Modules.Fuel.Services import fuel_enabled
    if not fuel_enabled(db, store_id):
        return
    total, count = db.query(
        func.coalesce(func.sum(FuelCardFee.fee_cents), 0),
        func.count(FuelCardFee.id),
    ).filter(
        FuelCardFee.store_id == store_id,
        FuelCardFee.day >= out.d_from, FuelCardFee.day <= out.d_to,
        FuelCardFee.fee_cents != 0,
    ).one()
    if total:
        out.expenses.append(Line(
            key="fuel_card_fees", name="", amount_cents=int(total),
            source="fuel", count=int(count),
        ))


__all__ = ["add_card_fees", "add_fuel"]
