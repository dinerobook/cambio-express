"""Department types: one list for every retail store, kept by the
superadmin, each type with its rules (owner, 2026-12-10).

Pinned:
* every database starts with the thirteen types its departments use;
* the superadmin adds, edits and deletes types (audited); a type a
  department has cannot be deleted; staff need Department types;
  a store login cannot touch the list but reads it for its form;
* a department is held to its type's rules: no tax where the type
  allows none, no negative sales or margin where it allows none,
  track inventory starting from the type; changing the rules reaches
  the departments that already have the type;
* a department's own settings round trip; an unknown type is refused.
"""
from __future__ import annotations

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin

TYPES = "/api/v2/superadmin/department-types"
STORE_TYPES = "/api/v2/dayclose/department-types"
DEPTS = "/api/v2/dayclose/departments"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _sa(client):
    return _h(login_superadmin(client))


def _type_id(client, sa, key):
    rows = client.get(TYPES, headers=sa).json()["types"]
    return next(r["id"] for r in rows if r["key"] == key)


def test_the_list_starts_with_the_types_stores_use(client, test_store_id):
    from api.Modules.DayClose.Models import DEPARTMENT_TYPES
    h = _h(login_admin(client, test_store_id))
    rows = client.get(STORE_TYPES, headers=h).json()["types"]
    assert [r["key"] for r in rows] == list(DEPARTMENT_TYPES)
    lottery = next(r for r in rows if r["key"] == "lottery_cash")
    assert (lottery["revenue_mode"], lottery["allow_tax"],
            lottery["allow_negative_sales"]) == ("commission_only", False, True)


def test_the_superadmin_adds_edits_and_deletes_a_type(client, test_store_id):
    from api.Modules.Audit.Models import SuperadminAuditLog
    sa = _sa(client)
    made = client.post(TYPES, headers=sa, json={
        "name": "Car wash", "group_key": "services",
        "revenue_mode": "full_sale", "allow_tax": True,
    })
    assert made.status_code == 201, made.text
    row = made.json()["type"]
    assert row["key"] == "car_wash" and row["commission_rate"] is None
    # A store sees it at once.
    h = _h(login_admin(client, test_store_id))
    assert "car_wash" in [r["key"] for r in client.get(STORE_TYPES, headers=h).json()["types"]]
    # Same name twice is refused.
    assert client.post(TYPES, headers=sa, json={"name": "car wash"}).status_code == 409

    edited = client.put(f"{TYPES}/{row['id']}", headers=sa, json={
        "name": "Car wash & vacuum", "revenue_mode": "commission_only",
        "commission_rate": 0.1,
    })
    assert edited.status_code == 200, edited.text
    assert edited.json()["type"]["commission_rate"] == 0.1
    assert edited.json()["type"]["key"] == "car_wash"  # the key never changes

    assert client.delete(f"{TYPES}/{row['id']}", headers=sa).status_code == 200
    with db_session():
        actions = {r.action for r in db.session.query(SuperadminAuditLog).filter(
            SuperadminAuditLog.action.like("%department_type%"),
        )}
    assert actions == {
        "create_department_type", "update_department_type", "delete_department_type",
    }


def test_a_type_a_department_has_cannot_be_deleted(client, test_store_id):
    sa = _sa(client)
    h = _h(login_admin(client, test_store_id))
    assert client.post(DEPTS, headers=h, json={"name": "Beer"}).status_code == 201
    resp = client.delete(f"{TYPES}/{_type_id(client, sa, 'merchandise')}", headers=sa)
    assert resp.status_code == 409
    assert "1 department" in resp.json()["detail"]
    counts = {r["key"]: r["department_count"]
              for r in client.get(TYPES, headers=sa).json()["types"]}
    assert counts["merchandise"] == 1


def test_a_deleted_department_counts_where_delete_checks(client, test_store_id):
    """The list's count and Delete's refusal are one number: a deleted
    department still holds its type (audit D3), so the page never
    offers a Delete the server refuses."""
    sa = _sa(client)
    h = _h(login_admin(client, test_store_id))
    dept = client.post(DEPTS, headers=h, json={
        "name": "Old car wash", "department_type": "service",
    }).json()["department"]
    with db_session():
        from api.Modules.DayClose.Models import Department
        db.session.get(Department, dept["id"]).is_active = False
        db.session.commit()
    rows = {r["key"]: r for r in client.get(TYPES, headers=sa).json()["types"]}
    assert rows["service"]["department_count"] == 1
    # The list shows the departments stores still use (browser pass,
    # 2026-12-18): the deleted one is not among them.
    assert rows["service"]["active_department_count"] == 0
    resp = client.delete(f"{TYPES}/{_type_id(client, sa, 'service')}", headers=sa)
    assert resp.status_code == 409


