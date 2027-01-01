"""DayClose — register department numbers no department holds.

The register's day report (Passport's merchandise code movement) sells
under a department NUMBER. When no department here holds that number
(never set up, or its department was deleted, which frees its numbers),
the sale has nowhere to go: the Daily book cannot be filled for that
day (``register_day``'s ``departments`` problem).

The owner (2026-12-10): a store adds a service (money orders, lottery)
months after it opened; with its old back office that took a phone
call. Here the register tells the store: the bell counts these numbers
(``departments.missing``), and the Departments page lists them, each
with "Set up", which opens the department form with the number and the
register's own name for it filled in. The Chart of accounts then asks
whether its sales show on the Daily book, In or Out.

A number counts when it sold something in the last ``LOOK_BACK_DAYS``
store days. A pure read.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.Core.Names import capital_words
from api.Modules.DayClose.Models import Department

# How far back a sale under an unknown number still counts.
LOOK_BACK_DAYS = 30


@dataclass(frozen=True)
class MissingNumber:
    """One department number the register sold under, held by none."""
    code: str
    # The register's own name for it, as on its latest day report, each
    # word with a capital.
    name: str
    first_day: date
    last_day: date
    # What it sold on ``last_day`` (cents, after refunds and promotions).
    last_amount_cents: int


def _unheld(db: Session, store_id: int, today: date):  # type: ignore[no-untyped-def]
    from api.Modules.PosImport.Models import (
        PosMerchandiseCodeMovement as Mcm, PosMerchandiseMap,
    )
    from api.Modules.PosImport.Services.movement_ingest import is_day_report
    held = select(PosMerchandiseMap.merchandise_code).join(
        Department, Department.id == PosMerchandiseMap.department_id,
    ).where(
        PosMerchandiseMap.store_id == store_id, Department.is_active.is_(True),
    )
    return db.query(Mcm).filter(
        Mcm.store_id == store_id,
        is_day_report(Mcm),
        Mcm.book_date >= today - timedelta(days=LOOK_BACK_DAYS),
        Mcm.sales_amount_cents != 0,
        Mcm.merchandise_code.not_in(held),
    )


def missing_summary(
    db: Session, store_id: int, today: date,
) -> tuple[int, date | None]:
    """(how many numbers, the oldest day one sold) — the bell's item."""
    from api.Modules.PosImport.Models import PosMerchandiseCodeMovement as Mcm

    count, oldest = _unheld(db, store_id, today).with_entities(
        func.count(func.distinct(Mcm.merchandise_code)),
        func.min(Mcm.book_date),
    ).one()
    return int(count or 0), oldest


def missing_numbers(
    db: Session, store_id: int, today: date,
) -> list[MissingNumber]:
    """Every such number, the latest seller first."""
    from api.Modules.PosImport.Models import PosMerchandiseCodeMovement as Mcm
    from api.Modules.PosImport.Services.movement_ingest import day_report_rows
    from api.Modules.StoreBook.Services.accounts import (
        day_mcm_is_net, department_net_cents,
    )

    spans = _unheld(db, store_id, today).with_entities(
        Mcm.merchandise_code,
        func.min(Mcm.book_date),
        func.max(Mcm.book_date),
    ).group_by(Mcm.merchandise_code).all()
    out: list[MissingNumber] = []
    for code, first, last in spans:
        day_rows = day_report_rows(db, Mcm, store_id, last)
        net_mcm = day_mcm_is_net(db, store_id, last, day_rows)
        rows = [r for r in day_rows if str(r.merchandise_code) == str(code)]
        names = [str(r.description or "").strip() for r in rows]
        out.append(MissingNumber(
            code=str(code),
            name=capital_words(next((n for n in names if n), "")),
            first_day=first, last_day=last,
            last_amount_cents=sum(
                department_net_cents(r, net_mcm=net_mcm) for r in rows
            ),
        ))
    out.sort(key=lambda m: (-m.last_day.toordinal(), m.code))
    return out


__all__ = [
    "LOOK_BACK_DAYS", "MissingNumber", "missing_numbers", "missing_summary",
]
