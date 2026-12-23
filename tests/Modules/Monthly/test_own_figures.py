"""The person's own figure (owner, 2026-12-22: a box that fills itself
stays open; what the person changes and saves counts, also later).
Services/own_figures.py, Monthly INVARIANTS "The person's own figure".

* any line, whatever fills it, and the store's own categories;
* it stands when more arrives, and null goes back to the automatic one;
* the rows behind it are listed, not counted: the Transactions rows add
  up to the statement line by line (random stores against a hand count);
* a cut month leaves it out whole and says so;
* a month nobody touched reads as before; scope, access, audit.
"""
import random
from datetime import date, datetime

import pytest

from tests._app import db, db_session
from tests.conftest import make_employee_client
from tests.Modules.Monthly.test_pl_range import _range
from tests.Modules.Monthly.test_pl_store_categories import CATS, _add
from tests.Modules.Monthly.test_transactions_ledger import (
    M, Y, _account, _admin, _all_rows, _bank, _categorize, _entry, _flags,
    _msb_day,
)
from tests.Modules.Monthly.test_typed_beside_bank import _adds_up, _pl
from tests.Modules.Monthly.test_uncounted_days import _days

URL = f"/api/v2/monthly/{Y}/{M}"


def _put(client, sid, figures, headers=None, **fields):
    return client.put(URL, json={"figures": figures, **fields},
                      headers=headers or _admin(client, sid))


def _save(client, sid, **figures):
    r = _put(client, sid, figures)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["report"]


def _auto(report):
    return {a["line"]: (a["amount"], a["source"]) for a in report["auto_figures"]}


@pytest.fixture
def sid(test_store_id):
    _flags(test_store_id)
    return test_store_id


# ── a line the bank fills ───────────────────────────────────


def test_a_figure_over_the_banks_counts_and_stays(client, sid):
    acct = _account(sid)
    _bank(sid, acct, -120_000, datetime(Y, M, 3, 10), "pl_money_order_rent")
    before = _pl(client, sid)
    assert before["money_order_rent"] == 1200.0
    assert before["own_lines"] == [] and "money_order_rent" in before["bank_locked"]

    r = _save(client, sid, money_order_rent=1500)
    assert r["money_order_rent"] == 1500.0 == r["total_expenses"]
    assert r["own_lines"] == ["money_order_rent"] and r["bank_locked"] == []
    assert _auto(r) == {"money_order_rent": (1200.0, "bank")}
    # More from the bank later: the person's figure still counts.
    _bank(sid, acct, -9_900, datetime(Y, M, 20, 10), "pl_money_order_rent")
    r = _adds_up(client, sid)
    assert r["money_order_rent"] == 1500.0
    assert _auto(r) == {"money_order_rent": (1299.0, "bank")}
    rows = {(x["source"], x["status"], x["counted"]) for x in _all_rows(client, sid)[1]}
    assert rows == {("bank", "typed_wins", False), ("typed", "typed", True)}

    r = _save(client, sid, money_order_rent=None)
    assert r["money_order_rent"] == 1299.0 and r["own_lines"] == []
    assert _adds_up(client, sid)["net_profit"] == -1299.0


def test_a_figure_typed_before_the_bank_stands_when_it_arrives(client, sid):
    acct = _account(sid)
    assert _save(client, sid, accounting_charges=250)["own_lines"] == ["accounting_charges"]
    _bank(sid, acct, -30_000, datetime(Y, M, 9, 10), "pl_accounting_charges")
    r = _adds_up(client, sid)
    assert r["accounting_charges"] == 250.0
    assert _auto(r) == {"accounting_charges": (300.0, "bank")}


def test_a_zero_is_a_figure_only_over_an_automatic_one(client, sid):
    acct = _account(sid)
    _bank(sid, acct, -5_000, datetime(Y, M, 9, 10), "pl_other_taxes")
    r = _save(client, sid, other_taxes=0, credit_card_fees=0)
    assert r["own_lines"] == ["other_taxes"]
    assert r["other_taxes"] == 0 == r["total_expenses"]
    _adds_up(client, sid)
    # The empty box said nothing: the bank fills that line when it can.
    _bank(sid, acct, -700, datetime(Y, M, 9, 10), "pl_credit_card_fees")
    assert _adds_up(client, sid)["credit_card_fees"] == 7.0


