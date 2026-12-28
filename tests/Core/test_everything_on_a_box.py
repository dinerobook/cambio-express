"""Every store feature is a box; access never comes from the role's name.

The owner (2026-12-08): "jis ki permission duga woo dikhega bhale uska
k role ka naam kuch bhi ho. warna faida kya" and "make sure karna sub
ki permission ho jo module mein ho aur jo module k bahir ho".

* The dashboard is two boxes: ``dashboard`` ("my day", every employee
  had it) and ``dashboard_overview`` (the store's numbers, the Admin's
  alone). The payload's ``view`` follows the box, never the role.
* The Employee row is edited by whoever holds Roles & access Edit,
  capped at what they hold.
* Referrals go with Billing; TV display with its box; the report list
  with ``reports.read``.
"""
from api.Core.Permissions import RBAC_DEFAULTS, RBAC_RESOURCES, actions_for
from tests._app import db, db_session

SUMMARY = "/api/v2/dashboard/summary"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _employee(store_id, username, perms=None):
    from tests.conftest import make_employee_client
    client, token = make_employee_client(store_id, username_suffix=username, permissions=perms)
    return client, _h(token)


def test_the_dashboard_is_two_boxes_with_todays_defaults():
    assert "dashboard" in RBAC_RESOURCES and "dashboard_overview" in RBAC_RESOURCES
    assert actions_for("dashboard") == ["read"]
    assert actions_for("dashboard_overview") == ["read"]
    assert "dashboard.read" in RBAC_DEFAULTS["employee"]
    assert "dashboard_overview.read" not in RBAC_DEFAULTS["employee"]
    # Both belong to no module, so every store's Admin holds them.
    from api.Core.Permissions.admin_modules import RESOURCE_MODULE
    assert "dashboard" not in RESOURCE_MODULE
    assert "dashboard_overview" not in RESOURCE_MODULE


def test_the_view_follows_the_box_not_the_role(client, test_store_id):
    from tests.conftest import login_admin
    admin = client.get(SUMMARY, headers=_h(login_admin(client, test_store_id))).get_json()
    assert admin["view"] == "overview"
    # An employee with today's defaults: "my day".
    emp_client, h = _employee(test_store_id, "box_day_emp")
    assert emp_client.get(SUMMARY, headers=h).get_json()["view"] == "day"
    # An employee given the store's numbers sees them, whatever the
    # role is called.
    emp2_client, h2 = _employee(
        test_store_id, "box_overview_emp",
        perms={"dashboard_overview": {"read": True}, "dashboard": {"read": True}},
    )
    assert emp2_client.get(SUMMARY, headers=h2).get_json()["view"] == "overview"
    # Neither box: no dashboard at all.
    emp3_client, h3 = _employee(
        test_store_id, "box_none_emp",
        perms={"transfers": {"read": True}},
    )
    resp = emp3_client.get(SUMMARY, headers=h3)
    assert resp.status_code == 403
    assert "dashboard.read" in resp.text


def test_roles_edit_lets_an_employee_edit_the_employee_row_within_their_reach(
    client, test_store_id,
):
    # Today's Employee boxes plus Roles & access: someone may hand out
    # only what they hold themselves (the ceiling).
    held: dict = {"roles": {"create": True, "read": True, "update": True, "delete": True}}
    for grant in RBAC_DEFAULTS["employee"]:
        res, _, act = grant.partition(".")
        held.setdefault(res, {})[act] = True
    emp_client, h = _employee(test_store_id, "box_roles_emp", perms=held)
    grid = emp_client.get("/api/v2/admin/store-permissions", headers=h).get_json()
    assert grid["editable_roles"] == ["employee"]
    # Beyond what they hold (Monthly P&L): refused. Within it: saved
    # (a save signs the store's employees out, this person included,
    # so the refusal is tried first).
    row = grid["matrix"]["employee"]
    beyond_row = {**row, "monthly": {"create": False, "read": True, "update": False, "delete": False}}
    beyond = emp_client.put("/api/v2/admin/store-permissions", headers=h,
                            json={"matrix": {"employee": beyond_row}})
    assert beyond.status_code == 403
    row["transfers"] = {**row.get("transfers", {}), "read": True}
    ok = emp_client.put("/api/v2/admin/store-permissions", headers=h,
                        json={"matrix": {"employee": row}})
    assert ok.status_code == 200, ok.text


def test_an_employee_without_roles_edit_cannot_edit_the_row(client, test_store_id):
    emp_client, h = _employee(test_store_id, "box_noroles_emp")
    grid = emp_client.get("/api/v2/admin/store-permissions", headers=h)
    if grid.status_code == 200:
        assert grid.get_json()["editable_roles"] == []


def test_referrals_go_with_billing_not_the_role(client, test_store_id):
    from api.Modules.Admin.Controllers import _sees_referrals
    base = {"role": "employee", "store_id": test_store_id, "sub": "999999"}
    assert _sees_referrals({**base, "role": "accountant"}) is False
    # A platform token (no store) never sees a store's referral code.
    assert _sees_referrals({"role": "superadmin", "store_id": None}) is False


