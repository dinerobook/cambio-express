"""The chart of accounts: which daily book line each register
department's sales go to, added or subtracted.

The page's promise is one rule: a line is the sum of everything put
on it, each with its own plus or minus. A store that changes nothing
keeps the figures its departments' types give (``expected``, from the
register feed's own tests): merchandise in the tax report split, fuel
on the fuel line, every other type on the store's line for it.
Figures are invented.
"""
from types import SimpleNamespace

import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.PosImport.Models import PosMerchandiseMap
from api.Modules.StoreBook.Models import (
    FIELD_COLUMN, StoreBookAccount, StoreDailyEntryOriginal,
)
from api.Modules.StoreBook.Services import (
    StoreBookError, column_totals, get_cents, get_or_create_entry,
    originals_for, update_entry,
)
from api.Modules.StoreBook.Services.lines import add_line
from api.Modules.StoreBook.Services.accounts import (
    ADD, MERCHANDISE, NONE, SUBTRACT, TARGET_LINES, TYPE_LINES,
    AccountDepartmentNotFound, Target, default_target,
    department_net_cents, overview, save_changes,
)
from api.Modules.StoreBook.Services.register_day import (
    IMPORT_SOURCE, PROBLEM_TAX_SPLIT, is_pending, pull_register_day,
    register_day,
)
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import (
    BUILTIN_EXPECTED, DAY, DAY_ISO, _flag_on, _h, _line, _ready_store,
    _seed_reports, _setup_departments, _store, column_of, expected,
)

URL = "/api/v2/storebook/accounts"


def _dept_id(store_id, name):
    return int(
        db.session.query(Department.id)
        .filter_by(store_id=store_id, name=name).scalar()
    )


def _put(store_id, name, line, effect=ADD):
    """Put one department on a line, the way the page saves it."""
    save_changes(
        db.session, store_id,
        [{"department_id": _dept_id(store_id, name), "line": line,
          "effect": effect}],
        user_id=None,
    )
    db.session.commit()


def _sales_column(values):
    return sum(c for line, c in values.items() if column_of(line) == "sales")


def _own_line(store_id, name, column="sales"):
    """A line the store added by hand; its key."""
    line = add_line(db.session, store_id, name=name, column=column, user_id=None)
    db.session.commit()
    return f"line:{line.id}"


# ── What a department does until the store says otherwise ────


def test_the_type_decides_until_the_store_says_otherwise():
    assert default_target("merchandise") == Target(MERCHANDISE)
    assert default_target(None) == Target(MERCHANDISE)
    assert default_target("fuel") == Target("fuel_amount", ADD)
    # Every other type: the store's line for it, else none yet.
    by_type = {"lottery_cash": ("line:9", SUBTRACT), "money_order": ("line:4", ADD)}
    assert default_target("lottery_cash", by_type) == Target("line:9", SUBTRACT)
    assert default_target("money_order", by_type) == Target("line:4", ADD)
    assert default_target("money_order") == Target(NONE)
    assert default_target("service", by_type) == Target(NONE)
    assert default_target("misc") == Target(NONE)
    for kind, line in TYPE_LINES.items():
        assert line == "merchandise" or line in TARGET_LINES, kind
    # The superadmin decides (a type's book_line): a house charge type
    # on the built-in House Account line, merchandise off the tax report.
    places = {"house_charge": "house_account"}
    assert default_target("house_charge", by_type, places=places) == Target(
        "house_account", ADD)
    assert default_target("merchandise", places=places) == Target(NONE)


def test_a_department_cannot_be_put_on_these_lines():
    """The opening balance is carried over, closing cash is what a
    person counted, and refunds, discounts and coupons only show what
    the register reported (never in a total)."""
    for line in (
        "opening_balance", "closing_cash", "refunds", "discounts",
        "store_coupons",
    ):
        assert line not in TARGET_LINES
    assert all(FIELD_COLUMN[line] in ("sales", "tenders") for line in TARGET_LINES)


