"""Fuel — Services: the grades, the register's fuel sales, and the
day's book inventory.

The day, for a grade with a tank (checked against the store's current
back office on 17 real days, 2026-11-11 .. 11-27)::

    opening     = the last closing stick reading, carried forward
    books       = opening + delivered − sold − what the blends took
    over/short  = closing stick − books

* **Sold** is the register's fuel report (FGM: every pump position
  and price tier of the grade added up) unless a person typed a
  number; a typed number is kept over the register's.
* **A blend has no tank** (Plus = 66% Regular + 34% Super at the
  store we read): its gallons sold come out of the tanks it is mixed
  from, by their share. It has no opening, books or stick of its own.
* **A day nobody stuck** does not reset the next day's opening to 0
  (the back office we read does, and its over/short is then
  meaningless). The opening is the last reading carried forward
  through the days in between, each day's deliveries added and sales
  taken off, and the page says it is estimated and from which day.
* Opening a day writes nothing; the first save creates the day.
"""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.Core.Clock import utc_now
from api.Modules.Billing.Services.feature_flags import opt_in_flag_enabled
from api.Core.Database import lock_store, one_row
from api.Modules.Fuel.Models import (
    BLEND, GRADE_KINDS, TANK, FuelBlendPart, FuelDay, FuelDayLine, FuelGrade,
)
from api.Modules.Fuel.Services.ready_grades import (
    GRADES_CHANGED, forget_removed, make_own, remove_grade, store_grades,
    stored_id,
)
from api.Modules.PosImport.Models import PosFuelGradeMovement
from api.Modules.PosImport.Services.movement_ingest import (
    is_day_report, summarise_fuel,
)

FUEL_FLAG = "fuel_book"

# An over / short this many gallons or more is flagged on the page: a
# stick misread shows as a big plus one day and a big minus the next.
LARGE_OVER_SHORT_GALLONS = 50.0

# How far back the opening looks for the last stick reading.
LOOKBACK_DAYS = 120

NAME_MAX = 40
CODE_MAX = 10

# The five numbers a person types on a grade's line.
LINE_FIELDS = (
    "gallons_sold", "amount_sold_cents", "delivered_gallons",
    "closing_inches", "closing_gallons",
)


class FuelError(Exception):
    """A request the fuel book refuses (422)."""


class FuelGradeNotFound(FuelError):
    """No such grade at this store (404)."""


class FuelGradeInUse(FuelError):
    """A grade that holds figures cannot be deleted (409)."""


def fuel_enabled(db: Session, store_id: int) -> bool:
    return opt_in_flag_enabled(db, store_id, FUEL_FLAG)


def _gal(value: float | None) -> float | None:
    return None if value is None else round(float(value), 3)


# ── Grades ───────────────────────────────────────────────────


def _grade(db: Session, store_id: int, grade_id: int) -> FuelGrade:
    """The store's grade of that id: a row of its own, or a ready-made
    one while it has none (``ready_grades``)."""
    wanted = stored_id(db, store_id, grade_id) or grade_id
    for grade in store_grades(db, store_id):
        if int(grade.id) == wanted:
            return grade
    raise FuelGradeNotFound(
        GRADES_CHANGED if grade_id < 0 else "That fuel grade was not found.",
    )


def own_grade(
    db: Session, store_id: int, grade_id: int, user_id: int | None,
) -> FuelGrade:
    """The same grade as a row something can be saved on."""
    grade = _grade(db, store_id, grade_id)
    if int(grade.id) > 0:
        return grade
    make_own(db, store_id, user_id)
    return _grade(db, store_id, grade_id)


def register_codes(db: Session, store_id: int) -> dict[str, date]:
    """Every grade number the register's day reports have sold, with
    the last day it did. A report also lists the grades that sold
    nothing: those hold no figure."""
    rows = (
        db.query(
            PosFuelGradeMovement.fuel_grade_id,
            func.max(PosFuelGradeMovement.book_date),
        )
        .filter(
            PosFuelGradeMovement.store_id == store_id,
            is_day_report(PosFuelGradeMovement),
            or_(
                PosFuelGradeMovement.sales_volume != 0,
                PosFuelGradeMovement.sales_amount_cents != 0,
            ),
        )
        .group_by(PosFuelGradeMovement.fuel_grade_id)
        .all()
    )
    return {str(code): last for code, last in rows if code}


