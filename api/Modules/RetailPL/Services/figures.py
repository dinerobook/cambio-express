"""RetailPL — a figure a person changed.

**An automatic figure fills its box; the box stays open** (owner,
2026-12-22): when the bank, an invoice or a worked-out line gives a
figure that is wrong, the person changes it and saves, and the saved
figure is the one that counts, whatever arrives later. The automatic
one stays readable beside it, with one press back to it.

A change is for ONE line in ONE month. It is applied on the month's last
day, as the difference from the automatic figure of that month, so two
halves of a month still add up to the month.

**It never counts money twice.** When the line's money goes to another
line later (the person types that bill, a bank row changes category),
that part comes off the changed figure; with none of it left the figure
is named under "Not counted". On a line vendor invoices are on, an
invoice may go to another line or month at any time (paid from the
register after all, for store use). There the changed figure is never
more than **what the line comes to by itself now, and what the person
had put on top of it** (``_counting``), whatever was moved, corrected
or deleted: nothing here follows an invoice. What it cannot know (that
the 20.00 on top is in the invoice too by now) the person sees: the
automatic amount stands beside the figure.
"""
from __future__ import annotations

import calendar
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from api.Core.Database import one_row
from api.Modules.RetailPL.Models import RetailPLBankLine, RetailPLFigure
from api.Modules.RetailPL.Services.commission import (
    LOTTERY_ESTIMATE, OTHER_ESTIMATE, REAL_FIGURE,
)
from api.Modules.RetailPL.Services.invoices import CASH, INVOICES, STORE_USE
from api.Modules.RetailPL.Services.money import categories
from api.Modules.RetailPL.Services.shapes import (
    FuelPart, LeftOut, Line, RetailPL, RetailPLError,
)

SECTIONS = ("sales", "cost", "other_income", "expenses")
# The one figure of the fuel part a person may change.
FUEL_COST = "fuel_cost"
MAX_CENTS = 100_000_000_00
# Reasons money of a line is left out because another line counts it.
MOVED = frozenset({
    "typed", "lottery_line", "fuel_invoices",
})
# The lines that are a source's own: the page names them.
OWN_KEYS = (
    FUEL_COST, INVOICES, STORE_USE, "lottery", "fuel_card_fees",
    LOTTERY_ESTIMATE, OTHER_ESTIMATE,
)

ESTIMATES = (LOTTERY_ESTIMATE, OTHER_ESTIMATE)
# The lines vendor invoices are on, and where they stand.
INVOICE_LINES = {CASH: "cost", INVOICES: "cost", STORE_USE: "expenses"}

WorkOut = Callable[[date, date], RetailPL]


def month_end(first: date) -> date:
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def _find(out: RetailPL, key: str) -> tuple[str, Line] | None:
    """The automatic line called ``key``. What a person typed is changed
    where it was typed: the Daily book's Expenses tab."""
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


def _moved(out: RetailPL, key: str) -> int:
    """The line's own money that another line counts now."""
    return sum(
        x.amount_cents for x in out.left_out
        if x.key == key and x.reason in MOVED
    )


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
    changes: list[tuple[RetailPLFigure, str, int, int]] = []
    names = _names(db, store_id)
    aside: dict[str, int] = {}
    fuel: list[tuple[RetailPLFigure, FuelPart]] = []
    for row in rows:
        if row.month not in months:
            whole = (row.month, month_end(row.month))
            months[row.month] = (
                out if whole == (out.d_from, out.d_to) else work_out(*whole)
            )
        month = months[row.month]
        if (
            row.key == LOTTERY_ESTIMATE and row.amount_cents
            and _all_replaced(row, month)
        ):
            continue
        if row.key == FUEL_COST:
            if month.fuel is not None:
                fuel.append((row, replace(month.fuel)))
                continue
        elif (found := _find(month, row.key)) is not None:
            changes.append((
                row, found[0], found[1].amount_cents,
                _counting(row, month, found[1].amount_cents),
            ))
            continue
        elif row.auto_then_cents is not None and (
            rest := _counting(row, month, 0)
        ) > 0:
            # The last invoice left the line: what the person had put on
            # top stays.
            changes.append((row, INVOICE_LINES[row.key], 0, rest))
            continue
        elif row.key in ESTIMATES and not _real_there(row.key, month):
            # The percent was taken off since; what was said stands.
            changes.append((row, "other_income", 0, row.amount_cents))
            continue
        # Its line has no money that month any more: the bank row went
        # to another category, or a person typed the same bill. Counting
        # the figure too would count that money twice, so it is named.
        if row.key in names:
            aside[row.key] = aside.get(row.key, 0) + row.amount_cents
    for row, part in fuel:
        _change_fuel(out, row, part)
    for row, section, auto, figure in changes:
        line = _line_for(
            out, row.key, section, months[row.month], names.get(row.key, ""))
        if line.auto_cents is None:
            line.auto_cents = line.amount_cents
        line.amount_cents += figure - auto
    out.left_out += [
        LeftOut(
            key=key, name=names[key], amount_cents=cents, reason="changed",
        )
        for key, cents in aside.items() if cents
    ]


