"""Departments: the faults the retail audit of 2026-12-23 found."""
from __future__ import annotations

import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.DayClose.Services import delete_department
from api.Modules.DayClose.Services.department_guess import guess_kind
from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin
from tests.Modules.DayClose.test_department_import import (
    IMPORT_URL, _check, _file, _reviewed,
)
from tests.Modules.DayClose.test_department_question import (
    TYPES, URL, _h, _old, _rows,
)


def _add(client, h, **body):
    resp = client.post(URL, headers=h, json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()["department"]


def _delete(store_id, dept_id):
    with db_session():
        delete_department(db.session, store_id, dept_id)
        db.session.commit()


@pytest.mark.parametrize("name, kind", [
    ("Deer Feed", "merchandise"), ("LOTTERY PD OUT", "lottery_cash"),
    ("LOTTO PAY", "lotto_cash"), ("LOTTERY OUT", "lottery_cash"),
    ("Propane gas", None), ("BUTANE GAS", None), ("GAS LIGHTERS", None),
    ("Envio de dinero", "money_transfer"),
])
def test_a_doubtful_name_is_not_guessed_wrong(name, kind):
    assert guess_kind(name) == kind


def test_a_deleted_departments_name_is_free(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    beer = _add(client, h, name="Beer")
    bear = _add(client, h, name="Bear", pos_codes=["4"])
    _delete(test_store_id, beer["id"])
    renamed = client.put(f"{URL}/{bear['id']}", headers=h, json={"name": "Beer"})
    assert renamed.status_code == 200, renamed.text
    assert list(_rows(client, h)) == ["Beer"]


def test_an_import_goes_through_beside_a_deleted_name(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    beer = _add(client, h, name="Beer")
    _add(client, h, name="Bear", pos_codes=["4"])
    _delete(test_store_id, beer["id"])
    rows = _check(client, h, _file(
        [4, "BEER", "Merchandise", 481, 0, 21, 3],
        [9, "CANDY", "Merchandise", 400, 0, "No Restriction", 3],
    )).json()["rows"]
    done = client.post(IMPORT_URL, headers=h, json={"rows": _reviewed(rows)})
    assert done.json() == {"created": 1, "updated": 1, "unchanged": 0}
    assert sorted(_rows(client, h)) == ["BEER", "CANDY"]


def test_a_department_made_again_starts_with_what_was_typed(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    old = _add(client, h, name="Beer", min_ring_cents=5_000, retail_margin=0.4, is_ebt=True)
    _delete(test_store_id, old["id"])
    new = _add(client, h, name="Beer", max_ring_cents=2_000)
    assert (new["min_ring_cents"], new["max_ring_cents"]) == (None, 2_000)
    assert (new["retail_margin"], new["is_ebt"]) == (None, False)


def test_an_untouched_row_of_an_import_still_asks(client, test_store_id):
    with db_session():
        _old(test_store_id, "GIFT CARDS", "merchandise", "21", is_taxable=False)
    h = _h(login_admin(client, test_store_id))
    assert _rows(client, h)["GIFT CARDS"]["needs"] == "kind"
    rows = _check(client, h, _file(
        [21, "GIFT CARDS", "Merchandise", "", 0, "No Restriction", 3],
    )).json()["rows"]
    client.post(IMPORT_URL, headers=h, json={
        "rows": [{**r, "answered": False} for r in _reviewed(rows)],
    })
    assert _rows(client, h)["GIFT CARDS"]["needs"] == "kind"


def test_an_import_twice_changes_nothing_the_second_time(client, test_store_id):
    """The file has a tax on lottery; the type has none."""
    h = _h(login_admin(client, test_store_id))
    file = _file([14, "LOTTERY", "Lottery", 510, 8.25, 18, 3])
    rows = _check(client, h, file).json()["rows"]
    client.post(IMPORT_URL, headers=h, json={"rows": _reviewed(rows)})
    again = _check(client, h, file).json()["rows"][0]
    assert (again["status"], again["changes"]) == ("same", [])


def test_an_import_without_the_starting_types(client, test_store_id):
    sa = _h(login_superadmin(client))
    h = _h(login_admin(client, test_store_id))
    ids = {t["key"]: t["id"] for t in client.get(TYPES, headers=sa).json()["types"]}
    for key in ("misc", "lotto_sell"):
        assert client.delete(f"{TYPES}/{ids[key]}", headers=sa).status_code == 200
    rows = _check(client, h, _file(
        [50, "STUFF", "Misc", "", 0, "No Restriction", 3],
        [51, "LOTTO", "Lottery", "", 0, 18, 3],
    )).json()["rows"]
    # The lottery one falls back on a sale, and is marked to be checked.
    assert [r["department_type"] for r in rows] == ["merchandise", "merchandise"]
    assert [r["type_sure"] for r in rows] == [False, False]
    done = client.post(IMPORT_URL, headers=h, json={"rows": _reviewed(rows)})
    assert done.json()["created"] == 2


def test_a_deleted_department_is_not_counted_on_a_type(client, test_store_id):
    sa = _h(login_superadmin(client))
    h = _h(login_admin(client, test_store_id))
    _delete(test_store_id, _add(client, h, name="Old one")["id"])
    row = next(
        t for t in client.get(TYPES, headers=sa).json()["types"]
        if t["key"] == "merchandise"
    )
    changes = client.get(
        f"{TYPES}/{row['id']}/changes?allow_tax=false", headers=sa,
    ).json()
    assert changes == {"departments": 0, "stores": 0}


def test_money_paid_out_takes_no_commission(client, test_store_id):
    sa = _h(login_superadmin(client))
    h = _h(login_admin(client, test_store_id))
    row = next(
        t for t in client.get(TYPES, headers=sa).json()["types"]
        if t["key"] == "lottery_cash"
    )
    saved = client.put(
        f"{TYPES}/{row['id']}", headers=sa, json={"commission_rate": 0.01},
    ).json()["type"]
    assert (saved["commission_rate"], saved["takes_commission"]) == (None, False)
    made = _add(client, h, name="Paid", department_type="lottery_cash")
    assert made["commission_rate"] is None


def test_a_name_of_spaces_is_refused(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.post(URL, headers=h, json={"name": "   "}).status_code == 422
    with db_session():
        assert db.session.query(Department).filter_by(store_id=test_store_id).count() == 0


def test_the_import_carries_in_and_out(client, test_store_id):
    """Check Cash is money out, its fee money in (owner, 2026-12-23);
    goods a person puts on Out come off the sales."""
    h = _h(login_admin(client, test_store_id))
    file = _file(
        [30, "CHECK CASH", "Services", "", 0, "No Restriction", 3],
        [31, "CHECK CASH FEE", "Services", "", 0, "No Restriction", 3],
        [32, "COUPONS", "Merchandise", "", 0, "No Restriction", 3],
    )
    rows = _check(client, h, file).json()["rows"]
    assert [(r["department_type"], r["type_sure"], r["money_out"]) for r in rows] == [
        ("money_paid_out", True, True), ("check_cash_fee", True, False),
        ("merchandise", True, False),
    ]
    sent = _reviewed(rows)
    sent[2].update(department_type=rows[2]["by_way"]["out"], money_out=True)
    done = client.post(IMPORT_URL, headers=h, json={"rows": sent})
    assert done.json()["created"] == 3
    held = _rows(client, h)
    assert {n: (d["department_type"], d["is_negative_sales"]) for n, d in held.items()} == {
        "CHECK CASH": ("money_paid_out", False),
        "CHECK CASH FEE": ("check_cash_fee", False), "COUPONS": ("misc", True),
    }
    # The same file again keeps the person's answer.
    again = _check(client, h, file).json()["rows"]
    assert [(r["status"], r["money_out"]) for r in again] == [
        ("same", True), ("same", False), ("same", True),
    ]