def _typed_on(db: Session, grade: FuelGrade) -> bool:
    """A typed number on any day, or a delivery on an invoice."""
    from api.Modules.Fuel.Models import FuelInvoiceLine
    has_lines = db.query(FuelDayLine.id).filter(
        FuelDayLine.grade_id == grade.id,
    ).first() is not None
    on_invoice = db.query(FuelInvoiceLine.id).filter(
        FuelInvoiceLine.grade_id == grade.id,
    ).first() is not None
    return has_lines or on_invoice


def _has_figures(
    db: Session, grade: FuelGrade, sold: Collection[str],
) -> bool:
    """Something is typed on the grade, or the register sold it
    (``sold``: ``register_codes``)."""
    return grade.code in sold or _typed_on(db, grade)


def _in_a_mix(grade: FuelGrade, grades: Iterable[FuelGrade]) -> bool:
    return any(
        p.source_grade_id == grade.id for g in grades for p in g.blend_parts
    )


def grades_overview(db: Session, store_id: int) -> dict[str, Any]:
    grades = store_grades(db, store_id)
    known = {g.code for g in grades}
    sold = register_codes(db, store_id)
    return {
        "grades": [grade_row(db, g, grades, sold) for g in grades],
        "register_codes": [
            {"code": code, "last_day": last.isoformat()}
            for code, last in sorted(sold.items())
            if code not in known
        ],
    }


def grade_row(
    db: Session, grade: FuelGrade, grades: list[FuelGrade],
    sold: Collection[str],
) -> dict[str, Any]:
    names = {g.id: g.name for g in grades}
    has_figures = _has_figures(db, grade, sold)
    return {
        "id": int(grade.id),
        "code": grade.code,
        "name": grade.name,
        "kind": grade.kind,
        "blend": [
            {
                "source_grade_id": int(p.source_grade_id),
                "source_name": names.get(p.source_grade_id, ""),
                "percent": float(p.percent),
            }
            for p in grade.blend_parts
        ],
        "has_figures": has_figures,
        "in_use": has_figures or _in_a_mix(grade, grades),
    }


def _clean_name(name: str) -> str:
    cleaned = " ".join((name or "").split())
    if not cleaned:
        raise FuelError("Give the grade a name.")
    if len(cleaned) > NAME_MAX:
        raise FuelError(f"A grade name is at most {NAME_MAX} characters.")
    return cleaned


def _clean_code(code: str) -> str:
    cleaned = (code or "").strip()
    if not cleaned:
        raise FuelError("Give the grade the register's grade number.")
    if len(cleaned) > CODE_MAX or not cleaned.isalnum():
        raise FuelError(
            "The grade number is the register's: letters and digits, "
            f"at most {CODE_MAX}.",
        )
    return cleaned


def _assert_free(
    db: Session, store_id: int, *, name: str | None = None,
    code: str | None = None, but: int | None = None,
) -> None:
    for g in store_grades(db, store_id):
        if but is not None and g.id == but:
            continue
        if name is not None and g.name.casefold() == name.casefold():
            raise FuelError(f"There is already a grade named '{g.name}'.")
        if code is not None and g.code == code:
            raise FuelError(f"Grade number {code} is already set up.")


