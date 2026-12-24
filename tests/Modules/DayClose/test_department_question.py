"""One question on a department (owner, 2026-12-23): "What is this
department?", answered from its name, asked only where the name leaves a
doubt, with the commission the store keeps on the department itself.

Pinned:
* what a name says, on the names of the two real registers and the ones
  that must be asked;
* a new lottery department starts with its type's percent; the store's
  own percent never follows a later change of that default;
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
from tests.conftest import login_admin, login_superadmin

URL = "/api/v2/dayclose/departments"
TYPES = "/api/v2/superadmin/department-types"
GROUPS = "/api/v2/superadmin/department-type-groups"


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
    ("Bottle deposit", None), ("ATM", None), ("MO", None), ("WU", None),
    ("Paid Out", None), ("Donations", None), ("7", None), ("--", None),
])
def test_what_a_name_says(name, kind):
    assert guess_kind(name) == kind


def test_the_answer_picks_the_kind_from_the_name(client, test_store_id):
    h = _h(login_admin(client, test_store_id))

    def said(name):
        r = client.get(f"{URL}/suggest", headers=h, query_string={"name": name})
        assert r.status_code == 200, r.text
        return r.json()

    assert said("WU")["department_type"] is None
    assert said("WU")["by_way"]["in"] == "money_transfer"
    assert said("Check Cash")["by_way"]["in"] == "check_cash_fee"
    assert said("Check Cash")["by_way"]["out"] == "money_paid_out"
    assert said("Powerball")["by_way"]["in"] == "lotto_sell"
    assert said("Powerball")["by_way"]["out"] == "lotto_cash"
    # A check cashed is money out, its fee money in (owner, 2026-12-23).
    assert said("Check Cash")["department_type"] == "money_paid_out"
    assert said("Check Cash Fee")["department_type"] == "check_cash_fee"
    # Owed to the card's company, whichever way it goes; a coupon or a
    # bottle refund is the store's own money.
    assert said("Phone cards")["by_way"] == {"in": "other_money", "out": "money_paid_out"}
    assert said("Coupons")["by_way"] == {"in": "merchandise", "out": "misc"}
    assert said("Bottle deposit")["by_way"] == {"in": "merchandise", "out": "misc"}


def test_a_name_never_suggests_a_type_the_superadmin_deleted(client, test_store_id):
    h, sa_ = _h(login_admin(client, test_store_id)), _h(login_superadmin(client))
    types = {t["key"]: t for t in client.get(TYPES, headers=sa_).json()["types"]}
    assert client.delete(
        f"{TYPES}/{types['money_order_fee']['id']}", headers=sa_,
    ).status_code == 200
    said = client.get(
        f"{URL}/suggest", headers=h, query_string={"name": "Money order fee"},
    ).json()
    assert said["department_type"] is None
    assert said["by_way"]["in"] == "merchandise"
    # One the superadmin made is suggested to a department of its name.
    assert client.post(TYPES, headers=sa_, json={
        "name": "Bitcoin", "group_key": "services", "revenue_mode": "pass_through",
    }).status_code == 201
    said = client.get(
        f"{URL}/suggest", headers=h, query_string={"name": "Bitcoin ATM"},
    ).json()
    assert said["department_type"] == "bitcoin"


def test_a_lottery_department_starts_with_5_and_keeps_its_own(client, test_store_id):
    h, sa_ = _h(login_admin(client, test_store_id)), _h(login_superadmin(client))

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
        assert dept["commission_rate"] is None, name

    # The superadmin's new default is for new departments only.
    types = {t["key"]: t for t in client.get(TYPES, headers=sa_).json()["types"]}
    assert client.put(
        f"{TYPES}/{types['lottery_sell']['id']}", headers=sa_,
        json={"commission_rate": 0.07},
    ).status_code == 200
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


def test_a_department_with_no_daily_book_line_is_asked(client, test_store_id):
    with db_session():
        _feed_on(test_store_id)
        _old(test_store_id, "Money Order", "money_order")
    h = _h(login_admin(client, test_store_id))
    row = _rows(client, h)["Money Order"]
    assert row["needs"] == "line"
    saved = client.put(f"{URL}/{row['id']}", headers=h, json={
        "department_type": "money_order", "book_line": "new",
        "book_line_name": "Money orders",
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["department"]["needs"] is None
    # A department on goods or gas has its place already.
    assert client.post(URL, headers=h, json={
        "name": "Beer", "department_type": "merchandise",
    }).json()["department"]["needs"] is None


def test_no_line_is_an_answer(client, test_store_id):
    with db_session():
        _feed_on(test_store_id)
        _old(test_store_id, "Money Order", "money_order")
    h = _h(login_admin(client, test_store_id))
    row = _rows(client, h)["Money Order"]
    assert (row["needs"], row["answered"]) == ("line", False)
    client.put(f"{URL}/{row['id']}", headers=h, json={
        "department_type": "money_order", "book_line": "none",
    })
    row = _rows(client, h)["Money Order"]
    assert (row["needs"], row["answered"]) == (None, True)
    assert (row["book_line"], row["book_line_from_type"]) == ("none", False)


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
                places={did: ("none", True)}, codes={}, today=date(2026, 12, 23),
                may_place=may,
            )[did].needs for may in (True, False)
        }
    assert said == {True: "line", False: None}


def test_an_import_keeps_what_a_person_said(client, test_store_id):
    from api.Modules.DayClose.Services.modisoft_departments import apply_rows
    with db_session():
        did = _old(test_store_id, "Lottery", "lottery_sell", "3")
        apply_rows(db.session, test_store_id, [dict(
            name="Lottery", pos_code="3", department_type="lottery_sell",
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


def test_the_superadmin_changes_an_answers_words(client, test_store_id):
    sa_ = _h(login_superadmin(client))
    groups = {g["key"]: g for g in client.get(TYPES, headers=sa_).json()["groups"]}
    url = f"{GROUPS}/{groups['lottery']['id']}"
    r = client.put(url, headers=sa_, json={
        "name": "Lottery tickets", "example": "Scratch, Powerball",
    })
    assert r.status_code == 200, r.text
    assert (r.json()["group"]["name"], r.json()["group"]["example"]) == (
        "Lottery tickets", "Scratch, Powerball",
    )
    # A name alone leaves the example.
    r = client.put(url, headers=sa_, json={"name": "Lottery"})
    assert r.json()["group"]["example"] == "Scratch, Powerball"


# ── The migration ────────────────────────────────────────────

_MIGRATION = (
    pathlib.Path(__file__).resolve().parents[3] / "alembic" / "versions"
    / "e4b9c7a1d3f6_department_one_question.py"
)


def _run(engine, step="upgrade"):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    spec = importlib.util.spec_from_file_location("question_migration", _MIGRATION)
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
            ("service", "fuel", "full_sale", None),     # moved by the superadmin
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
