"""Starting P&L categories by business type (owner, 2026-12-18, Q21 /
Q22) — Monthly INVARIANTS "Starting categories".

* the superadmin keeps one list per kind of business: add, rename,
  move under another, delete (with its sub-categories), audited; a
  sub-category takes its parent's half, two levels only, names unique
  per list; staff need ``sa_category_templates`` (grant / deny); a
  store login cannot touch it;
* a store takes one or more lists: the union by name, sub-categories
  under their parent (a built-in line or the new category), a name the
  store already has skipped, twice adds nothing twice, audited;
  needs ``monthly.update``;
* changing a list later changes no store.
"""
from __future__ import annotations

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin, make_employee_client
from tests.Modules.Staff.test_staff import _login, _role, _staff

LIST = "/api/v2/superadmin/category-templates"
STARTER = "/api/v2/monthly/categories/starter"
CATS = "/api/v2/monthly/categories/custom"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sa(client):
    return _h(login_superadmin(client))


def _add(client, h, kind, name, section="expense", parent=""):
    return client.post(LIST, headers=h, json={
        "business_type": kind, "section": section, "name": name, "parent": parent})


def _seed(client, sa):
    for kind, name, section, parent in (
        ("cstore", "Rent", "expense", ""),
        ("cstore", "Utilities", "expense", ""),
        ("cstore", "Electricity", "expense", "Utilities"),
        ("cstore", "Lottery commission", "income", ""),
        ("cstore", "Tobacco rebates", "expense", "rebates_commissions"),
        ("msb", "Rent", "expense", ""),
        ("msb", "Office supplies", "expense", ""),
    ):
        assert _add(client, sa, kind, name, section, parent).status_code == 201


def _store_cats(client, sid):
    rows = client.get(CATS, headers=_h(login_admin(client, sid))).get_json()["rows"]
    return {r["name"]: r for r in rows}


# ── The superadmin's lists ─────────────────────────────────


def test_the_superadmin_keeps_the_lists(client, sa):
    from api.Modules.Audit.Models import SuperadminAuditLog
    _seed(client, sa)
    rows = client.get(LIST, headers=sa).get_json()["rows"]
    by = {(r["business_type"], r["name"]): r for r in rows}
    # A sub-category takes its parent's half, whatever was sent.
    assert by[("cstore", "Tobacco rebates")]["section"] == "income"
    assert by[("cstore", "Electricity")]["parent"] == "Utilities"
    # Names unique per list, not across lists.
    assert _add(client, sa, "cstore", "rent").status_code == 422
    # Two levels only; a parent must be in the list; a known kind.
    assert _add(client, sa, "cstore", "Night rate", parent="Electricity").status_code == 422
    assert _add(client, sa, "cstore", "Gas", parent="Nope").status_code == 422
    assert _add(client, sa, "bakery", "Flour").status_code == 422
    util = by[("cstore", "Utilities")]["id"]
    resp = client.put(f"{LIST}/{util}", headers=sa, json={
        "business_type": "cstore", "section": "expense", "name": "Utility bills", "parent": ""})
    assert resp.status_code == 200, resp.text
    rows = {r["name"]: r for r in client.get(LIST, headers=sa).get_json()["rows"]}
    # Its sub-category follows the new name.
    assert rows["Electricity"]["parent"] == "Utility bills"
    assert client.delete(f"{LIST}/{util}", headers=sa).status_code == 200
    names = {r["name"] for r in client.get(LIST, headers=sa).get_json()["rows"]}
    assert "Utility bills" not in names and "Electricity" not in names
    assert client.delete(f"{LIST}/{util}", headers=sa).status_code == 404
    with db_session():
        actions = {a.action for a in db.session.query(SuperadminAuditLog)}
    assert {"create_category_template", "update_category_template",
            "delete_category_template"} <= actions


def test_staff_need_the_starting_categories_box(client, sa):
    _seed(client, sa)
    none = _role(client, sa, "No cats", [])
    view = _role(client, sa, "Cats view", ["sa_category_templates.read"])
    full = _role(client, sa, "Cats full", [
        f"sa_category_templates.{a}" for a in ("read", "create", "update", "delete")])
    _staff(client, sa, "nocat", none)
    _staff(client, sa, "viewcat", view)
    _staff(client, sa, "fullcat", full)
    h_none, h_view, h_full = (_login(client, n) for n in ("nocat", "viewcat", "fullcat"))
    assert client.get(LIST, headers=h_none).status_code == 403
    assert client.get(LIST, headers=h_view).status_code == 200
    assert _add(client, h_view, "msb", "Ice").status_code == 403
    assert _add(client, h_full, "msb", "Ice").status_code == 201


