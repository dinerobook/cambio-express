"""PosImport — movement reports into their tables, and the helpers
that read a day back out of them (G-7).

Ingest is replace-by-report: a report's rows are deleted by its key
(store, family, business date, begin date + time, report periods —
``MovementHeader.key``) and written again, so a re-sent or
regenerated file never doubles anything. Of several copies the one the
register sent last counts, whichever arrives last (``sent_later``;
every case: ``SCENARIOS.md`` of this module). Nothing here writes a book:
the Daily book (``StoreBook/Services/register_day``) and the Fuel book
read their figures from these tables.

The readers are careful about the two traps the real files hold:

* FGM meter readings (non-resettable totals) are stated once per pump
  position and repeated on every price-tier row. They are read once
  per (grade, position), from the latest report of the day, never
  summed across tiers or reports.
* MSM mixes subtotals and their parts. Rows are returned in file
  order with a ``role``: ``subtotal`` (no modifier, and the same code /
  sub code / tender also has rows with one), ``part`` (a row such a
  subtotal adds up) or ``""``. Nothing sums the family.

Only the business-day reports (``DAY_REPORT_PERIOD``) are read — a
site that also sends shift reports would otherwise count each sale
twice.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import and_
from sqlalchemy.orm import Session

from api.Modules.PosImport.Models import (
    PosFuelGradeMovement,
    PosItemSalesMovement,
    PosMerchandiseCodeMovement,
    PosMiscSummaryMovement,
    PosTaxLevelMovement,
)
from api.Modules.PosImport.Services.movement import MovementReport

# The family's table. TPM has none: the file is accepted, nothing kept.
FAMILY_MODELS: dict[str, Any] = {
    "FGM": PosFuelGradeMovement,
    "ISM": PosItemSalesMovement,
    "MCM": PosMerchandiseCodeMovement,
    "MSM": PosMiscSummaryMovement,
    "TLM": PosTaxLevelMovement,
}

# A business-day report (Passport's Store Close): PrimaryReportPeriod 2
# with SecondaryReportPeriod 0, as every day report in the sample site's
# export is. A Shift Close is a part of that same primary period (the
# secondary period counts the shifts), and a store may have both ticked
# on Passport, so a report with a secondary period is stored but never
# read into a day: its sales are already in the Store Close.
DAY_REPORT_PERIOD = 2


def is_day_report(model: Any) -> Any:
    """The SQL test for a business-day report's rows: the one filter
    every reader of the movement tables uses, so no shift report is
    ever added to a day."""
    return and_(
        model.primary_report_period == DAY_REPORT_PERIOD,
        model.secondary_report_period == 0,
    )


def is_shift_report(model: Any) -> Any:
    """The SQL test for a Shift Close's rows: a part of the business
    day, never read into it. Its one reader asks whether shifts are all
    a day has."""
    return and_(
        model.primary_report_period == DAY_REPORT_PERIOD,
        model.secondary_report_period > 0,
    )


# The register's own file name, e.g. MSM340YYMMDDHHMMSS<number>.xml: the
# report, three figures (340 in every real file seen), the moment it
# wrote the file and a number that grows with every file it writes.
_REGISTER_FILE = re.compile(
    r"[A-Z]{3}[0-9]{3}([0-9]{12})([0-9]+)\.xml", re.IGNORECASE,
)


def _sent(filename: str) -> tuple[datetime, int] | None:
    """When the register wrote the file, as its name says; None for a
    name that is not the register's."""
    m = _REGISTER_FILE.fullmatch(filename)
    if m is None:
        return None
    try:
        return datetime.strptime(m[1], "%y%m%d%H%M%S"), int(m[2])
    except ValueError:
        return None


def sent_later(filename: str, than: str) -> bool:
    """True when the register sent ``filename`` after ``than``. The
    time decides, the number only within one second: a new register
    starts its numbers over. False when either name does not say."""
    a, b = _sent(filename), _sent(than)
    return a is not None and b is not None and a > b


