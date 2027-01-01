"""The button "Import default departments" (Setup → Departments): the
ready-made departments, the register numbers they start with, the ones a
store has already, and In or Out on the Daily book. The cases are the
table in ``api/Modules/DayClose/SCENARIOS.md``. Every figure is invented.
"""
from datetime import timedelta

import pytest

from api.Core.Clock import store_local_today
from api.Modules.DayClose.Models import OUT_MONEY_TYPE, Department
from api.Modules.DayClose.Services.default_departments import (
    DEFAULT_DEPARTMENTS, GOODS, default_for,
)
from api.Modules.DayClose.Services.department_guess import guess_kind
from api.Modules.PosImport.Models import PosMerchandiseCodeMovement
from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin, make_employee_client
from tests.Modules.StoreBook.test_register_day import (
    DEPARTMENTS, _flag_on, _header, _seed_reports, _store, place_payment_types,
)

URL = "/api/v2/dayclose/departments"
DEFAULTS = f"{URL}/defaults"
MISSING = f"{URL}/missing"
ACCOUNTS = "/api/v2/storebook/accounts"
NAMES = [d.name for d in DEFAULT_DEPARTMENTS]


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


@pytest.fixture
def feed(test_store_id):
    """The register fills this store's Daily book."""
    with db_session():
        _flag_on(test_store_id)


def _sold(store_id, code, name, cents, *, ago=1):
    """The register's day report says it sold ``cents`` under ``code``."""
    with db_session():
        day = store_local_today(db.session, store_id) - timedelta(days=ago)
        db.session.add(PosMerchandiseCodeMovement(
            **_header(store_id, int(code), day=day), merchandise_code=code,
            description=name, sales_amount_cents=cents, sales_quantity=1,
            transaction_count=1,
        ))
        db.session.commit()


def _offer(client, h):
    r = client.get(DEFAULTS, headers=h)
    assert r.status_code == 200, r.text
    return {d["key"]: d for d in r.json()["departments"]}


def _take(client, h, **codes):
    """Press Add for these defaults: key → its numbers."""
    return client.post(DEFAULTS, headers=h, json={"departments": [
        {"key": key, "pos_codes": numbers} for key, numbers in codes.items()
    ]})


def _take_all(client, h):
    """Press Add on the popup as it opens."""
    return _take(client, h, **{
        key: d["pos_codes"] for key, d in _offer(client, h).items()
        if d["existing_name"] is None and not d["deleted"]
    })


def _have(client, h):
    return {
        d["name"]: d for d in client.get(URL, headers=h).json()["departments"]
    }


