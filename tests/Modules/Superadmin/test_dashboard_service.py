"""``superadmin_dashboard_counts``: the platform dashboard's five
store counts (owner, 2026-12-04: revenue, signups, churn, transfer
volume and the activity feed left the dashboard)."""
from api.Modules.Tenancy.Models import Store
from tests._app import db, db_session


def _seed(rows):
    with db_session():
        db.session.query(Store).delete()
        db.session.commit()
        for slug, plan, cycle, active in rows:
            db.session.add(Store(
                name=slug, slug=slug, plan=plan, billing_cycle=cycle,
                is_active=active, email=f"{slug}@test.com",
            ))
        db.session.commit()


def _counts():
    from api.Modules.Superadmin.Services import superadmin_dashboard_counts
    with db_session():
        return superadmin_dashboard_counts(db.session)


def test_counts_every_bucket():
    _seed([
        ("c-bm", "basic", "monthly", True),
        ("c-by", "basic", "yearly", True),
        ("c-pm", "pro", "monthly", True),
        ("c-py", "pro", "yearly", False),
        ("c-tr", "trial", "", True),
        ("c-in", "inactive", "", False),
        ("c-in2", "inactive", "", True),
    ])
    assert _counts() == {
        "total_stores": 7,
        # Not disabled, whatever the plan.
        "active_count": 5,
        "trial_count": 1,
        # Basic or Pro on either cycle.
        "paid_count": 4,
        "inactive_count": 2,
    }


def test_counts_are_zero_with_no_stores():
    _seed([])
    assert _counts() == {
        "total_stores": 0, "active_count": 0, "trial_count": 0,
        "paid_count": 0, "inactive_count": 0,
    }
