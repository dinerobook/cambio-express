"""Every word of a name on the Daily book and of a department starts
with a capital, wherever it is saved (owner, 2026-12-31). The rule
itself: ``tests/Core/test_names.py``; the cases: the table in
``api/Modules/DayClose/SCENARIOS.md``.
"""
import importlib.util
import random
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from api.Core.Names import capital_words
from api.Modules.DayClose.Services import create_department, update_department
from api.Modules.StoreBook.Models import FIELD_GROUPS, LINE_LABELS
from api.Modules.StoreBook.Services.lines import (
    OWN_SECTION_LABEL, add_line, bring_back, layout_for, own_lines,
    update_line,
)
from api.Modules.StoreBook.Services.payment_types import (
    READY_MADE, payment_places, save_payment_types,
)
from tests._app import db, db_session
from tests._expenses import Page, new_shop
from tests.conftest import login_admin, login_superadmin
from tests._place_department import place_department
from tests.Modules.DayClose.test_default_departments import MISSING, _sold
from tests.Modules.DayClose.test_department_import import (
    DEPTS_URL, IMPORT_URL, _check, _departments, _file, _reviewed,
)
from tests.Modules.StoreBook.test_register_day import (
    DAY, _flag_on, _seed_reports, _store, place_payment_types, register_day,
)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