def test_a_departments_figure_is_its_sales_after_refunds_and_promotions():
    row = SimpleNamespace(
        sales_amount_cents=34_380, refund_amount_cents=-399,
        promotion_amount_cents=-186, discount_amount_cents=0,
    )
    assert department_net_cents(row, net_mcm=False) == 33_795
    assert department_net_cents(SimpleNamespace(
        sales_amount_cents=-49_700, refund_amount_cents=None,
        promotion_amount_cents=None, discount_amount_cents=None,
    ), net_mcm=False) == -49_700


def test_a_store_that_changes_nothing_keeps_its_figures():
    with db_session():
        sid = _store("coa-default")
        _setup_departments(sid)
        _seed_reports(sid)
        assert db.session.query(StoreBookAccount).count() == 0
        assert register_day(db.session, sid, DAY).values == expected(sid)
        page = overview(db.session, sid)
        assert all(d["line"] == d["default_line"] for d in page["departments"])
        assert page["last_close"] == {
            "date": DAY_ISO, "ready": True, "problem": "",
            "values": expected(sid),
        }


# ── The one rule: a line is the sum of what is put on it ─────


def test_two_departments_on_one_line_add_up():
    """The owner's example: 500.00 and 40.00 both put on Taxable with
    a plus make 540.00 on Taxable."""
    with db_session():
        sid = _store("coa-sum")
        _setup_departments(sid)
        _seed_reports(sid)
        _put(sid, "Taxable Items", "taxable_sales")   # sold 500.00
        _put(sid, "Non-Taxable", "taxable_sales")     # sold 40.00
        values = register_day(db.session, sid, DAY).values
        assert values["taxable_sales"] == 54_000
        # No department is on Non Tax any more: not a register line.
        assert "non_taxable_sales" not in values


def test_subtract_turns_a_paid_out_department_into_a_positive_figure():
    with db_session():
        sid = _store("coa-effect")
        _setup_departments(sid)
        _seed_reports(sid)
        # By default a paid-out department is subtracted on its type's
        # line: -(-120.00) = 120.00.
        cashed = _line(sid, "lottery_cash")
        assert register_day(db.session, sid, DAY).values[cashed] == 12_000
        _put(sid, "Lottery Paid Out", cashed, ADD)
        # Added instead, the register's minus stays a minus.
        assert register_day(db.session, sid, DAY).values[cashed] == -12_000


def test_both_cashed_types_on_one_line_add_up():
    """A store that keeps one "Lotto payout" line (owner, 2026-12-10)
    puts both cashed departments on it."""
    with db_session():
        sid = _store("coa-one-payout")
        _setup_departments(sid)
        _seed_reports(sid)
        lotto_cashed = _line(sid, "lotto_cash")
        _put(sid, "Lottery Paid Out", lotto_cashed, SUBTRACT)
        values = register_day(db.session, sid, DAY).values
        assert values[lotto_cashed] == 12_000 + 500
        assert _line(sid, "lottery_cash") not in values


def test_moving_a_department_moves_its_money_and_loses_none():
    with db_session():
        sid = _store("coa-move")
        _setup_departments(sid)
        _seed_reports(sid)
        _put(sid, "Lotto Paid In", _line(sid, "lottery_sell"))
        values = register_day(db.session, sid, DAY).values
        assert values[_line(sid, "lottery_sell")] == 30_000 + 8_000
        # No department is left on Lotto sales.
        assert _line(sid, "lotto_sell") not in values
        assert _sales_column(values) == _sales_column(expected(sid))


def test_a_department_can_go_to_a_line_its_type_never_fills():
    with db_session():
        sid = _store("coa-anyline")
        _setup_departments(sid)
        _seed_reports(sid)
        phone = _own_line(sid, "Phone card")
        _put(sid, "Money Order Fee", phone)
        values = register_day(db.session, sid, DAY).values
        assert values[phone] == 300
        assert _line(sid, "money_order_fee") not in values
        assert _sales_column(values) == _sales_column(expected(sid))