def test_clearing_a_typed_line_empties_it(client, sid):
    _save(client, sid, other_expense_1=40)
    r = _save(client, sid, other_expense_1=0)
    assert r["other_expense_1"] == 0 and r["own_lines"] == []


def test_a_figure_from_before_the_daily_book_can_be_set_to_zero(client, sid):
    """The month was saved when the line could not be typed: nothing
    feeds it now, but its box shows the stored figure."""
    from api.Modules.Monthly.Models import MonthlyFinancial
    with db_session():
        db.session.add(MonthlyFinancial(store_id=sid, year=Y, month=M, cash_purchases=500.0))
        db.session.commit()
    assert _pl(client, sid)["cash_purchases"] == 500.0
    assert _save(client, sid, cash_purchases=400)["cash_purchases"] == 400.0
    r = _save(client, sid, cash_purchases=0, check_payroll=0)
    assert r["cash_purchases"] == 0 == r["total_expenses"]
    assert r["own_lines"] == ["cash_purchases"]
    assert _save(client, sid, cash_purchases=None)["cash_purchases"] == 500.0


# ── lines the daily books and returned checks fill ──────────


def test_the_daily_books_own_lines_can_be_changed(client, sid):
    _msb_day(sid, date(Y, M, 2), taxable_sales=900.0, check_cashing_fees=12.0)
    e = _entry(sid, date(Y, M, 3), "cash_expense", 40.0, "ice")
    _entry(sid, date(Y, M, 3), "check_purchase", 300.0, "Coke")
    _entry(sid, date(Y, M, 4), "payroll_check", 700.0, "Ana")
    # One entry moved onto another line: both lines change with it.
    assert client.put(
        f"/api/v2/monthly/entries/{e}/category", json={"slug": "pl_accounting_charges"},
        headers=_admin(client, sid),
    ).status_code == 200
    r = _save(client, sid, taxable_sales=1000, check_purchases=310.5,
              check_payroll=0, check_cashing_fees=13, cash_expenses=5,
              accounting_charges=41, over_short=-8.25)
    assert r["total_income"] == 1000 + 13 - 8.25
    assert r["total_expenses"] == 310.5 + 5 + 41
    assert not {"taxable_sales", "check_payroll", "cash_expenses"} & set(r["daily_fed"])
    auto = _auto(r)
    assert auto["check_payroll"] == (700.0, "daily")
    assert auto["accounting_charges"][0] == 40.0
    _adds_up(client, sid)
    # The daily book itself is untouched.
    from api.Modules.DailyBook.Models import DailyReport
    with db_session():
        day = db.session.query(DailyReport).filter_by(
            store_id=sid, report_date=date(Y, M, 2)).one()
        assert day.taxable_sales == 900.0


def test_the_returned_check_line_can_be_changed(client, sid):
    from api.Modules.ReturnChecks.Models import ReturnCheck
    with db_session():
        db.session.add(ReturnCheck(
            store_id=sid, customer_name="C", amount_cents=10_000,
            status="loss", bounced_on=date(Y, M, 1), status_changed_on=date(Y, M, 5),
        ))
        db.session.commit()
    was = _pl(client, sid)["return_check_gl"]
    assert was == 100.0
    r = _save(client, sid, return_check_gl=60)
    assert r["return_check_gl"] == 60.0
    assert _auto(r)["return_check_gl"] == (100.0, "returns")
    _adds_up(client, sid)
    cut = _range(client, sid, f"{Y}-{M}-01", f"{Y}-{M}-10").get_json()
    assert cut["report"]["return_check_gl"] == 0
    assert [x["amount"] for x in cut["left_out"]] == [60.0]
    assert _save(client, sid, return_check_gl=None)["return_check_gl"] == 100.0


