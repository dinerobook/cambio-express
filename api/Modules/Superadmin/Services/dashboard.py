"""Superadmin platform dashboard: the store counts.

The five tiles on ``/app/superadmin/dashboard`` (``GET
/superadmin/dashboard``): every store, the ones not disabled, and the
stores on a trial, a paid plan or no plan. Revenue (MRR / ARR),
signups, churn, transfer volume and the activity feed were taken off
the dashboard (owner, 2026-12-04).

Pure DB read: no commits, no side effects.
"""
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session


def superadmin_dashboard_counts(db: Session) -> dict[str, int]:
    """Store counts for the platform dashboard.

    ``active_count`` is stores not disabled (``is_active``), whatever
    their plan; ``trial_count`` / ``paid_count`` / ``inactive_count``
    count by plan, a paid store being Basic or Pro on either cycle."""
    from api.Modules.Superadmin.Repositories.stores import store_turned_on
    from api.Modules.Tenancy.Models import Store

    by_plan: dict[Any, int] = {
        plan: int(n)
        for plan, n in db.query(Store.plan, func.count(Store.id))
        .group_by(Store.plan).all()
    }
    return {
        "total_stores": db.query(Store).count(),
        # An empty switch counts as on, the way the Stores list and
        # sign-in read it (audit 2026-12-17 B5 / S12).
        "active_count": db.query(Store).filter(store_turned_on()).count(),
        "trial_count": by_plan.get("trial", 0),
        "paid_count": by_plan.get("basic", 0) + by_plan.get("pro", 0),
        "inactive_count": by_plan.get("inactive", 0),
    }
