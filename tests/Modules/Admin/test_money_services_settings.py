"""Store settings → Money services (owner, 2026-12-14: all MSB setup in
one spot).

Pins:
- ``money_services`` is its own box (View / Edit), copied once from
  Store settings, following the Money services module for the Admin;
- ``GET / PUT /admin/money-services`` grant, deny and revoke;
- what each company handles (``services``) is saved, kept when a
  client does not send it, and narrows the transfer form and the daily
  book's Services tabs without touching a saved figure;
- the store-info route needs the box too for a change to a Money
  services field, while a stale General tab re-sending stored values
  still saves.
"""
from __future__ import annotations

import datetime as _dt

from api.Core.Permissions import RBAC_DEFAULTS, RBAC_RESOURCES, actions_for
from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client

URL = "/api/v2/admin/money-services"
STORE_INFO = "/api/v2/admin/store-info"
ALL_ON = {"transfer": True, "bill_payment": True, "top_up": True, "recharge": True}


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _employee(store_id: int, name: str, perms: dict | None):
    client, token = make_employee_client(
        store_id, username_suffix=name, permissions=perms,
    )
    return client, _h(token)


def _store(store_id: int):
    from api.Modules.Tenancy.Models import Store
    return db.session.get(Store, store_id)


# ── The box ─────────────────────────────────────────────────


def test_money_services_is_its_own_box_on_the_msb_module():
    from api.Core.Permissions.admin_modules import RESOURCE_MODULE
    assert "money_services" in RBAC_RESOURCES
    assert actions_for("money_services") == ["read", "update"]
    assert RESOURCE_MODULE["money_services"] == "module_money_services"
    # Employees get it only through the one-time copy or an Admin.
    assert not any(g.startswith("money_services.") for g in RBAC_DEFAULTS["employee"])
    assert "money_services.update" in RBAC_DEFAULTS["admin"]


def test_the_copy_gives_the_box_to_whoever_had_store_settings():
    from api.Core.Permissions.split_resources import LATER_WAVES, split_rows
    (_marker, splits), = [w for w in LATER_WAVES if "money_services" in w[1]]
    rows = set(split_rows([("settings", "read"), ("settings", "update")], splits))
    assert {("money_services", "read"), ("money_services", "update")} <= rows
    rows = set(split_rows([("settings", "read")], splits))
    assert ("money_services", "read") in rows
    assert ("money_services", "update") not in rows
    # A row set that mentions Store settings with nothing granted
    # writes the box OFF, so the layer below cannot hand it back.
    rows = set(split_rows([("settings", "__none__")], splits))
    assert ("money_services", "__none__") in rows
    # Never mentioned: nothing written.
    assert split_rows([("transfers", "read")], splits) == [("transfers", "read")]


# ── GET ─────────────────────────────────────────────────────


def test_admin_reads_the_settings_with_every_service_on(client, test_store_id):
    resp = client.get(URL, headers=_h(login_admin(client, test_store_id)))
    assert resp.status_code == 200, resp.text
    body = resp.get_json()["settings"]
    assert [c["name"] for c in body["mt_companies"]] == ["Intermex", "Maxi", "Barri"]
    assert all(c["services"] == ALL_ON for c in body["mt_companies"])
    assert body["federal_tax_rate"] == 0.01
    # The receipt is a permanent feature: on for every store.
    assert body["receipt_enabled"] is True
    assert body["transfer_countries"]


def test_read_needs_a_signed_in_caller(client):
    assert client.get(URL).status_code == 401


def test_employee_without_the_box_is_refused(client, test_store_id):
    emp, h = _employee(test_store_id, "ms_none", {"transfers": {"read": True}})
    assert emp.get(URL, headers=h).status_code == 403
    assert emp.put(URL, headers=h, json={"federal_tax_rate": 0.02}).status_code == 403


def test_view_reads_but_cannot_save(client, test_store_id):
    emp, h = _employee(test_store_id, "ms_view", {"money_services": {"read": True}})
    assert emp.get(URL, headers=h).status_code == 200
    resp = emp.put(URL, headers=h, json={"federal_tax_rate": 0.02})
    assert resp.status_code == 403
    with db_session():
        assert float(_store(test_store_id).federal_tax_rate) == 0.01


