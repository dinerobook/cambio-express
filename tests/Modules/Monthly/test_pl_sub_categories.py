"""Setup → Categories (owner, 2026-12-16/18): sub-categories and hidden
built-in lines — Monthly INVARIANTS "Store categories".

* a sub-category sits under a built-in line or a store category, two
  levels only, in its parent's half of the P&L whatever is asked;
* it counts as its own line: the month's totals are exactly the sum of
  the rows (the P&L must tally to the cent), and it names its parent;
* the bank picker names it "Parent › Child";
* a built-in line can be hidden (never deleted): off the bank picker
  unless rows are on it, back with Show, audited; a rename and a reset
  keep it hidden;
* grant / deny and store scope.
"""
from datetime import datetime

from tests._app import db, db_session
from tests.conftest import make_employee_client
from tests.Modules.Monthly.test_pl_store_categories import (
    CATS, _admin, _categorize, _month, _picker,
)
from tests.Modules.Monthly.test_transactions_ledger import (
    M, Y, _account, _bank, _flags, _h,
)

LABELS = "/api/v2/monthly/labels"


def _sub(client, sid, name, parent, section="expense"):
    return client.post(CATS, json={"name": name, "section": section, "parent": parent},
                       headers=_admin(client, sid))


# ── Sub-categories ─────────────────────────────────────────


def test_a_sub_category_under_a_built_in_line_takes_its_half(client, test_store_id):
    sid = test_store_id
    # Asked for income, but the parent decides: money order rent is an
    # expense line.
    resp = _sub(client, sid, "Store 2 rent", "money_order_rent", section="income")
    assert resp.status_code == 201, resp.text
    cat = resp.get_json()["category"]
    assert (cat["parent"], cat["section"]) == ("money_order_rent", "expense")
    inc = _sub(client, sid, "Western Union rebate", "rebates_commissions").get_json()["category"]
    assert inc["section"] == "income"


def test_a_sub_category_under_a_store_category_and_two_levels_only(client, test_store_id):
    sid = test_store_id
    util = client.post(CATS, json={"name": "Utilities", "section": "expense"},
                       headers=_admin(client, sid)).get_json()["category"]
    elec = _sub(client, sid, "Electricity", util["slug"], section="income")
    assert elec.status_code == 201
    elec = elec.get_json()["category"]
    assert (elec["parent"], elec["section"]) == (util["slug"], "expense")
    # No third level.
    resp = _sub(client, sid, "Night rate", elec["slug"])
    assert resp.status_code == 422
    # Nothing to sit under: unknown line, a fixed line, an archived or
    # missing category.
    for parent in ("nope", "cash_expenses", "plc_99999"):
        assert _sub(client, sid, f"X {parent}", parent).status_code == 422
    h = _admin(client, sid)
    client.post(f"{CATS}/{util['id']}/archive", headers=h)
    assert _sub(client, sid, "Water", util["slug"]).status_code == 422


def test_a_sub_category_counts_on_its_own_and_the_totals_tally(client, test_store_id):
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    util = client.post(CATS, json={"name": "Utilities", "section": "expense"},
                       headers=_admin(client, sid)).get_json()["category"]
    elec = _sub(client, sid, "Electricity", util["slug"]).get_json()["category"]
    water = _sub(client, sid, "Water", util["slug"]).get_json()["category"]
    rent2 = _sub(client, sid, "Back room rent", "money_order_rent").get_json()["category"]
    rows = (
        (-12_345, util["slug"]), (-20_001, elec["slug"]), (-3_333, water["slug"]),
        (-40_000, rent2["slug"]),
    )
    for i, (cents, slug) in enumerate(rows):
        txn = _bank(sid, acct, cents, datetime(Y, M, 3 + i), desc=f"ROW {i}")
        assert _categorize(client, sid, txn, slug).status_code == 200
    r = _month(client, sid)["report"]
    lines = {x["name"]: x for x in r["custom_lines"]}
    assert lines["Electricity"] == {
        "id": elec["id"], "slug": elec["slug"], "name": "Electricity",
        "section": "expense", "amount": 200.01, "parent": util["slug"],
        "parent_name": "Utilities",
    }
    assert lines["Utilities"]["parent"] == ""
    assert lines["Back room rent"]["parent"] == "money_order_rent"
    assert lines["Back room rent"]["parent_name"] == "Money order rent"
    # To the cent: every row once, nowhere twice.
    assert r["total_expenses"] == round((12_345 + 20_001 + 3_333 + 40_000) / 100, 2)


def test_a_range_names_the_parent_too(client, test_store_id):
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    elec = _sub(client, sid, "Electricity", "money_order_rent").get_json()["category"]
    txn = _bank(sid, acct, -5_000, datetime(Y, M, 5), desc="TXU")
    assert _categorize(client, sid, txn, elec["slug"]).status_code == 200
    r = client.get(f"/api/v2/monthly/range?from={Y}-{M:02d}-01&to={Y}-{M:02d}-20",
                   headers=_admin(client, sid)).get_json()["report"]
    line = {x["name"]: x for x in r["custom_lines"]}["Electricity"]
    assert (line["parent"], line["parent_name"], line["amount"]) == (
        "money_order_rent", "Money order rent", 50.0)