def test_a_department_on_a_line_the_register_also_fills_is_added_to_it():
    """Cards and Paid Out purchases come from the register's own
    totals; a department put on one of them adds to it, the total is
    never put over it."""
    with db_session():
        sid = _store("coa-on-register-line")
        _setup_departments(sid)
        _seed_reports(sid)
        _put(sid, "Money Order Fee", "cards")
        _put(sid, "Lotto Paid Out", "paid_out_purchases", SUBTRACT)
        values = register_day(db.session, sid, DAY).values
        assert values["cards"] == 55_000 + 300
        assert values["paid_out_purchases"] == 20_000 + 500


def test_none_takes_a_department_off_the_sheet_and_the_day_lists_it():
    with db_session():
        sid = _store("coa-none")
        _setup_departments(sid)
        _seed_reports(sid)
        _put(sid, "Money Order Fee", NONE)
        figures = register_day(db.session, sid, DAY)
        assert _line(sid, "money_order_fee") not in figures.values
        assert ("department", "7", "Money Order Fee", 300) in [
            (i.kind, i.code, i.name, i.amount_cents) for i in figures.unplaced
        ]
        # Still not merchandise: Non Tax does not gain its 3.00.
        assert figures.values["non_taxable_sales"] == BUILTIN_EXPECTED["non_taxable_sales"]


def test_dont_show_never_takes_store_goods_out_of_taxable():
    """"Don't show" for beer: no line of its own, its sale still counted
    in Taxable / Non Tax (owner, 2026-12-24)."""
    with db_session():
        sid = _store("coa-goods")
        _setup_departments(sid)
        _seed_reports(sid)
        goods = db.session.query(Department).filter_by(
            store_id=sid, department_type="merchandise",
        ).all()
        assert goods
        before = register_day(db.session, sid, DAY)
        # Said on the page: nothing changed, so nothing is stored.
        assert save_changes(db.session, sid, [
            {"department_id": int(d.id), "line": NONE} for d in goods
        ], user_id=None) == []
        assert db.session.query(StoreBookAccount).filter_by(store_id=sid).count() == 0
        # One stored before the rule reads the same way.
        for d in goods:
            db.session.add(StoreBookAccount(
                store_id=sid, department_id=int(d.id), line=NONE, effect=ADD,
            ))
        db.session.commit()
        after = register_day(db.session, sid, DAY)
        assert (after.values, after.unplaced) == (before.values, before.unplaced)
        rows = {
            r["department_id"]: r
            for r in overview(db.session, sid)["departments"]
        }
        for d in goods:
            row = rows[int(d.id)]
            assert (row["line"], row["waiting"]) == (
                MERCHANDISE, False,
            )


def test_merchandise_leaves_a_department_in_the_tax_report_split():
    with db_session():
        sid = _store("coa-merch")
        _setup_departments(sid)
        _seed_reports(sid)
        _put(sid, "Money Order Fee", MERCHANDISE)
        values = register_day(db.session, sid, DAY).values
        assert _line(sid, "money_order_fee") not in values
        # Its 3.00 is in an untaxed level, so it now counts as Non Tax.
        assert (
            values["non_taxable_sales"]
            == BUILTIN_EXPECTED["non_taxable_sales"] + 300
        )
        assert _sales_column(values) == _sales_column(expected(sid))


def test_merchandise_put_on_a_line_by_hand_comes_out_of_the_tax_report():
    """One merchandise department on Non Tax by hand, the other left
    to the tax report: the report's untaxed total gives up what the
    department sold and the line gets it back, so nothing moves."""
    with db_session():
        sid = _store("coa-mixed")
        _setup_departments(sid)
        _seed_reports(sid)
        _put(sid, "Non-Taxable", "non_taxable_sales")
        assert register_day(db.session, sid, DAY).values == expected(sid)


def test_more_on_taxable_than_was_taxed_is_refused_not_guessed():
    """The tax report taxed 497.00; a department that sold 600.00 put
    on Taxable beside a merchandise department cannot be right."""
    with db_session():
        sid = _store("coa-overtaxed")
        _setup_departments(sid)
        _seed_reports(sid)
        _put(sid, "Fuel 1", "taxable_sales")
        figures = register_day(db.session, sid, DAY)
        assert figures.ready is False
        assert figures.problem == PROBLEM_TAX_SPLIT
        assert figures.values == {}


