"""Admin controller routes that had no HTTP coverage: team/employee
404 + validation paths, matrix-mode store
permissions, coming-soon add-ons, and the paid-plan subscription
summary."""
import pytest

from api.Modules.Audit.Models import OperatorAuditLog
from api.Modules.Tenancy.Models import Store, StoreEmployee
from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _paid(store_id, plan="basic"):
    with db_session():
        db.session.get(Store, store_id).plan = plan
        db.session.commit()


# ── Employees hub: 404 / validation ─────────────────────────────

def test_employee_blank_rename_and_missing_ids(client, test_store_id):
    token = login_admin(client, test_store_id)
    made = client.post("/api/v2/admin/employees", headers=_h(token),
                       json={"name": "Gap Member"})
    assert made.status_code == 201
    mid = made.get_json()["id"]

    blank = client.patch(f"/api/v2/admin/employees/{mid}",
                         headers=_h(token), json={"name": "   "})
    assert blank.status_code == 422
    with db_session():
        assert db.session.get(StoreEmployee, mid).name == "Gap Member"

    assert client.patch("/api/v2/admin/employees/99999", headers=_h(token),
                        json={"name": "x"}).status_code == 404


def test_employee_rows_of_other_store_are_404(client, test_store_id):
    with db_session():
        other = Store(name="Gap Other", slug="gap-other", is_active=True)
        db.session.add(other)
        db.session.commit()
        foreign = StoreEmployee(store_id=other.id, name="Foreign Emp")
        db.session.add(foreign)
        db.session.commit()
        fid = foreign.id
    token = login_admin(client, test_store_id)
    assert client.patch(f"/api/v2/admin/employees/{fid}", headers=_h(token),
                        json={"name": "Hijack"}).status_code == 404
    assert client.post(f"/api/v2/admin/employees/{fid}/link",
                       headers=_h(token), json={"user_id": 1}).status_code == 404
    assert client.delete(f"/api/v2/admin/employees/{fid}/link",
                         headers=_h(token)).status_code == 404
    with db_session():
        assert db.session.get(StoreEmployee, fid).name == "Foreign Emp"
        assert db.session.get(StoreEmployee, fid).is_active


def test_linking_an_unknown_login_is_422(client, test_store_id):
    token = login_admin(client, test_store_id)
    emp_id = client.post("/api/v2/admin/employees", headers=_h(token),
                         json={"name": "Gap Linked"}).get_json()["id"]
    resp = client.post(f"/api/v2/admin/employees/{emp_id}/link",
                       headers=_h(token), json={"user_id": 987654})
    assert resp.status_code == 422


def test_update_employee_blank_name_is_422_and_unaudited(client, test_store_id):
    token = login_admin(client, test_store_id)
    emp_id = client.post("/api/v2/admin/employees", headers=_h(token),
                         json={"name": "Gap Person"}).get_json()["id"]
    resp = client.patch(f"/api/v2/admin/employees/{emp_id}",
                        headers=_h(token), json={"name": " "})
    assert resp.status_code == 422
    with db_session():
        assert db.session.get(StoreEmployee, emp_id).name == "Gap Person"
        assert db.session.query(OperatorAuditLog).filter_by(
            action="update_employee").count() == 0


def test_empty_store_info_update_writes_no_audit_row(client, test_store_id):
    """An empty PUT changes nothing and must not write an audit row."""
    token = login_admin(client, test_store_id)
    resp = client.put("/api/v2/admin/store-info", headers=_h(token), json={})
    assert resp.status_code == 200
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            action="update_store_info").count() == 0


# ── Users: saved-role assignment on create ──────────────────────

def test_create_user_with_unknown_role_is_404(client, test_store_id):
    token = login_admin(client, test_store_id)
    resp = client.post("/api/v2/admin/users", headers=_h(token), json={
        "email": "gap.newhire@example.com", "password": "Passw0rd!long",
        "full_name": "New Hire", "role": "employee", "store_role_id": 424242,
    })
    assert resp.status_code == 404


# ── Store permissions: matrix mode + reset ──────────────────────