def test_a_store_login_cannot_touch_the_lists(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.get(LIST, headers=h).status_code == 403
    assert _add(client, h, "msb", "Ice").status_code == 403


# ── A store takes them ─────────────────────────────────────


def test_a_store_takes_one_or_more_lists(client, sa, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    _seed(client, sa)
    h = _h(login_admin(client, test_store_id))
    types = {t["key"]: t["count"] for t in client.get(STARTER, headers=h).get_json()["types"]}
    assert types == {"msb": 2, "cstore": 5, "gas_station": 0, "grocery": 0}
    # The store already made its own "Office supplies".
    client.post(CATS, headers=h, json={"name": "office  SUPPLIES", "section": "expense"})
    resp = client.post(STARTER, headers=h, json={"business_types": ["cstore", "msb"]})
    assert resp.status_code == 200, resp.text
    body = resp.get_json()
    # Rent is in both lists: once.
    assert sorted(body["added"]) == sorted([
        "Rent", "Utilities", "Lottery commission", "Electricity", "Tobacco rebates"])
    assert body["skipped"] == 1
    cats = _store_cats(client, test_store_id)
    assert cats["Electricity"]["parent"] == cats["Utilities"]["slug"]
    assert (cats["Tobacco rebates"]["parent"], cats["Tobacco rebates"]["section"]) == (
        "rebates_commissions", "income")
    assert cats["Lottery commission"]["section"] == "income"
    # Again: nothing twice.
    again = client.post(STARTER, headers=h, json={"business_types": ["cstore"]}).get_json()
    assert again["added"] == [] and again["skipped"] == 5
    with db_session():
        n = db.session.query(OperatorAuditLog).filter_by(action="monthly_category_starter").count()
    assert n == 1


def test_a_shops_names_money_services_has_lines_for(client, sa, test_store_id):
    """Payroll and the like are on a shop's list for its own P&L; the
    Monthly P&L was born with lines for them (owner, 2026-12-30)."""
    _seed(client, sa)
    for name in ("Payroll", "Payroll taxes", "Credit card fees", "Taxes and licenses"):
        assert _add(client, sa, "cstore", name).status_code == 201
    assert _add(client, sa, "msb", "Payroll").status_code == 201
    h = _h(login_admin(client, test_store_id))
    counts = {t["key"]: t["count"] for t in client.get(STARTER, headers=h).get_json()["types"]}
    assert (counts["cstore"], counts["msb"]) == (5, 3)
    took = client.post(STARTER, headers=h, json={"business_types": ["cstore"]}).get_json()
    assert (len(took["added"]), took["skipped"]) == (5, 0)
    assert not {"Payroll", "Credit card fees"} & set(took["added"])
    # The superadmin put it on the money services' own list: it is given.
    more = client.post(STARTER, headers=h, json={"business_types": ["msb"]}).get_json()
    assert sorted(more["added"]) == ["Office supplies", "Payroll"]


def test_the_superadmins_own_payroll_with_parts_is_given(client, sa, test_store_id):
    """Only the bare name is a shop's: one he put sub-categories under is
    a category of his own, and comes with them."""
    for name, parent in (
        ("Payroll", ""), ("Manager pay", "Payroll"), ("Cashier pay", "Payroll"),
        ("Taxes and licenses", ""),
    ):
        assert _add(client, sa, "cstore", name, parent=parent).status_code == 201
    h = _h(login_admin(client, test_store_id))
    counts = {t["key"]: t["count"] for t in client.get(STARTER, headers=h).get_json()["types"]}
    assert counts["cstore"] == 3
    took = client.post(STARTER, headers=h, json={"business_types": ["cstore"]}).get_json()
    assert (sorted(took["added"]), took["skipped"]) == (
        ["Cashier pay", "Manager pay", "Payroll"], 0)


def test_changing_a_list_later_changes_no_store(client, sa, test_store_id):
    _seed(client, sa)
    h = _h(login_admin(client, test_store_id))
    client.post(STARTER, headers=h, json={"business_types": ["msb"]})
    rows = {r["name"]: r for r in client.get(LIST, headers=sa).get_json()["rows"]
            if r["business_type"] == "msb"}
    client.delete(f"{LIST}/{rows['Rent']['id']}", headers=sa)
    assert "Rent" in _store_cats(client, test_store_id)


def test_taking_a_list_needs_monthly_update_and_a_kind(client, sa, test_store_id):
    _seed(client, sa)
    _c, deny = make_employee_client(test_store_id, username_suffix="stdeny", permissions={
        "monthly": {"read": True, "update": False}})
    assert client.get(STARTER, headers=_h(deny)).status_code == 200
    assert client.post(STARTER, headers=_h(deny), json={"business_types": ["msb"]}).status_code == 403
    _c, grant = make_employee_client(test_store_id, username_suffix="stgrant", permissions={
        "monthly": {"read": True, "update": True}})
    assert client.post(STARTER, headers=_h(grant), json={"business_types": ["msb"]}).status_code == 200
    h = _h(login_admin(client, test_store_id))
    assert client.post(STARTER, headers=h, json={"business_types": ["bakery"]}).status_code == 422
    assert client.post(STARTER, headers=h, json={"business_types": []}).status_code == 422


# ── New stores ─────────────────────────────────────────────


def test_a_new_store_starts_with_its_lists(client, sa):
    """Made by the superadmin or by sign-up, a store with money services
    has their list (owner, 2026-12-23); a shop is given nothing (row 93
    of RetailPL ``SCENARIOS.md``)."""
    from api.Modules.Auth.Services.signup import create_store_and_admin
    from api.Modules.Monthly.Models import MonthlyPLCategory
    _seed(client, sa)
    with db_session():
        made = {}
        for kind in ("cstore", "msb_hybrid"):
            res = create_store_and_admin(
                db.session, store_name=f"New {kind}", email=f"{kind}@new.test",
                password="Passw0rd!long", business_type=kind)
            db.session.commit()
            made[kind] = {
                c.name for c in db.session.query(MonthlyPLCategory)
                .filter_by(store_id=res.store.id)
            }
    assert made["cstore"] == set()
    assert made["msb_hybrid"] == {"Rent", "Office supplies"}