# ── Days already taken ──────────────────────────────────────


def test_a_day_already_taken_follows_a_moved_department():
    """The line the department left is emptied, or its money would sit
    on both lines."""
    with db_session():
        sid = _store("coa-retake")
        _setup_departments(sid)
        _seed_reports(sid)
        lottery, lotto = _line(sid, "lottery_sell"), _line(sid, "lotto_sell")
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert get_cents(entry, lotto) == 8_000
        assert is_pending(entry, register_day(db.session, sid, DAY)) is False

        _put(sid, "Lotto Paid In", lottery)
        assert is_pending(entry, register_day(db.session, sid, DAY)) is True
        pull_register_day(db.session, entry)
        db.session.commit()
        assert get_cents(entry, lottery) == 38_000
        assert get_cents(entry, lotto) == 0
        assert lotto not in originals_for(entry)
        assert is_pending(entry, register_day(db.session, sid, DAY)) is False
        assert (
            db.session.query(StoreDailyEntryOriginal)
            .filter_by(entry_id=entry.id, field_key=lotto).count()
        ) == 0


def test_a_number_somebody_typed_stays_when_its_line_is_left():
    with db_session():
        sid = _store("coa-retake-typed")
        _setup_departments(sid)
        _seed_reports(sid)
        lottery, lotto = _line(sid, "lottery_sell"), _line(sid, "lotto_sell")
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        update_entry(db.session, entry, {lotto: 7_777})
        db.session.commit()
        _put(sid, "Lotto Paid In", lottery)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert get_cents(entry, lotto) == 7_777
        assert lotto not in originals_for(entry)


def test_fuel_put_on_another_line_leaves_the_fuel_line_empty():
    with db_session():
        sid = _store("coa-count")
        _setup_departments(sid)
        _seed_reports(sid)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert entry.fuel_amount_cents == 60_000
        other = _own_line(sid, "Fuel elsewhere")
        _put(sid, "Fuel 1", other)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert entry.fuel_amount_cents == 0
        assert get_cents(entry, other) == 60_000


def test_an_older_days_gallons_are_never_money():
    """Owner, 2026-12-28: the gallons box is gone (the Fuel book has
    them by grade). A day filled before still has the register's gallons
    on record, in thousandths: never cents, never a line, never a reason
    to pull again, and no pull takes them away."""
    with db_session():
        sid = _store("coa-old-gallons")
        _setup_departments(sid)
        _seed_reports(sid)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        before = column_totals(entry)
        entry.typed_zeros = "fuel_gallons"
        entry.originals.append(StoreDailyEntryOriginal(
            store_id=sid, field_key="fuel_gallons",
            amount_cents=200_500, source=IMPORT_SOURCE,
        ))
        db.session.commit()

        def kept():
            return db.session.query(StoreDailyEntryOriginal.amount_cents).filter_by(
                entry_id=entry.id, field_key="fuel_gallons",
            ).scalar()

        assert originals_for(entry) == expected(sid)
        assert column_totals(entry) == before
        assert not is_pending(entry, register_day(db.session, sid, DAY))
        pull_register_day(db.session, entry)
        db.session.commit()
        assert kept() == 200_500
        # The fuel leaves its line: the money goes, the record stays.
        _put(sid, "Fuel 1", _own_line(sid, "Fuel elsewhere"))
        pull_register_day(db.session, entry)
        db.session.commit()
        assert entry.fuel_amount_cents == 0 and kept() == 200_500


# ── Saving ──────────────────────────────────────────────────


def test_a_choice_equal_to_the_type_is_stored_as_no_row():
    with db_session():
        sid = _store("coa-rows")
        _setup_departments(sid)
        _put(sid, "Lotto Paid In", _line(sid, "lottery_sell"))
        assert db.session.query(StoreBookAccount).filter_by(store_id=sid).count() == 1
        _put(sid, "Lotto Paid In", _line(sid, "lotto_sell"))  # what its type says
        assert db.session.query(StoreBookAccount).filter_by(store_id=sid).count() == 0
        _put(sid, "Lotto Paid In", NONE)
        _put(sid, "Lotto Paid In", None)                   # back to the type
        assert db.session.query(StoreBookAccount).filter_by(store_id=sid).count() == 0


