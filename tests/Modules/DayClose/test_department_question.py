"""What a department is (owner, 2026-12-23): one of five types, picked
by a person and started from its name, asked again only where the name
leaves a doubt, with the commission the store keeps on the department
itself.

Pinned:
* what a name says, on the names of the two real registers and the ones
  that must be asked;
* the rule behind the type: the name, "Negative department" and what the
  store keeps say which one, and no two of them are asked;
* a new lottery department starts with its type's percent; the store's
  own percent never follows a later change of that default, and a new
  percent counts from its day on;
* which departments the page asks about, and why;
* a department whose money keeps coming in the other way round is named
  and nothing about it changes;
* the migration renames only what nobody touched and changes no
  department.
"""
from __future__ import annotations

import importlib.util
import pathlib
from datetime import date, time, timedelta

import pytest
import sqlalchemy as sa

from api.Modules.DayClose.Services.department_guess import guess_kind
from tests._app import db, db_session
from tests.conftest import login_admin

URL = "/api/v2/dayclose/departments"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("name, kind", [
    ("Beer", "merchandise"), ("Department 14", "merchandise"),
    ("Non-Taxable (5)", "merchandise"), ("Car wash", "merchandise"),
    ("Wine", "merchandise"), ("Gas treatment", None), ("E-Cig", "merchandise"),
    ("Fuel 1", "fuel"), ("DIESEL #2", "fuel"),
    ("Lottery Paid In", "lottery_sell"), ("Lottery (Sell)", "lottery_sell"),
    ("Scratch Off", "lottery_sell"), ("Lottery Paid Out", "lottery_cash"),
    ("Lottery (Cashed)", "lottery_cash"), ("Lotto (Sell)", "lotto_sell"),
    ("Lotto Paid Out", "lotto_cash"), ("LOTTERY ONLINE", "lotto_sell"),
    ("Money Order", "money_order"), ("Money Order Fee", "money_order_fee"),
    ("MONEY TRANS FEE", "money_transfer_fee"), ("Western Union", "money_transfer"),
    ("CHECK CASHING FEE", "check_cash_fee"), ("Cheque cash fees", "check_cash_fee"),
    ("Check Cash", "money_paid_out"), ("CHEQUE CASHING", "money_paid_out"),
    ("ATM Fee", "service"),
    ("Bill Payment", "other_money"),
    # Could be two things: a person says it.
    ("Checks", None), ("Phone Cards", None), ("Gift card", None),
    ("ATM", None), ("MO", None), ("WU", None),
    ("Paid Out", None), ("7", None), ("--", None), ("Deposit", None),
    # Not goods, not a service.
    ("Bottle deposit", "misc"), ("CAN RETURN", "misc"), ("Donations", "misc"),
    ("Store Coupon", "misc"), ("LOYALTY DISCOUNT", "misc"),
    ("Drive Off", "misc"), ("STORE SUPPLIES", "misc"), ("Bottled water", "merchandise"),
])
def test_what_a_name_says(name, kind):
    assert guess_kind(name) == kind


def _said(client, h, name):
    r = client.get(f"{URL}/suggest", headers=h, query_string={"name": name})
    assert r.status_code == 200, r.text
    said = r.json()
    return said["type_group"], said["is_negative_sales"], said["commission_rate"]


