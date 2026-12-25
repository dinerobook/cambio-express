"""Department types: the rules behind the five a person picks, one list
for every retail store (owner, 2026-12-10 and 2026-12-23).

Pinned:
* every database starts with the types its departments use; a store
  login reads them, with their Daily book side and place;
* a department is held to its type's rules: no tax and no negative
  sales where the type allows none;
* its settings are the fields of Gilbarco's Department Maintenance and
  no other (owner, 2026-12-23: "sirf gilbarco wali field rakho"): they
  round trip, and one Gilbarco does not have is refused;
* an unknown type is refused.
"""
from __future__ import annotations

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin

STORE_TYPES = "/api/v2/dayclose/department-types"
DEPTS = "/api/v2/dayclose/departments"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def test_the_list_starts_with_the_types_stores_use(client, test_store_id):
    from api.Modules.DayClose.Models import DEFAULT_DEPARTMENT_TYPES, DepartmentType
    h = _h(login_admin(client, test_store_id))
    rows = client.get(STORE_TYPES, headers=h).json()["types"]
    assert [r["key"] for r in rows] == [t[0] for t in DEFAULT_DEPARTMENT_TYPES]
    lottery = next(r for r in rows if r["key"] == "lottery_cash")
    assert (lottery["revenue_mode"], lottery["allow_tax"]) == ("commission_only", False)
    with db_session():
        saved = db.session.query(DepartmentType).all()
        assert {t.key for t in saved if t.book_side == "out"} == {
            "lottery_cash", "lotto_cash", "money_paid_out",
        }
        assert {t.key: t.book_line for t in saved if t.book_line} == {
            "merchandise": "merchandise", "fuel": "fuel_amount",
        }


def test_a_department_follows_its_types_rules(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    # Lottery cashed: no tax, negative sales allowed.
    resp = client.post(DEPTS, headers=h, json={
        "name": "Lottery paid out", "department_type": "lottery_cash",
        "is_taxable": True, "is_negative_sales": True,
    })
    assert resp.status_code == 201, resp.text
    d = resp.json()["department"]
    assert d["is_taxable"] is False
    assert d["is_negative_sales"] is True
    # Merchandise: taxed; the register lets any department be negative
    # (owner, 2026-12-23).
    resp = client.post(DEPTS, headers=h, json={
        "name": "Snacks", "is_negative_sales": True,
    })
    d = resp.json()["department"]
    assert (d["is_taxable"], d["is_negative_sales"]) == (True, True)


# Gilbarco's Department Maintenance (Passport manual, p. 14-25): the
# number is ``pos_codes``, the tax group is Taxable / Non taxable, the
# restriction group the age.
GILBARCO = {
    "name": "Tobacco", "pos_codes": ["9"], "is_taxable": True, "min_age": 21,
    "is_ebt": True, "is_discountable": True, "is_negative_sales": True,
    "nacs_code": "411", "is_department_key": True, "is_coupon_key": True,
    "on_till_report": True,
}
NOT_GILBARCOS = {
    "track_inventory": True, "import_to_deli": True, "retail_margin": 0.3,
    "min_ring_cents": 100, "max_ring_cents": 900, "age_time_restricted": True,
    "pos_icon": "cigarette", "parent_id": 1, "sort_order": 2,
}


def test_every_field_of_gilbarcos_screen_round_trips(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    dept = client.post(DEPTS, headers=h, json=GILBARCO).json()["department"]
    assert {k: dept[k] for k in GILBARCO} == GILBARCO
    ticks = {k: False for k, v in GILBARCO.items() if v is True}
    dept = client.put(f"{DEPTS}/{dept['id']}", headers=h, json={
        **ticks, "min_age": 0, "nacs_code": "",
    }).json()["department"]
    assert {k: dept[k] for k in ticks} == ticks
    assert (dept["min_age"], dept["nacs_code"]) == (None, "")


@pytest.mark.parametrize("field", sorted(NOT_GILBARCOS))
def test_a_field_gilbarco_does_not_have_is_gone(client, test_store_id, field):
    h = _h(login_admin(client, test_store_id))
    body = {"name": "Tobacco", field: NOT_GILBARCOS[field]}
    assert client.post(DEPTS, headers=h, json=body).status_code == 422
    dept = client.post(DEPTS, headers=h, json={"name": "Tobacco"}).json()["department"]
    assert field not in dept
    assert client.put(
        f"{DEPTS}/{dept['id']}", headers=h, json={field: NOT_GILBARCOS[field]},
    ).status_code == 422


def test_the_list_is_by_name(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    for name in ("Tobacco", "Beer", "Grocery"):
        client.post(DEPTS, headers=h, json={"name": name})
    rows = client.get(DEPTS, headers=h).json()["departments"]
    assert [r["name"] for r in rows] == ["Beer", "Grocery", "Tobacco"]


def test_an_unknown_type_is_refused(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    resp = client.post(DEPTS, headers=h, json={"name": "X", "department_type": "groceries"})
    assert resp.status_code == 422