def test_no_store_feature_is_gated_on_the_role_name_alone():
    """A guard on the four places that decided by role name before:
    the dashboard dispatch, the TV display scope, the report list and
    the Employee-row editor read boxes now."""
    import inspect
    from api.Modules.Admin.Controllers import _editable_roles_for, _sees_referrals
    from api.Modules.Dashboard.Controllers import dashboard_summary
    from api.Modules.Reports.Controllers import list_reports_route
    from api.Modules.TVDisplay import Controllers as tv
    for fn in (dashboard_summary, list_reports_route, _editable_roles_for,
               _sees_referrals, tv._require_tv_store):
        src = inspect.getsource(fn)
        assert 'claims.get("role")' not in src, fn.__name__


# ── Review fixes (2026-12-08) ───────────────────────────────


def test_reset_to_defaults_never_hands_out_more_than_the_caller_holds(
    client, test_store_id,
):
    # Roles & access but none of the Employee's default boxes: putting
    # the defaults back would hand out what this person lacks.
    emp_client, h = _employee(test_store_id, "box_reset_emp", perms={
        "roles": {"create": True, "read": True, "update": True, "delete": True},
        "dashboard": {"read": True},
    })
    resp = emp_client.post("/api/v2/admin/store-permissions/reset",
                           headers=h, json={"role": "employee"})
    assert resp.status_code == 403, resp.text


def test_purchase_invoices_are_their_own_box(client, test_store_id):
    from api.Core.Permissions import RBAC_RESOURCE_ACTIONS
    from api.Core.Permissions.admin_modules import RESOURCE_MODULE
    assert "purchases" in RBAC_RESOURCES
    assert RBAC_RESOURCE_ACTIONS["purchases"] == [
        "create", "read", "update", "delete",
    ]
    assert RESOURCE_MODULE["purchases"] == "module_price_book"
    assert not any(g.startswith("purchases.") for g in RBAC_DEFAULTS["employee"])
    # Price book View alone no longer opens the invoices.
    emp_client, h = _employee(test_store_id, "box_pi_emp", perms={
        "catalog": {"read": True}, "dashboard": {"read": True},
    })
    resp = emp_client.get("/api/v2/catalog/invoices", headers=h)
    assert resp.status_code == 403
    assert "purchases" in resp.text


def test_verifying_an_invoice_is_a_box_on_top_of_purchases():
    from api.Core.Permissions import RBAC_RESOURCE_ACTIONS
    from api.Core.Permissions.admin_modules import RESOURCE_MODULE
    assert RBAC_RESOURCE_ACTIONS["purchases_verify"] == ["update"]
    assert RESOURCE_MODULE["purchases_verify"] == "module_price_book"
    assert "purchases_verify.update" not in RBAC_DEFAULTS["employee"]


def test_who_enters_invoices_may_pick_a_department(client, test_store_id):
    # A new item on an invoice asks for its department; the day close
    # stays shut to this person.
    perms = {"dashboard": {"read": True}, "day_close": {"read": False}}
    emp_client, h = _employee(test_store_id, "box_pi_dept", perms={
        **perms, "purchases": {"read": True, "create": True},
    })
    assert emp_client.get("/api/v2/dayclose/departments", headers=h).status_code == 200
    assert emp_client.get("/api/v2/dayclose/day/2026-11-03", headers=h).status_code == 403
    emp_client, h = _employee(test_store_id, "box_no_dept", perms=perms)
    assert emp_client.get("/api/v2/dayclose/departments", headers=h).status_code == 403


def test_the_purchases_copy_keeps_whoever_could_enter_invoices():
    from api.Core.Permissions.split_resources import LATER_WAVES, split_rows
    (_marker, splits), = [w for w in LATER_WAVES if "purchases" in w[1]]
    # Price book Edit: may still add / change invoices.
    rows = split_rows([("catalog", "read"), ("catalog", "update")], splits)
    assert {("purchases", "update"), ("purchases", "read")} <= set(rows)
    assert ("purchases", "create") not in rows
    rows = split_rows([("catalog", "create"), ("catalog", "read")], splits)
    assert {("purchases", "create"), ("purchases", "read")} <= set(rows)
    # View alone: written OFF, so the global row cannot hand it back.
    rows = split_rows([("catalog", "read")], splits)
    assert ("purchases", "__none__") in rows
    assert not any(r == "purchases" and a != "__none__" for r, a in rows)


def test_the_check_cashing_report_is_a_report(client, test_store_id):
    emp_client, h = _employee(test_store_id, "box_ccr_emp", perms={
        "check_cashing": {"read": True}, "dashboard": {"read": True},
    })
    resp = emp_client.get("/api/v2/check-cashing/report", headers=h)
    assert resp.status_code == 403
    assert "reports" in resp.text


def test_saved_roles_get_my_day_once(test_store_id):
    from api.Core.Boot import _DASHBOARD_COPY_MARKER, copy_dashboard_into_saved_roles
    from api.Modules.Superadmin.Models import PlatformSetting
    from api.Modules.Tenancy.Models import StoreRole, StoreRolePermission
    with db_session():
        db.session.query(PlatformSetting).filter_by(key=_DASHBOARD_COPY_MARKER).delete()
        role = StoreRole(store_id=test_store_id, name="Cashier before boxes")
        db.session.add(role)
        db.session.flush()
        db.session.add(StoreRolePermission(
            store_id=test_store_id, role_id=role.id,
            resource="transfers", action="read",
        ))
        db.session.commit()
        rid = int(role.id)
        assert copy_dashboard_into_saved_roles(db.session) >= 1
        db.session.commit()
        assert copy_dashboard_into_saved_roles(db.session) == 0
        role = db.session.get(StoreRole, rid)
        have = {(p.resource, p.action) for p in role.permissions}
    assert ("dashboard", "read") in have
