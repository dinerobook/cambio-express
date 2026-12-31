"""A store's own daily book lines (owner, 2026-11-28: each store has its
own fields, departments are put on them with a plus or a minus).

A store adds a line (name + column), renames or deletes its own, and
switches off a built-in one it does not use. Its lines are boxes on the day like any
other: they count in their column, the register fills them through
the chart of accounts, a typed number is never replaced. Figures are
invented, in the shapes of the register feed's own tests.
"""
from datetime import timedelta

import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.DayClose.Services import delete_department
from api.Modules.PosImport.Models import PosMerchandiseCodeMovement
from api.Modules.StoreBook.Models import (
    DEFAULT_OFF_FIELDS, FIELD_GROUPS, StoreBookLine, StoreDailyEntry,
    StoreDailyLineValue, line_key,
)
from api.Modules.StoreBook.Services import (
    StoreBookError, column_totals, get_cents, get_or_create_entry,
    month_summary, originals_for, restore_original, update_entry,
)
from api.Modules.StoreBook.Services.accounts import (
    ADD, SUBTRACT, overview, save_changes, store_targets,
)
from api.Modules.StoreBook.Services.lines import (
    LineNotFound, OWN_SECTION_KEY, add_line, delete_line, layout_for,
    lines_overview, off_lines, update_line,
)
from api.Modules.StoreBook.Services.register_day import (
    PROBLEM_TAX_SPLIT, pull_register_day, register_day,
)
from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import (
    BUILTIN_EXPECTED, DAY, DAY_ISO, _flag_on, _h, _ready_store,
    _seed_reports, _setup_departments, _store,
)
from tests.Modules.StoreBook.test_register_day import _line as _type_line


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


def test_a_store_that_adds_nothing_has_the_registers_lines():
    """The register's extra day close lines start off, and Deposit &
    balance (no built-in line) is not shown at all."""
    with db_session():
        sid = _store("sl-none")
        layout = layout_for(db.session, sid)
        assert [c["column"] for c in layout] == ["sales", "tenders"]
        shown = _keys(layout, "sales") + _keys(layout, "tenders")
        assert shown == [
            "opening_balance", "taxable_sales", "non_taxable_sales",
            "sales_tax", "fuel_amount", "closing_cash", "cards",
            "gas_pos_cards", "paid_out_purchases",
        ]
        assert off_lines(db.session, sid) == set(DEFAULT_OFF_FIELDS)
        rows = lines_overview(db.session, sid)
        assert not any(row["custom"] for row in rows)
        assert {row["key"] for row in rows if row["hidden"]} == DEFAULT_OFF_FIELDS
        # The setup page names every line, the ones that are off too.
        everything = layout_for(db.session, sid, include_hidden=True)
        assert [c["column"] for c in everything] == ["sales", "tenders"]
        assert len(_keys(everything, "sales") + _keys(everything, "tenders")) == 18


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
        assert last["fields"] == [{
        "key": club, "label": "Club Citgo", "in_total": True, "worked": False,
    }]


def test_a_deposit_line_of_the_stores_own_brings_the_column_back():
    with db_session():
        sid = _store("sl-deposit")
        bank = _line(sid, "Bank deposit", "deposit")
        layout = layout_for(db.session, sid)
        assert [c["column"] for c in layout] == ["sales", "tenders", "deposit"]
        assert _keys(layout, "deposit") == [bank]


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
            update_line(db.session, b, key, name="Ours", user_id=None)
        with pytest.raises(LineNotFound):
            delete_line(db.session, b, key)


def test_a_line_off_or_deleted_leaves_the_page_but_never_hides_money():
    with db_session():
        sid = _store("sl-hide")
        update_line(db.session, sid, "gas_pos_cards", hidden=True, user_id=None)
        own = _line(sid, "Givable", "tenders")
        before = get_or_create_entry(db.session, sid, DAY - timedelta(days=1))
        update_entry(db.session, before, {own: 100})
        assert delete_line(db.session, sid, own) == (
            "deleted the daily book line 'Givable'")
        db.session.commit()

        empty = get_or_create_entry(db.session, sid, DAY)
        keys = _keys(layout_for(db.session, sid, empty), "tenders")
        assert "gas_pos_cards" not in keys and own not in keys

        # A day that holds money on them still shows them, and counts it:
        # one typed on a page open since before is no less money.
        update_entry(db.session, empty, {"gas_pos_cards": 2_500, own: 700})
        db.session.commit()
        keys = _keys(layout_for(db.session, sid, empty), "tenders")
        assert "gas_pos_cards" in keys and own in keys
        assert column_totals(empty)["tenders"] == 3_200

        # The setup page names every line, those too.
        assert own in _keys(layout_for(db.session, sid, include_hidden=True), "tenders")


def test_showing_a_line_again_leaves_no_row():
    with db_session():
        sid = _store("sl-show")
        update_line(db.session, sid, "gas_pos_cards", hidden=True, user_id=None)
        assert db.session.query(StoreBookLine).filter_by(store_id=sid).count() == 1
        update_line(db.session, sid, "gas_pos_cards", hidden=False, user_id=None)
        assert db.session.query(StoreBookLine).filter_by(store_id=sid).count() == 0
        assert update_line(db.session, sid, "gas_pos_cards", hidden=False, user_id=None) == ""