def add_grade(
    db: Session, store_id: int, *, code: str, name: str, kind: str = TANK,
    blend: list[tuple[int, float]] | None = None, user_id: int | None,
) -> FuelGrade:
    code = _clean_code(code)
    name = _clean_name(name)
    if kind not in GRADE_KINDS:
        raise FuelError("A grade is a tank or a blend.")
    # Beside somebody deleting the last one, or the row that says there
    # is none would stay with this one.
    lock_store(db, store_id)
    make_own(db, store_id, user_id)
    _assert_free(db, store_id, name=name, code=code)
    forget_removed(db, store_id)
    grade = FuelGrade(
        store_id=store_id, code=code, name=name, kind=kind,
        updated_by=user_id,
    )
    db.add(grade)
    db.flush()
    if blend:
        # A blend's mix can be set as it is added (owner, 2026-12-17:
        # choosing Blend shows the shares in the same popup).
        if kind != BLEND:
            raise FuelError("Only a blend is mixed from other grades.")
        _set_blend(db, store_id, grade, blend)
        db.flush()
    return grade


def _set_blend(
    db: Session, store_id: int, grade: FuelGrade,
    parts: list[tuple[int, float]],
) -> None:
    mix: dict[int, float] = {}
    for source_id, percent in parts:
        source = _grade(db, store_id, source_id)
        if source.id == grade.id:
            raise FuelError("A blend cannot be mixed from itself.")
        if source.kind != TANK:
            raise FuelError(
                f"{source.name} is a blend: a blend is mixed from grades "
                "with a tank.",
            )
        if source.id in mix:
            raise FuelError(f"{source.name} is in the mix twice.")
        if not 0 < percent <= 100:
            raise FuelError("Each share is more than 0% and at most 100%.")
        mix[int(source.id)] = percent
    if parts and abs(sum(p for _s, p in parts) - 100) > 0.01:
        raise FuelError("The shares of a blend add up to 100%.")
    grade.blend_parts.clear()
    db.flush()
    for source_id, percent in mix.items():
        grade.blend_parts.append(FuelBlendPart(
            store_id=store_id, source_grade_id=source_id,
            percent=round(float(percent), 2),
        ))


def update_grade(
    db: Session, store_id: int, grade_id: int, *,
    name: str | None = None, code: str | None = None, kind: str | None = None,
    blend: list[tuple[int, float]] | None = None, user_id: int | None,
) -> str:
    """Change a grade. Returns what changed, for the audit log; nothing
    changed is nothing to save (the caller rolls back)."""
    grade = own_grade(db, store_id, grade_id, user_id)
    if blend is not None:
        # A mix read before the grades were the store's own.
        blend = [
            (stored_id(db, store_id, source) or source, percent)
            for source, percent in blend
        ]
    changed: list[str] = []
    if name is not None:
        cleaned = _clean_name(name)
        if cleaned != grade.name:
            _assert_free(db, store_id, name=cleaned, but=grade.id)
            changed.append(f"renamed {grade.name} to {cleaned}")
            grade.name = cleaned
    if code is not None:
        # A typo in the register's grade number is fixed here: a grade
        # holding figures cannot be deleted and added again.
        cleaned = _clean_code(code)
        if cleaned != grade.code:
            _assert_free(db, store_id, code=cleaned, but=grade.id)
            changed.append(
                f"{grade.name}: grade number {grade.code} to {cleaned}",
            )
            grade.code = cleaned
    if kind is not None and kind != grade.kind:
        if kind not in GRADE_KINDS:
            raise FuelError("A grade is a tank or a blend.")
        if kind == BLEND and db.query(FuelBlendPart.id).filter(
            FuelBlendPart.source_grade_id == grade.id,
        ).first() is not None:
            raise FuelError(
                f"{grade.name} is in another grade's mix: it keeps its tank.",
            )
        if kind == BLEND and _typed_on(db, grade):
            # A blend has no tank: its typed sticks and invoice
            # deliveries would drop out of the books.
            raise FuelError(
                f"{grade.name} has stick readings or deliveries: it "
                "keeps its tank.",
            )
        changed.append(f"{grade.name} is now a {kind}")
        grade.kind = kind
        if kind == TANK:
            grade.blend_parts.clear()
    if blend is not None:
        if grade.kind != BLEND and blend:
            raise FuelError("Only a blend is mixed from other grades.")
        before = {(p.source_grade_id, float(p.percent)) for p in grade.blend_parts}
        if {(s, round(float(p), 2)) for s, p in blend} != before:
            _set_blend(db, store_id, grade, blend)
            changed.append(f"set the mix of {grade.name}")
    if changed:
        grade.updated_by = user_id
    db.flush()
    return "; ".join(changed)


