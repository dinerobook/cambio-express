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
invoice, or on an invoice typed with no amount, there is no cost to
use: those gallons are reported as ``cost_cents`` None and the caller
leaves their sale out of the profit. (The back office read costs them
$0.00 and shows the whole sale as profit.) A tank that runs past its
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
    LOOKBACK_DAYS, _lines_between, store_grades,
)
from api.Modules.Fuel.Services.invoices import deliveries
from api.Modules.PosImport.Models import PosFuelGradeMovement
from api.Modules.PosImport.Services.movement_ingest import is_day_report

# An over / short this big is a delivery nobody typed or a stick
# misread, not fuel gained or lost (the smallest truck compartment is
# about 1,000 gallons): it is named, never turned into money. Both ways,
# so a misread and its correction the next day cancel out.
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

    @property
    def real(self) -> bool:
        return abs(self.gallons) < NOT_REAL_GALLONS


@dataclass
class FuelCosts:
    # Day → the grades sold.
    sales: dict[date, list[GradeSale]] = field(default_factory=dict)
    over_short: list[TankOverShort] = field(default_factory=list)
    # Grades whose tank went below empty by the books in the period,
    # counted from a real stick reading.
    below_empty: list[str] = field(default_factory=list)


@dataclass
class _Tank:
    cost: Decimal | None = None       # cents a gallon
    gallons: float = 0.0
    stick_day: date | None = None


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
    grades = store_grades(db, store_id)
    register = _register(db, store_id, end)
    typed = _lines_between(db, store_id, date.min, end)
    invoiced = deliveries(db, store_id, date.min, end)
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

    below: set[str] = set()
    for day in days:
        in_period = start <= day <= end
        for grade in grades:
            if grade.kind != TANK:
                continue
            gid = int(grade.id)
            tank = tanks[gid]
            line = typed.get(day, {}).get(gid)
            inv_gallons, inv_cents = invoiced.get(day, {}).get(gid, (0.0, 0))
            if inv_gallons > 0 and inv_cents > 0:
                held = Decimal(str(round(max(tank.gallons, 0.0), 3)))
                before = held * tank.cost if tank.cost is not None else Decimal(0)
                # Fuel already in the tank at an unknown cost takes the
                # first invoice's.
                weight = held if tank.cost is not None else Decimal(0)
                tank.cost = (before + inv_cents) / (weight + Decimal(str(inv_gallons)))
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
                if (
                    in_period and tank.stick_day is not None
                    and day - tank.stick_day <= timedelta(days=LOOKBACK_DAYS)
                ):
                    gallons = round(float(closing) - tank.gallons, 3)
                    if gallons:
                        out.over_short.append(TankOverShort(
                            day=day, name=grade.name, gallons=gallons,
                            cost_cents=(
                                _cents(gallons, tank.cost)
                                if tank.cost is not None else None
                            ),
                        ))
                tank.gallons = float(closing)
                tank.stick_day = day
            elif tank.gallons < 0:
                if in_period and tank.stick_day is not None:
                    below.add(grade.name)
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
                cost_cents=_cents(gallons, cost) if cost is not None else None,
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
    out.below_empty = sorted(below)
    return out


__all__ = [
    "NOT_REAL_GALLONS", "FuelCosts", "GradeSale", "TankOverShort",
    "fuel_costs",
]