def test_the_form_starts_with_what_the_name_says(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert {n: _said(client, h, n) for n in (
        "Beer", "Fuel", "Lottery Sales", "Lotto Paid Out", "Money Order",
        "Money Order Fee", "Check Cash", "Coupons", "Bottle deposit",
        "Bottle return", "WU",
    )} == {
        "Beer": ("merchandise", False, None), "Fuel": ("fuel", False, None),
        "Lottery Sales": ("lottery", False, 0.05),
        # A prize is a negative department, and nothing is kept of it.
        "Lotto Paid Out": ("lottery", True, None),
        "Money Order": ("services", False, None),
        "Money Order Fee": ("services", False, 1),
        "Check Cash": ("services", True, None),
        "Coupons": ("misc", True, None),
        "Bottle deposit": ("misc", False, None),
        "Bottle return": ("misc", True, None),
        "WU": (None, False, None),
    }


def test_a_name_taken_for_goods_only_by_default_is_not_sure(client, test_store_id):
    """"Winners" says nothing of itself, so the form keeps the saved
    type instead of calling it goods."""
    h = _h(login_admin(client, test_store_id))

    def sure(name):
        return client.get(f"{URL}/suggest", headers=h, query_string={"name": name}).json()["sure"]

    assert sure("Lottery Sales") is True and sure("Money Order Fee") is True
    assert sure("WINNERS") is False and sure("WU") is False


@pytest.mark.parametrize("group, name, negative, kept, kind", [
    ("merchandise", "Beer", False, None, "merchandise"),
    ("merchandise", "Beer return", True, None, "merchandise"),
    ("lottery", "Lottery Sales", False, 0.05, "lottery_sell"),
    ("lottery", "Lotto Sales", False, 0.05, "lotto_sell"),
    ("lottery", "Lotto Paid Out", True, None, "lotto_cash"),
    # One paid-out department for both games.
    ("lottery", "Paid Out", True, None, "lottery_cash"),
    # The tick wins over the name: the register sends it as a minus.
    ("lottery", "Lottery Sales", True, 0.05, "lottery_cash"),
    ("services", "Money Order", False, 0, "money_order"),
    ("services", "Money Order Fee", False, 1, "money_order_fee"),
    ("services", "Money Transfer", False, None, "money_transfer"),
    ("services", "Check Cash Fee", False, 1, "check_cash_fee"),
    ("services", "Check Cash", True, 0, "money_paid_out"),
    # A new service of the store's own: what it keeps says what it is.
    ("services", "Phone cards", False, 0.1, "commission_sale"),
    ("services", "Phone cards", False, 0, "other_money"),
    ("services", "Notary", False, 1, "service"),
    ("fuel", "Regular", False, None, "fuel"),
    ("misc", "Coupons", True, None, "misc"),
    ("misc", "Money Order Fee", False, None, "misc"),     # the person's pick
])
def test_the_rule_behind_the_type(
    client, test_store_id, group, name, negative, kept, kind,
):
    h = _h(login_admin(client, test_store_id))
    body = {"name": name, "type_group": group, "is_negative_sales": negative}
    if kept is not None:
        body["commission_rate"] = kept
    r = client.post(URL, headers=h, json=body)
    assert r.status_code == 201, r.text
    d = r.json()["department"]
    assert (d["type_group"], d["department_type"], d["is_negative_sales"]) == (
        group, kind, negative,
    )
    assert d["answered"] is True
    # The same form saved again changes nothing.
    again = client.put(f"{URL}/{d['id']}", headers=h, json={
        **body, "commission_rate": d["commission_rate"] or 0,
    })
    assert again.json()["department"] == d


def test_an_edit_moves_the_rule_with_the_answers(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    d = client.post(URL, headers=h, json={
        "name": "Phone cards", "type_group": "services", "commission_rate": 0,
    }).json()["department"]

    def put(**body):
        r = client.put(f"{URL}/{d['id']}", headers=h, json={
            "type_group": "services", **body,
        })
        assert r.status_code == 200, r.text
        row = r.json()["department"]
        return row["department_type"], row["commission_rate"]

    # Others' money with any percent kept: the same rule all along.
    assert put(commission_rate=0.1) == ("other_money", 0.1)
    assert put(commission_rate=1) == ("other_money", 1)
    assert put(name="Money order", commission_rate=0) == ("other_money", None)
    # Another type is another rule, and the name says which.
    assert put(type_group="misc")[0] == "misc"
    assert put(commission_rate=0.02) == ("money_order", 0.02)
    # All of it the store's, then only a part: no longer its own sale.
    fee = client.post(URL, headers=h, json={
        "name": "Notary", "type_group": "services", "commission_rate": 1,
    }).json()["department"]
    assert fee["department_type"] == "service"
    r = client.put(f"{URL}/{fee['id']}", headers=h, json={
        "type_group": "services", "commission_rate": 0.05,
    }).json()["department"]
    assert (r["department_type"], r["commission_rate"]) == ("commission_sale", 0.05)


def test_a_type_that_is_not_there_is_refused(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    r = client.post(URL, headers=h, json={"name": "X", "type_group": "tobacco"})
    assert r.status_code == 422


def test_a_name_never_suggests_a_type_that_is_not_there(client, test_store_id):
    from api.Modules.DayClose.Models import DepartmentType
    h = _h(login_admin(client, test_store_id))
    with db_session():
        # One deleted while the superadmin's page still could.
        db.session.query(DepartmentType).filter_by(key="money_order_fee").delete()
        db.session.commit()
    assert _said(client, h, "Money order fee") == (None, False, None)
    # A person still saves it: the next fee rule takes it.
    d = client.post(URL, headers=h, json={
        "name": "Money order fee", "type_group": "services", "commission_rate": 1,
    }).json()["department"]
    assert d["department_type"] == "service"


def test_the_registers_own_fields_are_kept(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    fields = ("is_discountable", "is_department_key", "is_coupon_key", "on_till_report")
    d = client.post(URL, headers=h, json={"name": "Beer"}).json()["department"]
    assert [d[f] for f in fields] == [False] * 4        # as on the register
    r = client.put(f"{URL}/{d['id']}", headers=h, json=dict.fromkeys(fields, True))
    assert [r.json()["department"][f] for f in fields] == [True] * 4


def test_a_new_percent_counts_from_its_day_on(client, test_store_id):
    from api.Modules.DayClose.Models import Department, DepartmentCommission
    from api.Modules.DayClose.Services.commission_dates import (
        commission_periods, rate_on,
    )
    from api.Core.Clock import store_local_today
    h = _h(login_admin(client, test_store_id))
    d = client.post(URL, headers=h, json={
        "name": "Lottery", "type_group": "lottery",
    }).json()["department"]
    assert (d["commission_rate"], d["commission_since"]) == (0.05, None)

    def put(**body):
        return client.put(f"{URL}/{d['id']}", headers=h, json=body)

    # Set up today: a second thought is no history.
    row = put(commission_rate=0.06).json()["department"]
    assert (row["commission_rate"], row["commission_since"]) == (0.06, None)
    with db_session():
        dept = db.session.get(Department, d["id"])
        dept.created_at -= timedelta(days=90)
        db.session.commit()
        today = store_local_today(db.session, test_store_id)
    row = put(commission_rate=0.07).json()["department"]
    assert (row["commission_rate"], row["commission_since"]) == (0.07, today.isoformat())
    # Really from the first of last month.
    since = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    row = put(commission_rate=0.07, commission_since=since.isoformat()).json()["department"]
    assert row["commission_since"] == since.isoformat()
    with db_session():
        periods = commission_periods(db.session, test_store_id)[d["id"]]
        assert rate_on(periods, since - timedelta(days=1)) == 0.06
        assert rate_on(periods, since) == rate_on(periods, today) == 0.07
        assert db.session.query(DepartmentCommission).count() == 2
    # The same percent saved again adds nothing; the future is refused.
    assert put(commission_rate=0.07).json()["department"] == row
    late = put(commission_rate=0.08, commission_since=(today + timedelta(days=1)).isoformat())
    assert late.status_code == 422
    assert _rows(client, h)["Lottery"]["commission_rate"] == 0.07


def test_a_lottery_department_starts_with_5_and_keeps_its_own(client, test_store_id):
    h = _h(login_admin(client, test_store_id))

    def add(**body):
        r = client.post(URL, headers=h, json=body)
        assert r.status_code == 201, r.text
        return r.json()["department"]

    def put(dept, **body):
        r = client.put(f"{URL}/{dept['id']}", headers=h, json=body)
        assert r.status_code == 200, r.text
        return r.json()["department"]

    first = add(name="Scratch", department_type="lottery_sell")
    assert first["commission_rate"] == 0.05
    own = add(name="Lotto", department_type="lotto_sell", commission_rate=0.06)
    none = add(name="Lotto 2", department_type="lotto_sell", commission_rate=0)
    assert (own["commission_rate"], none["commission_rate"]) == (0.06, None)
    # Prizes paid, goods and fees keep none, whatever is sent.
    for name, kind in (("Paid", "lottery_cash"), ("Beer", "merchandise"),
                       ("MO fee", "money_order_fee")):
        dept = add(name=name, department_type=kind, commission_rate=0.05)
        # All of a fee is the store's.
        assert dept["commission_rate"] == (1 if "fee" in name else None), name

    # Another starting percent is for new departments only.
    from api.Modules.DayClose.Models import DepartmentType
    with db_session():
        db.session.query(DepartmentType).filter_by(
            key="lottery_sell",
        ).one().commission_rate = 0.07
        db.session.commit()
    rows = {d["name"]: d for d in client.get(URL, headers=h).json()["departments"]}
    assert rows["Scratch"]["commission_rate"] == 0.05
    assert add(name="Scratch 2", department_type="lottery_sell")["commission_rate"] == 0.07

    # A rename leaves it; another kind starts with that kind's.
    assert put(own, name="Lotto tickets")["commission_rate"] == 0.06
    assert put(own, department_type="lotto_cash")["commission_rate"] is None
    assert put(own, department_type="lotto_sell")["commission_rate"] == 0.05
    assert put(own, commission_rate=0)["commission_rate"] is None
    assert client.put(f"{URL}/{own['id']}", headers=h, json={
        "commission_rate": 1.5,
    }).status_code == 422


def _feed_on(sid):
    from api.Modules.Billing.Models import StoreFeatureOverride
    db.session.add(StoreFeatureOverride(
        store_id=sid, flag_key="register_day_book", enabled=True,
    ))
    db.session.commit()


def _old(sid, name, kind="merchandise", *codes, **kw):
    """A department from before the question."""
    from api.Modules.DayClose.Models import Department
    from api.Modules.PosImport.Models import PosMerchandiseMap
    d = Department(store_id=sid, name=name, department_type=kind, **kw)
    db.session.add(d)
    db.session.flush()
    for code in codes:
        db.session.add(PosMerchandiseMap(
            store_id=sid, merchandise_code=code, department_id=d.id,
        ))
    db.session.commit()
    return d.id


def _rows(client, h):
    return {
        d["name"]: d for d in client.get(URL, headers=h).json()["departments"]
    }


def test_the_page_asks_only_what_the_name_leaves_open(client, test_store_id):
    with db_session():
        for name, kind in (
            ("Beer", "merchandise"), ("Fuel", "fuel"), ("Check Cash", "check_cash_fee"),
            ("Lotto (Cashed)", "merchandise"), ("Lotto (Sell)", "lotto_sell"),
            ("Money Order", "money_order"), ("Old", "gone"),
        ):
            _old(test_store_id, name, kind)
    h = _h(login_admin(client, test_store_id))
    rows = _rows(client, h)
    assert {n: d["needs"] for n, d in rows.items()} == {
        "Beer": None, "Fuel": None, "Money Order": None,
        "Check Cash": "kind",           # set to the fee, its name is money out
        "Lotto (Cashed)": "kind",       # set to goods, its name says a payout
        "Lotto (Sell)": "commission",
        "Old": "kind",                  # its type was deleted
    }
    # An answer settles it, whatever the name says.
    for name, body in {
        "Check Cash": {"department_type": "check_cash_fee"},
        "Lotto (Cashed)": {"department_type": "merchandise"},
        "Lotto (Sell)": {"department_type": "lotto_sell", "commission_rate": 0},
        "Old": {"department_type": "merchandise"},
    }.items():
        assert client.put(
            f"{URL}/{rows[name]['id']}", headers=h, json=body,
        ).status_code == 200, name
    assert {d["needs"] for d in _rows(client, h).values()} == {None}


def test_a_department_waits_for_its_line(client, test_store_id):
    from api.Modules.StoreBook.Services.department_line import place_departments
    with db_session():
        _feed_on(test_store_id)
        did = _old(test_store_id, "Money Order", "money_order", "9")
        _old(test_store_id, "Beer", "merchandise", "4")
        _old(test_store_id, "Fuel", "fuel")
    h = _h(login_admin(client, test_store_id))
    # Goods and gas have their place.
    assert {n: d["waiting"] for n, d in _rows(client, h).items()} == {
        "Money Order": True, "Beer": False, "Fuel": False,
    }
    with db_session():      # "Don't show it" is an answer
        place_departments(
            db.session, test_store_id,
            [{"department_id": did, "line": "none"}], user_id=None,
        )
        db.session.commit()
    row = _rows(client, h)["Money Order"]
    assert (row["waiting"], row["book_line"]) == (False, "none")


def test_a_line_is_asked_only_of_who_may_pick_one(client, test_store_id):
    from api.Modules.DayClose.Services import list_departments
    from api.Modules.DayClose.Services.department_status import department_status
    with db_session():
        _feed_on(test_store_id)
        did = _old(test_store_id, "Money Order", "money_order")
        said = {
            may: department_status(
                db.session, test_store_id,
                list_departments(db.session, test_store_id),
                places={did: ("none", True)}, codes={did: ["9"]},
                today=date(2026, 12, 23), may_place=may,
            )[did].waiting for may in (True, False)
        }
    assert said == {True: True, False: False}


def test_an_import_keeps_what_a_person_said(client, test_store_id):
    from api.Modules.DayClose.Services.modisoft_departments import apply_rows
    with db_session():
        did = _old(test_store_id, "Lottery", "lottery_sell", "3")
        apply_rows(db.session, test_store_id, [dict(
            name="Lottery", pos_code="3", type_group="lottery",
            is_taxable=False, tax_rate=None, min_age=18, nacs_code="",
        )])
        db.session.commit()
        from api.Modules.DayClose.Models import Department
        dept = db.session.get(Department, did)
        assert (dept.min_age, dept.commission_rate) == (18, None)
    h = _h(login_admin(client, test_store_id))
    # The import never asked what the store keeps.
    assert _rows(client, h)["Lottery"]["needs"] == "commission"


def _sold(sid, code, day, cents):
    from api.Modules.PosImport.Models import PosMerchandiseCodeMovement
    db.session.add(PosMerchandiseCodeMovement(
        store_id=sid, source_file="MCM.xml", detail_seq=int(code),
        primary_report_period=2, secondary_report_period=0,
        business_date=day, book_date=day, begin_date=day, end_date=day,
        begin_time=time(0, 1), end_time=time(23, 59),
        merchandise_code=code, description=code, sales_amount_cents=cents,
    ))


def test_money_that_keeps_coming_the_other_way_is_named(client, test_store_id):
    with db_session():
        _old(test_store_id, "Lotto (Sell)", "lotto_sell", "7")
        _old(test_store_id, "Lotto (Cashed)", "lotto_cash", "8")
        _old(test_store_id, "Drinks", "merchandise", "11")
        for n in range(1, 6):
            day = date.today() - timedelta(days=n)
            _sold(test_store_id, "7", day, -5_000)      # really a payout
            _sold(test_store_id, "8", day, -4_000)      # as it should be
            # One day of refunds says nothing.
            _sold(test_store_id, "11", day, -1_444 if n == 1 else 20_000)
        db.session.commit()
    h = _h(login_admin(client, test_store_id))
    rows = _rows(client, h)
    assert {n: d["wrong_way"] for n, d in rows.items()} == {
        "Lotto (Sell)": True, "Lotto (Cashed)": False, "Drinks": False,
    }
    assert rows["Lotto (Sell)"]["department_type"] == "lotto_sell"


# ── The migration ────────────────────────────────────────────

_MIGRATION = (
    pathlib.Path(__file__).resolve().parents[3] / "alembic" / "versions"
    / "e4b9c7a1d3f6_department_one_question.py"
)


_FIVE_TYPES = _MIGRATION.parent / "b6e3a9d1c7f4_department_five_types.py"


def _run(engine, step="upgrade", path=_MIGRATION):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    spec = importlib.util.spec_from_file_location("question_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(module, step)()


def _before(tmp_path):
    engine = sa.create_engine(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    with engine.begin() as c:
        c.exec_driver_sql(
            "CREATE TABLE retail_department (id INTEGER PRIMARY KEY, name TEXT,"
            " department_type TEXT, store_id INTEGER)")
        c.exec_driver_sql(
            "CREATE TABLE retail_department_type_group (id INTEGER PRIMARY KEY,"
            " key TEXT UNIQUE, name TEXT, sort_order INTEGER)")
        c.exec_driver_sql(
            "CREATE TABLE retail_department_type (id INTEGER PRIMARY KEY,"
            " key TEXT UNIQUE, name TEXT, group_key TEXT, revenue_mode TEXT,"
            " commission_rate FLOAT, allow_tax BOOLEAN,"
            " default_track_inventory BOOLEAN, allow_negative_sales BOOLEAN,"
            " enable_margin BOOLEAN, book_side TEXT, sort_order INTEGER)")
        c.exec_driver_sql("CREATE TABLE retail_pl_figure (id INTEGER PRIMARY KEY)")
        c.exec_driver_sql(
            "CREATE TABLE retail_store_book_line (id INTEGER PRIMARY KEY,"
            " store_id INTEGER, formula TEXT)")
        c.exec_driver_sql(
            "INSERT INTO retail_store_book_line (store_id, formula) VALUES"
            " (1, 'LOTTO * commission( lotto_sell )'),"
            " (1, 'SCRATCH * COMMISSION(lottery_sell)'), (2, 'A + B')")
        for i, (k, n) in enumerate((
            ("merchandise", "Merchandise"), ("fuel", "Petrol"),
            ("lottery", "Lottery"), ("services", "Services"), ("misc", "Misc"),
        )):
            c.exec_driver_sql(
                "INSERT INTO retail_department_type_group (key, name, sort_order)"
                " VALUES (?, ?, ?)", (k, n, i))
        for k, g, mode, rate in (
            ("merchandise", "merchandise", "full_sale", None),
            ("lottery_sell", "lottery", "commission_only", None),
            ("lotto_sell", "lottery", "commission_only", 0.06),
            ("lottery_cash", "lottery", "commission_only", None),
            ("service", "fuel", "full_sale", None),     # moved to another group
            ("misc", "misc", "full_sale", None),
        ):
            c.exec_driver_sql(
                "INSERT INTO retail_department_type (key, name, group_key,"
                " revenue_mode, commission_rate) VALUES (?, ?, ?, ?, ?)",
                (k, k, g, mode, rate))
        c.exec_driver_sql(
            "INSERT INTO retail_department (name, department_type, store_id)"
            " VALUES ('Coupons', 'misc', 1), ('Lotto', 'lotto_sell', 1),"
            " ('Scratch', 'lottery_sell', 1), ('Lotto', 'lotto_sell', 2)")
    return engine


def test_the_migration_changes_only_what_nobody_touched(tmp_path):
    engine = _before(tmp_path)
    _run(engine)
    _run(engine)        # a second run changes nothing
    with engine.connect() as c:
        groups = dict(c.exec_driver_sql(
            "SELECT key, name FROM retail_department_type_group").fetchall())
        types = {r[0]: r[1:] for r in c.exec_driver_sql(
            "SELECT key, group_key, commission_rate FROM retail_department_type")}
        depts = c.exec_driver_sql(
            "SELECT name, department_type, commission_rate, kind_answered"
            " FROM retail_department").fetchall()
    assert groups == {
        "merchandise": "Store sales", "fuel": "Petrol",     # renamed: kept
        "lottery": "Lottery or Lotto sold",
        "lottery_paid": "Lottery or Lotto prizes paid",
        "services": "Money for others", "fees": "Fees we keep",
    }
    assert types["lottery_cash"] == ("lottery_paid", None)
    assert types["lottery_sell"] == ("lottery", 0.05)
    assert types["lotto_sell"] == ("lottery", 0.06)         # its own percent
    assert types["service"] == ("fuel", None)               # stays where put
    assert types["misc"] == ("merchandise", None)
    assert types["commission_sale"][0] == "merchandise"
    assert types["other_money"][0] == "services"
    # Store 1's formula read the superadmin's 6%: it keeps its figure.
    # The 5% new here moves no line, and store 2 has no formula.
    assert [tuple(d) for d in depts] == [
        ("Coupons", "misc", None, 0), ("Lotto", "lotto_sell", 0.06, 0),
        ("Scratch", "lottery_sell", None, 0), ("Lotto", "lotto_sell", None, 0),
    ]
    _run(engine, "downgrade")
    with engine.connect() as c:
        assert "commission_rate" not in {
            x["name"] for x in sa.inspect(c).get_columns("retail_department")}


def test_misc_stays_while_a_type_is_in_it(tmp_path):
    engine = _before(tmp_path)
    with engine.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO retail_department_type (key, name, group_key, revenue_mode)"
            " VALUES ('ice', 'Ice', 'misc', 'full_sale')")
    _run(engine)
    with engine.connect() as c:
        assert c.exec_driver_sql(
            "SELECT name FROM retail_department_type_group WHERE key = 'misc'"
        ).scalar() == "Misc"


def test_the_five_types_migration_keeps_every_department(tmp_path):
    engine = _before(tmp_path)
    _run(engine)
    with engine.begin() as c:
        c.exec_driver_sql(
            "ALTER TABLE retail_department ADD COLUMN is_negative_sales BOOLEAN")
        c.exec_driver_sql("CREATE TABLE tenancy_store (id INTEGER PRIMARY KEY)")
        c.exec_driver_sql(
            "CREATE TABLE retail_starter_line (id INTEGER PRIMARY KEY,"
            " type_key TEXT, name TEXT)")
        c.exec_driver_sql(
            "INSERT INTO retail_starter_line (type_key, name) VALUES"
            " ('lotto_cash', 'Lotto cashed'), ('lottery_cash', 'Winners')")
        c.exec_driver_sql(
            "UPDATE retail_department_type SET book_side = 'out',"
            " name = 'Lottery cashed' WHERE key = 'lottery_cash'")
        c.exec_driver_sql(
            "INSERT INTO retail_department (name, department_type, store_id)"
            " VALUES ('Paid', 'lottery_cash', 1)")
        before = c.exec_driver_sql(
            "SELECT id, name, department_type, commission_rate"
            " FROM retail_department").fetchall()
    _run(engine, path=_FIVE_TYPES)
    with engine.begin() as c:
        # Words changed afterwards stay on a second run.
        c.exec_driver_sql(
            "UPDATE retail_department_type_group SET name = 'Gas' WHERE key = 'fuel'")
    _run(engine, path=_FIVE_TYPES)
    with engine.connect() as c:
        assert dict(c.exec_driver_sql(
            "SELECT key, name FROM retail_department_type_group").fetchall()) == {
            "merchandise": "Merchandise", "lottery": "Lottery",
            "services": "Service", "fuel": "Gas", "misc": "Misc (Other Income)",
        }
        types = {r[0]: r[1:] for r in c.exec_driver_sql(
            "SELECT key, name, group_key FROM retail_department_type")}
        assert types["lottery_cash"] == ("Lottery Paid Out", "lottery")
        assert types["service"][1] == types["commission_sale"][1] == "services"
        assert types["misc"][1] == "misc"
        assert [r[0] for r in c.exec_driver_sql(
            "SELECT name FROM retail_starter_line ORDER BY id")] == [
            "Lotto Paid Out", "Winners",
        ]
        assert c.exec_driver_sql(
            "SELECT id, name, department_type, commission_rate"
            " FROM retail_department").fetchall() == before
        assert [r[0] for r in c.exec_driver_sql(
            "SELECT name FROM retail_department WHERE is_negative_sales")] == ["Paid"]
    _run(engine, "downgrade", _FIVE_TYPES)
    with engine.connect() as c:
        assert not sa.inspect(c).has_table("retail_department_commission")
