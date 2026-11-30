"""A store's own daily book lines (owner, 2026-11-28: each store has its
own fields, departments are put on them with a plus or a minus).

A store adds a line (name + column), hides a line it does not use,
renames or deletes its own. Its lines are boxes on the day like any
other: they count in their column, the register fills them through
the chart of accounts, a typed number is never replaced. Figures are
invented, in the shapes of the register feed's own tests.
"""
import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.PosImport.Models import PosMerchandiseCodeMovement
from api.Modules.StoreBook.Models import (
    FIELD_GROUPS, StoreBookLine, StoreDailyEntry, StoreDailyLineValue,
    line_key,
)
from api.Modules.StoreBook.Services import (
    StoreBookError, column_totals, get_or_create_entry, month_summary,
    originals_for, restore_original, update_entry,
)
from api.Modules.StoreBook.Services.accounts import (
    ADD, SUBTRACT, overview, save_changes, store_targets,
)
from api.Modules.StoreBook.Services.lines import (
    LineNotFound, OWN_SECTION_KEY, add_line, delete_line, layout_for,
    lines_overview, update_line,
)
from api.Modules.StoreBook.Services.register_day import (
    PROBLEM_TAX_SPLIT, pull_register_day, register_day,
)
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import (
    DAY, DAY_ISO, EXPECTED, _flag_on, _h, _ready_store, _seed_reports,
    _setup_departments, _store,
)


def _line(store_id, name, column="sales"):
    line = add_line(db.session, store_id, name=name, column=column, user_id=None)
    db.session.commit()
    return line_key(int(line.id))


def _dept_id(store_id, name):
    return int(
        db.session.query(Department.id)
        .filter_by(store_id=store_id, name=name).scalar()
    )


def _put(store_id, name, line, effect=ADD):
    save_changes(db.session, store_id, [
        {"department_id": _dept_id(store_id, name), "line": line, "effect": effect},
    ], user_id=None)
    db.session.commit()


def _keys(layout, column):
    col = next(c for c in layout if c["column"] == column)
    return [f["key"] for s in col["sections"] for f in s["fields"]]


# ── Adding, naming, hiding ──────────────────────────────────


def test_a_store_that_adds_nothing_keeps_the_sheet_it_had():
    with db_session():
        sid = _store("sl-none")
        assert layout_for(db.session, sid) == FIELD_GROUPS
        assert all(not row["custom"] and not row["hidden"]
                   for row in lines_overview(db.session, sid))


def test_an_added_line_sits_at_the_end_of_its_column():
    with db_session():
        sid = _store("sl-add")
        club = _line(sid, "Club Citgo", "sales")
        ebt = _line(sid, "EBT", "tenders")
        layout = layout_for(db.session, sid)
        assert _keys(layout, "sales")[-1] == club
        assert _keys(layout, "tenders")[-1] == ebt
        sales = next(c for c in layout if c["column"] == "sales")
        last = sales["sections"][-1]
        assert last["key"] == OWN_SECTION_KEY
        assert last["fields"] == [{"key": club, "label": "Club Citgo"}]


def test_a_name_is_trimmed_unique_and_required():
    with db_session():
        sid = _store("sl-names")
        _line(sid, "  Club   Citgo ")
        assert lines_overview(db.session, sid)[-1]["name"] != ""
        names = [r["name"] for r in lines_overview(db.session, sid) if r["custom"]]
        assert names == ["Club Citgo"]
        for bad in ("club citgo", "", "   ", "x" * 41):
            with pytest.raises(StoreBookError):
                add_line(db.session, sid, name=bad, column="sales", user_id=None)
            db.session.rollback()
        with pytest.raises(StoreBookError):
            add_line(db.session, sid, name="Other", column="nope", user_id=None)


def test_one_stores_lines_are_its_own():
    with db_session():
        a = _store("sl-a")
        b = _store("sl-b")
        key = _line(a, "Club Citgo")
        assert key not in _keys(layout_for(db.session, b), "sales")
        entry = get_or_create_entry(db.session, b, DAY)
        with pytest.raises(StoreBookError):
            update_entry(db.session, entry, {key: 1_000})
        db.session.rollback()
        with pytest.raises(LineNotFound):
            update_line(db.session, b, key, hidden=True, user_id=None)
        with pytest.raises(LineNotFound):
            delete_line(db.session, b, key)