def test_the_changes_a_rule_edit_would_make_are_counted_first(
    client, test_store_id,
):
    """Read only: how many departments in how many stores lose tax,
    negative sales or their margin if the rules are saved (audit D2)."""
    from api.Modules.Tenancy.Models import Store
    from api.Modules.DayClose.Models import Department
    sa = _sa(client)
    with db_session():
        other = Store(name="Other", slug="dtype-other", email="o@x.com", plan="basic")
        db.session.add(other)
        db.session.flush()
        for sid, name, taxed in (
            (test_store_id, "Ice", True), (test_store_id, "Bags", False),
            (other.id, "Ice 2", True),
        ):
            db.session.add(Department(
                store_id=sid, name=name, department_type="misc",
                is_taxable=taxed, tax_rate=0.0825 if taxed else None,
            ))
        db.session.commit()
    tid = _type_id(client, sa, "misc")
    url = f"{TYPES}/{tid}/changes"
    assert client.get(url, headers=sa).json() == {"departments": 0, "stores": 0}
    assert client.get(f"{url}?allow_tax=false", headers=sa).json() == {
        "departments": 2, "stores": 2,
    }
    # Nothing is written by asking.
    with db_session():
        assert db.session.query(Department).filter_by(
            department_type="misc", is_taxable=True).count() == 2
    h = _h(login_admin(client, test_store_id))
    assert client.get(url, headers=h).status_code == 403


def test_a_rule_edit_audits_old_and_new_values(client, test_store_id):
    from api.Modules.Audit.Models import SuperadminAuditLog
    sa = _sa(client)
    h = _h(login_admin(client, test_store_id))
    client.post(DEPTS, headers=h, json={
        "name": "Ice", "department_type": "misc", "tax_rate": 0.0825,
    })
    tid = _type_id(client, sa, "misc")
    assert client.put(f"{TYPES}/{tid}", headers=sa, json={
        "allow_tax": False,
    }).status_code == 200
    with db_session():
        row = db.session.query(SuperadminAuditLog).filter_by(
            action="update_department_type").order_by(
            SuperadminAuditLog.id.desc()).first()
        details = row.details
    assert "allow_tax: True -> False" in details
    assert "departments changed: 1 in 1 store(s)" in details


