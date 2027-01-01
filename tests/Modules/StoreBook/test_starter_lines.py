"""Ready-made Daily book lines (owner, 2026-12-22): the superadmin keeps
one list, basic to advanced; a store picks what it needs and then
changes or adds anything itself.

* the superadmin adds, changes and deletes (audited); a taken name and
  a column other than In and Out are refused; staff need
  ``sa_starter_lines``; a store login has no way in;
* "Add field" (Chart of accounts, Custom fields) offers a store the
  ones it does not have. With a register it is not offered what its
  departments make;
* a store that types its day by hand has the lines too, with
  ``custom_fields.update``;
* changing the list later changes no store.
"""
import pytest

from api.Modules.StoreBook.Models import StarterLine, StoreBookLine
from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin, login_superadmin
from tests.Modules.Staff.test_staff import _login, _role, _staff
from tests.Modules.StoreBook.test_register_day import _flag_on, _h

LIST = "/api/v2/superadmin/starter-lines"
LINES = "/api/v2/storebook/lines"

_SEED = [
    dict(level="advanced", name="Owner Took Out", column="tenders", category="equity"),
    dict(level="basic", name="Lottery Cashed", column="tenders", category="liability",
         note="Prizes you paid out."),
    dict(level="basic", name="Bank Deposit", column="tenders", category="asset"),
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
    with db_session():
        # As the first list has it: a register sells it by itself.
        db.session.query(StarterLine).filter_by(
            name="Lottery Cashed").one().type_key = "lottery_cash"
        db.session.commit()
    return {r["name"]: r for r in client.get(LIST, headers=sa).json()["rows"]}


@pytest.fixture
def admin(client, test_store_id):
    give_admin_boxes(test_store_id, "custom_fields.update", "custom_fields.delete")
    return _h(login_admin(client, test_store_id))


# ── The superadmin's list ──────────────────────────────────


def test_the_superadmin_keeps_the_list(client, sa, listed):
    from api.Modules.Audit.Models import SuperadminAuditLog
    rows = client.get(LIST, headers=sa).json()["rows"]
    # Basic first, whatever was added first.
    assert [r["name"] for r in rows] == ["Lottery Cashed", "Bank Deposit", "Owner Took Out"]
    cashed = listed["Lottery Cashed"]
    assert (cashed["column"], cashed["category"], cashed["from_register"]) == (
        "tenders", "liability", True)

    for bad in (
        dict(level="basic", name="Bank DEPOSIT", column="sales"),
        dict(level="basic", name="Odd", column="deposit"),
        dict(level="basic", name="Odd", type_key="lottery_cash"),
        dict(level="expert", name="Odd"),
        dict(level="basic", name="  "),
    ):
        assert client.post(LIST, headers=sa, json=bad).status_code == 422, bad

    url = f"{LIST}/{cashed['id']}"
    resp = client.put(url, headers=sa, json=dict(
        level="more", name="Scratch Prizes", column="tenders"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["row"]["level"] == "more"
    assert resp.json()["row"]["from_register"] is True      # still
    assert client.put(f"{LIST}/999999", headers=sa, json=_SEED[0]).status_code == 404
    assert client.delete(url, headers=sa).json() == {"ok": True}
    assert client.delete(url, headers=sa).status_code == 404
    actions = {a for (a,) in db.session.query(SuperadminAuditLog.action)}
    assert {"create_starter_line", "update_starter_line", "delete_starter_line"} <= actions


def test_staff_need_the_box_and_a_store_has_no_way_in(client, sa, listed, admin):
    row = listed["Bank Deposit"]
    assert client.get(LIST, headers=admin).status_code == 403
    assert client.post(LIST, headers=admin, json=_SEED[0]).status_code == 403
    view = _role(client, sa, "Starter view", ["sa_starter_lines.read"])
    _staff(client, sa, "starterview", view)
    h = _login(client, "starterview")
    assert client.get(LIST, headers=h).status_code == 200
    assert client.post(LIST, headers=h, json=dict(level="basic", name="X")).status_code == 403
    assert client.delete(f"{LIST}/{row['id']}", headers=h).status_code == 403


# ── A store's "Add field" ──────────────────────────────────


def _ready(client, headers):
    answer = client.get(LINES, headers=headers)
    assert answer.status_code == 200, answer.text
    return [row["name"] for row in answer.json()["ready"]]


def test_a_store_is_offered_what_it_does_not_have(client, listed, admin):
    everything = ["Lottery Cashed", "Bank Deposit", "Owner Took Out"]
    assert _ready(client, admin) == everything
    body = client.post(LINES, headers=admin, json={
        "name": "Bank  DEPOSIT", "column": "tenders", "category": "asset",
    })
    assert body.status_code == 200, body.text
    assert [r["name"] for r in body.json()["ready"]] == ["Lottery Cashed", "Owner Took Out"]
    mine = next(r for r in body.json()["lines"] if r["custom"])
    assert (mine["name"], mine["category"], mine["departments"]) == ("Bank DEPOSIT", "asset", [])
    assert mine["register_fills"] is False
    # Deleted again, it is offered again.
    client.delete(f"{LINES}/{mine['key']}", headers=admin)
    assert _ready(client, admin) == everything


def test_with_a_register_its_departments_lines_are_not_offered(
    client, listed, admin, test_store_id,
):
    with db_session():
        _flag_on(test_store_id)
    assert _ready(client, admin) == ["Bank Deposit", "Owner Took Out"]
    fills = {
        r["key"] for r in client.get(LINES, headers=admin).json()["lines"]
        if r["register_fills"]
    }
    assert "taxable_sales" in fills and "opening_balance" not in fills


def test_changing_the_list_changes_no_store(client, sa, listed, admin, test_store_id):
    row = listed["Owner Took Out"]
    client.post(LINES, headers=admin, json={"name": "Owner Took Out", "column": "tenders"})
    client.put(f"{LIST}/{row['id']}", headers=sa, json=dict(
        level="basic", name="Owner Draw", column="sales"))
    client.delete(f"{LIST}/{row['id']}", headers=sa)
    with db_session():
        line = db.session.query(StoreBookLine).filter_by(
            store_id=test_store_id, builtin_key=None).one()
        assert (line.name, line.column) == ("Owner Took Out", "tenders")


def test_an_employee_without_the_box_is_refused(client, listed, admin, test_store_id):
    from tests.conftest import make_employee_client
    ec, jwt = make_employee_client(test_store_id)
    assert ec.get(LINES, headers=_h(jwt)).status_code == 403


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
        for level, name, column, category, _, note in module._ROWS:
            row = create_starter(
                db.session, level=level, name=name, column=column,
                category=category, note=note,
            )
            assert (row.column, row.category) == (column, category), name
        db.session.rollback()