def test_a_hidden_line_leaves_the_page_but_never_hides_money():
    with db_session():
        sid = _store("sl-hide")
        update_line(db.session, sid, "atm_loads", hidden=True, user_id=None)
        own = _line(sid, "Givable", "tenders")
        update_line(db.session, sid, own, hidden=True, user_id=None)
        db.session.commit()

        empty = get_or_create_entry(db.session, sid, DAY)
        keys = _keys(layout_for(db.session, sid, empty), "tenders")
        assert "atm_loads" not in keys and own not in keys

        # A day that holds money on them still shows them, and counts it.
        update_entry(db.session, empty, {"atm_loads": 2_500, own: 700})
        db.session.commit()
        keys = _keys(layout_for(db.session, sid, empty), "tenders")
        assert "atm_loads" in keys and own in keys
        assert column_totals(empty)["tenders"] == 3_200

        # The setup page names every line, hidden ones too.
        assert own in _keys(layout_for(db.session, sid, include_hidden=True), "tenders")


def test_showing_a_line_again_leaves_no_row():
    with db_session():
        sid = _store("sl-show")
        update_line(db.session, sid, "atm_loads", hidden=True, user_id=None)
        assert db.session.query(StoreBookLine).filter_by(store_id=sid).count() == 1
        update_line(db.session, sid, "atm_loads", hidden=False, user_id=None)
        assert db.session.query(StoreBookLine).filter_by(store_id=sid).count() == 0
        assert update_line(db.session, sid, "atm_loads", hidden=False, user_id=None) == ""


def test_rename_own_line_but_never_a_built_in_one():
    with db_session():
        sid = _store("sl-rename")
        key = _line(sid, "Club Citgo")
        _line(sid, "Fee")
        assert update_line(
            db.session, sid, key, name="Club Citgo rewards", user_id=None,
        ) == "Club Citgo rewards: renamed 'Club Citgo' to 'Club Citgo rewards'"
        with pytest.raises(StoreBookError):
            update_line(db.session, sid, key, name="fee", user_id=None)
        with pytest.raises(StoreBookError):
            update_line(db.session, sid, "cards", name="Credit card", user_id=None)


# ── Money on the store's own line ───────────────────────────


def test_a_typed_number_on_an_own_line_counts_in_its_column():
    with db_session():
        sid = _store("sl-money")
        fee = _line(sid, "service fee", "sales")
        ebt = _line(sid, "EBT", "tenders")
        deposit = _line(sid, "Safe drop", "deposit")
        entry = get_or_create_entry(db.session, sid, DAY)
        update_entry(db.session, entry, {
            "lottery_sales": 10_000, fee: 2_500, ebt: 4_000, deposit: 900,
        })
        db.session.commit()
        assert column_totals(entry) == {
            "sales": 12_500, "tenders": 4_000, "deposit": 900,
        }
        row = month_summary(db.session, sid, DAY.year, DAY.month)[0]
        assert (row["sales_cents"], row["over_short_cents"]) == (12_500, -8_500)
        # Zero again: the row stays, the money goes.
        update_entry(db.session, entry, {fee: 0})
        assert column_totals(entry)["sales"] == 10_000


# ── The chart of accounts puts departments on them ─────────


def test_departments_can_go_to_the_stores_sales_and_tenders_lines():
    with db_session():
        sid = _store("sl-targets")
        sales = _line(sid, "Club Citgo", "sales")
        tenders = _line(sid, "EBT", "tenders")
        deposit = _line(sid, "Safe drop", "deposit")
        targets = store_targets(db.session, sid)
        assert sales in targets and tenders in targets
        assert deposit not in targets