def _real_there(key: str, month: RetailPL) -> bool:
    """Whether the month has the figure an estimate stands in for."""
    if any(x.key == key and x.reason == REAL_FIGURE for x in month.left_out):
        return True
    return key == LOTTERY_ESTIMATE and any(
        x.key == "lottery" or x.source == "book"
        for x in month.other_income
    )


def _counting(row: RetailPLFigure, month: RetailPL, auto: int) -> int:
    """What of a changed figure still counts. A person said what the
    line's money comes to; the part another line counts since then (they
    typed one of its bills) is off it, so no bill counts twice.
    ``auto``: what the line comes to by itself now."""
    if row.key == LOTTERY_ESTIMATE:
        return _estimate_counting(row, month)
    figure = row.amount_cents
    if figure <= 0:
        return figure
    if row.auto_then_cents is not None:
        on_top = max(figure - row.auto_then_cents, 0)
        return min(figure, auto + on_top)
    since = max(_moved(month, row.key) - row.moved_cents, 0)
    return max(figure - since, 0)


def _said_for(row: RetailPLFigure, month: RetailPL) -> tuple[int, int]:
    """Of the days a lottery estimate was changed for: what they come to
    by the percent, and how much of it a real figure has replaced."""
    said_for = {int(day) for day in (row.for_days or "").split(",") if day}
    days = [
        x for day, x in month.lottery_days.items() if day.day in said_for
    ]
    return sum(cents for cents, _real in days), sum(real for _cents, real in days)


def _all_replaced(row: RetailPLFigure, month: RetailPL) -> bool:
    """Every day the figure was said for has its real commission now:
    nothing is left of it."""
    whole, replaced = _said_for(row, month)
    return 0 < whole == replaced


def _estimate_counting(row: RetailPLFigure, month: RetailPL) -> int:
    """The same for the lottery's estimate: a line whose real commission
    is known since takes its share of the estimate off. A new percent or
    a corrected sale moves nothing."""
    whole, replaced = _said_for(row, month)
    if row.amount_cents <= 0 or whole <= 0 or not 0 < replaced <= whole:
        return row.amount_cents
    return (row.amount_cents * (whole - replaced) * 2 + whole) // (whole * 2)


def _change_fuel(
    out: RetailPL, row: RetailPLFigure, month: FuelPart,
) -> None:
    if out.fuel is None:
        # Fuel was sold on the month's other days.
        out.fuel = FuelPart()
    part = out.fuel
    if part.auto_cost_cents is None:
        part.auto_cost_cents = part.cost_cents
    if row.month < out.d_from:
        part.cost_cents += row.amount_cents - _fuel_cost(month)
        return
    # The whole month shows: its own three figures become the one.
    bought, no_cost = month.bought_cents, month.no_cost_sales_cents
    part.auto_cost_cents += bought + no_cost
    part.cost_cents += row.amount_cents - month.cost_cents
    part.bought_cents -= bought
    part.no_cost_sales_cents -= no_cost


def _names(db: Session, store_id: int) -> dict[str, str]:
    from api.Modules.StoreBook.Services.formulas import (
        build_chart, store_accounts,
    )
    chart = build_chart(store_accounts(db, store_id), strict=False)
    return {
        **{key: "" for key in OWN_KEYS},
        **{slug: c.name for slug, c in categories(db, store_id).items()},
        **{a.key: a.name for a in chart.accounts},
    }


def _line_for(
    out: RetailPL, key: str, section: str, month: RetailPL, name: str,
) -> Line:
    """The line on the dates shown; empty when its money is on the
    month's other days."""
    found = _find(out, key)
    if found is not None:
        return found[1]
    there = _find(month, key)
    line = Line(
        key=key, name=there[1].name, amount_cents=0, source=there[1].source,
    ) if there is not None else Line(    # nothing stands on it now
        key=key, name=name if key == CASH else "", amount_cents=0,
        source="estimate" if key in ESTIMATES
        else "book" if key == CASH else "invoices",
    )
    getattr(out, section).append(line)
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
    name = _names(db, store_id).get(key, "") or key
    if cents is None:
        if row is not None:
            db.delete(row)
            db.flush()
        return name
    if abs(cents) > MAX_CENTS:
        raise RetailPLError("That amount is too large.")
    auto = work_out(first, month_end(first))
    found = _find(auto, key)
    there = (auto.fuel if key == FUEL_COST else found) is not None
    # An estimate or an invoice line already changed stays on the page
    # after the money it stood for is gone, so it can still be changed.
    if not there and not (row is not None and (
        key in ESTIMATES or row.auto_then_cents is not None
    )):
        raise LookupError("That line is not on this month's statement.")
    if row is None:
        row = one_row(db, RetailPLFigure, dict(
            store_id=store_id, month=first, key=key,
        ), amount_cents=cents)
    row.amount_cents, row.updated_by = cents, user_id
    row.moved_cents = _moved(auto, key)
    row.auto_then_cents = (
        found[1].amount_cents if found else 0
    ) if key in INVOICE_LINES else None
    row.for_days = ",".join(
        str(day.day) for day, (cents, real) in sorted(auto.lottery_days.items())
        if real != cents
    ) if key == LOTTERY_ESTIMATE else None
    db.flush()
    return name


__all__ = ["FUEL_COST", "apply_figures", "month_end", "set_figure"]