def test_money_order_fees_changed_carry_no_charges(client, sid):
    from api.Modules.DailyBook.Models import DailyReport, MoneyServiceSummary
    from api.Modules.Tenancy.Models import Store
    with db_session():
        store = db.session.get(Store, sid)
        store.companies = "Intermex"
        store.money_order_charges = '{"Intermex": 0.5}'
        db.session.add(DailyReport(store_id=sid, report_date=date(Y, M, 6)))
        db.session.add(MoneyServiceSummary(
            store_id=sid, report_date=date(Y, M, 6), company="Intermex",
            service="money_order", amount=500.0, fees=10.0, item_count=4,
        ))
        db.session.commit()
    r = _pl(client, sid)
    assert (r["money_order_fees"], r["money_order_count"]) == (8.0, 4)
    r = _save(client, sid, money_order_fees=9.5)
    assert (r["money_order_fees"], r["money_order_count"],
            r["money_order_charges"]) == (9.5, 0, 0)
    assert _auto(r)["money_order_fees"] == (8.0, "daily")
    _adds_up(client, sid)
    cut = _range(client, sid, f"{Y}-{M}-05", f"{Y}-{M}-10").get_json()
    assert cut["report"]["money_order_fees"] == 0
    assert [(x["line"], x["amount"]) for x in cut["left_out"]] == [("money_order_fees", 9.5)]


def test_over_short_typed_ends_the_uncounted_days(client, sid):
    # A day with sales and no counted cash: nothing for the month.
    _days(sid, (date(Y, M, 1), dict(forward_balance=1000.0, taxable_sales=200.0, safe_balance=1195.0)),
          (date(Y, M, 2), dict(forward_balance=1195.0, taxable_sales=900.0)))
    assert _pl(client, sid)["uncounted_days"] == [f"{Y}-{M}-02"]
    r = _save(client, sid, over_short=-15)
    assert r["over_short"] == -15.0 and r["uncounted_days"] == []


# ── the store's own categories ──────────────────────────────


def test_a_store_with_no_bank_types_its_own_categories(client, sid):
    water = _add(client, sid, "Water").get_json()["category"]["slug"]
    atm = _add(client, sid, "ATM income", "income").get_json()["category"]["slug"]
    r = _save(client, sid, **{water: 45.25, atm: 60})
    assert (r["total_income"], r["total_expenses"]) == (60.0, 45.25)
    lines = {c["slug"]: c["amount"] for c in r["custom_lines"]}
    assert lines == {water: 45.25, atm: 60.0}
    assert sorted(r["own_lines"]) == sorted([water, atm]) and r["auto_figures"] == []
    _adds_up(client, sid)
    whole = _range(client, sid, f"{Y}-10-01", f"{Y}-{M}-30").get_json()["report"]
    assert (whole["total_income"], whole["total_expenses"]) == (60.0, 45.25)
    cut = _range(client, sid, f"{Y}-{M}-01", f"{Y}-{M}-15").get_json()
    assert cut["report"]["custom_lines"] == []
    assert {x["line"] for x in cut["left_out"]} == {water, atm}
    r = _save(client, sid, **{water: None, atm: 0})
    assert r["custom_lines"] == []


def test_a_category_the_bank_fills_can_be_changed_and_taken_back(client, sid):
    acct = _account(sid)
    ice = _add(client, sid, "Ice").get_json()["category"]
    a = _bank(sid, acct, -2_500, datetime(Y, M, 5))
    assert _categorize(client, sid, a, ice["slug"]).status_code == 200
    r = _save(client, sid, **{ice["slug"]: 30})
    assert r["total_expenses"] == 30.0
    assert _auto(r) == {ice["slug"]: (25.0, "bank")}
    _adds_up(client, sid)
    # Archived: the figure keeps its line, and a refund row changes
    # only the automatic one.
    client.post(f"{CATS}/{ice['id']}/archive", headers=_admin(client, sid))
    b = _bank(sid, acct, 500, datetime(Y, M, 6))
    _categorize(client, sid, b, ice["slug"])
    assert _adds_up(client, sid)["total_expenses"] == 30.0
    assert _save(client, sid, **{ice["slug"]: None})["own_lines"] == []


def test_the_tax_pack_and_the_dashboard_read_the_same_figure(client, sid):
    from api.Modules.Admin.Services.tax_pack import _monthly_pl_csv
    water = _add(client, sid, "Water").get_json()["category"]["slug"]
    _save(client, sid, cash_expenses=77.5, **{water: 12})
    with db_session():
        text = _monthly_pl_csv(db.session, sid, Y)
    text = text.decode() if isinstance(text, bytes) else text
    assert "77.5" in text and "Water" in text