def test_two_departments_on_an_own_line_add_up():
    """Money Order (400.00) and Lottery Paid In (300.00) both on the
    store's own line with a plus: 700.00, and their old lines are not
    the register's any more."""
    with db_session():
        sid = _store("sl-sum")
        _setup_departments(sid)
        _seed_reports(sid)
        key = _line(sid, "Services and lottery")
        _put(sid, "Money Order", key)
        _put(sid, "Lottery Paid In", key)
        values = register_day(db.session, sid, DAY).values
        assert values[key] == 70_000
        assert "money_order" not in values and "lottery_sales" not in values
        # The money moved, none was added or lost.
        assert values[key] + values["money_order_fee"] == (
            EXPECTED["money_order"] + EXPECTED["lottery_sales"]
            + EXPECTED["money_order_fee"]
        )


def test_subtract_on_an_own_line_turns_a_paid_out_into_a_positive():
    with db_session():
        sid = _store("sl-paid-out")
        _setup_departments(sid)
        _seed_reports(sid)
        key = _line(sid, "Scratch-Off Payouts", "tenders")
        _put(sid, "Lottery Paid Out", key, SUBTRACT)
        values = register_day(db.session, sid, DAY).values
        assert values[key] == 12_000          # the register sent -120.00
        assert values["lotto_paid_out"] == 500  # Lotto Paid Out stays there
        _put(sid, "Lottery Paid Out", key, ADD)
        assert register_day(db.session, sid, DAY).values[key] == -12_000


def test_a_taxed_merchandise_department_comes_out_of_taxable():
    """Taxable Items (497.00 after a 3.00 refund, set up as taxable) on
    the store's own line: Taxable loses it, the own line gets it, Non
    tax keeps its figure and nothing is added or lost."""
    with db_session():
        sid = _store("sl-taxed")
        _setup_departments(sid)
        _seed_reports(sid)
        db.session.query(PosMerchandiseCodeMovement).filter_by(
            store_id=sid, merchandise_code="1",
        ).update({"refund_amount_cents": -300})
        db.session.commit()
        key = _line(sid, "Beer and wine")
        _put(sid, "Taxable Items", key)
        figures = register_day(db.session, sid, DAY)
        assert figures.ready, figures.problem
        assert figures.values[key] == 49_700
        assert figures.values["taxable_sales"] == 0
        assert figures.values["non_taxable_sales"] == EXPECTED["non_taxable_sales"]


def test_a_department_set_up_as_taxable_that_was_not_taxed_is_refused():
    """Non-Taxable set up as taxable by mistake, then put on a line: the
    taxed total cannot give up what it never held, so the day waits."""
    with db_session():
        sid = _store("sl-wrong-tax")
        _setup_departments(sid)
        _seed_reports(sid)
        dept = db.session.get(Department, _dept_id(sid, "Non-Taxable"))
        dept.is_taxable = True
        db.session.query(PosMerchandiseCodeMovement).filter_by(
            store_id=sid, merchandise_code="1",
        ).update({"sales_amount_cents": 49_700})
        db.session.commit()
        key = _line(sid, "Odd")
        _put(sid, "Non-Taxable", key)
        _put(sid, "Taxable Items", key)
        figures = register_day(db.session, sid, DAY)
        assert figures.problem == PROBLEM_TAX_SPLIT


def test_the_register_fills_an_own_line_and_never_over_a_typed_number():
    with db_session():
        sid = _store("sl-pull")
        _setup_departments(sid)
        _seed_reports(sid)
        key = _line(sid, "Lotto all")
        _put(sid, "Lotto Paid In", key)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert originals_for(entry)[key] == 8_000
        assert column_totals(entry)["sales"] >= 8_000
        values = {v.line_id: v.amount_cents for v in entry.line_values}
        assert list(values.values()) == [8_000]

        update_entry(db.session, entry, {key: 9_999})
        pull_register_day(db.session, entry)
        db.session.commit()
        assert [v.amount_cents for v in entry.line_values] == [9_999]
        restore_original(db.session, entry, key)
        assert [v.amount_cents for v in entry.line_values] == [8_000]


