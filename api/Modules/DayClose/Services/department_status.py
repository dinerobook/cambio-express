"""DayClose — which departments still need a person, and why.

The Departments page says "22 are done. 3 need you." (owner,
2026-12-23) and asks only those. A department needs a person when:

* ``kind``: nobody picked its type and its name leaves a doubt, or
  says something else than what it is set to;
* ``commission``: it is sold for a commission, and nobody said what
  the store keeps.

``waiting``: nobody said on the Chart of accounts whether the Daily book
shows it In, Out or not at all (a store with the register feed on;
nobody without the Chart of accounts box is told).

``wrong_way``: the register keeps sending its money the other way round
(sales as a minus, payouts as a plus). The sign never moves a figure
between In and Out by itself: goods come in minus on a day of refunds.
So a person is told, and nothing changes. A pure read.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.DayClose.Services.department_guess import suggest
from api.Modules.DayClose.Services.department_types import (
    list_types, takes_commission,
)

LOOK_BACK_DAYS = 30
# Fewer days than this say nothing about which way the money goes.
WRONG_WAY_DAYS = 3


@dataclass(frozen=True)
class Status:
    needs: str | None = None        # kind | commission
    waiting: bool = False
    wrong_way: bool = False


def _wrong_way(
    db: Session, store_id: int, today: date, outs: dict[str, bool],
) -> set[str]:
    """The register numbers whose money came the other way round on more
    than half of the days they sold. ``outs``: number → money out."""
    from api.Modules.PosImport.Models import PosMerchandiseCodeMovement as Mcm
    from api.Modules.PosImport.Services.movement_ingest import is_day_report
    if not outs:
        return set()
    days: dict[str, list[bool]] = {}
    for code, _day, cents in db.query(
        Mcm.merchandise_code, Mcm.book_date, func.sum(Mcm.sales_amount_cents),
    ).filter(
        Mcm.store_id == store_id, is_day_report(Mcm),
        Mcm.book_date >= today - timedelta(days=LOOK_BACK_DAYS),
    ).group_by(Mcm.merchandise_code, Mcm.book_date):
        if cents and str(code) in outs:
            days.setdefault(str(code), []).append((cents > 0) == outs[str(code)])
    return {
        code for code, wrong in days.items()
        if sum(wrong) >= WRONG_WAY_DAYS and sum(wrong) * 2 > len(wrong)
    }


def department_status(
    db: Session, store_id: int, departments: Iterable[Any], *,
    places: dict[int, tuple[str, bool]], codes: dict[int, list[str]],
    today: date, may_place: bool = True,
) -> dict[int, Status]:
    """``{department id: Status}``. ``places`` and ``codes`` are the
    list's own (``department_places``, ``pos_codes_by_department``)."""
    from api.Modules.StoreBook.Services.register_day import register_day_enabled
    rows = list(departments)
    types = list_types(db)
    by_key = {str(t.key): t for t in types}
    asks_line = may_place and register_day_enabled(db, store_id)

    outs: dict[str, bool] = {}
    for d in rows:
        typ = by_key.get(str(d.department_type))
        out = bool(d.is_negative_sales) or (typ is not None and typ.book_side == "out")
        for code in codes.get(int(d.id), []):
            outs[str(code)] = out
    wrong = _wrong_way(db, store_id, today, outs)

    out_rows: dict[int, Status] = {}
    for d in rows:
        typ = by_key.get(str(d.department_type))
        needs: str | None = None
        if typ is None:
            needs = "kind"
        elif not d.kind_answered:
            said = suggest(str(d.name or ""), types)
            if said.type_group != typ.group_key or (
                said.negative and not d.is_negative_sales
            ):
                needs = "kind"
        if needs is None and typ is not None and not d.kind_answered and (
            takes_commission(typ) and typ.commission_rate
            and d.commission_rate is None
        ):
            needs = "commission"
        numbers = codes.get(int(d.id), [])
        out_rows[int(d.id)] = Status(
            needs, bool(asks_line and places[int(d.id)][1]),
            any(str(c) in wrong for c in numbers),
        )
    return out_rows


__all__ = ["LOOK_BACK_DAYS", "Status", "department_status"]
