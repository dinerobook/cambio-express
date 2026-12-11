"""Departments item: the register sold under a department number that
no department here holds.

The owner (2026-12-10): "missing department ka unko show ho agar koi
delete kar deta ha". A number shows when the register's day report
(Passport's merchandise code movement) sold something under it in the
last 30 store days (``LOOK_BACK_DAYS``) and no department holds it: it was
never set up, or its department was deleted (deleting frees its
numbers). One item for all such numbers; it goes the moment each
number is given to a department.
"""
from __future__ import annotations

from api.Modules.Notifications.Services.bell.types import (
    BellContext, BellItem, BellSource,
)


def collect_missing(ctx: BellContext) -> list[BellItem]:
    # The one copy of the rule (DayClose ``missing_numbers``); the
    # Departments page lists the same numbers.
    from api.Modules.DayClose.Services.missing_numbers import missing_summary

    count, oldest = missing_summary(ctx.db, ctx.store_id, ctx.today)
    if not count:
        return []
    return [BellItem(
        key="departments.missing", kind="departments.missing",
        urgency="overdue", count=count, day=oldest,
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