def delete_grade(
    db: Session, store_id: int, grade_id: int, user_id: int | None = None,
) -> str:
    """Only a grade with no figures that no blend is mixed from. An
    invoice line has no cascade: deleting its grade would fail or orphan
    it; a sold blend's gallons would go back into the tanks of every
    past day."""
    # Two people deleting the last two at once must leave the "none
    # here" row (``remove_grade``).
    lock_store(db, store_id)
    grade = own_grade(db, store_id, grade_id, user_id)
    if (
        _in_a_mix(grade, store_grades(db, store_id))
        or _has_figures(db, grade, register_codes(db, store_id))
    ):
        raise FuelGradeInUse(
            f"{grade.name} holds figures or is in a blend, so it stays.",
        )
    name = grade.name
    remove_grade(db, grade)
    return name


# ── The register's fuel sales ────────────────────────────────


def register_sales(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, dict[str, tuple[float, int]]]:
    """Day → grade number → (gallons, cents) from the register's
    business-day fuel reports between ``start`` and ``end``."""
    rows = (
        db.query(PosFuelGradeMovement)
        .filter(
            PosFuelGradeMovement.store_id == store_id,
            is_day_report(PosFuelGradeMovement),
            PosFuelGradeMovement.book_date >= start,
            PosFuelGradeMovement.book_date <= end,
        )
        .order_by(
            PosFuelGradeMovement.book_date,
            PosFuelGradeMovement.begin_date, PosFuelGradeMovement.begin_time,
            PosFuelGradeMovement.detail_seq,
        )
        .all()
    )
    by_day: dict[date, list[Any]] = {}
    for r in rows:
        by_day.setdefault(r.book_date, []).append(r)
    return {
        day: {
            g.grade_id: (round(g.sales_volume, 3), int(g.sales_amount_cents))
            for g in summarise_fuel(day_rows)
        }
        for day, day_rows in by_day.items()
    }


# ── The day ──────────────────────────────────────────────────


@dataclass
class LineFigures:
    grade: FuelGrade
    register_gallons: float | None = None
    register_amount_cents: int | None = None
    gallons_sold: float | None = None          # typed
    amount_sold_cents: int | None = None       # typed
    sold_gallons: float = 0.0                  # what counts
    sold_amount_cents: int = 0
    delivered_gallons: float | None = None     # typed
    # What the day's fuel invoices delivered of this grade, and their
    # cost per gallon (cents); None without an invoice.
    invoice_gallons: float | None = None
    invoice_cost_per_gallon_cents: int | None = None
    blend_out_gallons: float = 0.0
    opening_inches: float | None = None
    opening_gallons: float | None = None
    opening_from: date | None = None
    opening_estimated: bool = False
    books_gallons: float | None = None
    closing_inches: float | None = None
    closing_gallons: float | None = None
    over_short_gallons: float | None = None
    large_over_short: bool = False
    # A stick was read and nobody knows what was sold on this day since
    # the stick before it: no over / short.
    sold_missing: date | None = None
    # A stick was read and a grade sold since the one before it has no
    # tank to come out of (``sale_on_no_tank``): no over / short.
    sold_no_tank: str | None = None
    # The day the same delivery seems to count again (typed on one day,
    # its invoice dated another).
    delivery_again: date | None = None


@dataclass
class DayFigures:
    day: date
    grades: list[FuelGrade]
    lines: list[LineFigures]
    # Grade numbers the register sold that are not set up.
    unset: list[tuple[str, float, int]] = field(default_factory=list)
    has_register_data: bool = False
    notes: str = ""
    updated_at: Any = None


