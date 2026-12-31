"""Fuel — what the gallons sold cost (the Retail P&L, 2026-12-22).

**Weighted average, per tank**, rolled day by day from the store's
first figure, so a day's cost never depends on the dates a page asks
for::

    a delivery:  cost = (gallons in the tank × cost + invoice amount)
                        / (gallons in the tank + invoice gallons)
    a sale:      gallons × that cost; the cost stays

A delivery counts from its own day, before that day's sales (the back
office read on 2026-12-22 does the same). The gallons in the tank are
the Fuel book's: the last closing stick carried forward, else what the
invoices delivered less what was sold.

**A blend has no tank**: a gallon of it costs its parts at their share.

**A cost nobody knows is unknown, never 0.** Before a grade's first
invoice, or for money typed with no gallons, there is no cost to use (an
invoice typed with no amount says nothing about the price): that sale is
reported with ``cost_cents`` None and the caller leaves it out of the
profit. (The back office read costs it $0.00 and shows the whole sale as
profit.) A tank that runs past its
last invoice keeps the last known cost and is reported in
``below_empty``: an invoice is probably missing.

Pure reads.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.Fuel.Models import BLEND, TANK, FuelGrade
from api.Modules.Fuel.Services import (
    LOOKBACK_DAYS, _lines_between, first_day_without_sales, sale_on_no_tank,
)
from api.Modules.Fuel.Services.invoices import deliveries, priced_gallons
from api.Modules.Fuel.Services.ready_grades import own_grades
from api.Modules.PosImport.Models import PosFuelGradeMovement
from api.Modules.PosImport.Services.movement_ingest import is_day_report

# An over / short this big is a delivery nobody typed or a stick
# misread, not fuel gained or lost (the smallest truck compartment is
# about 1,000 gallons): it is named, never turned into money. The next
# stick that puts it right counts only what the two leave together, so a
# misread and its correction cancel out.
NOT_REAL_GALLONS = 1000.0

_ONE = Decimal(1)


@dataclass
class GradeSale:
    """One grade on one day."""
    name: str
    gallons: float
    sales_cents: int
    # None = no cost known for these gallons.
    cost_cents: int | None


@dataclass
class TankOverShort:
    day: date
    name: str
    gallons: float
    # None = no cost known for the grade yet.
    cost_cents: int | None
    # A day since the last stick on which nobody knows what was sold:
    # the gallons are named, never turned into money.
    sold_missing: date | None = None
    # A grade sold since the last stick that comes out of no tank
    # (``sale_on_no_tank``): named the same way.
    sold_no_tank: str | None = None

    @property
    def real(self) -> bool:
        return abs(self.gallons) < NOT_REAL_GALLONS


@dataclass
class FuelCosts:
    # Day → the grades sold.
    sales: dict[date, list[GradeSale]] = field(default_factory=dict)
    over_short: list[TankOverShort] = field(default_factory=list)
    # Grades whose tank went below empty by the books, counted from a
    # real stick reading, and the day.
    below: list[tuple[date, str]] = field(default_factory=list)

    def between(self, start: date, end: date) -> FuelCosts:
        """The same costs, some of the days."""
        return FuelCosts(
            sales={d: r for d, r in self.sales.items() if start <= d <= end},
            over_short=[s for s in self.over_short if start <= s.day <= end],
            below=[b for b in self.below if start <= b[0] <= end],
        )

    @property
    def below_empty(self) -> list[str]:
        return sorted({name for _day, name in self.below})


@dataclass
class _Tank:
    cost: Decimal | None = None       # cents a gallon
    gallons: float = 0.0
    stick_day: date | None = None
    # The last stick's over / short when it was too big to be real.
    misread: float = 0.0


def _cents(gallons: float, cost: Decimal) -> int:
    return int(
        (Decimal(str(round(gallons, 3))) * cost)
        .quantize(_ONE, rounding=ROUND_HALF_UP),
    )


def _register(
    db: Session, store_id: int, end: date,
) -> dict[date, dict[str, tuple[float, int]]]:
    """``register_sales`` for the store's whole history, added up by
    the database: every pump position and price tier of a grade."""
    m = PosFuelGradeMovement
    out: dict[date, dict[str, tuple[float, int]]] = {}
    for day, code, gallons, cents in (
        db.query(
            m.book_date, m.fuel_grade_id,
            func.sum(m.sales_volume), func.sum(m.sales_amount_cents),
        )
        .filter(m.store_id == store_id, is_day_report(m), m.book_date <= end)
        .group_by(m.book_date, m.fuel_grade_id)
    ):
        out.setdefault(day, {})[str(code)] = (
            round(float(gallons or 0), 3), int(cents or 0),
        )
    return out


def fuel_costs(
    db: Session, store_id: int, start: date, end: date,
) -> FuelCosts:
    """The gallons sold and the sticks between ``start`` and ``end``,
    at cost."""
    out = FuelCosts()
    grades = own_grades(db, store_id)
    if not grades:
        # Nobody uses the Fuel page here (it is on in every Retail
        # store, with grades ready): the register's fuel reports alone
        # say nothing the Daily book does not, and must raise no note
        # about the page.
        return out
    register = _register(db, store_id, end)
    typed = _lines_between(db, store_id, date.min, end)
    invoiced = deliveries(db, store_id, date.min, end)
    priced = priced_gallons(db, store_id, end)
    days = sorted({*register, *typed, *invoiced})
    if not days:
        return out

    tanks = {int(g.id): _Tank() for g in grades if g.kind == TANK}
    blends = [g for g in grades if g.kind == BLEND]
    known = {g.code for g in grades}

    def sold(day: date, grade: FuelGrade) -> tuple[float, int]:
        """The Fuel book's rule: a typed number, else the register's."""
        gallons, cents = register.get(day, {}).get(grade.code, (0.0, 0))
        line = typed.get(day, {}).get(int(grade.id))
        if line is not None:
            if line.gallons_sold is not None:
                gallons = float(line.gallons_sold)
            if line.amount_sold_cents is not None:
                cents = int(line.amount_sold_cents)
        return gallons, cents

    def cost_of(grade: FuelGrade) -> Decimal | None:
        if grade.kind == TANK:
            return tanks[int(grade.id)].cost
        total = Decimal(0)
        for part in grade.blend_parts:
            tank = tanks.get(int(part.source_grade_id))
            if tank is None or tank.cost is None:
                return None
            total += tank.cost * Decimal(str(part.percent)) / 100
        return total if grade.blend_parts else None

    for day in days:
        in_period = start <= day <= end
        for grade in grades:
            if grade.kind != TANK:
                continue
            gid = int(grade.id)
            tank = tanks[gid]
            line = typed.get(day, {}).get(gid)
            inv_gallons, inv_cents = invoiced.get(day, {}).get(gid, (0.0, 0))
            paid_gallons = priced.get(day, {}).get(gid, 0.0)
            if paid_gallons > 0 and inv_cents > 0:
                held = Decimal(str(round(max(tank.gallons, 0.0), 3)))
                before = held * tank.cost if tank.cost is not None else Decimal(0)
                # Fuel already in the tank at an unknown cost takes the
                # first invoice's.
                weight = held if tank.cost is not None else Decimal(0)
                tank.cost = (before + inv_cents) / (weight + Decimal(str(paid_gallons)))
            delivered = (
                float(line.delivered_gallons)
                if line is not None and line.delivered_gallons is not None
                else inv_gallons
            )
            out_gallons = sold(day, grade)[0] + sum(
                sold(day, b)[0] * float(p.percent) / 100
                for b in blends for p in b.blend_parts
                if int(p.source_grade_id) == gid
            )
            tank.gallons = round(tank.gallons + delivered - out_gallons, 3)
            closing = line.closing_gallons if line is not None else None
            if closing is not None:
                misread, tank.misread = tank.misread, 0.0
                if (
                    tank.stick_day is not None
                    and day - tank.stick_day <= timedelta(days=LOOKBACK_DAYS)
                ):
                    gallons = round(float(closing) - tank.gallons, 3)
                    blind = first_day_without_sales(
                        grade, tank.stick_day, day, register, typed,
                    )
                    no_tank = sale_on_no_tank(
                        grades, tank.stick_day, day, register, typed,
                    )
                    if blind is not None or no_tank is not None:
                        pass
                    elif misread and abs(misread + gallons) < NOT_REAL_GALLONS:
                        gallons = round(misread + gallons, 3)
                    elif abs(gallons) >= NOT_REAL_GALLONS:
                        tank.misread = gallons
                    if gallons and in_period:
                        out.over_short.append(TankOverShort(
                            day=day, name=grade.name, gallons=gallons,
                            cost_cents=(
                                _cents(gallons, tank.cost)
                                if tank.cost is not None else None
                            ),
                            sold_missing=blind, sold_no_tank=no_tank,
                        ))
                tank.gallons = float(closing)
                tank.stick_day = day
            elif tank.gallons < 0:
                if in_period and tank.stick_day is not None:
                    out.below.append((day, grade.name))
                if tank.stick_day is None:
                    # Nobody ever read this tank: what it held before
                    # the first invoice is unknown.
                    tank.gallons = 0.0
        if not in_period:
            continue
        rows: list[GradeSale] = []
        for grade in grades:
            gallons, cents = sold(day, grade)
            if not gallons and not cents:
                continue
            cost = cost_of(grade)
            rows.append(GradeSale(
                name=grade.name, gallons=gallons, sales_cents=cents,
                # Money with no gallons has no cost to work out.
                cost_cents=(
                    _cents(gallons, cost) if cost is not None and gallons
                    else None
                ),
            ))
        # A grade number the register sold that is not set up.
        for code, (gallons, cents) in sorted(register.get(day, {}).items()):
            if code not in known and (gallons or cents):
                rows.append(GradeSale(
                    name=code, gallons=gallons, sales_cents=cents,
                    cost_cents=None,
                ))
        if rows:
            out.sales[day] = rows
    return out


__all__ = [
    "NOT_REAL_GALLONS", "FuelCosts", "GradeSale", "TankOverShort",
    "fuel_costs",
]