def test_a_line_that_starts_off_is_switched_on_and_back():
    """Off is the default for the register's extra lines: switching
    one on stores a row, switching it off again leaves none."""
    with db_session():
        sid = _store("sl-default-off")
        assert "safe_drop" in off_lines(db.session, sid)
        assert update_line(
            db.session, sid, "safe_drop", hidden=False, user_id=None,
        ) == "safe_drop: on"
        assert "safe_drop" not in off_lines(db.session, sid)
        row = db.session.query(StoreBookLine).filter_by(store_id=sid).one()
        assert (row.builtin_key, row.hidden) == ("safe_drop", False)
        assert "safe_drop" in _keys(layout_for(db.session, sid), "tenders")
        assert update_line(
            db.session, sid, "safe_drop", hidden=True, user_id=None,
        ) == "safe_drop: off"
        assert db.session.query(StoreBookLine).filter_by(store_id=sid).count() == 0
        assert update_line(db.session, sid, "safe_drop", hidden=True, user_id=None) == ""


def test_opening_balance_and_closing_cash_are_always_on():
    with db_session():
        sid = _store("sl-always")
        for key in ("opening_balance", "closing_cash"):
            with pytest.raises(StoreBookError):
                update_line(db.session, sid, key, hidden=True, user_id=None)
            # Switching on what is on already is no change.
            assert update_line(db.session, sid, key, hidden=False, user_id=None) == ""
        assert db.session.query(StoreBookLine).filter_by(store_id=sid).count() == 0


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
            "taxable_sales": 10_000, fee: 2_500, ebt: 4_000, deposit: 900,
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
        assert _type_line(sid, "money_order") not in values
        assert _type_line(sid, "lottery_sell") not in values
        # The money moved, none was added or lost.
        assert values[key] + values[_type_line(sid, "money_order_fee")] == (
            40_000 + 30_000 + 300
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
        # Lotto Paid Out stays on its type's line.
        assert values[_type_line(sid, "lotto_cash")] == 500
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
        assert figures.values["non_taxable_sales"] == BUILTIN_EXPECTED["non_taxable_sales"]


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
        assert get_cents(entry, key) == 8_000

        update_entry(db.session, entry, {key: 9_999})
        pull_register_day(db.session, entry)
        db.session.commit()
        assert get_cents(entry, key) == 9_999
        restore_original(db.session, entry, key)
        assert get_cents(entry, key) == 8_000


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
        assert get_cents(entry, _type_line(sid, "lotto_sell")) == 8_000
        assert get_cents(entry, key) == 0
        assert key not in originals_for(entry)


# ── Deleting ────────────────────────────────────────────────


def test_an_unused_own_line_goes_whole_one_with_money_stays_for_its_days():
    with db_session():
        sid = _store("sl-delete")
        _flag_on(sid)
        _setup_departments(sid)
        typo = _line(sid, "Clb Citgo")
        entry = get_or_create_entry(db.session, sid, DAY)
        update_entry(db.session, entry, {typo: 0})   # only ever 0.00
        db.session.commit()
        assert delete_line(db.session, sid, typo) == (
            "deleted the daily book line 'Clb Citgo'")
        db.session.commit()
        assert db.session.query(StoreDailyLineValue).count() == 0

        money = _line(sid, "With money")
        update_entry(db.session, entry, {money: 100})
        mapped = _line(sid, "With a department")
        _put(sid, "Lotto Paid In", mapped)
        with pytest.raises(StoreBookError, match="Lotto Paid In"):
            delete_line(db.session, sid, mapped)
        with pytest.raises(LineNotFound):
            delete_line(db.session, sid, "cards")
        assert delete_line(db.session, sid, money) == (
            "deleted the daily book line 'With money'")
        with pytest.raises(LineNotFound):
            delete_line(db.session, sid, money)
        rows = {r["key"]: r for r in lines_overview(db.session, sid)}
        # What the delete asks about: whether a day has a figure on it.
        assert rows[money]["in_use"] and rows["cards"]["in_use"]
        assert not rows[mapped]["in_use"]
        assert rows[money]["hidden"] and not rows[mapped]["hidden"]
        assert get_cents(entry, money) == 100


def test_a_type_line_with_departments_of_its_type_is_not_deleted():
    """Lotto Paid In lands on the Lotto sales line by its type: the
    line cannot be deleted while a department of the type is there."""
    with db_session():
        sid = _store("sl-type-in-use")
        _flag_on(sid)
        _setup_departments(sid)
        lotto = _type_line(sid, "lotto_sell")
        with pytest.raises(StoreBookError, match="Lotto Paid In"):
            delete_line(db.session, sid, lotto)
        db.session.rollback()
        rows = {r["key"]: r for r in lines_overview(db.session, sid)}
        assert rows[lotto]["type_key"] == "lotto_sell"
        # Its department deleted, nothing holds it any more.
        db.session.get(StoreBookLine, int(lotto.partition(":")[2])).updated_by = 1
        delete_department(db.session, sid, _dept_id(sid, "Lotto Paid In"))
        db.session.commit()
        assert delete_line(db.session, sid, lotto) == (
            "deleted the daily book line 'Lotto Sales'")


# ── Routes ──────────────────────────────────────────────────


URL = "/api/v2/storebook/lines"
EDIT, DELETE = "custom_fields.update", "custom_fields.delete"


def test_a_store_that_types_by_hand_has_its_own_lines_too(client, test_store_id):
    """No register feed: the lines are what such a store needs most
    (audit, 2026-12-24); the Chart of accounts stays a 404."""
    give_admin_boxes(test_store_id, EDIT, DELETE)
    h = _h(login_admin(client, test_store_id))
    r = client.post(URL, headers=h, json={"name": "Bank deposit", "column": "tenders"})
    assert r.status_code == 200, r.text
    key = next(x["key"] for x in r.json()["lines"] if x["custom"])
    assert client.patch(f"{URL}/cards", headers=h, json={"hidden": True}).status_code == 200
    day = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=h).json()
    out = next(c for c in day["layout"] if c["column"] == "tenders")
    keys = [f["key"] for s in out["sections"] for f in s["fields"]]
    assert key in keys and "cards" not in keys
    assert client.delete(f"{URL}/{key}", headers=h).status_code == 200
    assert client.get("/api/v2/storebook/accounts", headers=h).status_code == 404