def test_store_permissions_matrix_mode_and_reset(client, test_store_id):
    token = login_admin(client, test_store_id)
    current = client.get("/api/v2/admin/store-permissions",
                         headers=_h(token)).get_json()
    matrix = {"employee": current["matrix"]["employee"]}
    matrix["employee"]["settings"]["delete"] = True
    put = client.put("/api/v2/admin/store-permissions", headers=_h(token),
                     json={"matrix": matrix})
    assert put.status_code == 200
    assert put.get_json()["matrix"]["employee"]["settings"]["delete"] is True
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            action="update_store_permissions").count() == 1

    reset = client.post("/api/v2/admin/store-permissions/reset",
                        headers=_h(token), json={"role": "employee"})
    assert reset.status_code == 200
    assert reset.get_json()["matrix"]["employee"]["settings"]["delete"] is False


def test_store_permissions_matrix_for_non_editable_role_is_403(client, test_store_id):
    token = login_admin(client, test_store_id)
    current = client.get("/api/v2/admin/store-permissions",
                         headers=_h(token)).get_json()
    resp = client.put("/api/v2/admin/store-permissions", headers=_h(token),
                      json={"matrix": {"admin": current["matrix"]["employee"]}})
    assert resp.status_code == 403
    assert client.post("/api/v2/admin/store-permissions/reset",
                       headers=_h(token),
                       json={"role": "admin"}).status_code == 403


# ── Add-ons + subscription summary ──────────────────────────────

def test_toggle_coming_soon_addon_is_409(client, test_store_id, monkeypatch):
    from api.Modules.Billing.Services import ADDONS_CATALOG
    monkeypatch.setitem(ADDONS_CATALOG, "gap_future",
                        {"name": "Future Thing", "status": "coming_soon"})
    _paid(test_store_id)
    token = login_admin(client, test_store_id)
    resp = client.post("/api/v2/admin/addons/gap_future/toggle",
                       headers=_h(token))
    assert resp.status_code == 409
    assert "coming soon" in resp.get_json()["detail"]
    with db_session():
        assert "gap_future" not in (db.session.get(Store, test_store_id).addons or "")


def test_subscription_summary_for_paid_store_mints_referral_code(client, test_store_id):
    _paid(test_store_id, "pro")
    token = login_admin(client, test_store_id)
    body = client.get("/api/v2/admin/subscription", headers=_h(token)).get_json()
    assert body["has_paid_plan"] is True
    assert body["trial_status"] is None and body["trial_days_left"] is None
    assert body["referral_code"]
    assert body["cancel_at_period_end"] is False
    # The code shown must be the one persisted (regression: the mint was
    # flushed but never committed, so every load showed a new code).
    from api.Modules.Billing.Models import ReferralCode
    with db_session():
        stored = db.session.query(ReferralCode).filter_by(
            owner_store_id=test_store_id).all()
        assert [r.code for r in stored] == [body["referral_code"]]
    info = client.get("/api/v2/admin/store-info", headers=_h(token)).get_json()
    assert info["referral_code"] == body["referral_code"]


def test_subscription_summary_for_trial_store_reports_countdown(client, test_store_id):
    token = login_admin(client, test_store_id)
    body = client.get("/api/v2/admin/subscription", headers=_h(token)).get_json()
    assert body["has_paid_plan"] is False
    assert body["trial_status"] in {"active", "expiring_soon"}
    assert 0 <= body["trial_days_left"] <= 7
    assert body["referral_code"] is None


def test_subscription_summary_shows_the_scheduled_cancel_date(client, test_store_id, monkeypatch):
    """A paid store whose subscription ends at the period end sees the
    date it ends, read from Stripe's Unix timestamp in UTC."""
    import stripe
    from types import SimpleNamespace
    _paid(test_store_id, "pro")
    with db_session():
        db.session.get(Store, test_store_id).stripe_subscription_id = "sub_gap"
        db.session.commit()
    seen = []

    def _retrieve(sub_id):
        seen.append(sub_id)
        # 2026-11-01 02:30 UTC — still Oct 31 in the US.
        return SimpleNamespace(cancel_at_period_end=True,
                               current_period_end=1793500200)

    monkeypatch.setattr(stripe.Subscription, "retrieve", _retrieve)
    token = login_admin(client, test_store_id)
    body = client.get("/api/v2/admin/subscription", headers=_h(token)).get_json()
    assert seen == ["sub_gap"]
    assert body["cancel_at_period_end"] is True
    assert body["cancel_at"] == "November 01, 2026"
    # The same instant as a timestamp, for the SPA to show in the
    # store's timezone and the reader's language (Oct 31 in the US).
    assert body["cancel_at_iso"] == "2026-11-01T02:30:00"


