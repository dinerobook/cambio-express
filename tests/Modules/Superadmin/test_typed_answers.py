"""The superadmin answers with every list filled in.

Each of these routes documents its answer with a model
(``Superadmin.Requests.responses``) while still sending the dict it
always built. conftest checks every answer against its model, but a
list that is empty in every other test proves nothing about its rows —
so here each list carries at least one row: stores in every billing
state, transfers, a store role worn by an Employee and a sent
email.
"""
from datetime import timedelta
from unittest.mock import patch

import pytest

from api.Core.Clock import utc_now
from tests._app import db, db_session
from tests.conftest import login_superadmin, seed_transfer

SA = "/api/v2/superadmin"


@pytest.fixture
def h(client):
    return {"Authorization": f"Bearer {login_superadmin(client)}"}


def _stores():
    """One store per billing-overview list, a transfer on the test
    store and an admin email. Returns the test store's id."""
    from api.Modules.Tenancy.Models import Store, User
    now = utc_now()
    with db_session():
        home = db.session.query(Store).filter_by(slug="test-store").one()
        home.trial_ends_at = now + timedelta(days=2)       # expiring soon
        db.session.add_all([
            Store(name="Grace", slug="grace", plan="trial",
                  trial_ends_at=now - timedelta(days=1),
                  grace_ends_at=now + timedelta(days=3)),
            Store(name="Gone", slug="gone", plan="inactive",
                  canceled_at=now - timedelta(days=2),
                  data_retention_until=now + timedelta(days=80)),
            Store(name="Expired", slug="expired", plan="inactive",
                  canceled_at=now - timedelta(days=200),
                  data_retention_until=now - timedelta(days=1)),
        ])
        admin = db.session.query(User).filter_by(store_id=home.id).first()
        admin.email = "admin@test.com"  # who "Email admin" reaches
        db.session.commit()
        sid, admin_id = home.id, admin.id
    seed_transfer(sid, admin_id)
    return sid


def test_dashboard_counts_every_store(client, h):
    _stores()
    data = client.get(f"{SA}/dashboard", headers=h).json()
    assert data["total_stores"] == 4
    assert data["trial_count"] == 2
    assert data["inactive_count"] == 2


def test_billing_overview_every_list(client, h):
    _stores()
    data = client.get(f"{SA}/billing-overview", headers=h).json()
    assert data["expiring_soon"][0]["trial_ends_at"]
    assert data["in_grace"][0]["grace_ends_at"]
    assert data["retention_queue"][0]["days_left"] >= 79
    assert data["recent_cancels"][0]["canceled_at"]


def test_store_drill_carries_no_store_numbers(client, h):
    sid = _stores()
    data = client.get(f"{SA}/stores/{sid}/drill", headers=h).json()
    assert data["store"]["id"] == sid
    assert "stats_30d" not in data


def test_retention_dry_run_lists_the_expired_store(client, h):
    _stores()
    data = client.get(f"{SA}/retention-dry-run", headers=h).json()
    assert [s["slug"] for s in data["stores"]] == ["expired"]


def test_store_roles_and_the_team_row_wearing_one(client, h):
    """The store page's roles (owner, 2026-12-08): the list, a role's
    edit with the people it reached, the assign answer and the drill's
    team row naming the role."""
    sid = _stores()
    from api.Modules.Tenancy.Models import User
    with db_session():
        emp = User(store_id=sid, username="typed.emp@test.com",
                   full_name="Typed Emp", role="employee", is_active=True)
        emp.set_password("pw12345678")
        db.session.add(emp)
        db.session.commit()
        emp_id = emp.id
    made = client.post(f"{SA}/stores/{sid}/roles", headers=h, json={
        "name": "Teller", "matrix": {"transfers": {"read": True}},
    })
    assert made.status_code == 201, made.text
    role_id = made.json()["id"]
    given = client.put(f"{SA}/stores/{sid}/users/{emp_id}/role", headers=h,
                       json={"role_id": role_id}).json()
    assert given == {"user_id": emp_id, "store_role_id": role_id,
                     "store_role_name": "Teller"}
    listed = client.get(f"{SA}/stores/{sid}/roles", headers=h).json()
    mine = next(r for r in listed["roles"] if r["id"] == role_id)
    assert mine["member_count"] == 1
    assert mine["matrix"]["transfers"]["read"] is True
    assert listed["admin_grants"] and listed["resources"] and listed["actions"]
    edited = client.put(f"{SA}/stores/{sid}/roles/{role_id}", headers=h,
                        json={"matrix": {"transfers": {"read": True,
                                                       "create": True}}}).json()
    assert edited["affected_members"] == [{"id": emp_id, "name": "Typed Emp"}]
    team = client.get(f"{SA}/stores/{sid}/drill", headers=h).json()["team"]
    row = next(u for u in team if u["id"] == emp_id)
    assert row["store_role_id"] == role_id
    assert row["store_role_name"] == "Teller"


def test_store_email_lists_who_got_it(client, h):
    sid = _stores()
    with patch("api.Modules.Notifications.Services.smtp.send_email",
               return_value=True):
        data = client.post(f"{SA}/stores/{sid}/email", headers=h,
                           json={"subject": "Hi", "message": "Hello"}).json()
    assert data == {"ok": True, "sent_to": ["admin@test.com"], "total": 1}


def test_bulk_extend_trial_reports_skips(client, h):
    sid = _stores()
    from api.Modules.Tenancy.Models import Store
    with db_session():
        paid = Store(name="Paid", slug="paid", plan="pro")
        db.session.add(paid)
        db.session.commit()
        paid_id = paid.id
    data = client.post(f"{SA}/bulk-action", headers=h, json={
        "store_ids": [sid, paid_id], "action": "extend_trial", "days": 7,
    }).json()
    by_id = {r["store_id"]: r for r in data["results"]}
    assert by_id[sid]["trial_ends_at"]
    assert by_id[paid_id]["skipped"]
