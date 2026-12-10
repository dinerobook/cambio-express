"""Departments item: the register sold under a department number that
no department here holds.

The owner (2026-12-10): "missing department ka unko show ho agar koi
delete kar deta ha". A number shows when the register's day report
(Passport's merchandise code movement) sold something under it in the
last ``LOOK_BACK_DAYS`` store days and no department holds it: it was
never set up, or its department was deleted (deleting frees its
numbers). One item for all such numbers; it goes the moment each
number is given to a department.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from api.Modules.Notifications.Services.bell.types import (
    BellContext, BellItem, BellSource,
)

# How far back a sale under an unknown number still counts.
LOOK_BACK_DAYS = 30


def collect_missing(ctx: BellContext) -> list[BellItem]:
    from api.Modules.PosImport.Models import (
        PosMerchandiseCodeMovement as Mcm, PosMerchandiseMap,
    )
    from api.Modules.PosImport.Services.movement_ingest import (
        DAY_REPORT_PERIOD,
    )
    held = select(PosMerchandiseMap.merchandise_code).where(
        PosMerchandiseMap.store_id == ctx.store_id,
    )
    count, oldest = ctx.db.query(
        func.count(func.distinct(Mcm.merchandise_code)),
        func.min(Mcm.business_date),
    ).filter(
        Mcm.store_id == ctx.store_id,
        Mcm.primary_report_period == DAY_REPORT_PERIOD,
        Mcm.business_date >= ctx.today - timedelta(days=LOOK_BACK_DAYS),
        Mcm.sales_amount_cents != 0,
        Mcm.merchandise_code.not_in(held),
    ).one()
    if not count:
        return []
    return [BellItem(
        key="departments.missing", kind="departments.missing",
        urgency="overdue", count=int(count), day=oldest,
    )]


MISSING = BellSource(
    kind="departments.missing",
    # Fixing it is adding the department (or giving an existing one
    # the number, which is an edit; Add is the box everyone who sets
    # departments up holds).
    permissions=("departments.create",),
    module="module_day_close",
    collect=collect_missing,
)
