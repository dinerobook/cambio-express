"""RetailPL — a figure a person changed.

**An automatic figure fills its box; the box stays open** (owner,
2026-12-22): when the bank, an invoice or a worked-out line gives a
figure that is wrong, the person changes it and saves, and the saved
figure is the one that counts, whatever arrives later. The automatic
one stays readable beside it, with one press back to it.

A change is for ONE line in ONE month. It is applied on the month's last
day, as the difference from the automatic figure of that month, so two
halves of a month still add up to the month.
"""
from __future__ import annotations

import calendar
from collections.abc import Callable
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.RetailPL.Models import RetailPLBankLine, RetailPLFigure
from api.Modules.RetailPL.Services.money import categories
from api.Modules.RetailPL.Services.shapes import (
    FuelPart, Line, RetailPL, RetailPLError,
)

SECTIONS = ("sales", "cost", "other_income", "expenses")
# The one figure of the fuel part a person may change.
FUEL_COST = "fuel_cost"
MAX_CENTS = 100_000_000_00

WorkOut = Callable[[date, date], RetailPL]


def month_end(first: date) -> date:
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def _find(out: RetailPL, key: str) -> tuple[str, Line] | None:
    """The automatic line called ``key``. What a person typed on the
    page is changed where it was typed."""
    for section in SECTIONS:
        for line in getattr(out, section):
            if line.key == key and line.source != "typed":
                return section, line
    return None


def _fuel_cost(part: FuelPart | None) -> int:
    """All that a month takes off its fuel sales for the fuel."""
    if part is None:
        return 0
    return part.cost_cents + part.bought_cents + part.no_cost_sales_cents


def _amount(out: RetailPL, key: str) -> int:
    if key == FUEL_COST:
        return _fuel_cost(out.fuel)
    found = _find(out, key)
    return found[1].amount_cents if found is not None else 0


def apply_figures(
    db: Session, store_id: int, out: RetailPL, work_out: WorkOut,
) -> None:
    """Put the changed figures over the automatic ones."""
    off = {
        str(slug) for (slug,) in db.query(RetailPLBankLine.slug).filter(
            RetailPLBankLine.store_id == store_id,
            RetailPLBankLine.counted.is_(False),
        )
    }
    rows = [
        row for row in db.query(RetailPLFigure).filter(
            RetailPLFigure.store_id == store_id,
            RetailPLFigure.month >= out.d_from.replace(day=1),
            RetailPLFigure.month <= out.d_to,
        ).order_by(RetailPLFigure.month, RetailPLFigure.id)
        # A bank category the store left out stays out.
        if row.key not in off and month_end(row.month) <= out.d_to
    ]
    if not rows:
        return
    # The automatic amounts first: ``out`` itself may be the month.
    months: dict[date, RetailPL] = {}
    changes: list[tuple[RetailPLFigure, int]] = []
    for row in rows:
        if row.month not in months:
            whole = (row.month, month_end(row.month))
            months[row.month] = (
                out if whole == (out.d_from, out.d_to) else work_out(*whole)
            )
        changes.append((row, _amount(months[row.month], row.key)))
    names = _names(db, store_id)
    for row, auto in changes:
        if row.key == FUEL_COST:
            _change_fuel(out, row, months[row.month].fuel)
            continue
        line = _line_for(out, row, names)
        if line.auto_cents is None:
            line.auto_cents = line.amount_cents
        line.amount_cents += row.amount_cents - auto


def _change_fuel(
    out: RetailPL, row: RetailPLFigure, month: FuelPart | None,
) -> None:
    if out.fuel is None:
        return                              # no fuel sold on these dates
    part = out.fuel
    if part.auto_cost_cents is None:
        part.auto_cost_cents = _fuel_cost(part)
    if month is None:
        part.cost_cents += row.amount_cents
    elif row.month >= out.d_from:
        # The whole month shows: its own three figures become the one.
        bought, no_cost = month.bought_cents, month.no_cost_sales_cents
        part.cost_cents += row.amount_cents - month.cost_cents
        part.bought_cents -= bought
        part.no_cost_sales_cents -= no_cost
    else:
        part.cost_cents += row.amount_cents - _fuel_cost(month)


def _names(db: Session, store_id: int) -> dict[str, str]:
    from api.Modules.StoreBook.Services.formulas import (
        build_chart, store_accounts,
    )
    chart = build_chart(store_accounts(db, store_id), strict=False)
    return {
        **{slug: c.name for slug, c in categories(db, store_id).items()},
        **{a.key: a.name for a in chart.accounts},
    }


def _line_for(
    out: RetailPL, row: RetailPLFigure, names: dict[str, str],
) -> Line:
    found = _find(out, row.key)
    if found is not None:
        return found[1]
    # Its automatic figure is gone (a bank row moved to another
    # category): the person's own figure still counts.
    line = Line(
        key=row.key, name=names.get(row.key, ""), amount_cents=0,
        source=row.source,
    )
    getattr(out, row.section).append(line)
    return line


def set_figure(
    db: Session, store_id: int, *, month: date, key: str,
    cents: int | None, user_id: int | None, work_out: WorkOut,
) -> str:
    """Save a line's own figure for a month; None goes back to the
    automatic one. Returns the line's name for the audit log. The caller
    commits."""
    first = month.replace(day=1)
    row: Any = db.query(RetailPLFigure).filter_by(
        store_id=store_id, month=first, key=key,
    ).first()
    name = _names(db, store_id).get(key, key)
    if cents is None:
        if row is not None:
            db.delete(row)
            db.flush()
        return name
    if abs(cents) > MAX_CENTS:
        raise RetailPLError("That amount is too large.")
    auto = work_out(first, month_end(first))
    if key == FUEL_COST:
        place = ("fuel", "fuel") if auto.fuel is not None else None
    else:
        found = _find(auto, key)
        place = (found[0], found[1].source) if found is not None else None
    if place is None and row is None:
        raise LookupError("That line is not on this month's statement.")
    if row is None:
        row = RetailPLFigure(store_id=store_id, month=first, key=key)
        db.add(row)
    if place is not None:
        row.section, row.source = place
    row.amount_cents, row.updated_by = cents, user_id
    db.flush()
    return name


__all__ = ["FUEL_COST", "apply_figures", "month_end", "set_figure"]