def _lines_between(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, dict[int, FuelDayLine]]:
    rows = (
        db.query(FuelDay.day, FuelDayLine)
        .join(FuelDayLine, FuelDayLine.fuel_day_id == FuelDay.id)
        .filter(
            FuelDay.store_id == store_id,
            FuelDay.day >= start, FuelDay.day <= end,
        )
        .all()
    )
    out: dict[date, dict[int, FuelDayLine]] = {}
    for day, line in rows:
        out.setdefault(day, {})[int(line.grade_id)] = line
    return out


def _days(start: date, end: date) -> Iterable[date]:
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def first_day_without_sales(
    grade: FuelGrade, after: date, day: date,
    register: dict[date, Any], typed: dict[date, dict[int, FuelDayLine]],
) -> date | None:
    """The first day after ``after``, up to ``day``, on which nobody
    knows what the tank sold: no fuel report from the register and no
    gallons typed (0 is typed for a day the store was shut). A stick
    read over such a day would call every gallon sold a loss."""
    for d in _days(after + timedelta(days=1), day):
        if register.get(d):
            continue
        line = typed.get(d, {}).get(int(grade.id))
        if line is None or line.gallons_sold is None:
            return d
    return None


def sale_on_no_tank(
    grades: Iterable[FuelGrade], after: date, day: date,
    register: dict[date, dict[str, tuple[float, int]]],
    typed: dict[date, dict[int, FuelDayLine]],
) -> str | None:
    """The first grade sold after ``after``, up to ``day``, whose
    gallons nobody can say which tank they left: a grade number not set
    up, or a blend with no mix. Every tank's over / short would call
    them a loss, so there is none until the grade is set up (past days
    then come right by themselves)."""
    grades = list(grades)
    known = {g.code for g in grades}
    unmixed = [g for g in grades if g.kind == BLEND and not g.blend_parts]
    for d in _days(after + timedelta(days=1), day):
        sold = register.get(d, {})
        for code in sorted(sold):
            if code not in known and sold[code][0] > 0:
                return code
        for g in unmixed:
            line = typed.get(d, {}).get(int(g.id))
            gallons = (
                line.gallons_sold
                if line is not None and line.gallons_sold is not None
                else sold.get(g.code, (0.0, 0))[0]
            )
            if gallons > 0:
                return str(g.name)
    return None


# A delivery typed on one day and its invoice dated another, this near
# and this alike (net and gross gallons differ by about 1%).
SAME_DELIVERY_DAYS = 3
SAME_DELIVERY_SHARE = 0.02


def _delivery_again(
    grade: FuelGrade, day: date,
    typed: dict[date, dict[int, FuelDayLine]],
    invoiced: dict[date, dict[int, tuple[float, int]]],
) -> date | None:
    """The other day this day's delivery seems to be counted on."""
    gid = int(grade.id)

    def by_hand(d: date) -> float:
        line = typed.get(d, {}).get(gid)
        value = line.delivered_gallons if line is not None else None
        return float(value or 0)

    def by_invoice(d: date) -> float:
        line = typed.get(d, {}).get(gid)
        if line is not None and line.delivered_gallons is not None:
            return 0.0
        return invoiced.get(d, {}).get(gid, (0.0, 0))[0]

    def only_typed(d: date) -> float:
        return 0.0 if gid in invoiced.get(d, {}) else by_hand(d)

    near = [
        day + timedelta(days=n * sign)
        for n in range(1, SAME_DELIVERY_DAYS + 1) for sign in (1, -1)
    ]
    for mine, other in (
        (only_typed(day), by_invoice), (by_invoice(day), only_typed),
    ):
        for d in near:
            there = other(d)
            if mine > 0 and there > 0 and (
                abs(mine - there) <= SAME_DELIVERY_SHARE * max(mine, there)
            ):
                return d
    return None


