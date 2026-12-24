"""Ready-made Daily book lines (owner, 2026-12-22): the superadmin keeps
one list, basic to advanced; a store ticks what it needs and then
changes or adds anything itself.

* the first list is there, basic first, and gives no store a line;
* the superadmin adds, changes and deletes (audited); a taken name, a
  type with a built-in place and a doubled type are refused; the type
  decides the side; staff need ``sa_starter_lines``; a store login has
  no way in;
* a store takes the ticked lines once, as its own: a line it has is
  skipped, a type's line takes its departments, money paid out sits in
  Out; it needs ``chart_of_accounts.update`` and the register feed;
* changing the list later changes no store.
"""
import pytest

from api.Modules.DayClose.Services import create_department
from api.Modules.StoreBook.Models import StarterLine, StoreBookLine
from api.Modules.StoreBook.Services.accounts import SUBTRACT, targets_for
from api.Modules.StoreBook.Services.lines import add_line
from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin
from tests.Modules.Staff.test_staff import _login, _role, _staff
from tests.Modules.StoreBook.test_register_day import _flag_on, _h

LIST = "/api/v2/superadmin/starter-lines"
MINE = "/api/v2/storebook/starter-lines"

_SEED = [
    dict(level="advanced", name="Owner took out", column="tenders", category="equity"),
    dict(level="basic", name="Lottery cashed", column="sales", type_key="lottery_cash",
         note="Prizes you paid out."),
    dict(level="basic", name="Bank deposit", column="tenders", category="asset"),
]


@pytest.fixture
def sa(client):
    with db_session():
        db.session.query(StarterLine).delete()
        db.session.commit()
    return _h(login_superadmin(client))


@pytest.fixture
def listed(client, sa):
    for row in _SEED:
        resp = client.post(LIST, headers=sa, json=row)
        assert resp.status_code == 201, resp.text
    return {r["name"]: r for r in client.get(LIST, headers=sa).json()["rows"]}


@pytest.fixture
def admin(client, test_store_id):
    with db_session():
        _flag_on(test_store_id)
    return _h(login_admin(client, test_store_id))


def _own(store_id):
    return {
        line.name: (line.column, line.category, line.type_key)
        for line in db.session.query(StoreBookLine).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
        )
    }


# ── The superadmin's list ──────────────────────────────────