def test_save_says_what_changed_and_only_that():
    with db_session():
        sid = _store("coa-summary")
        _setup_departments(sid)
        lottery = _line(sid, "lottery_sell")
        changed = save_changes(db.session, sid, [
            {"department_id": _dept_id(sid, "Lotto Paid In"),
             "line": lottery, "effect": ADD},
            {"department_id": _dept_id(sid, "Lottery Paid Out"),
             "line": _line(sid, "lottery_cash"), "effect": SUBTRACT},  # no change
            {"department_id": _dept_id(sid, "Money Order Fee"),
             "line": NONE, "effect": ADD},
        ], user_id=None)
        assert changed == [
            f"Lotto Paid In: {lottery} (+)", "Money Order Fee: none",
        ]


def test_save_refuses_a_line_the_sheet_does_not_offer():
    with db_session():
        sid = _store("coa-badline")
        _setup_departments(sid)
        db.session.commit()
        dept = _dept_id(sid, "Lotto Paid In")
        # A retired line, two a department may not go on, an unknown one.
        for line in ("gross_sales", "closing_cash", "refunds", "nope"):
            with pytest.raises(StoreBookError) as refused:
                save_changes(db.session, sid, [
                    {"department_id": dept, "line": line, "effect": ADD},
                ], user_id=None)
            assert line in str(refused.value)
            db.session.rollback()


def test_save_refuses_another_stores_department_and_a_repeat():
    with db_session():
        mine = _store("coa-mine")
        theirs = _store("coa-theirs")
        _setup_departments(mine)
        _setup_departments(theirs)
        db.session.commit()
        with pytest.raises(AccountDepartmentNotFound):
            save_changes(db.session, mine, [
                {"department_id": _dept_id(theirs, "Fuel 1"),
                 "line": NONE, "effect": ADD},
            ], user_id=None)
        db.session.rollback()
        dept = _dept_id(mine, "Fuel 1")
        with pytest.raises(StoreBookError):
            save_changes(db.session, mine, [
                {"department_id": dept, "line": NONE, "effect": ADD},
                {"department_id": dept, "line": MERCHANDISE, "effect": ADD},
            ], user_id=None)
        db.session.rollback()
        assert db.session.query(StoreBookAccount).count() == 0


def test_a_line_the_sheet_no_longer_has_falls_back_to_the_type():
    with db_session():
        sid = _store("coa-stale")
        _setup_departments(sid)
        _seed_reports(sid)
        db.session.add(StoreBookAccount(
            store_id=sid, department_id=_dept_id(sid, "Lotto Paid In"),
            line="a_line_removed_later", effect=1,
        ))
        db.session.commit()
        assert register_day(db.session, sid, DAY).values == expected(sid)


def test_every_department_is_listed_and_no_deleted_one():
    with db_session():
        sid = _store("coa-listed")
        _setup_departments(sid)
        # In or Out is said here only, so a department without its
        # register number yet is listed too.
        db.session.add(Department(store_id=sid, name="No Register Number"))
        db.session.add(Department(store_id=sid, name="Deleted", is_active=False))
        # Switched Off before 2026-12-10, when that was not a delete: it
        # kept its register number, and is deleted all the same.
        old = Department(store_id=sid, name="Switched Off", is_active=False)
        db.session.add(old)
        db.session.flush()
        db.session.add(PosMerchandiseMap(
            store_id=sid, merchandise_code="977", department_id=old.id))
        db.session.commit()
        names = [d["name"] for d in overview(db.session, sid)["departments"]]
        assert "No Register Number" in names
        assert not {"Deleted", "Switched Off"} & set(names)
        assert "Fuel 1" in names
        # No day close yet: nothing to show beside a department.
        page = overview(db.session, sid)
        assert page["last_close"] is None
        assert all(d["last_amount_cents"] is None for d in page["departments"])