def test_a_store_adds_renames_and_deletes_lines_and_switches_one_off(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
    give_admin_boxes(test_store_id, EDIT)
    h = _h(login_admin(client, test_store_id))

    r = client.post(URL, headers=h, json={"name": " Club Citgo ", "column": "sales"})
    assert r.status_code == 200, r.text
    body = r.json()
    # The store's departments made a line per type; this one is typed.
    mine = [row for row in body["lines"] if row["custom"] and not row["type_key"]]
    assert [(x["name"], x["column"], x["in_use"]) for x in mine] == [
        ("Club Citgo", "sales", False),
    ]
    key = mine[0]["key"]
    chart = client.get("/api/v2/storebook/accounts", headers=h).json()
    assert key in chart["targets"]
    sales = next(c for c in chart["layout"] if c["column"] == "sales")
    assert sales["sections"][-1]["fields"][-1] == {
        "key": key, "label": "Club Citgo",
        "always_on": False, "default_off": False, "in_total": True,
        "worked": False,
    }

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
    r = client.patch(f"{URL}/gas_pos_cards", headers=h, json={"hidden": True})
    assert next(x for x in r.json()["lines"] if x["key"] == "gas_pos_cards")["hidden"]
    day = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=h).json()
    tenders = next(c for c in day["layout"] if c["column"] == "tenders")
    assert "gas_pos_cards" not in [f["key"] for s in tenders["sections"] for f in s["fields"]]

    # Edit alone deletes nothing: that box starts off.
    assert client.delete(f"{URL}/{key}", headers=h).status_code == 403
    give_admin_boxes(test_store_id, DELETE)
    client.patch(f"/api/v2/storebook/{DAY_ISO}", headers=h, json={"values": {key: 0}})
    r = client.delete(f"{URL}/{key}", headers=h)
    assert r.status_code == 200
    assert not any(x["custom"] and not x["type_key"] for x in r.json()["lines"])

    with db_session():
        summaries = [
            row.summary for row in db.session.query(OperatorAuditLog)
            .filter_by(store_id=test_store_id, target_type="store_book_line")
            .order_by(OperatorAuditLog.id)
        ]
    assert summaries == [
        "added the daily book line 'Club Citgo' (sales, CLUB_CITGO, entry)",
        "daily book line Club Citgo points: renamed 'Club Citgo' to 'Club Citgo points'",
        "daily book line gas_pos_cards: off",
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
    ("patch", f"{URL}/opening_balance", {"hidden": True}),
    ("patch", f"{URL}/closing_cash", {"hidden": True}),
])
def test_a_bad_line_request_is_refused(client, test_store_id, method, path, body):
    give_admin_boxes(test_store_id, EDIT)
    with db_session():
        _flag_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    r = getattr(client, method)(path, headers=h, json=body)
    assert r.status_code == 422


def test_an_unknown_line_is_not_found(client, test_store_id):
    give_admin_boxes(test_store_id, EDIT, DELETE)
    with db_session():
        _flag_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    assert client.patch(f"{URL}/line:987654", headers=h, json={"name": "X"}).status_code == 404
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
        assert client.get(URL, headers=h).status_code == 403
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
        "always_on": False, "in_total": True, "type_key": None,
        # EBT is a built-in line's code (P9): the store's own takes
        # the next free one.
        "type_payout": False, "code": "EBT_2", "category": "tender",
        "source": "entry", "formula": None, "carry_from": None,
        "used_by": None,
    }
    by_key = {x["key"]: x for x in body["lines"]}
    assert by_key["closing_cash"]["always_on"] is True
    assert by_key["refunds"]["in_total"] is False
    assert by_key["refunds"]["hidden"] is True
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