def fuel_day(db: Session, store_id: int, day: date) -> DayFigures:
    """The fuel book for ``day``. A pure read."""
    grades = store_grades(db, store_id)
    start = day - timedelta(days=LOOKBACK_DAYS)
    soon = day + timedelta(days=SAME_DELIVERY_DAYS)
    typed = _lines_between(db, store_id, start, soon)
    register = register_sales(db, store_id, start, day)
    from api.Modules.Fuel.Services.invoices import (
        cost_per_gallon_cents, deliveries,
    )
    invoiced = deliveries(db, store_id, start, soon)
    blends = [g for g in grades if g.kind == BLEND]

    def sold(d: date, grade: FuelGrade) -> float:
        line = typed.get(d, {}).get(int(grade.id))
        if line is not None and line.gallons_sold is not None:
            return float(line.gallons_sold)
        return register.get(d, {}).get(grade.code, (0.0, 0))[0]

    def blend_out(d: date, grade: FuelGrade) -> float:
        return sum(
            sold(d, b) * float(p.percent) / 100
            for b in blends for p in b.blend_parts
            if int(p.source_grade_id) == int(grade.id)
        )

    def delivered(d: date, grade: FuelGrade) -> float:
        """A typed number, else what the day's invoices delivered."""
        line = typed.get(d, {}).get(int(grade.id))
        if line is not None and line.delivered_gallons is not None:
            return float(line.delivered_gallons)
        return invoiced.get(d, {}).get(int(grade.id), (0.0, 0))[0]

    today_typed = typed.get(day, {})
    today_register = register.get(day, {})
    lines: list[LineFigures] = []
    for grade in grades:
        line = today_typed.get(int(grade.id))
        reg = today_register.get(grade.code)
        fig = LineFigures(
            grade=grade,
            register_gallons=reg[0] if reg else None,
            register_amount_cents=reg[1] if reg else None,
        )
        if line is not None:
            fig.gallons_sold = _gal(line.gallons_sold)
            fig.amount_sold_cents = (
                None if line.amount_sold_cents is None
                else int(line.amount_sold_cents)
            )
            fig.delivered_gallons = _gal(line.delivered_gallons)
            fig.closing_inches = _gal(line.closing_inches)
            fig.closing_gallons = _gal(line.closing_gallons)
        inv = invoiced.get(day, {}).get(int(grade.id))
        if inv is not None:
            fig.invoice_gallons = inv[0]
            fig.invoice_cost_per_gallon_cents = cost_per_gallon_cents(inv[1], inv[0])
        fig.sold_gallons = round(sold(day, grade), 3)
        fig.sold_amount_cents = (
            fig.amount_sold_cents if fig.amount_sold_cents is not None
            else (reg[1] if reg else 0)
        )
        if grade.kind == TANK:
            _tank_figures(fig, grade, grades, day, typed, sold, blend_out,
                          delivered, register)
            fig.delivery_again = _delivery_again(grade, day, typed, invoiced)
        lines.append(fig)

    known = {g.code for g in grades}
    day_row = (
        db.query(FuelDay)
        .filter(FuelDay.store_id == store_id, FuelDay.day == day)
        .one_or_none()
    )
    return DayFigures(
        day=day, grades=grades, lines=lines,
        unset=[
            (code, gallons, cents)
            for code, (gallons, cents) in sorted(today_register.items())
            if code not in known and (gallons or cents)
        ],
        has_register_data=bool(today_register),
        notes=day_row.notes if day_row is not None else "",
        updated_at=day_row.updated_at if day_row is not None else None,
    )