def _add(client, h, **body):
    r = client.post(URL, headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()["department"]


# ── The button ──────────────────────────────────────────────


def test_nothing_is_made_until_somebody_presses(client, admin):
    assert list(_offer(client, admin)) == [d.key for d in DEFAULT_DEPARTMENTS]
    assert _have(client, admin) == {}


def test_a_new_store_gets_all_thirteen(client, admin, test_store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        assert not db.session.get(Store, test_store_id).timezone
    r = _take_all(client, admin)
    assert (r.status_code, r.json()) == (201, {"created": 13})
    have = _have(client, admin)
    assert sorted(have) == sorted(NAMES)
    assert len(NAMES) == 13
    # Its type, the money going out, its tax, what the store keeps.
    assert {
        name: (d["type_group"], d["is_negative_sales"], d["is_taxable"],
               d["commission_rate"])
        for name, d in have.items()
    } == {
        "Fuel": ("fuel", False, False, None),
        "Taxable Items": ("merchandise", False, True, None),
        "Non-Taxable": ("merchandise", False, False, None),
        "Lottery Sales": ("lottery", False, False, 0.05),
        "Lottery Paid Out": ("lottery", True, False, None),
        "Lotto Sales": ("lottery", False, False, 0.05),
        "Lotto Paid Out": ("lottery", True, False, None),
        "Money Order": ("services", False, False, None),
        "Money Order Fee": ("services", False, False, 1.0),
        "Money Transfer": ("services", False, False, None),
        "Money Transfer Fee": ("services", False, False, 1.0),
        "Check Cash": ("services", True, False, None),
        "Check Cash Fee": ("services", False, False, 1.0),
    }
    assert all(d["answered"] and d["needs"] is None for d in have.values())
    assert {n: d["pos_codes"] for n, d in have.items() if d["pos_codes"]} == {
        "Fuel": ["1024"],
    }


def test_every_default_reads_as_what_it_is(client, admin):
    """The form opens without a doubt: the name says the type it has."""
    for d in DEFAULT_DEPARTMENTS:
        assert guess_kind(d.name) == d.kind
        said = client.get(f"{URL}/suggest?name={d.name}", headers=admin).json()
        assert said["is_negative_sales"] == (d.side == "out"), d.name


def test_an_unticked_one_is_not_made(client, admin):
    assert _take(client, admin, fuel=["1024"], lottery_sales=[]).status_code == 201
    assert sorted(_have(client, admin)) == ["Fuel", "Lottery Sales"]


def test_an_empty_list_is_refused(client, admin):
    assert _take(client, admin).status_code == 422


def test_an_unknown_or_double_one_is_refused(client, admin):
    assert _take(client, admin, fuel=["1024"], beer=[]).status_code == 422
    r = client.post(DEFAULTS, headers=admin, json={"departments": [
        {"key": "fuel", "pos_codes": ["1024"]}, {"key": "fuel", "pos_codes": []},
    ]})
    assert r.status_code == 422
    assert _have(client, admin) == {}


def test_the_second_press_makes_nothing_twice(client, admin):
    assert _take(client, admin, money_order=[]).status_code == 201
    r = _take(client, admin, fuel=["1024"], money_order=[])
    assert (r.status_code, r.json()["detail"]) == (
        409, "You have 'Money Order' already.",
    )
    # All or nothing: no Fuel either.
    assert list(_have(client, admin)) == ["Money Order"]
    assert _take_all(client, admin).json() == {"created": 12}


def test_two_presses_at_the_same_moment_make_one(client, admin, monkeypatch):
    """The other person's Add lands while this one waits for the store:
    what is there is asked after the wait, not before it."""
    from api.Core import Database
    from api.Modules.DayClose.Services import create_department
    real = Database.lock_store

    def the_other_first(session, store_id):
        monkeypatch.setattr(Database, "lock_store", real)
        create_department(
            session, store_id, name="Money Order",
            department_type="money_order", answered=True,
        )

    monkeypatch.setattr(Database, "lock_store", the_other_first)
    r = _take(client, admin, money_order=[])
    assert (r.status_code, r.json()["detail"]) == (
        409, "You have 'Money Order' already.",
    )


def test_it_needs_departments_add(client, test_store_id):
    _c, jwt_ = make_employee_client(test_store_id, permissions={
        "day_close": {"read": True}, "departments": {"update": True},
    })
    assert client.get(DEFAULTS, headers=_h(jwt_)).status_code == 403
    assert _take(client, _h(jwt_), fuel=[]).status_code == 403
    _c, jwt_ = make_employee_client(test_store_id, permissions={
        "day_close": {"read": True}, "departments": {"create": True},
    })
    assert _take(client, _h(jwt_), fuel=["1024"]).status_code == 201


def test_only_the_persons_own_store_gets_them(client, admin):
    with db_session():
        other = _store("dd-other")
        db.session.add(Department(
            store_id=other, name="Fuel", department_type="fuel",
        ))
        db.session.commit()
    _sold(other, "44", "MONEY ORDER", 5_000)
    offer = _offer(client, admin)
    assert offer["fuel"]["existing_name"] is None
    assert offer["money_order"]["pos_codes"] == []
    assert _take_all(client, admin).status_code == 201
    with db_session():
        assert db.session.query(Department).filter_by(store_id=other).count() == 1


def test_the_log_names_what_was_made(client, admin, test_store_id, feed):
    from api.Modules.Audit.Models import OperatorAuditLog
    assert _take(client, admin, fuel=["1024"], check_cash=["38", "39"]).status_code == 201
    with db_session():
        rows = {
            row.action: row.summary for row in
            db.session.query(OperatorAuditLog).filter_by(store_id=test_store_id)
            if row.action == "import_default_departments"
            or row.target_type == "store_book_account"
        }
    assert rows["import_default_departments"] == (
        "default departments added: Fuel (POS 1024), Check Cash (POS 38, 39)"
    )
    assert "new daily book line 'Check Cash' (tenders)" in rows["update"]


# ── Its register number ─────────────────────────────────────


def test_only_fuel_comes_with_a_number(client, admin):
    offer = _offer(client, admin)
    assert offer["fuel"]["pos_codes"] == ["1024"]
    assert offer["fuel"]["fixed"] is True
    for key, d in offer.items():
        if key != "fuel":
            assert (d["pos_codes"], d["fixed"], d["register_name"]) == ([], False, None)


def test_a_second_fuel_number_is_not_said_to_be_1024(client, admin, test_store_id):
    _sold(test_store_id, "55", "GASOLINE", 9_000)
    fuel = _offer(client, admin)["fuel"]
    assert (fuel["pos_codes"], fuel["register_name"]) == (["1024"], None)


def test_the_registers_own_name_fills_the_number(client, admin, test_store_id):
    _sold(test_store_id, "3", "LOTTERY PAID IN", 9_000)
    _sold(test_store_id, "37", "LOTTO (CASHED)", -2_500)
    _sold(test_store_id, "41", "MONEY TRANS FEE", 300)
    _sold(test_store_id, "8", "CIGARETTES", 70_000)
    offer = _offer(client, admin)
    assert {
        key: (d["pos_codes"], d["register_name"]) for key, d in offer.items()
        if d["register_name"]
    } == {
        "lottery_sales": (["3"], "Lottery Paid In"),
        "lotto_paid_out": (["37"], "Lotto (Cashed)"),
        "money_transfer_fee": (["41"], "Money Trans Fee"),
    }
    assert _take_all(client, admin).status_code == 201
    assert _have(client, admin)["Lotto Paid Out"]["pos_codes"] == ["37"]
    # What fits none is still there to be set up by hand.
    left = client.get(MISSING, headers=admin).json()["numbers"]
    assert [(n["code"], n["name"], n["fits"]) for n in left] == [
        ("8", "Cigarettes", None),
    ]


def test_two_that_fit_are_not_guessed(client, admin, test_store_id):
    _sold(test_store_id, "7", "LOTTERY TICKET", 9_000)
    _sold(test_store_id, "9", "SCRATCH OFF", 4_000)
    assert _offer(client, admin)["lottery_sales"]["pos_codes"] == []
    _sold(test_store_id, "12", "LOTTERY SALES", 1_000)
    assert _offer(client, admin)["lottery_sales"]["pos_codes"] == ["12"]


@pytest.mark.parametrize(("cents", "key"), [
    (-20_000, "check_cash"), (1_500, "check_cash_fee"), (0, None),
])
def test_check_cash_goes_by_the_sign(cents, key):
    found = default_for("38", "CHECK CASH", cents)
    assert (found.key if found else None) == key
    # "Check cash fee" says it itself.
    assert default_for("39", "CHECK CASH FEE", cents).key == "check_cash_fee"


def test_a_payout_is_no_number_of_money_in(client, admin, test_store_id):
    _sold(test_store_id, "52", "MONEY TRANS PAID OUT", -30_000)
    _sold(test_store_id, "53", "LOTTERY", -5_000)
    _sold(test_store_id, "54", "LOTTO PAID", -2_000)
    offer = _offer(client, admin)
    assert {k: d["pos_codes"] for k, d in offer.items() if d["pos_codes"]} == {
        "fuel": ["1024"], "lotto_paid_out": ["54"],
    }


@pytest.mark.parametrize(("name", "key"), [
    ("TAXABLE", "taxable"), ("TAXABLE ITEMS", "taxable"),
    ("NON TAXABLE", "non_taxable"), ("NON-TAX", "non_taxable"),
    ("BEER", None), ("CIGARETTES", None), ("GROCERY TAXABLE", None),
])
def test_goods_fit_by_the_name_only(name, key):
    found = default_for("4", name, 5_000)
    assert (found.key if found else None) == key


def test_a_number_somebody_has_saves_nothing(client, admin):
    _add(client, admin, name="Beer", pos_codes=["14"])
    r = _take(client, admin, fuel=["1024"], money_order=["14"])
    assert (r.status_code, r.json()["detail"]) == (
        409, "POS dept no 14 already belongs to 'Beer'.",
    )
    assert list(_have(client, admin)) == ["Beer"]
    # One number in two boxes of the popup is the same thing.
    r = _take(client, admin, money_order=["15"], money_transfer=["15"])
    assert r.status_code == 409
    assert list(_have(client, admin)) == ["Beer"]


def test_one_may_have_several_numbers(client, admin):
    assert _take(client, admin, lottery_sales=["3", "36"]).status_code == 201
    assert _have(client, admin)["Lottery Sales"]["pos_codes"] == ["3", "36"]


# ── One the store has already ───────────────────────────────


@pytest.mark.parametrize("name", ["NON TAXABLE", "Non-Taxable", "non tax"])
def test_one_of_the_name_is_there_already(client, admin, name):
    made = _add(client, admin, name=name, is_taxable=False)
    offer = _offer(client, admin)
    assert offer["non_taxable"]["existing_name"] == made["name"]
    assert offer["taxable"]["existing_name"] is None


def test_the_one_with_its_number_is_there_already(client, admin):
    _add(client, admin, name="Pumps", type_group="misc", pos_codes=["1024"])
    fuel = _offer(client, admin)["fuel"]
    assert (fuel["existing_name"], fuel["pos_codes"]) == ("Pumps", [])


def test_the_same_kind_under_another_name_is_there_already(client, admin):
    _add(client, admin, name="Scratch Off", type_group="lottery")
    offer = _offer(client, admin)
    assert offer["lottery_sales"]["existing_name"] == "Scratch Off"
    assert offer["lotto_sales"]["existing_name"] is None
    assert offer["lottery_paid_out"]["existing_name"] is None
    assert _take(client, admin, lottery_sales=[]).status_code == 409
    # Of several that are this one, the one of its very name is named,
    # wherever it is in the list.
    _add(client, admin, name="Instant Games", type_group="lottery")
    _add(client, admin, name="Lottery Sales", type_group="lottery")
    assert _offer(client, admin)["lottery_sales"]["existing_name"] == "Lottery Sales"


def test_another_payout_is_not_the_check(client, admin, test_store_id):
    """Every money service paid out has one rule row: the name says
    which it is."""
    _add(client, admin, name="Money Transfer Paid Out",
         type_group="services", is_negative_sales=True)
    assert _offer(client, admin)["check_cash"]["existing_name"] is None
    _sold(test_store_id, "38", "CHECK CASH", -9_000)
    (number,) = client.get(MISSING, headers=admin).json()["numbers"]
    assert number["fits"] is None
    assert _take(client, admin, check_cash=["38"]).status_code == 201


def test_a_check_by_another_name_is_the_check(client, admin):
    _add(client, admin, name="Checks", type_group="services",
         is_negative_sales=True)
    assert _offer(client, admin)["check_cash"]["existing_name"] == "Checks"


def test_a_fuel_off_the_shelf_is_not_the_pumps(client, admin):
    _add(client, admin, name="Diesel Exhaust Fluid", type_group="fuel")
    assert _offer(client, admin)["fuel"]["existing_name"] is None
    _add(client, admin, name="Pumps", type_group="fuel")
    assert _offer(client, admin)["fuel"]["existing_name"] == "Pumps"


def test_a_fee_called_check_cash_is_both(client, admin):
    _add(client, admin, name="Check Cash", type_group="services",
         commission_rate=1, is_negative_sales=False)
    offer = _offer(client, admin)
    assert offer["check_cash"]["existing_name"] == "Check Cash"
    assert offer["check_cash_fee"]["existing_name"] == "Check Cash"


def test_goods_of_another_name_do_not_stand_for_it(client, admin):
    _add(client, admin, name="Beer")
    _add(client, admin, name="Milk", is_taxable=False)
    offer = _offer(client, admin)
    assert offer["taxable"]["existing_name"] is None
    assert offer["non_taxable"]["existing_name"] is None


def test_a_deleted_one_starts_unticked_and_comes_back(
    client, admin, test_store_id,
):
    give_admin_boxes(test_store_id, "departments.delete")
    h = admin
    assert _take(client, h, lotto_sales=["36"]).status_code == 201
    was = _have(client, h)["Lotto Sales"]["id"]
    assert client.delete(f"{URL}/{was}", headers=h).status_code == 200
    offer = _offer(client, h)
    assert offer["lotto_sales"]["deleted"] is True
    assert offer["lotto_sales"]["existing_name"] is None
    assert [d["key"] for d in offer.values() if d["deleted"]] == ["lotto_sales"]
    assert _take_all(client, h).json() == {"created": 12}
    assert "Lotto Sales" not in _have(client, h)
    assert _take(client, h, lotto_sales=["36"]).status_code == 201
    assert _have(client, h)["Lotto Sales"]["id"] == was


def test_a_deleted_one_of_nearly_its_name_is_said(client, admin, test_store_id):
    give_admin_boxes(test_store_id, "departments.delete")
    made = _add(client, admin, name="Non Taxable", is_taxable=False)
    assert client.delete(f"{URL}/{made['id']}", headers=admin).status_code == 200
    offer = _offer(client, admin)
    assert offer["non_taxable"]["deleted"] is True
    assert offer["taxable"]["deleted"] is False


# ── In or Out ───────────────────────────────────────────────


def _lines(client, h):
    """Department → the name of its Daily book field and its side."""
    page = client.get(ACCOUNTS, headers=h).json()
    lines = {x["key"]: (x["name"], x["column"]) for x in page["lines"]}
    return {
        d["name"]: lines.get(d["line"], d["line"]) for d in page["departments"]
    }


def test_each_goes_in_or_out_as_its_row_says(client, admin, feed):
    r = client.get(DEFAULTS, headers=admin).json()
    assert r["places"] is True
    sides = {d["name"]: d["side"] for d in r["departments"]}
    assert _take_all(client, admin).status_code == 201
    column = {"in": "sales", "out": "tenders"}
    assert _lines(client, admin) == {
        **{name: (name, column[side]) for name, side in sides.items()},
        "Fuel": ("Fuel Sales", "sales"),
        "Taxable Items": "merchandise", "Non-Taxable": "merchandise",
    }
    assert [n for n, side in sides.items() if side == "out"] == [
        "Lottery Paid Out", "Lotto Paid Out", "Check Cash",
    ]
    assert not any(d["waiting"] for d in _have(client, admin).values())


def test_without_the_chart_box_they_wait(client, admin, test_store_id, feed):
    _c, jwt_ = make_employee_client(test_store_id, permissions={
        "day_close": {"read": True}, "departments": {"create": True},
    })
    assert client.get(DEFAULTS, headers=_h(jwt_)).json()["places"] is False
    assert _take_all(client, _h(jwt_)).status_code == 201
    # The Admin, who has the box, is asked.
    assert sorted(
        name for name, d in _have(client, admin).items() if d["waiting"]
    ) == sorted(
        d.name for d in DEFAULT_DEPARTMENTS if d.kind not in (GOODS, "fuel")
    )


def test_without_the_feed_the_daily_book_is_left_alone(
    client, admin, test_store_id,
):
    from api.Modules.StoreBook.Models import StoreBookLine
    assert client.get(DEFAULTS, headers=admin).json()["places"] is False
    assert _take_all(client, admin).status_code == 201
    with db_session():
        assert db.session.query(StoreBookLine).filter_by(
            store_id=test_store_id,
        ).count() == 0


def test_a_field_of_the_name_is_used(client, admin, test_store_id, feed):
    from api.Modules.StoreBook.Services.lines import add_line
    with db_session():
        add_line(
            db.session, test_store_id, name="Money order", column="sales",
            user_id=None, category="liability",
        )
        db.session.commit()
    assert _take_all(client, admin).status_code == 201
    page = client.get(ACCOUNTS, headers=admin).json()
    assert [x["name"] for x in page["lines"] if "Money Order" in x["name"]] == [
        "Money Order", "Money Order Fee",
    ]
    assert _lines(client, admin)["Money Order"] == ("Money Order", "sales")


def _wait_for_close(store_id):
    """Yesterday's whole day close, nothing set up yet but the payment
    numbers. Returns the day."""
    with db_session():
        day = store_local_today(db.session, store_id) - timedelta(days=1)
        place_payment_types(store_id)
        _seed_reports(store_id, day=day)
        db.session.commit()
    return day


def test_a_day_close_on_all_of_them_adds_up(client, admin, test_store_id, feed):
    """The popup as it opens takes every number of this close, and In
    less Out is then what the register rang less what it was paid with:
    nothing twice, nothing lost."""
    day = _wait_for_close(test_store_id)
    offer = _offer(client, admin)
    assert {
        d["name"]: d["pos_codes"] for d in offer.values() if d["pos_codes"]
    } == {
        "Fuel": ["1024"], "Taxable Items": ["1"], "Non-Taxable": ["2"],
        "Lottery Sales": ["3"], "Lottery Paid Out": ["6"],
        "Lotto Sales": ["36"], "Lotto Paid Out": ["37"],
        "Money Order": ["4"], "Money Order Fee": ["7"],
        "Money Transfer": ["39"], "Money Transfer Fee": ["41"],
    }
    assert _take_all(client, admin).status_code == 201
    # Counted by hand from the invented close.
    by_hand = {
        "Fuel": 600.0, "Lottery Sales": 300.0, "Lotto Sales": 80.0,
        "Lottery Paid Out": 120.0, "Lotto Paid Out": 5.0,
        "Money Order": 400.0, "Money Order Fee": 3.0,
        "Money Transfer": 250.0, "Money Transfer Fee": 9.0,
    }
    page = client.get(ACCOUNTS, headers=admin).json()
    assert page["last_close"]["ready"] is True, page["last_close"]
    names = {d["line"]: d["name"] for d in page["departments"]}
    values = page["last_close"]["values"]
    assert {
        names[key]: cents / 100 for key, cents in values.items()
        if key in names and cents
    } == by_hand
    column = {x["key"]: x["column"] for x in page["lines"]}
    total = {
        side: sum(c for k, c in values.items() if column[k] == side)
        for side in ("sales", "tenders")
    }
    # 16,654.00 - 125.00 paid out, and the tax: see ``DEPARTMENTS``.
    rang = sum(c or 0 for _n, _k, c, _q in DEPARTMENTS.values())
    paid_out = 12_500
    assert total["sales"] == rang + paid_out + 4_100 - 300
    assert day is not None


def test_the_days_that_waited_fill_themselves(
    client, admin, test_store_id, feed,
):
    day = _wait_for_close(test_store_id).isoformat()
    url = f"/api/v2/storebook/{day}"

    def boxes():
        values = client.get(url, headers=admin).json()["values"]
        return {k: v for k, v in values.items() if v}

    from api.Modules.StoreBook.Models import StoreDailyEntry
    with db_session():
        assert db.session.query(StoreDailyEntry).count() == 0
    assert _take_all(client, admin).status_code == 201
    with db_session():
        # Nobody opened it.
        assert db.session.query(StoreDailyEntry).count() == 1
    filled = boxes()
    assert filled["taxable_sales"] == 49_700
    assert filled["fuel_amount"] == 60_000
    assert sorted(v for k, v in filled.items() if k.startswith("line:")) == [
        300, 500, 900, 8_000, 12_000, 25_000, 30_000, 40_000,
    ]


# ── A number that comes later ───────────────────────────────


def _fits(client, h):
    return {
        n["code"]: n["fits"]["name"] if n["fits"] else None
        for n in client.get(MISSING, headers=h).json()["numbers"]
    }


def test_a_later_number_names_the_department_it_fits(
    client, admin, test_store_id,
):
    assert _take_all(client, admin).status_code == 201
    _add(client, admin, name="Cigarettes")
    _sold(test_store_id, "7", "LOTTO (SELL)", 8_000)
    _sold(test_store_id, "8", "CIGARETTES", 50_000)
    _sold(test_store_id, "38", "CHECK CASH", 1_500)
    _sold(test_store_id, "40", "CHECK CASH", -30_000)
    _sold(test_store_id, "11", "DRINKS", 6_000)
    assert _fits(client, admin) == {
        "7": "Lotto Sales", "8": "Cigarettes", "38": "Check Cash Fee",
        "40": "Check Cash", "11": None,
    }
    lotto = _have(client, admin)["Lotto Sales"]["id"]
    r = client.put(f"{URL}/{lotto}", headers=admin, json={"pos_codes": ["7"]})
    assert r.status_code == 200
    assert "7" not in _fits(client, admin)
    assert len(_have(client, admin)) == 14


def test_one_with_a_number_is_not_offered(client, admin, test_store_id):
    assert _take(client, admin, lotto_sales=["36"]).status_code == 201
    _sold(test_store_id, "7", "LOTTO (SELL)", 8_000)
    assert _fits(client, admin) == {"7": None}


def test_two_it_could_be_are_not_offered(client, admin, test_store_id):
    _add(client, admin, name="Scratch Off", type_group="lottery")
    _add(client, admin, name="Lottery Ticket", type_group="lottery")
    _sold(test_store_id, "7", "SCRATCHERS", 8_000)
    _sold(test_store_id, "9", "CHECK CASH", 0)
    assert _fits(client, admin) == {"7": None}


def test_the_check_and_its_fee_are_the_registers_two_kinds():
    """The rule row behind each default is one the app has."""
    from api.Modules.DayClose.Models import DEFAULT_DEPARTMENT_TYPES
    kinds = {row[0] for row in DEFAULT_DEPARTMENT_TYPES}
    assert {d.kind for d in DEFAULT_DEPARTMENTS} <= kinds
    assert OUT_MONEY_TYPE in {d.kind for d in DEFAULT_DEPARTMENTS}