# ── Routes ──────────────────────────────────────────────────


def test_the_page_is_only_there_with_the_register_feed(client, test_store_id):
    _ready_store(test_store_id)
    h = _h(login_admin(client, test_store_id))
    assert client.get(URL, headers=h).status_code == 404
    assert client.put(URL, headers=h, json={"departments": [
        {"department_id": 1, "line": "none"},
    ]}).status_code == 404
    features = client.get("/api/v2/auth/session-status", headers=h).json()["features"]
    assert "register_day_book" not in features
    with db_session():
        _flag_on(test_store_id)
    assert client.get(URL, headers=h).status_code == 200
    features = client.get("/api/v2/auth/session-status", headers=h).json()["features"]
    assert "register_day_book" in features


def test_the_page_lists_every_department_with_its_line(client, test_store_id):
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
    body = client.get(URL, headers=_h(login_admin(client, test_store_id))).json()
    with db_session():
        cashed = _line(test_store_id, "lottery_cash")
        # Every store starts with a number on EBT (8, not used here).
        want = {**expected(test_store_id), "ebt": 0}
    by_name = {d["name"]: d for d in body["departments"]}
    assert len(by_name) == 12
    paid_out = by_name["Lottery Paid Out"]
    assert paid_out["pos_codes"] == ["6"]
    assert paid_out["department_type"] == "lottery_cash"
    assert (paid_out["line"], paid_out["effect"]) == (cashed, -1)
    assert paid_out["last_amount_cents"] == -12_000
    assert by_name["Taxable Items"]["line"] == "merchandise"
    # Set up, sold nothing on the latest close.
    assert by_name["Check Cash"]["last_amount_cents"] is None
    assert body["last_close"]["values"] == want
    assert cashed in body["targets"]
    assert "closing_cash" not in body["targets"]
    assert {(f["line"], f["source"]) for f in body["fixed"]} == {
        ("taxable_sales", "tax_report_taxed"),
        ("non_taxable_sales", "tax_report_untaxed"),
        ("sales_tax", "tax_collected"),
        ("cards", "payment_types"),
        ("gas_pos_cards", "payment_types"),
        ("ebt", "payment_types"),
        ("paid_out_purchases", "payouts"),
    }
    detail = {f["line"]: f["detail"] for f in body["fixed"]}
    assert (detail["cards"], detail["gas_pos_cards"]) == ("3, 4", "202, 203")
    # No Deposit & Balance line of the store's own: no third column.
    assert [c["column"] for c in body["layout"]] == ["sales", "tenders"]