def test_subscription_summary_survives_a_stripe_outage(client, test_store_id, monkeypatch):
    import stripe
    _paid(test_store_id, "pro")
    with db_session():
        db.session.get(Store, test_store_id).stripe_subscription_id = "sub_down"
        db.session.commit()

    def _boom(sub_id):
        raise stripe.error.APIConnectionError("down")

    monkeypatch.setattr(stripe.Subscription, "retrieve", _boom)
    token = login_admin(client, test_store_id)
    resp = client.get("/api/v2/admin/subscription", headers=_h(token))
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["cancel_at_period_end"] is False
    assert body["cancel_at"] is None
    assert body["cancel_at_iso"] is None


# ── Which plan the store is billed on (the Subscribe page) ──────
# `Store.plan` is only the tier: "pro" for monthly AND yearly. The
# summary names the catalog key so the Subscribe page marks the tile
# the store actually pays for (it used to mark a yearly store's
# monthly tile, and show it "$45 / month").


def _billed(store_id, plan, cycle, **extra):
    with db_session():
        s = db.session.get(Store, store_id)
        s.plan, s.billing_cycle = plan, cycle
        for k, v in extra.items():
            setattr(s, k, v)
        db.session.commit()


@pytest.mark.parametrize("plan,cycle,key,label,price", [
    ("pro", "yearly", "pro_yearly", "Pro (yearly)", "$450 / year"),
    ("basic", "yearly", "basic_yearly", "Basic (yearly)", "$350 / year"),
    ("pro", "monthly", "pro", "Pro", "$45 / month"),
    ("basic", "monthly", "basic", "Basic", "$35 / month"),
    # A store from before billing_cycle was stamped reads as monthly.
    ("pro", "", "pro", "Pro", "$45 / month"),
])
def test_subscription_summary_names_the_billed_plan(
    client, test_store_id, plan, cycle, key, label, price,
):
    _billed(test_store_id, plan, cycle)
    token = login_admin(client, test_store_id)
    body = client.get("/api/v2/admin/subscription", headers=_h(token)).get_json()
    assert body["store"]["plan"] == plan
    assert body["plan_key"] == key
    assert body["plan_label"] == label
    assert body["plan_price"] == price
    assert body["comped"] is False
    assert body["has_paid_plan"] is True


def test_subscription_summary_trial_key_matches_no_paid_tile(client, test_store_id):
    token = login_admin(client, test_store_id)
    body = client.get("/api/v2/admin/subscription", headers=_h(token)).get_json()
    assert body["plan_key"] == "trial"
    assert body["plan_price"] == ""
    assert body["has_paid_plan"] is False


def test_subscription_summary_comped_store_quotes_no_price(client, test_store_id):
    from api.Core.Clock import utc_now
    _billed(test_store_id, "pro", "comp", comped_at=utc_now(), comp_reason="beta")
    token = login_admin(client, test_store_id)
    body = client.get("/api/v2/admin/subscription", headers=_h(token)).get_json()
    assert body["comped"] is True
    assert body["plan_label"] == "Pro"
    assert body["plan_price"] == ""


def test_subscription_summary_refuses_an_employee(client, test_store_id):
    """Billing state is an admin's page; a default employee lacks
    settings.read and is refused."""
    _billed(test_store_id, "pro", "yearly")
    _, jwt = make_employee_client(test_store_id)
    resp = client.get("/api/v2/admin/subscription", headers=_h(jwt))
    assert resp.status_code == 403