def test_moving_a_department_off_an_own_line_empties_it():
    with db_session():
        sid = _store("sl-move-off")
        _setup_departments(sid)
        _seed_reports(sid)
        key = _line(sid, "Lotto all")
        _put(sid, "Lotto Paid In", key)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        _put(sid, "Lotto Paid In", None)  # back to its type: Lotto sales
        pull_register_day(db.session, entry)
        db.session.commit()
        assert entry.lotto_sales_cents == 8_000
        assert [v.amount_cents for v in entry.line_values] == [0]
        assert key not in originals_for(entry)


# ── Deleting ────────────────────────────────────────────────


def test_an_unused_own_line_can_be_deleted_a_used_one_is_hidden_instead():
    with db_session():
        sid = _store("sl-delete")
        _setup_departments(sid)
        typo = _line(sid, "Clb Citgo")
        entry = get_or_create_entry(db.session, sid, DAY)
        update_entry(db.session, entry, {typo: 0})   # only ever 0.00
        db.session.commit()
        assert delete_line(db.session, sid, typo) == "Clb Citgo"
        db.session.commit()
        assert db.session.query(StoreDailyLineValue).count() == 0

        money = _line(sid, "With money")
        update_entry(db.session, entry, {money: 100})
        mapped = _line(sid, "With a department")
        _put(sid, "Lotto Paid In", mapped)
        for key in (money, mapped):
            with pytest.raises(StoreBookError):
                delete_line(db.session, sid, key)
        with pytest.raises(LineNotFound):
            delete_line(db.session, sid, "cards")
        rows = {r["key"]: r["in_use"] for r in lines_overview(db.session, sid)}
        assert rows[money] and rows[mapped] and rows["cards"]


# ── Routes ──────────────────────────────────────────────────


URL = "/api/v2/storebook/lines"


def test_the_line_routes_need_the_register_feed(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.post(URL, headers=h, json={"name": "X", "column": "sales"}).status_code == 404
    assert client.patch(f"{URL}/cards", headers=h, json={"hidden": True}).status_code == 404
    assert client.delete(f"{URL}/line:1", headers=h).status_code == 404


def test_a_store_adds_hides_renames_and_deletes_lines(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
    h = _h(login_admin(client, test_store_id))

    r = client.post(URL, headers=h, json={"name": " Club Citgo ", "column": "sales"})
    assert r.status_code == 200, r.text
    body = r.json()
    mine = [row for row in body["lines"] if row["custom"]]
    assert [(x["name"], x["column"], x["in_use"]) for x in mine] == [
        ("Club Citgo", "sales", False),
    ]
    key = mine[0]["key"]
    assert key in body["targets"]
    sales = next(c for c in body["layout"] if c["column"] == "sales")
    assert sales["sections"][-1]["fields"] == [{
        "key": key, "label": "Club Citgo", "count_field": None,
        "gallons_field": None,
    }]

    # The day page shows it, the box takes money, the totals count it.
    day = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=h).json()
    assert day["values"][key] == 0
    r = client.patch(f"/api/v2/storebook/{DAY_ISO}", headers=h,
                     json={"values": {key: 1_500}})
    assert r.status_code == 200, r.text
    assert r.json()["values"][key] == 1_500
    assert r.json()["totals"]["sales_cents"] == 1_500

    r = client.patch(f"{URL}/{key}", headers=h, json={"name": "Club Citgo points"})
    assert r.status_code == 200
    assert next(x for x in r.json()["lines"] if x["key"] == key)["name"] == "Club Citgo points"
    r = client.patch(f"{URL}/atm_loads", headers=h, json={"hidden": True})
    assert next(x for x in r.json()["lines"] if x["key"] == "atm_loads")["hidden"]
    day = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=h).json()
    tenders = next(c for c in day["layout"] if c["column"] == "tenders")
    assert "atm_loads" not in [f["key"] for s in tenders["sections"] for f in s["fields"]]

    # In use (1,500 on a day): refused, hidden instead.
    assert client.delete(f"{URL}/{key}", headers=h).status_code == 409
    client.patch(f"/api/v2/storebook/{DAY_ISO}", headers=h, json={"values": {key: 0}})
    r = client.delete(f"{URL}/{key}", headers=h)
    assert r.status_code == 200
    assert not any(x["custom"] for x in r.json()["lines"])

    with db_session():
        summaries = [
            row.summary for row in db.session.query(OperatorAuditLog)
            .filter_by(store_id=test_store_id, target_type="store_book_line")
            .order_by(OperatorAuditLog.id)
        ]
    assert summaries == [
        "added the daily book line 'Club Citgo' (sales)",
        "daily book line Club Citgo points: renamed 'Club Citgo' to 'Club Citgo points'",
        "daily book line atm_loads: hidden",
        "deleted the daily book line 'Club Citgo points'",
    ]


