"""Departments: the faults the retail audit of 2026-12-23 found."""
from __future__ import annotations

import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.DayClose.Services import delete_department
from api.Modules.DayClose.Services.department_guess import guess_kind
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.DayClose.test_department_import import (
    IMPORT_URL, _check, _file, _reviewed,
)
from tests.Modules.DayClose.test_department_question import (
    URL, _h, _old, _rows,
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
    old = _add(client, h, name="Beer", min_age=21, is_ebt=True, is_discountable=True)
    _delete(test_store_id, old["id"])
    new = _add(client, h, name="Beer", on_till_report=True)
    assert new["id"] == old["id"] and new["on_till_report"] is True
    assert (new["min_age"], new["is_ebt"], new["is_discountable"]) == (None, False, False)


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
    from api.Modules.DayClose.Models import DepartmentType
    h = _h(login_admin(client, test_store_id))
    with db_session():
        # Deleted while the superadmin's page still could.
        for key in ("misc", "lotto_sell"):
            db.session.query(DepartmentType).filter_by(key=key).delete()
        db.session.commit()
    rows = _check(client, h, _file(
        [50, "STUFF", "Misc", "", 0, "No Restriction", 3],
        [51, "LOTTO", "Lottery", "", 0, 18, 3],
    )).json()["rows"]
    # Misc has nothing behind it now: marked to be checked. Lotto is
    # still lottery.
    assert [(r["type_group"], r["type_sure"]) for r in rows] == [
        ("merchandise", False), ("lottery", False),
    ]
    done = client.post(IMPORT_URL, headers=h, json={"rows": _reviewed(rows)})
    assert done.json()["created"] == 2


def test_money_paid_out_takes_no_commission(client, test_store_id):
    from api.Modules.DayClose.Services.department_types import (
        takes_commission, type_by_key,
    )
    h = _h(login_admin(client, test_store_id))
    with db_session():
        assert not takes_commission(type_by_key(db.session, "lottery_cash"))
    made = _add(client, h, name="Paid", department_type="lottery_cash", commission_rate=0.01)
    assert made["commission_rate"] is None


def test_a_name_of_spaces_is_refused(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.post(URL, headers=h, json={"name": "   "}).status_code == 422
    with db_session():
        assert db.session.query(Department).filter_by(store_id=test_store_id).count() == 0


def test_the_import_carries_the_negative_tick(client, test_store_id):
    """A check cashed is money handed out, its fee is not (owner,
    2026-12-23); a coupon comes off the sales."""
    h = _h(login_admin(client, test_store_id))
    file = _file(
        [30, "CHECK CASH", "Services", "", 0, "No Restriction", 3],
        [31, "CHECK CASH FEE", "Misc", "", 0, "No Restriction", 3],
        [32, "COUPONS", "Merchandise", "", 0, "No Restriction", 3],
    )
    rows = _check(client, h, file).json()["rows"]
    assert [
        (r["type_group"], r["type_sure"], r["is_negative_sales"]) for r in rows
    ] == [
        ("services", True, True), ("services", False, False),
        ("misc", False, True),
    ]
    sent = _reviewed(rows, COUPONS="merchandise")
    done = client.post(IMPORT_URL, headers=h, json={"rows": sent})
    assert done.json()["created"] == 3
    held = _rows(client, h)
    assert {n: (d["department_type"], d["is_negative_sales"]) for n, d in held.items()} == {
        "CHECK CASH": ("money_paid_out", True),
        "CHECK CASH FEE": ("check_cash_fee", False),
        "COUPONS": ("merchandise", True),
    }
    # The same file again keeps the person's answers.
    again = _check(client, h, file).json()["rows"]
    assert [(r["status"], r["type_group"]) for r in again] == [
        ("same", "services"), ("same", "services"), ("same", "merchandise"),
    ]