# ── what may not be saved ───────────────────────────────────


@pytest.mark.parametrize("line", [
    "total_income", "net_profit", "notes", "nonsense", "plc_999999", "plc_x",
    "plc_01", "bank_locked", "store_id",
])
def test_an_unknown_line_is_refused_and_nothing_is_saved(client, sid, line):
    r = _put(client, sid, {"other_taxes": 5, line: 10})
    assert r.status_code == 422, r.get_json()
    assert client.get(URL, headers=_admin(client, sid)).status_code == 404


def test_another_stores_category_is_refused(client, sid):
    from api.Modules.Monthly.Models import MonthlyPLCategory
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Other", slug="own-figure-other", plan="basic")
        db.session.add(other)
        db.session.flush()
        cat = MonthlyPLCategory(store_id=other.id, name="Theirs", section="expense")
        db.session.add(cat)
        db.session.commit()
        slug = f"plc_{cat.id}"
    assert _put(client, sid, {slug: 10}).status_code == 422


def test_not_a_number_or_too_large_is_refused(client, sid):
    for bad in ("NaN", "Infinity", "1e12", '"x"'):
        r = client.put(
            URL, content=f'{{"figures": {{"other_taxes": {bad}}}}}',
            headers={**_admin(client, sid), "Content-Type": "application/json"},
        ) if hasattr(client, "content") else client.put(
            URL, data=f'{{"figures": {{"other_taxes": {bad}}}}}',
            headers={**_admin(client, sid), "Content-Type": "application/json"},
        )
        assert r.status_code == 422, bad


def test_access_and_audit(client, sid):
    from api.Modules.Audit.Models import OperatorAuditLog
    _save(client, sid, cash_expenses=431.77)
    _save(client, sid, cash_expenses=None)
    c, jwt = make_employee_client(sid, permissions={"monthly": {"read": True, "update": False}})
    r = c.put(URL, json={"figures": {"cash_expenses": 1}},
              headers={"Authorization": f"Bearer {jwt}"})
    assert r.status_code == 403
    with db_session():
        said = [a.summary for a in db.session.query(OperatorAuditLog).filter_by(
            action="update_monthly").order_by(OperatorAuditLog.id)]
    assert said == ["saved cash_expenses", "saved; automatic again: cash_expenses"]


# ── what was there before ───────────────────────────────────


def test_a_plain_value_beside_the_bank_is_still_left_out(client, sid):
    """An old tab, or a script, that sends the plain fields."""
    acct = _account(sid)
    _bank(sid, acct, -9_000, datetime(Y, M, 9, 10), "pl_other_taxes")
    r = _put(client, sid, {}, other_taxes=1, other_expense_2=6).get_json()["report"]
    assert (r["other_taxes"], r["other_expense_2"]) == (90.0, 6.0)
    assert r["own_lines"] == []
    # On a line that shows the person's figure, it is about that figure.
    _save(client, sid, other_taxes=95)
    r = _put(client, sid, {}, other_taxes=96).get_json()["report"]
    assert r["other_taxes"] == 96.0
    _adds_up(client, sid)


def test_a_saved_month_nobody_changed_reads_as_before(client, sid):
    from api.Modules.Monthly.Models import MonthlyFinancial
    acct = _account(sid)
    with db_session():
        # Typed beside the bank before there were own figures.
        db.session.add(MonthlyFinancial(
            store_id=sid, year=Y, month=M, other_taxes=500.0, money_order_rent=80.0,
        ))
        db.session.commit()
    _bank(sid, acct, -9_000, datetime(Y, M, 9, 10), "pl_other_taxes")
    r = _adds_up(client, sid)
    assert (r["other_taxes"], r["money_order_rent"], r["own_lines"]) == (90.0, 80.0, [])


def test_the_purge_takes_the_figures(client, sid):
    from api.Modules.Billing.Services.retention import STORE_OWNED_MODELS
    assert "MonthlyOwnFigure" in STORE_OWNED_MODELS


# ── random stores against a hand count ──────────────────────

BANK = {"pl_money_order_rent": "money_order_rent", "pl_other_taxes": "other_taxes",
        "pl_credit_card_fees": "credit_card_fees", "pl_accounting_charges": "accounting_charges",
        "bank_charge": "bank_charges_total"}