def test_the_superadmin_keeps_the_list(client, sa, listed):
    from api.Modules.Audit.Models import SuperadminAuditLog
    rows = client.get(LIST, headers=sa).json()["rows"]
    # Basic first, whatever was added first.
    assert [r["name"] for r in rows] == ["Lottery cashed", "Bank deposit", "Owner took out"]
    # The type says the side and what it is.
    cashed = listed["Lottery cashed"]
    assert (cashed["column"], cashed["category"]) == ("tenders", "liability")

    for bad in (
        dict(level="basic", name="bank DEPOSIT", column="sales"),
        dict(level="basic", name="Beer", type_key="merchandise"),
        dict(level="basic", name="Prizes", type_key="lottery_cash"),
        dict(level="basic", name="Odd", type_key="no_such_type"),
        dict(level="expert", name="Odd"),
        dict(level="basic", name="  "),
    ):
        assert client.post(LIST, headers=sa, json=bad).status_code == 422, bad

    url = f"{LIST}/{cashed['id']}"
    resp = client.put(url, headers=sa, json=dict(
        level="more", name="Scratch prizes", type_key="lottery_cash"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["row"]["level"] == "more"
    assert client.put(f"{LIST}/999999", headers=sa, json=_SEED[0]).status_code == 404
    assert client.delete(url, headers=sa).json() == {"ok": True}
    assert client.delete(url, headers=sa).status_code == 404
    actions = {a for (a,) in db.session.query(SuperadminAuditLog.action)}
    assert {"create_starter_line", "update_starter_line", "delete_starter_line"} <= actions


def test_staff_need_the_box_and_a_store_has_no_way_in(client, sa, listed, admin):
    row = listed["Bank deposit"]
    assert client.get(LIST, headers=admin).status_code == 403
    assert client.post(LIST, headers=admin, json=_SEED[0]).status_code == 403
    view = _role(client, sa, "Starter view", ["sa_starter_lines.read"])
    _staff(client, sa, "starterview", view)
    h = _login(client, "starterview")
    # The box alone brings the types a line can be for.
    answer = client.get(LIST, headers=h)
    assert answer.status_code == 200
    keys = {t["key"] for t in answer.json()["types"]}
    assert "lottery_sell" in keys and not keys & {"merchandise", "fuel"}
    assert client.post(LIST, headers=h, json=dict(level="basic", name="X")).status_code == 403
    assert client.delete(f"{LIST}/{row['id']}", headers=h).status_code == 403


# ── A store takes them ─────────────────────────────────────


def test_a_store_takes_the_ticked_lines_once(client, listed, admin, test_store_id):
    with db_session():
        add_line(db.session, test_store_id, name="Bank Deposit", column="deposit", user_id=None)
        dept = create_department(
            db.session, test_store_id, name="Scratch PO", department_type="lottery_cash",
        )
        db.session.commit()
        dept_id = int(dept.id)
    rows = client.get(MINE, headers=admin).json()["rows"]
    assert {r["name"]: r["have"] for r in rows} == {
        "Lottery cashed": False, "Bank deposit": True, "Owner took out": False,
    }
    ids = [r["id"] for r in rows if r["name"] != "Owner took out"]
    for _ in range(2):
        resp = client.post(MINE, headers=admin, json={"ids": ids})
        assert resp.status_code == 200, resp.text
    with db_session():
        # Its own Bank Deposit is left as it was; one line was added.
        assert _own(test_store_id) == {
            "Bank Deposit": ("deposit", "asset", None),
            "Lottery cashed": ("tenders", "liability", "lottery_cash"),
        }
        from api.Modules.DayClose.Models import Department
        dept = db.session.get(Department, dept_id)
        assert targets_for(db.session, test_store_id, [dept])[dept_id].effect == SUBTRACT
    assert all(
        r["have"] for r in client.get(MINE, headers=admin).json()["rows"]
        if r["id"] in ids
    )
    assert client.post(MINE, headers=admin, json={"ids": [999999]}).status_code == 422
    assert client.post(MINE, headers=admin, json={"ids": []}).status_code == 422


def test_changing_the_list_changes_no_store(client, sa, listed, admin, test_store_id):
    row = listed["Owner took out"]
    client.post(MINE, headers=admin, json={"ids": [row["id"]]})
    client.put(f"{LIST}/{row['id']}", headers=sa, json=dict(
        level="basic", name="Owner draw", column="deposit"))
    client.delete(f"{LIST}/{row['id']}", headers=sa)
    with db_session():
        assert _own(test_store_id) == {"Owner took out": ("tenders", "equity", None)}


def test_a_store_needs_the_register_feed(client, listed, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.get(MINE, headers=h).status_code == 404
    assert client.post(MINE, headers=h, json={"ids": [1]}).status_code == 404


def test_an_employee_without_the_box_is_refused(client, listed, admin, test_store_id):
    from tests.conftest import make_employee_client
    ec, jwt = make_employee_client(test_store_id)
    assert ec.get(MINE, headers=_h(jwt)).status_code == 403
    assert ec.post(MINE, headers=_h(jwt), json={"ids": [1]}).status_code == 403


# ── The first list ─────────────────────────────────────────


def test_the_first_list_is_one_the_rules_accept():
    """Every row the migration writes passes the checks a person's
    would, and no application code is imported by it."""
    import importlib.util
    from pathlib import Path
    from api.Modules.StoreBook.Services.starter_lines import create_starter
    path = Path(__file__).resolve().parents[3] / "alembic" / "versions" / (
        "a9d3f6b1e8c4_starter_lines.py")
    text = path.read_text(encoding="utf-8")
    assert "import api" not in text and "from api" not in text
    spec = importlib.util.spec_from_file_location("starter_lines_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with db_session():
        db.session.query(StarterLine).delete()
        for level, name, column, category, type_key, note in module._ROWS:
            row = create_starter(
                db.session, level=level, name=name, column=column,
                category=category, type_key=type_key, note=note,
            )
            assert (row.column, row.category) == (column, category), name
        db.session.rollback()