def test_edit_saves_and_revoking_it_refuses_the_next_save(client, test_store_id):
    from api.Core.Permissions import set_user_permissions
    from api.Modules.Tenancy.Models import User
    emp, h = _employee(test_store_id, "ms_edit",
                       {"money_services": {"read": True, "update": True}})
    resp = emp.put(URL, headers=h, json={"federal_tax_rate": 0.015})
    assert resp.status_code == 200, resp.text
    assert resp.get_json()["settings"]["federal_tax_rate"] == 0.015
    with db_session():
        uid = db.session.query(User).filter(
            User.username.like("ms_edit_%"),
        ).one().id
    set_user_permissions(test_store_id, uid, {"money_services": {"read": True}})
    assert emp.put(URL, headers=h, json={"federal_tax_rate": 0.01}).status_code == 403
    with db_session():
        assert float(_store(test_store_id).federal_tax_rate) == 0.015


def test_money_services_off_answers_404_for_everyone(client, test_store_id):
    from api.Core.Permissions.admin_modules import forget_store_modules
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        db.session.add(StoreFeatureOverride(
            store_id=test_store_id, flag_key="module_money_services", enabled=False,
        ))
        db.session.commit()
    forget_store_modules(test_store_id)
    h = _h(login_admin(client, test_store_id))
    assert client.get(URL, headers=h).status_code == 404
    assert client.put(URL, headers=h, json={"federal_tax_rate": 0.02}).status_code == 404
    # An employee given the box keeps no way in either.
    emp, eh = _employee(test_store_id, "ms_off",
                        {"money_services": {"read": True, "update": True}})
    assert emp.get(URL, headers=eh).status_code == 404
    # And the store's Admin no longer holds the box itself.
    from api.Core.Permissions.admin_modules import admin_grants
    from api.Core.Permissions import RBAC_RESOURCES as ALL
    assert ("money_services", "update") not in admin_grants(test_store_id, list(ALL))


# ── PUT ─────────────────────────────────────────────────────