def test_saving_puts_departments_on_other_lines(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
        lotto = _dept_id(test_store_id, "Lotto Paid In")
        fee = _dept_id(test_store_id, "Money Order Fee")
        lottery_line = _line(test_store_id, "lottery_sell")
        lotto_line = _line(test_store_id, "lotto_sell")
    h = _h(login_admin(client, test_store_id))
    r = client.put(URL, headers=h, json={"departments": [
        {"department_id": lotto, "line": lottery_line, "effect": 1},
        {"department_id": fee, "line": "none"},
    ]})
    assert r.status_code == 200, r.text
    body = r.json()
    by_name = {d["name"]: d for d in body["departments"]}
    assert by_name["Lotto Paid In"]["line"] == lottery_line
    assert by_name["Lotto Paid In"]["default_line"] == lotto_line
    assert by_name["Money Order Fee"]["line"] == "none"
    assert body["last_close"]["values"][lottery_line] == 38_000
    assert lotto_line not in body["last_close"]["values"]
    with db_session():
        row = (
            db.session.query(OperatorAuditLog)
            .filter_by(store_id=test_store_id, target_type="store_book_account")
            .one()
        )
        assert f"Lotto Paid In: {lottery_line} (+)" in row.summary
        assert "Money Order Fee: none" in row.summary

    # Back to what the type says: null.
    r = client.put(URL, headers=h, json={"departments": [
        {"department_id": lotto, "line": None},
    ]})
    assert r.status_code == 200
    back = {d["name"]: d for d in r.json()["departments"]}["Lotto Paid In"]
    assert back["line"] == lotto_line


def test_a_save_that_changes_nothing_writes_no_audit_row(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
        dept = _dept_id(test_store_id, "Lottery Paid Out")
        cashed = _line(test_store_id, "lottery_cash")
    r = client.put(URL, headers=_h(login_admin(client, test_store_id)), json={
        "departments": [
            {"department_id": dept, "line": cashed, "effect": -1},
        ],
    })
    assert r.status_code == 200
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            store_id=test_store_id, target_type="store_book_account",
        ).count() == 0


def test_a_bad_change_saves_none_of_the_list(client, test_store_id):
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
        lotto = _dept_id(test_store_id, "Lotto Paid In")
        fee = _dept_id(test_store_id, "Money Order Fee")
        lottery_line = _line(test_store_id, "lottery_sell")
    h = _h(login_admin(client, test_store_id))
    r = client.put(URL, headers=h, json={"departments": [
        {"department_id": lotto, "line": lottery_line},
        {"department_id": fee, "line": "closing_cash"},
    ]})
    assert r.status_code == 422
    assert "closing_cash" in r.json()["detail"]
    r = client.put(URL, headers=h, json={"departments": [
        {"department_id": lotto, "line": lottery_line},
        {"department_id": 987_654, "line": "none"},
    ]})
    assert r.status_code == 404
    with db_session():
        assert db.session.query(StoreBookAccount).filter_by(
            store_id=test_store_id,
        ).count() == 0


@pytest.mark.parametrize("body", [
    {"departments": []},
    {"departments": [{"department_id": 0, "line": "none"}]},
    {"departments": [{"department_id": 1, "line": "none", "effect": 2}]},
    {"departments": [{"department_id": 1, "line": ""}]},
    {"departments": [{"department_id": 1, "line": "none", "extra": 1}]},
    {},
])
def test_a_malformed_save_is_refused(client, test_store_id, body):
    with db_session():
        _flag_on(test_store_id)
    r = client.put(URL, headers=_h(login_admin(client, test_store_id)), json=body)
    assert r.status_code == 422


def test_the_page_needs_edit_rights(client, test_store_id):
    from api.Core.Permissions import clear_user_permissions, set_user_permissions
    from api.Modules.Tenancy.Models import User
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
        u = User(store_id=test_store_id, username="coa-viewer@x.com",
                 email="coa-viewer@x.com", role="employee",
                 full_name="Viewer", is_active=True)
        u.set_password("viewerpw1!")
        db.session.add(u)
        db.session.commit()
        uid = u.id
        set_user_permissions(test_store_id, uid, {"day_close": {"read": True}})
    try:
        tok = client.post("/api/v2/auth/login", json={
            "username": "coa-viewer@x.com", "password": "viewerpw1!",
            "store_id": test_store_id,
        }).get_json()["access_token"]
        assert client.get(URL, headers=_h(tok)).status_code == 403
        assert client.put(URL, headers=_h(tok), json={"departments": [
            {"department_id": 1, "line": "none"},
        ]}).status_code == 403
    finally:
        clear_user_permissions(test_store_id, uid)


def test_a_stranger_gets_nothing(client):
    assert client.get(URL).status_code == 401
    assert client.put(URL, json={"departments": []}).status_code == 401


def test_one_stores_choices_do_not_reach_another():
    with db_session():
        a = _store("coa-a")
        b = _store("coa-b")
        for sid in (a, b):
            _setup_departments(sid)
            _seed_reports(sid)
        _put(a, "Lotto Paid In", _line(a, "lottery_sell"))
        assert register_day(db.session, a, DAY).values[_line(a, "lottery_sell")] == 38_000
        assert register_day(db.session, b, DAY).values == expected(b)
        assert all(
            d["line"] == d["default_line"]
            for d in overview(db.session, b)["departments"]
        )
        # The map that names departments is per store too.
        assert db.session.query(PosMerchandiseMap).filter_by(store_id=b).count() == 12