def test_no_store_login_changes_the_list(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.get(TYPES, headers=h).status_code == 403
    assert client.post(TYPES, headers=h, json={"name": "X"}).status_code == 403


def test_a_department_follows_its_types_rules(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    # Lottery cashed: no tax, negative sales allowed, no margin.
    resp = client.post(DEPTS, headers=h, json={
        "name": "Lottery paid out", "department_type": "lottery_cash",
        "is_taxable": True, "tax_rate": 0.0825, "is_negative_sales": True,
        "retail_margin": 0.3,
    })
    assert resp.status_code == 201, resp.text
    d = resp.json()["department"]
    assert (d["is_taxable"], d["tax_rate"]) == (False, None)
    assert d["is_negative_sales"] is True
    assert d["retail_margin"] is None
    assert d["track_inventory"] is False
    # Merchandise: taxed, inventory on by default, margin kept, no
    # negative sales.
    resp = client.post(DEPTS, headers=h, json={
        "name": "Snacks", "tax_rate": 0.0825, "is_negative_sales": True,
        "retail_margin": 0.3,
    })
    d = resp.json()["department"]
    assert (d["is_taxable"], d["tax_rate"]) == (True, 0.0825)
    assert d["is_negative_sales"] is False
    assert d["retail_margin"] == 0.3 and d["track_inventory"] is True


def test_a_rule_change_reaches_the_departments(client, test_store_id):
    sa = _sa(client)
    h = _h(login_admin(client, test_store_id))
    dept = client.post(DEPTS, headers=h, json={
        "name": "Ice", "department_type": "misc", "tax_rate": 0.0825,
        "is_negative_sales": True,
    }).json()["department"]
    assert dept["is_taxable"] and dept["is_negative_sales"]
    resp = client.put(f"{TYPES}/{_type_id(client, sa, 'misc')}", headers=sa, json={
        "allow_tax": False, "allow_negative_sales": False,
    })
    assert resp.status_code == 200, resp.text
    after = next(d for d in client.get(DEPTS, headers=h).json()["departments"]
                 if d["id"] == dept["id"])
    assert (after["is_taxable"], after["tax_rate"], after["is_negative_sales"]) == (
        False, None, False,
    )


def test_a_departments_own_settings_round_trip(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    dept = client.post(DEPTS, headers=h, json={
        "name": "Tobacco", "min_age": 21, "age_time_restricted": True,
        "is_ebt": False, "import_to_deli": True, "pos_icon": "cigarette",
        "min_ring_cents": 100, "max_ring_cents": 50_000,
    }).json()["department"]
    assert (dept["age_time_restricted"], dept["import_to_deli"], dept["pos_icon"]) == (
        True, True, "cigarette",
    )
    assert (dept["min_ring_cents"], dept["max_ring_cents"]) == (100, 50_000)
    resp = client.put(f"{DEPTS}/{dept['id']}", headers=h, json={
        "max_ring_cents": 0, "is_ebt": True, "track_inventory": False,
    })
    d = resp.json()["department"]
    assert (d["max_ring_cents"], d["is_ebt"], d["track_inventory"]) == (None, True, False)
    assert d["min_ring_cents"] == 100
    bad = client.put(f"{DEPTS}/{dept['id']}", headers=h, json={
        "min_ring_cents": 900, "max_ring_cents": 500,
    })
    assert bad.status_code == 409


def test_an_unknown_type_is_refused(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    resp = client.post(DEPTS, headers=h, json={"name": "X", "department_type": "groceries"})
    assert resp.status_code == 422


def test_a_types_daily_book_side_round_trips(client, test_store_id):
    """Where a store's line for the type sits: Sales (in) or Tenders
    (out). The cashed lottery types and money paid out start out."""
    sa = _sa(client)
    rows = {r["key"]: r for r in client.get(TYPES, headers=sa).json()["types"]}
    assert {k for k, r in rows.items() if r["book_side"] == "out"} == {
        "lottery_cash", "lotto_cash", "money_paid_out",
    }
    made = client.post(TYPES, headers=sa, json={
        "name": "Bill pay payout", "group_key": "services", "book_side": "out",
    })
    assert made.status_code == 201, made.text
    assert made.json()["type"]["book_side"] == "out"
    tid = made.json()["type"]["id"]
    edited = client.put(f"{TYPES}/{tid}", headers=sa, json={"book_side": "in"})
    assert edited.status_code == 200
    assert edited.json()["type"]["book_side"] == "in"
    # Left out on an edit: unchanged.
    kept = client.put(f"{TYPES}/{tid}", headers=sa, json={"name": "Bill pay out"})
    assert kept.json()["type"]["book_side"] == "in"
    for bad in ("sideways", "", "OUT"):
        assert client.put(
            f"{TYPES}/{tid}", headers=sa, json={"book_side": bad},
        ).status_code == 422
    # The store's own read carries it for the form.
    h = _h(login_admin(client, test_store_id))
    store_rows = client.get(STORE_TYPES, headers=h).json()["types"]
    assert next(r for r in store_rows if r["key"] == "lotto_cash")["book_side"] == "out"


def test_a_types_daily_book_line_is_the_superadmins(client, test_store_id):
    """Owner, 2026-12-15: the superadmin changes everything about a
    type. Merchandise starts on the tax report's split and fuel on the
    fuel line; any type can be put on a built-in line or back on the
    store's own line for it ("")."""
    sa = _sa(client)
    rows = {r["key"]: r for r in client.get(TYPES, headers=sa).json()["types"]}
    assert rows["merchandise"]["book_line"] == "merchandise"
    assert rows["fuel"]["book_line"] == "fuel_amount"
    assert rows["lottery_sell"]["book_line"] is None

    tid = rows["lottery_sell"]["id"]
    r = client.put(f"{TYPES}/{tid}", headers=sa, json={"book_line": "house_account"})
    assert r.status_code == 200, r.text
    assert r.json()["type"]["book_line"] == "house_account"
    kept = client.put(f"{TYPES}/{tid}", headers=sa, json={"name": "Scratch-off"})
    assert kept.json()["type"]["book_line"] == "house_account"
    back = client.put(f"{TYPES}/{tid}", headers=sa, json={"book_line": ""})
    assert back.json()["type"]["book_line"] is None
    for bad in ("opening_balance", "closing_cash", "nowhere"):
        assert client.put(
            f"{TYPES}/{tid}", headers=sa, json={"book_line": bad},
        ).status_code == 422
    made = client.post(TYPES, headers=sa, json={
        "name": "Car wash", "group_key": "services", "book_line": "merchandise",
    })
    assert made.status_code == 201, made.text
    assert made.json()["type"]["book_line"] == "merchandise"
    # The store's own read carries it.
    h = _h(login_admin(client, test_store_id))
    store_rows = client.get(STORE_TYPES, headers=h).json()["types"]
    assert next(r for r in store_rows if r["key"] == "fuel")["book_line"] == "fuel_amount"