def test_a_card_saves_only_its_own_fields(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    client.put(URL, headers=h, json={"mt_companies": [
        {"name": "Intermex"}, {"name": "Sigue", "money_order_charge": 0.3},
    ]})
    resp = client.put(URL, headers=h, json={
        "federal_tax_rate": 0.02, "receipt_footer": "Gracias",
    })
    assert resp.status_code == 200, resp.text
    body = resp.get_json()["settings"]
    assert [c["name"] for c in body["mt_companies"]] == ["Intermex", "Sigue"]
    assert body["mt_companies"][1]["money_order_charge"] == 0.3
    assert body["federal_tax_rate"] == 0.02
    assert body["receipt_footer"] == "Gracias"


def test_save_is_audited_with_field_names_only(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    h = _h(login_admin(client, test_store_id))
    assert client.put(URL, headers=h, json={"federal_tax_rate": 0.02}).status_code == 200
    with db_session():
        row = (db.session.query(OperatorAuditLog)
               .filter_by(store_id=test_store_id, action="update_money_services")
               .order_by(OperatorAuditLog.id.desc()).first())
        assert row is not None
        assert row.summary == "changed: federal_tax_rate"
        assert "0.02" not in (row.summary or "")


def test_bad_values_are_refused_and_nothing_is_saved(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.put(URL, headers=h, json={"federal_tax_rate": -0.01}).status_code == 422
    assert client.put(URL, headers=h, json={"federal_tax_rate": 2}).status_code == 422
    assert client.put(URL, headers=h, json={"unknown": 1}).status_code == 422
    resp = client.put(URL, headers=h, json={"mt_companies": [
        {"name": "Maxi"}, {"name": "maxi"},
    ]})
    assert resp.status_code == 422
    resp = client.put(URL, headers=h, json={"mt_companies": [
        {"name": "Maxi", "services": {"transfer": False, "fax": False}},
    ]})
    assert resp.status_code == 422
    with db_session():
        assert float(_store(test_store_id).federal_tax_rate) == 0.01
        assert _store(test_store_id).mt_company_settings is None


# ── What each company handles ───────────────────────────────


def _roster(services_maxi: dict | None) -> list[dict]:
    maxi: dict = {"name": "Maxi"}
    if services_maxi is not None:
        maxi["services"] = services_maxi
    return [{"name": "Intermex"}, maxi, {"name": "Barri"}]


def test_services_switched_off_narrow_the_transfer_form_not_the_batches(
    client, test_store_id,
):
    h = _h(login_admin(client, test_store_id))
    resp = client.put(URL, headers=h, json={"mt_companies": _roster(
        {**ALL_ON, "transfer": False, "top_up": False},
    )})
    assert resp.status_code == 200, resp.text
    maxi = resp.get_json()["settings"]["mt_companies"][1]
    assert maxi["services"] == {**ALL_ON, "transfer": False, "top_up": False}
    choices = client.get("/api/v2/transfers/choices", headers=h).get_json()
    assert choices["transfer_companies"] == ["Intermex", "Barri"]
    # The batch form keeps every active company: Maxi still pulls ACH.
    assert choices["companies"] == ["Intermex", "Maxi", "Barri"]


def test_a_save_without_services_keeps_the_saved_ones(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    client.put(URL, headers=h, json={"mt_companies": _roster({**ALL_ON, "recharge": False})})
    resp = client.put(URL, headers=h, json={"mt_companies": _roster(None)})
    assert resp.status_code == 200
    assert resp.get_json()["settings"]["mt_companies"][1]["services"]["recharge"] is False
    # Everything back on clears the stored JSON (NULL = today's default).
    client.put(URL, headers=h, json={"mt_companies": _roster(ALL_ON)})
    with db_session():
        assert _store(test_store_id).mt_company_settings is None


def test_a_removed_company_takes_its_settings_with_it(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    client.put(URL, headers=h, json={"mt_companies": _roster({**ALL_ON, "top_up": False})})
    client.put(URL, headers=h, json={"mt_companies": [{"name": "Intermex"}, {"name": "Barri"}]})
    with db_session():
        assert _store(test_store_id).mt_company_settings is None


def test_daily_book_lists_per_service_and_keeps_saved_figures(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    day = _dt.date(2026, 12, 1).isoformat()
    base = f"/api/v2/daily/{test_store_id}/{day}/mt-breakdown"
    # A top-up saved for Maxi before the switch goes off.
    resp = client.put(base, headers=h, json={
        "rows": [],
        "services": [{"company": "Maxi", "service": "top_up", "amount": 40, "fees": 2}],
    })
    assert resp.status_code == 200, resp.text
    client.put(URL, headers=h, json={"mt_companies": _roster({**ALL_ON, "top_up": False})})
    body = client.get(base, headers=h).get_json()
    sc = body["service_companies"]
    assert sc["top_up"] == ["Intermex", "Barri"]
    assert sc["bill_payment"] == ["Intermex", "Maxi", "Barri"]
    assert sc["transfer"] == ["Intermex", "Maxi", "Barri"]
    assert sc["money_order"] == ["Intermex", "Maxi", "Barri"]
    # The saved figure is untouched, and still counts.
    assert {(s["company"], s["service"], s["amount"]) for s in body["services"]} == {
        ("Maxi", "top_up", 40.0),
    }
    assert body["saved_total"] == 42.0


def test_bad_stored_json_reads_as_every_service_on(test_store_id):
    from api.Modules.Transfers.Services import (
        store_company_services, store_service_companies,
    )
    with db_session():
        store = _store(test_store_id)
        store.mt_company_settings = "{not json"
        assert store_service_companies(store, "top_up") == ["Intermex", "Maxi", "Barri"]
        assert store_company_services(store)["Maxi"] == ALL_ON
        store.mt_company_settings = '{"maxi": {"services_off": ["top_up", "nonsense"]}}'
        assert store_service_companies(store, "top_up") == ["Intermex", "Barri"]
        assert store_service_companies(store, "transfer") == ["Intermex", "Maxi", "Barri"]
        db.session.rollback()


# ── The store-info route needs the box for these fields ─────


def test_store_settings_edit_alone_cannot_change_money_services(client, test_store_id):
    emp, h = _employee(test_store_id, "ms_general", {
        "settings": {"read": True, "update": True},
        "money_services": {"read": False, "update": False},
    })
    assert emp.put(STORE_INFO, headers=h, json={"federal_tax_rate": 0.05}).status_code == 403
    assert emp.put(STORE_INFO, headers=h, json={
        "mt_companies": [{"name": "Intermex"}],
    }).status_code == 403
    assert emp.put(STORE_INFO, headers=h, json={
        "transfer_countries": ["Mexico"],
    }).status_code == 403
    assert emp.put(STORE_INFO, headers=h, json={"receipt_footer": "x"}).status_code == 403
    # A stale General tab re-sends the stored values: that still saves.
    resp = emp.put(STORE_INFO, headers=h, json={
        "name": "Renamed store", "federal_tax_rate": 0.01,
        "receipt_footer": "", "receipt_logo_url": "", "receipt_tax_id": "",
    })
    assert resp.status_code == 200, resp.text
    with db_session():
        store = _store(test_store_id)
        assert store.name == "Renamed store"
        assert float(store.federal_tax_rate) == 0.01


def test_store_info_with_both_boxes_still_saves_money_fields(client, test_store_id):
    emp, h = _employee(test_store_id, "ms_both", {
        "settings": {"read": True, "update": True},
        "money_services": {"read": True, "update": True},
    })
    resp = emp.put(STORE_INFO, headers=h, json={"federal_tax_rate": 0.02})
    assert resp.status_code == 200, resp.text