def ingest_movement_report(
    db: Session, store_id: int, report: MovementReport, *, source_file: str,
) -> bool:
    """Replace one report's rows. False, and nothing changed, when the
    rows held are from a copy the register sent later than this one
    (owner, 2026-12-28). The caller commits."""
    model = FAMILY_MODELS.get(report.family)
    if model is None:
        return True
    held = db.query(model).filter_by(store_id=store_id, **report.header.key())
    copy = held.with_entities(model.source_file).first()
    if copy is not None and sent_later(copy[0], source_file):
        return False
    held.delete(synchronize_session=False)
    header = report.header.columns()
    for seq, row in enumerate(report.rows, 1):
        db.add(model(
            store_id=store_id,
            source_file=source_file[:120],
            detail_seq=seq,
            **header,
            **row,
        ))
    db.flush()
    return True


# ── Day summaries ──────────────────────────────────────────


@dataclass
class FuelGradeDay:
    grade_id: str
    sales_volume: float = 0.0
    sales_amount_cents: int = 0
    # Lifetime pump meters at the end of the day: one reading per
    # position, added across positions — never across tiers.
    meter_volume: float = 0.0
    meter_amount_cents: int = 0
    positions: int = 0


def day_report_rows(
    db: Session, model: Any, store_id: int, day: date,
) -> list[Any]:
    """One family's rows from the business-day reports of ``day`` (the
    books' day: the date holding most of the period), in report then
    file order. Shift and other periods are left out, so nothing is
    read twice."""
    return list(
        db.query(model)
        .filter(
            model.store_id == store_id, model.book_date == day,
            is_day_report(model),
        )
        .order_by(model.begin_date, model.begin_time, model.detail_seq)
        .all()
    )


def _end_of(row: Any) -> tuple[date, time]:
    return (
        row.end_date or row.begin_date,
        row.end_time or row.begin_time,
    )


def summarise_fuel(rows: list[Any]) -> list[FuelGradeDay]:
    """Per grade: sales added over every position and tier; meter
    readings taken once per (grade, position) from the row of the
    latest report, so neither price tiers nor several reports in one
    day inflate them."""
    grades: dict[str, FuelGradeDay] = {}
    latest_meter: dict[tuple[str, str], Any] = {}
    for r in rows:
        g = grades.setdefault(r.fuel_grade_id, FuelGradeDay(r.fuel_grade_id))
        g.sales_volume += float(r.sales_volume or 0)
        g.sales_amount_cents += int(r.sales_amount_cents or 0)
        key = (r.fuel_grade_id, r.fuel_position_id)
        seen = latest_meter.get(key)
        if seen is None or _end_of(r) > _end_of(seen):
            latest_meter[key] = r
    for (grade_id, _pos), r in latest_meter.items():
        g = grades[grade_id]
        g.meter_volume += float(r.non_resettable_total_volume or 0)
        g.meter_amount_cents += int(r.non_resettable_total_amount_cents or 0)
        g.positions += 1
    for g in grades.values():
        g.sales_volume = round(g.sales_volume, 3)
        g.meter_volume = round(g.meter_volume, 3)
    return sorted(grades.values(), key=lambda g: g.grade_id)


def msm_roles(rows: list[Any]) -> list[str]:
    """``subtotal`` / ``part`` / ``""`` for each MSM row, same order.

    A group is one report's (code, sub code, tender). When it holds
    both a row without a modifier and rows with one, the former is
    the subtotal of the latter — payouts / vendorPay. Summing the
    whole group counts every payout twice."""
    def group(r: Any) -> tuple[Any, ...]:
        return (
            r.begin_date, r.begin_time, r.summary_code, r.summary_sub_code,
            r.tender_code, r.tender_sub_code,
        )

    has_plain: set[tuple[Any, ...]] = set()
    has_modified: set[tuple[Any, ...]] = set()
    for r in rows:
        (has_plain if r.summary_sub_code_modifier is None else has_modified).add(
            group(r),
        )
    split = has_plain & has_modified
    roles = []
    for r in rows:
        if group(r) not in split:
            roles.append("")
        elif r.summary_sub_code_modifier is None:
            roles.append("subtotal")
        else:
            roles.append("part")
    return roles


__all__ = [
    "DAY_REPORT_PERIOD", "FAMILY_MODELS", "FuelGradeDay",
    "day_report_rows", "ingest_movement_report", "is_day_report", "msm_roles",
    "sent_later", "summarise_fuel",
]