def _add(client, h, name):
    r = client.post(DEPTS_URL, headers=h, json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["department"]


def _put(client, h, dept, **body):
    r = client.put(f"{DEPTS_URL}/{dept['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()["department"]


# ── Departments ─────────────────────────────────────────────


def test_a_department_is_written_with_capitals(client, admin):
    assert _add(client, admin, "LOTTO PAID IN")["name"] == "Lotto Paid In"
    beer = _add(client, admin, "beer & wine")
    assert beer["name"] == "Beer & Wine"
    assert _put(client, admin, beer, name="ATM fee")["name"] == "ATM Fee"
    # One of the name is there, whatever its capitals.
    r = client.post(DEPTS_URL, headers=admin, json={"name": "lotto PAID in"})
    assert r.status_code == 409


def test_only_the_capitals_changed_stay(client, admin):
    otb = _add(client, admin, "OTB")
    assert otb["name"] == "Otb"
    assert _put(client, admin, otb, name="OTB")["name"] == "OTB"
    # A save that changes something else, as the form sends it.
    again = _put(client, admin, otb, name="OTB", min_age=21)
    assert (again["name"], again["min_age"]) == ("OTB", 21)


def test_the_field_follows_with_its_capitals():
    with db_session():
        sid = _store("cap-field")
        dept = create_department(
            db.session, sid, name="off track", department_type="misc",
        )
        place_department(db.session, sid, dept, "in", user_id=None)

        def field():
            return [line.name for line in own_lines(db.session, sid)]

        assert field() == ["Off Track"]
        update_department(db.session, sid, int(dept.id), name="otb BETS")
        assert field() == ["Otb BETS"]
        # Put right by hand, it is the same on the Daily book.
        update_department(db.session, sid, int(dept.id), name="OTB Bets")
        assert field() == ["OTB Bets"]
        other = create_department(
            db.session, sid, name="Keno", department_type="misc",
        )
        update_department(db.session, sid, int(other.id), name="KENO")
        place_department(db.session, sid, other, "in", user_id=None)
        assert field() == ["OTB Bets", "KENO"]


def test_the_same_file_again_changes_no_capitals(client, admin):
    file = _file([4, "ATM & OTB", "Merchandise", "", 0, "No Restriction", 3])
    rows = _check(client, admin, file).json()["rows"]
    assert rows[0]["name"] == "ATM & Otb"
    client.post(IMPORT_URL, headers=admin, json={"rows": _reviewed(rows)})
    dept = _departments(client, admin)["ATM & Otb"]
    _put(client, admin, dept, name="ATM & OTB")
    (again,) = _check(client, admin, file).json()["rows"]
    assert (again["status"], again["changes"]) == ("same", [])
    assert list(_departments(client, admin)) == ["ATM & OTB"]


def test_the_registers_name_is_shown_with_capitals(client, admin, test_store_id):
    _sold(test_store_id, "11", "HOT FOOD", 4_000)
    (number,) = client.get(MISSING, headers=admin).json()["numbers"]
    assert number["name"] == "Hot Food"
    with db_session():
        sid = _store("cap-day")
        _flag_on(sid)
        place_payment_types(sid)
        _seed_reports(sid)
        names = {u.name for u in register_day(db.session, sid, DAY).unmapped}
        assert {"Taxable Items", "Money Trans Fee"} <= names


# ── The Daily book's fields and ways of paying ──────────────


def test_an_own_field_is_written_with_capitals():
    with db_session():
        sid = _store("cap-own")
        line = add_line(
            db.session, sid, name="ice BAGS sold", column="sales", user_id=None,
        )
        assert line.name == "Ice BAGS Sold"
        update_line(
            db.session, sid, f"line:{line.id}", name="ICE BAGS", user_id=None,
        )
        assert line.name == "Ice Bags"
        # Nothing but its capitals: meant so.
        update_line(
            db.session, sid, f"line:{line.id}", name="ICE Bags", user_id=None,
        )
        assert line.name == "ICE Bags"
        # Deleted, and added again with small letters.
        own = add_line(
            db.session, sid, name="beer tips", column="sales", user_id=None,
        )
        own.hidden = True
        back = bring_back(
            db.session, sid, name="beer tips", column="sales", user_id=None,
        )
        assert back is not None and back.id == own.id
        assert (back.name, back.hidden) == ("Beer Tips", False)


def test_a_payment_type_is_written_with_capitals():
    with db_session():
        sid = _store("cap-pay")
        _flag_on(sid)

        def save(code, place, name):
            save_payment_types(
                db.session, sid, [{"code": code, "place": place, "name": name}],
                user_id=None,
            )
            db.session.commit()

        assert [n for _c, n, _p in READY_MADE] == [
            "Cash", "Credit Card", "Debit Card", "EBT Food", "Pump Credit",
            "Pump Debit",
        ]
        save("9", "own", "gift card")
        assert str(payment_places(db.session, sid)["9"].name) == "Gift Card"
        assert [x.name for x in own_lines(db.session, sid)] == ["Gift Card"]
        save("9", "own", "GIFT Card")
        assert [x.name for x in own_lines(db.session, sid)] == ["GIFT Card"]
        save("3", "card", "house visa")
        assert str(payment_places(db.session, sid)["3"].name) == "House Visa"


def test_the_built_in_fields_are_written_with_capitals():
    with db_session():
        layout = layout_for(db.session, _store("cap-built"))
    sections = [s["label"] for g in FIELD_GROUPS for s in g["sections"]]
    for label in (
        *LINE_LABELS.values(), *sections, *(g["label"] for g in FIELD_GROUPS),
        OWN_SECTION_LABEL, *(s["label"] for g in layout for s in g["sections"]),
    ):
        assert capital_words(label) == label
    assert LINE_LABELS["gas_pos_cards"] == "Gas POS Cards"


def test_a_starting_field_is_written_with_capitals(client):
    from api.Modules.StoreBook.Models import StarterLine
    url = "/api/v2/superadmin/starter-lines"
    with db_session():
        db.session.query(StarterLine).delete()
        db.session.commit()
    sa_ = _h(login_superadmin(client))
    row = dict(level="basic", name="owner took out", column="tenders",
               category="equity")
    assert client.post(url, headers=sa_, json=row).status_code == 201
    (made,) = client.get(url, headers=sa_).json()["rows"]
    assert made["name"] == "Owner Took Out"
    r = client.put(
        f"{url}/{made['id']}", headers=sa_, json={**row, "name": "BANK DEPOSIT"},
    )
    assert r.status_code == 200, r.text
    (made,) = client.get(url, headers=sa_).json()["rows"]
    assert made["name"] == "Bank Deposit"


def test_an_expense_name_is_written_with_capitals(client):
    shop = Page(client, new_shop())
    light = shop.name("light bill")
    assert [r["name"] for r in shop.names()] == ["Light Bill"]
    assert shop.rename(light, "POWER AND LIGHT").status_code == 200
    assert [r["name"] for r in shop.names()] == ["Power And Light"]


# ── The names from before ───────────────────────────────────

PATH = (
    Path(__file__).resolve().parents[3] / "alembic" / "versions"
    / "b8f2d6a4c1e9_names_start_with_capitals.py"
)


def _migration():
    spec = importlib.util.spec_from_file_location(PATH.stem, PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _upgraded(*before):
    """The database after the migration, run twice, and how to read it."""
    engine = sa.create_engine("sqlite://")
    conn = engine.connect()
    for statement in before:
        conn.execute(sa.text(statement))
    for _ in range(2):
        with Operations.context(MigrationContext.configure(conn)):
            _migration().upgrade()
    return lambda query: [tuple(r) for r in conn.execute(sa.text(query))]


DEPARTMENT = (
    "CREATE TABLE retail_department (id INTEGER PRIMARY KEY, store_id INTEGER, "
    "name VARCHAR, department_type VARCHAR, UNIQUE (store_id, name))"
)


def test_the_names_from_before_are_written_with_capitals():
    read = _upgraded(
        DEPARTMENT,
        "INSERT INTO retail_department VALUES (1, 7, 'LOTTO PAID IN', 'lotto_sell'), "
        "(2, 7, 'Beer', 'merchandise'), (3, 7, 'hot food (deleted 3)', 'merchandise'), "
        "(4, 8, 'LOTTO PAID IN', 'lotto_sell'), (5, 7, 'ATM FEE', 'commission')",
        'CREATE TABLE retail_store_book_line (id INTEGER PRIMARY KEY, store_id '
        'INTEGER, name VARCHAR, "column" VARCHAR, code VARCHAR)',
        "INSERT INTO retail_store_book_line VALUES (1, 7, 'LOTTO PAID IN', 'sales', "
        "'LOTTO_PAID_IN'), (2, 7, 'Ice bags', 'sales', 'ICE_BAGS'), "
        "(3, 7, NULL, 'sales', NULL)",
        'CREATE TABLE retail_starter_line (id INTEGER PRIMARY KEY, name VARCHAR, '
        '"column" VARCHAR)',
        "INSERT INTO retail_starter_line VALUES (1, 'Bank deposit', 'tenders')",
        "CREATE TABLE retail_store_payment_type (id INTEGER PRIMARY KEY, store_id "
        "INTEGER, code VARCHAR, name VARCHAR)",
        "INSERT INTO retail_store_payment_type VALUES (1, 7, '9', 'Gift card'), "
        "(2, 7, '10', 'Gift card'), (3, 7, '11', '')",
        # No expense table yet: a database that has not got that far.
    )
    assert read(
        "SELECT id, name, department_type FROM retail_department ORDER BY id") == [
        (1, "Lotto Paid In", "lotto_sell"), (2, "Beer", "merchandise"),
        (3, "Hot Food (deleted 3)", "merchandise"),
        (4, "Lotto Paid In", "lotto_sell"), (5, "ATM Fee", "commission"),
    ]
    # Its code, which formulas name, stays.
    assert read("SELECT name, code FROM retail_store_book_line") == [
        ("Lotto Paid In", "LOTTO_PAID_IN"), ("Ice Bags", "ICE_BAGS"), (None, None),
    ]
    assert read("SELECT name FROM retail_starter_line") == [("Bank Deposit",)]
    assert read("SELECT name FROM retail_store_payment_type") == [
        ("Gift Card",), ("Gift Card",), ("",),
    ]


def test_a_name_that_is_taken_stays_as_it_was():
    read = _upgraded(
        DEPARTMENT,
        "INSERT INTO retail_department VALUES (1, 7, 'BEER', 'merchandise'), "
        "(2, 7, 'Beer', 'merchandise'), (3, 7, 'hot food', 'merchandise'), "
        "(4, 7, 'HOT FOOD', 'merchandise')",
    )
    assert read("SELECT id, name FROM retail_department ORDER BY id") == [
        (1, "BEER"), (2, "Beer"), (3, "Hot Food"), (4, "HOT FOOD"),
    ]


def test_the_migration_writes_names_as_the_app_does():
    """It may import nothing of the app, so its rule is a copy."""
    text = PATH.read_text(encoding="utf-8")
    assert "from api" not in text and "import api" not in text
    its = _migration().capital_words
    rng = random.Random(7)
    parts = ("LOTTO", "lotto", "Paid", "in", "ATM", "atm", "O'BRIEN", "12OZ",
             "DR", "cbd", "TV", "&", "snap", "UPS", "Mo", "MEN'S", "Lotería",
             "loteri\u0301a", "İSTANBUL", "straße", "A/C", "-")
    for _ in range(3_000):
        name = " ".join(rng.choices(parts, k=rng.randint(1, 5)))
        for said in (name, name.upper(), name.lower()):
            assert its(said) == capital_words(said)