def test_the_picker_names_where_a_sub_category_counts(client, test_store_id):
    sid = test_store_id
    util = client.post(CATS, json={"name": "Utilities", "section": "expense"},
                       headers=_admin(client, sid)).get_json()["category"]
    elec = _sub(client, sid, "Electricity", util["slug"]).get_json()["category"]
    rent2 = _sub(client, sid, "Back room", "money_order_rent").get_json()["category"]
    picker = _picker(client, sid)
    assert picker[elec["slug"]] == "Utilities › Electricity"
    assert picker[rent2["slug"]] == "Money order rent › Back room"
    assert picker[util["slug"]] == "Utilities"


def test_adding_a_sub_category_needs_monthly_update(test_store_id):
    sid = test_store_id
    body = {"name": "Ice", "section": "expense", "parent": "money_order_rent"}
    c, jwt = make_employee_client(sid, username_suffix="subdeny", permissions={
        "monthly": {"read": True, "update": False}})
    assert c.post(CATS, json=body, headers=_h(jwt)).status_code == 403
    c, jwt = make_employee_client(sid, username_suffix="subgrant", permissions={
        "monthly": {"read": True, "update": True}})
    assert c.post(CATS, json=body, headers=_h(jwt)).status_code == 201


def test_another_stores_category_is_never_a_parent(client, test_store_id):
    from api.Modules.Monthly.Services.custom_categories import create_category
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Other subs", slug="other-subs", plan="trial")
        db.session.add(other)
        db.session.commit()
        theirs = create_category(db.session, other.id, "Theirs", "expense")
        db.session.commit()
        slug = theirs.slug
    assert _sub(client, test_store_id, "Mine", slug).status_code == 422


# ── Hidden built-in lines ──────────────────────────────────


def _lines(client, sid):
    return {x["field"]: x for x in client.get(LABELS, headers=_admin(client, sid)).get_json()["lines"]}


def test_hide_and_show_a_built_in_line(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    sid = test_store_id
    h = _admin(client, sid)
    assert _lines(client, sid)["emaginenet_tech"]["hidden"] is False
    assert "pl_emaginenet_tech" in _picker(client, sid)
    resp = client.put(LABELS, json={"hidden": {"emaginenet_tech": True}}, headers=h)
    assert resp.status_code == 200, resp.text
    assert _lines(client, sid)["emaginenet_tech"]["hidden"] is True
    assert "pl_emaginenet_tech" not in _picker(client, sid)
    # A rename and a reset keep it hidden.
    client.put(LABELS, json={"labels": {"emaginenet_tech": "Programs"}}, headers=h)
    client.put(LABELS, json={"labels": {"emaginenet_tech": ""}}, headers=h)
    line = _lines(client, sid)["emaginenet_tech"]
    assert (line["hidden"], line["label"]) == (True, "Software")
    client.put(LABELS, json={"hidden": {"emaginenet_tech": False}}, headers=h)
    assert _lines(client, sid)["emaginenet_tech"]["hidden"] is False
    assert "pl_emaginenet_tech" in _picker(client, sid)
    with db_session():
        audits = db.session.query(OperatorAuditLog).filter_by(action="monthly_lines_hidden").count()
    assert audits == 2


def test_a_hidden_line_with_rows_on_it_stays_in_the_picker_and_counts(client, test_store_id):
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    txn = _bank(sid, acct, -9_999, datetime(Y, M, 4), desc="TECH")
    assert _categorize(client, sid, txn, "pl_emaginenet_tech").status_code == 200
    client.put(LABELS, json={"hidden": {"emaginenet_tech": True}}, headers=_admin(client, sid))
    assert "pl_emaginenet_tech" in _picker(client, sid)
    assert _month(client, sid)["report"]["emaginenet_tech"] == 99.99


def test_retired_lines_leave_the_picker_until_named(client, test_store_id):
    sid = test_store_id
    h = _admin(client, sid)
    retired = {"bill_payment_charge", "phone_recargas", "boost_mobile",
               "return_check_hold_fees", "other_income_1", "other_expense_5"}
    lines = _lines(client, sid)
    assert all(lines[f]["is_slot"] for f in retired)
    assert not lines["mt_commission_in_bank"]["is_slot"]
    assert not {f"pl_{f}" for f in retired} & set(_picker(client, sid))
    client.put(LABELS, json={"labels": {"boost_mobile": "Boost store"}}, headers=h)
    assert "pl_boost_mobile" in _picker(client, sid)


def test_money_taken_out_has_no_sub_categories(client, test_store_id):
    resp = client.post(
        "/api/v2/monthly/categories/custom", headers=_admin(client, test_store_id),
        json={"name": "Ana", "section": "expense", "parent": "profit_distributed"})
    assert resp.status_code == 422, resp.text


def test_hiding_an_unknown_line_is_refused(client, test_store_id):
    resp = client.put(LABELS, json={"hidden": {"cash_expenses": True}},
                      headers=_admin(client, test_store_id))
    assert resp.status_code == 422


def test_hiding_needs_monthly_update(test_store_id):
    sid = test_store_id
    body = {"hidden": {"emaginenet_tech": True}}
    c, jwt = make_employee_client(sid, username_suffix="hidedeny", permissions={
        "monthly": {"read": True, "update": False}})
    assert c.put(LABELS, json=body, headers=_h(jwt)).status_code == 403
    c, jwt = make_employee_client(sid, username_suffix="hidegrant", permissions={
        "monthly": {"read": True, "update": True}})
    assert c.put(LABELS, json=body, headers=_h(jwt)).status_code == 200