def _tank_figures(
    fig: LineFigures, grade: FuelGrade, grades: list[FuelGrade], day: date,
    typed: dict[date, dict[int, FuelDayLine]],
    sold: Any, blend_out: Any, delivered: Any, register: dict[date, Any],
) -> None:
    gid = int(grade.id)
    # The last day before this one with a stick reading.
    last = max(
        (
            d for d, lines in typed.items()
            if d < day and gid in lines
            and lines[gid].closing_gallons is not None
        ),
        default=None,
    )
    if last is not None:
        reading = typed[last][gid]
        inventory = float(reading.closing_gallons or 0)
        for d in _days(last + timedelta(days=1), day - timedelta(days=1)):
            inventory += delivered(d, grade) - sold(d, grade) - blend_out(d, grade)
        fig.opening_gallons = round(inventory, 3)
        fig.opening_from = last
        fig.opening_estimated = last != day - timedelta(days=1)
        if not fig.opening_estimated:
            fig.opening_inches = _gal(reading.closing_inches)
    fig.blend_out_gallons = round(blend_out(day, grade), 3)
    if fig.opening_gallons is not None:
        fig.books_gallons = round(
            fig.opening_gallons + delivered(day, grade)
            - fig.sold_gallons - fig.blend_out_gallons,
            3,
        )
        if fig.closing_gallons is not None and last is not None:
            fig.sold_missing = first_day_without_sales(
                grade, last, day, register, typed,
            )
            fig.sold_no_tank = sale_on_no_tank(
                grades, last, day, register, typed,
            )
        if (
            fig.closing_gallons is not None
            and fig.sold_missing is None and fig.sold_no_tank is None
        ):
            fig.over_short_gallons = round(
                fig.closing_gallons - fig.books_gallons, 3,
            )
            fig.large_over_short = (
                abs(fig.over_short_gallons) >= LARGE_OVER_SHORT_GALLONS
            )


def save_day(
    db: Session, store_id: int, day: date, *,
    lines: list[dict[str, Any]] | None = None, notes: str | None = None,
    user_id: int | None,
) -> None:
    """Store what a person typed. A line changes only the numbers sent
    with it (None clears one), so a page opened before somebody else
    saved never wipes what they typed; a number equal to the register's figure is stored as
    "take the register's", so a later correction from the register
    still reaches it. The caller commits."""
    row = one_row(db, FuelDay, {"store_id": store_id, "day": day}, notes="")
    if notes is not None:
        row.notes = notes.strip()[:1000]
    register = register_sales(db, store_id, day, day).get(day, {})
    from api.Modules.Fuel.Services.invoices import deliveries
    invoiced = deliveries(db, store_id, day, day).get(day, {})
    existing = {int(line.grade_id): line for line in row.lines}
    for sent in lines or []:
        grade = _grade(db, store_id, int(sent["grade_id"]))
        line = existing.get(int(grade.id))
        values = {
            key: sent[key] if key in sent else getattr(line, key, None)
            for key in LINE_FIELDS
        }
        reg = register.get(grade.code)
        if reg is not None:
            if values["gallons_sold"] is not None and round(
                float(values["gallons_sold"]), 3,
            ) == reg[0]:
                values["gallons_sold"] = None
            if values["amount_sold_cents"] == reg[1]:
                values["amount_sold_cents"] = None
        inv = invoiced.get(int(grade.id))
        if (
            inv is not None and values["delivered_gallons"] is not None
            and round(float(values["delivered_gallons"]), 3) == inv[0]
        ):
            # The invoices' own figure: follow them, so a corrected
            # invoice still reaches the day.
            values["delivered_gallons"] = None
        if all(v is None for v in values.values()):
            if line is not None:
                row.lines.remove(line)
            continue
        if line is None:
            grade = own_grade(db, store_id, int(grade.id), user_id)
            line = FuelDayLine(store_id=store_id, grade_id=grade.id)
            row.lines.append(line)
            existing[int(grade.id)] = line
        for key, value in values.items():
            setattr(line, key, value)
    row.updated_by = user_id
    row.updated_at = utc_now()
    db.flush()


__all__ = [
    "FUEL_FLAG", "FuelError", "FuelGradeInUse", "FuelGradeNotFound",
    "LARGE_OVER_SHORT_GALLONS", "LINE_FIELDS", "LOOKBACK_DAYS",
    "DayFigures", "LineFigures", "add_grade", "delete_grade",
    "first_day_without_sales", "fuel_day",
    "fuel_enabled", "grade_row", "grades_overview", "own_grade",
    "register_codes",
    "register_sales", "sale_on_no_tank", "save_day", "store_grades", "update_grade",
]