KINDS = {"cash_expense": "cash_expenses", "check_purchase": "check_purchases",
         "payroll_check": "check_payroll"}
PLAIN = ("other_expense_1", "other_expense_2", "other_income_1", "irs_payroll_tax")


@pytest.mark.parametrize("seed", range(12))
def test_random_months_against_a_hand_count(client, sid, seed):
    rng = random.Random(seed)
    acct = _account(sid)
    half = {k: "expense" for k in (*BANK.values(), *KINDS.values(), *PLAIN)}
    half |= {"other_income_1": "income", "taxable_sales": "income"}
    cats = []
    for i in range(3):
        section = rng.choice(("expense", "income"))
        slug = _add(client, sid, f"Cat {i}", section).get_json()["category"]["slug"]
        half[slug] = section
        cats.append(slug)
    auto: dict[str, int] = {}
    first: dict[str, int] = {}          # the 1st to the 15th only
    own: dict[str, int] = {}

    def more():
        day = rng.randint(1, 30)
        cents = rng.randint(1, 90_000)
        what = rng.choice(("bank", "bank", "cat", "entry", "day"))
        if what == "day":
            line = "taxable_sales"
            from api.Modules.DailyBook.Models import DailyReport
            with db_session():
                r = db.session.query(DailyReport).filter_by(
                    store_id=sid, report_date=date(Y, M, day)).first()
                if r is None:
                    r = DailyReport(store_id=sid, report_date=date(Y, M, day))
                    db.session.add(r)
                    db.session.flush()
                r.taxable_sales_cents = int(r.taxable_sales_cents or 0) + cents
                db.session.commit()
            money = cents
        elif what == "entry":
            kind = rng.choice(list(KINDS))
            line = KINDS[kind]
            _entry(sid, date(Y, M, day), kind, cents / 100)
            money = cents
        else:
            slug = rng.choice(list(BANK) if what == "bank" else cats)
            line = BANK.get(slug, slug)
            sign = rng.choice((1, 1, 1, -1))      # a refund now and then
            money = cents * sign
            _bank(sid, acct, money if half[line] == "income" else -money,
                  datetime(Y, M, day, 15), slug)
        auto[line] = auto.get(line, 0) + money
        if day <= 15:
            first[line] = first.get(line, 0) + money

    def check():
        r = _adds_up(client, sid)
        want = {k: own.get(k, auto.get(k, 0)) for k in half}
        shown = {c["slug"]: c["amount"] for c in r["custom_lines"]}
        for line, cents in want.items():
            got = shown.get(line, 0) if line.startswith("plc_") else r[line]
            assert round(got * 100) == cents, (seed, line)
        for total, section in (("total_income", "income"), ("total_expenses", "expense")):
            other = r["over_short"] if section == "income" else 0
            assert round((r[total] - other) * 100) == sum(
                c for k, c in want.items() if half[k] == section), (seed, total)
        assert {k: round(v[0] * 100) for k, v in _auto(r).items() if k != "over_short"} \
            == {k: v for k, v in auto.items() if v}
        cut = _range(client, sid, f"{Y}-{M}-01", f"{Y}-{M}-15").get_json()
        part = {c["slug"]: c["amount"] for c in cut["report"]["custom_lines"]}
        for line in half:
            got = part.get(line, 0) if line.startswith("plc_") else cut["report"][line]
            assert round(got * 100) == (0 if line in own else first.get(line, 0)), (seed, line)
        assert {x["line"]: round(x["amount"] * 100) for x in cut["left_out"]} == own

    for _ in range(rng.randint(3, 10)):
        more()
    check()
    for _ in range(4):
        figures = {}
        for line in rng.sample(sorted(half), 4):
            pick = rng.choice(("figure", "figure", "zero", "back"))
            cents = {"figure": rng.randint(1, 99_999), "zero": 0, "back": None}[pick]
            figures[line] = None if cents is None else cents / 100
            if cents is None or (cents == 0 and not auto.get(line)):
                own.pop(line, None)
            else:
                own[line] = cents
        page = _save(client, sid, **figures)
        assert page == _pl(client, sid)
        check()
        for _ in range(rng.randint(0, 3)):
            more()
        check()
