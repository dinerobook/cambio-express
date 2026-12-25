"""DayClose — a department's commission, day by day.

The owner (2026-12-23): the lottery's and the services' percent goes up
and down. A new one counts from a day the person picks (today unless
said); the days before keep the old one, so a month already closed
never moves. The rows are ``DepartmentCommission``.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import Department, DepartmentCommission


@dataclass(frozen=True)
class Period:
    """A percent and the days it counts for, both included (None: from
    the start / still)."""
    rate: float
    since: date | None = None
    until: date | None = None


def set_commission(
    db: Session, dept: Department, rate: float | None, *,
    since: date | None, today: date, dated: bool,
) -> None:
    """Give ``dept`` a percent from ``since`` on (today when left out).
    ``dated`` false: the one before it was never an answer (a new
    department, or a guess nobody had looked at), so the new one counts
    for all its days."""
    was, new = float(dept.commission_rate or 0), float(rate or 0)
    if new == was and since is None:
        return
    rows = db.query(DepartmentCommission).filter_by(department_id=int(dept.id))
    if new == was and rows.first() is None:
        return
    if not dated and since is None:
        rows.delete(synchronize_session=False)
    else:
        start = since or today
        if rows.first() is None:
            db.add(DepartmentCommission(
                store_id=dept.store_id, department_id=dept.id, since=None, rate=was,
            ))
        rows.filter(DepartmentCommission.since >= start).delete(
            synchronize_session=False,
        )
        db.add(DepartmentCommission(
            store_id=dept.store_id, department_id=dept.id, since=start, rate=new,
        ))
    dept.commission_rate = new or None  # type: ignore[assignment]
    db.flush()


def made_today(db: Session, dept: Department) -> bool:
    """Whether the department was added on the store's today: a store
    being set up tries a few things, and none of them is history."""
    from api.Core.Clock import local_day_start_utc, local_today
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, int(dept.store_id))
    timezone = store.timezone if store is not None else None
    return bool(
        dept.created_at
        and dept.created_at >= local_day_start_utc(local_today(timezone), timezone)
    )


def has_percents(db: Session, dept: Department) -> bool:
    """Whether the department's percent has changed on a day before."""
    return db.query(DepartmentCommission.id).filter_by(
        department_id=int(dept.id),
    ).first() is not None


def has_history(db: Session, dept: Department) -> bool:
    """Whether the department was somewhere before (one that was deleted
    and came back)."""
    from api.Modules.StoreBook.Models import DepartmentPastLine
    return db.query(DepartmentPastLine.id).filter_by(
        department_id=int(dept.id),
    ).first() is not None


def commission_periods(db: Session, store_id: int) -> dict[int, list[Period]]:
    """``{department id: its percents, in order}`` for the departments
    whose percent has changed."""
    # One percent a day: the last one said.
    held: dict[int, dict[date | None, DepartmentCommission]] = {}
    for row in db.query(DepartmentCommission).filter_by(
        store_id=store_id,
    ).order_by(DepartmentCommission.id):
        since: Any = row.since
        held.setdefault(int(row.department_id), {})[since] = row
    out: dict[int, list[Period]] = {}
    for dept_id, by_day in held.items():
        rows = sorted(
            by_day.values(), key=lambda r: (r.since is not None, r.since or date.min),
        )
        ends = [r.since - timedelta(days=1) for r in rows[1:]]
        out[dept_id] = [
            Period(float(r.rate), r.since, until)  # type: ignore[arg-type]
            for r, until in zip(rows, [*ends, None])
        ]
    return out


def rate_on(periods: Sequence[Period], day: date) -> float:
    """The percent that counted that day."""
    for period in periods:
        if period.until is None or day <= period.until:
            return period.rate
    return 0.0


__all__ = [
    "Period", "commission_periods", "has_history", "has_percents",
    "made_today", "rate_on", "set_commission",
]