@pytest.mark.parametrize("method,path,body", [
    ("post", URL, {"name": "", "column": "sales"}),
    ("post", URL, {"name": "x" * 41, "column": "sales"}),
    ("post", URL, {"name": "X", "column": "cash"}),
    ("post", URL, {"name": "X", "column": "sales", "extra": 1}),
    ("patch", f"{URL}/Cards", {"hidden": True}),
    ("patch", f"{URL}/line:x", {"hidden": True}),
    ("patch", f"{URL}/cards", {"name": "Renamed"}),
])
def test_a_bad_line_request_is_refused(client, test_store_id, method, path, body):
    with db_session():
        _flag_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    r = getattr(client, method)(path, headers=h, json=body)
    assert r.status_code == 422


def test_an_unknown_line_is_not_found(client, test_store_id):
    with db_session():
        _flag_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    assert client.patch(f"{URL}/line:987654", headers=h, json={"hidden": True}).status_code == 404
    assert client.delete(f"{URL}/line:987654", headers=h).status_code == 404


def test_the_line_routes_need_edit_rights(client, test_store_id):
    from api.Core.Permissions import clear_user_permissions, set_user_permissions
    from api.Modules.Tenancy.Models import User
    with db_session():
        _flag_on(test_store_id)
        u = User(store_id=test_store_id, username="sl-viewer@x.com",
                 email="sl-viewer@x.com", role="employee",
                 full_name="Viewer", is_active=True)
        u.set_password("viewerpw1!")
        db.session.add(u)
        db.session.commit()
        uid = u.id
        set_user_permissions(test_store_id, uid, {"day_close": {"read": True}})
    try:
        tok = client.post("/api/v2/auth/login", json={
            "username": "sl-viewer@x.com", "password": "viewerpw1!",
            "store_id": test_store_id,
        }).get_json()["access_token"]
        h = _h(tok)
        assert client.post(URL, headers=h, json={"name": "X", "column": "sales"}).status_code == 403
        assert client.patch(f"{URL}/cards", headers=h, json={"hidden": True}).status_code == 403
        assert client.delete(f"{URL}/line:1", headers=h).status_code == 403
    finally:
        clear_user_permissions(test_store_id, uid)


def test_the_chart_of_accounts_lists_the_stores_lines(client, test_store_id):
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
        key = _line(test_store_id, "EBT", "tenders")
        page = overview(db.session, test_store_id)
        assert key in page["targets"]
    body = client.get(
        "/api/v2/storebook/accounts",
        headers=_h(login_admin(client, test_store_id)),
    ).json()
    row = next(x for x in body["lines"] if x["key"] == key)
    assert row == {
        "key": key, "name": "EBT", "section": "store_lines",
        "column": "tenders", "custom": True, "hidden": False, "in_use": False,
    }
    assert sum(1 for x in body["lines"] if not x["custom"]) == sum(
        len(s["fields"]) for c in FIELD_GROUPS for s in c["sections"]
    )


def test_a_store_purged_takes_its_lines_with_it():
    from api.Modules.Billing.Services.retention import STORE_OWNED_MODELS
    names = list(STORE_OWNED_MODELS)
    assert "StoreBookLine" in names and "StoreDailyLineValue" in names
    assert names.index("StoreDailyLineValue") < names.index("StoreDailyEntry")
    assert names.index("StoreDailyLineValue") < names.index("StoreBookLine")
    assert StoreDailyEntry.__tablename__ == "retail_store_daily_entry"
