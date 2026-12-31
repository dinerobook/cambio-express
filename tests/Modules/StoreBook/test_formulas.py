"""The chart of accounts' worked-out lines (phase 3 of the owner's
retail engine, 2026-12-10): formulas over account codes, SUM_SECTION,
settings as rates, carried figures, loops refused.

The three examples are the owner's own (the spec of 2026-12-10).
Example 3's stated totals do not add up; the
owner said build now and check on a real store, so these tests hold
what the listed lines add up to.
"""
from datetime import date
from decimal import Decimal

import pytest

from api.Modules.StoreBook.Models import StoreDailyEntry, line_key
from api.Modules.StoreBook.Services import column_totals, set_cents
from api.Modules.StoreBook.Services.formulas import (
    Account, FormulaError, build_chart, builtin_accounts, clean_code,
    code_from, parse, work_out, worked_day,
)
from api.Modules.StoreBook.Services.lines import add_line, update_line
from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import DAY, DAY_ISO, _flag_on, _h


def own(code, column="sales", *, source="entry", formula=None,
        carry_from=None, in_total=True, name=None):
    return Account(
        key=f"line:{code}", code=code, name=name or code.title(),
        column=column, in_total=in_total, source=source, formula=formula,
        carry_from=carry_from,
    )


def chart(*accounts):
    return build_chart([*builtin_accounts(), *accounts], type_keys={
        "lottery_sell", "lotto_sell",
    })


def cents(dollars):
    return int(Decimal(str(dollars)) * 100)


# ── Reading a formula ───────────────────────────────────────


def test_a_formula_reads_like_arithmetic():
    c = chart(own("A"), own("B"), own("C", formula="A + B * 2", source="formula"))
    day = work_out(c, {"line:A": 100, "line:B": 250})
    assert day.values["line:C"] == 600          # 1.00 + 2.50 * 2 = 6.00

    c = chart(own("A"), own("B"), own(
        "C", formula="(A + B) × 2 ÷ 4", source="formula",
    ))
    assert work_out(c, {"line:A": 100, "line:B": 300}).values["line:C"] == 200


@pytest.mark.parametrize("text, words", [
    ("", "needs a formula"),
    ("A +", "ends too early"),
    ("A $ B", "cannot use"),
    ("(A + B", "ends too early"),
    ("(A + B C", r"Expected '\)'"),
    ("SUM_SECTION(SIDEWAYS)", "IN, OUT or DEPOSIT"),
    ("COMMISSION(5)", "department type"),
    ("IN + A", "cannot stand on its own"),
])
def test_a_formula_that_does_not_read_says_why(text, words):
    with pytest.raises(FormulaError, match=words):
        parse(text)


def test_a_formula_names_lines_that_exist():
    with pytest.raises(FormulaError, match="no line has the code NOPE"):
        chart(own("C", formula="TAXABLE_SALES + NOPE", source="formula"))
    with pytest.raises(FormulaError, match="no department type 'nope'"):
        chart(own("C", formula="TAXABLE_SALES * COMMISSION(nope)", source="formula"))


def test_loops_are_refused():
    with pytest.raises(FormulaError, match="cannot use itself"):
        chart(own("A", formula="A + 1", source="formula"))
    with pytest.raises(FormulaError, match="use each other"):
        chart(
            own("A", formula="B + 1", source="formula"),
            own("B", formula="A + 1", source="formula"),
        )
    # A line that counts in Sales cannot add Sales up.
    with pytest.raises(FormulaError, match="counts in the column it adds up"):
        chart(own("TOTAL_IN", formula="SUM_SECTION(IN)", source="formula"))
    # Out of the total it can.
    chart(own("TOTAL_IN", formula="SUM_SECTION(IN)", source="formula",
              in_total=False))


def test_formulas_are_worked_out_in_the_order_they_need():
    c = chart(
        own("C", formula="B * 2", source="formula"),
        own("B", formula="A + 1", source="formula"),
        own("A"),
    )
    assert work_out(c, {"line:A": 100}).values == {"line:C": 400, "line:B": 200}


def test_a_division_by_zero_is_zero():
    c = chart(own("A"), own("B"), own("C", formula="A / B", source="formula"))
    assert work_out(c, {"line:A": 500}).values["line:C"] == 0


def test_codes():
    assert code_from("Lotto payout") == "LOTTO_PAYOUT"
    assert code_from("7-Eleven fee") == "L_7_ELEVEN_FEE"
    assert clean_code("lotto sales") == "LOTTO_SALES"
    with pytest.raises(FormulaError, match="built-in line's code"):
        clean_code("cards")
    with pytest.raises(FormulaError, match="word formulas use"):
        clean_code("sum_section")
    with pytest.raises(FormulaError, match="starts with a letter"):
        clean_code("9 lives")


# ── The owner's three examples ──────────────────────────────


def test_example_1_merchandise_and_its_tax():
    """BEER (10) 867.30 taxable, GROCERY (28) 2.25 non-taxable: total
    merchandise 869.55 (a subtotal, not in the total) and the tax at
    the store's 8.25 % = 71.55."""
    c = chart(
        own("TOT_MERCH", formula="TAXABLE_SALES + NON_TAXABLE_SALES",
            source="formula", in_total=False),
        own("TAX_PAYABLE", formula="TAXABLE_SALES * SALES_TAX_RATE",
            source="formula"),
    )
    day = work_out(c, {
        "taxable_sales": cents("867.30"), "non_taxable_sales": cents("2.25"),
    }, tax_rate=Decimal("0.0825"))
    assert day.values == {"line:TOT_MERCH": 86955, "line:TAX_PAYABLE": 7155}
    # The subtotal stays out of Sales; the tax counts.
    assert day.totals == {"sales": 7155}


def test_example_2_lottery_commission_is_hidden():
    """Lottery 2,713.00 + lotto 86.00 at a 6 % commission = 167.94, in
    the hidden column (the P&L), never in the cash count."""
    c = chart(
        own("LOT_SALES"), own("LOTTO_SALES"),
        own("SCRATCH_PAY", "tenders"), own("LOTTO_PAY", "tenders"),
        own("LOT_COMM", "hidden",
            formula="(LOT_SALES + LOTTO_SALES) * COMMISSION(lottery_sell)",
            source="formula"),
    )
    day = work_out(c, {
        "line:LOT_SALES": cents("2713.00"), "line:LOTTO_SALES": cents("86.00"),
        "line:SCRATCH_PAY": cents("1400.00"), "line:LOTTO_PAY": cents("2.00"),
    }, commissions={"lottery_sell": Decimal("0.06")})
    assert day.values == {"line:LOT_COMM": 16794}
    assert day.totals == {}


def test_example_3_a_full_day():
    c = chart(
        own("OPENING_CHECK", source="carry", carry_from="CLOSING_CHECK"),
        own("MONEY_ORDER"), own("LOTTERY"), own("LOTTO"),
        own("BANK_DEPOSIT", "tenders"), own("EXPENSES", "tenders"),
        own("ATM", "tenders"), own("LOTTO_PAY", "tenders"),
        own("SCRATCH_PAY", "tenders"), own("CLOSING_CHECK", "deposit"),
        own("TOT_MERCH", formula="TAXABLE_SALES + NON_TAXABLE_SALES",
            source="formula", in_total=False),
        own("TOTAL_IN", formula="SUM_SECTION(IN)", source="formula",
            in_total=False),
        own("TOTAL_OUT", "tenders", formula="SUM_SECTION(OUT)",
            source="formula", in_total=False),
        own("OVER_SHORT", "hidden", formula="TOTAL_OUT - TOTAL_IN",
            source="formula"),
        own("SALES_VS_PURCHASES", "hidden",
            formula="((PAID_OUT_PURCHASES - TOT_MERCH) / TOT_MERCH) * 100",
            source="formula"),
    )
    figures = {
        "opening_balance": cents("20116.00"),
        "taxable_sales": cents("867.30"), "non_taxable_sales": cents("2.25"),
        "sales_tax": cents("71.55"), "fuel_amount": cents("1595.50"),
        "line:MONEY_ORDER": cents("371.00"), "line:LOTTERY": cents("2713.00"),
        "line:LOTTO": cents("86.00"),
        "line:BANK_DEPOSIT": cents("11272.00"), "cards": cents("3388.97"),
        "paid_out_purchases": cents("373.80"), "line:EXPENSES": cents("77.00"),
        "line:ATM": cents("3000.00"), "line:LOTTO_PAY": cents("2.00"),
        "line:SCRATCH_PAY": cents("1400.00"),
        "closing_cash": cents("15803.00"),
    }
    day = work_out(c, figures, previous={"line:CLOSING_CHECK": cents("9500.00")})
    assert day.values["line:OPENING_CHECK"] == 950000
    assert day.values["line:TOTAL_IN"] == cents("35322.60")
    assert day.values["line:TOTAL_OUT"] == cents("35316.77")
    assert day.values["line:OVER_SHORT"] == cents("-5.83")
    # ((373.80 - 869.55) / 869.55) × 100 = -57.01 (a percent).
    assert day.values["line:SALES_VS_PURCHASES"] == cents("-57.01")
    # The carried check counts in Sales; the subtotals do not.
    assert day.totals == {"sales": 950000}


# ── A store's lines and days ────────────────────────────────


def _entry(store_id, day=DAY):
    entry = StoreDailyEntry(store_id=store_id, entry_date=day)
    db.session.add(entry)
    db.session.flush()
    return entry


def test_a_day_works_its_lines_out_and_counts_them(test_store_id):
    with db_session():
        lottery = add_line(db.session, test_store_id, name="Lottery sales",
                           column="sales", user_id=None)
        double = add_line(
            db.session, test_store_id, name="Double lottery", column="sales",
            user_id=None, source="formula", formula="LOTTERY_SALES * 2",
        )
        entry = _entry(test_store_id)
        set_cents(entry, line_key(lottery.id), 1000)
        db.session.commit()
        day = worked_day(db.session, test_store_id, entry)
        assert day.values == {line_key(double.id): 2000}
        assert column_totals(entry, day.totals)["sales"] == 3000
        # Never stored.
        assert column_totals(entry)["sales"] == 1000


def test_a_carried_line_takes_the_previous_day(test_store_id):
    with db_session():
        closing = add_line(db.session, test_store_id, name="Closing check",
                           column="deposit", user_id=None)
        opening = add_line(
            db.session, test_store_id, name="Opening check", column="sales",
            user_id=None, source="carry", carry_from="closing_check",
        )
        before = _entry(test_store_id, date(2026, 9, 12))
        set_cents(before, line_key(closing.id), 9500)
        today = _entry(test_store_id)
        db.session.commit()
        assert worked_day(db.session, test_store_id, today).values == {
            line_key(opening.id): 9500,
        }
        # The first day has nothing before it.
        assert worked_day(db.session, test_store_id, before).values == {
            line_key(opening.id): 0,
        }


def test_a_carried_line_carries_a_typed_line_only(test_store_id):
    with db_session():
        add_line(db.session, test_store_id, name="Twice", column="sales",
                 user_id=None, source="formula", formula="CARDS * 2")
        with pytest.raises(FormulaError, match="typed or register line"):
            add_line(db.session, test_store_id, name="Carry", column="sales",
                     user_id=None, source="carry", carry_from="TWICE")
        with pytest.raises(FormulaError, match="pick the line"):
            add_line(db.session, test_store_id, name="Carry", column="sales",
                     user_id=None, source="carry", carry_from="NOPE")


def test_a_used_line_keeps_its_code_and_cannot_go(test_store_id):
    from api.Modules.StoreBook.Services import StoreBookError
    from api.Modules.StoreBook.Services.lines import delete_line
    with db_session():
        lottery = add_line(db.session, test_store_id, name="Lottery",
                           column="sales", user_id=None)
        add_line(db.session, test_store_id, name="Commission", column="hidden",
                 user_id=None, source="formula", formula="LOTTERY * 0.06")
        key = line_key(lottery.id)
        with pytest.raises(StoreBookError, match="uses the code LOTTERY"):
            update_line(db.session, test_store_id, key, code="LOT",
                        user_id=None)
        with pytest.raises(StoreBookError, match="change that first"):
            delete_line(db.session, test_store_id, key)


def test_a_line_with_figures_cannot_become_a_formula(test_store_id):
    from api.Modules.StoreBook.Services import StoreBookError
    with db_session():
        lottery = add_line(db.session, test_store_id, name="Lottery",
                           column="sales", user_id=None)
        entry = _entry(test_store_id)
        set_cents(entry, line_key(lottery.id), 500)
        db.session.commit()
        with pytest.raises(StoreBookError, match="has to be a new one"):
            update_line(db.session, test_store_id, line_key(lottery.id),
                        source="formula", formula="CARDS", user_id=None)


def test_built_in_lines_keep_their_code():
    from api.Modules.StoreBook.Services import StoreBookError
    with db_session():
        with pytest.raises(StoreBookError, match="keeps its code"):
            update_line(db.session, 1, "cards", code="CC", user_id=None)


# ── Routes ──────────────────────────────────────────────────


URL = "/api/v2/storebook/lines"


def _admin(client, sid):
    """The Admin with the box the platform turns on to set a store up."""
    give_admin_boxes(sid, "custom_fields.update")
    return _h(login_admin(client, sid))


def _seller(sid, rate):
    from api.Modules.DayClose.Services import create_department
    create_department(
        db.session, sid, name="Lottery", department_type="lottery_sell",
        commission_rate=rate, answered=True,
    )
    db.session.commit()


def test_the_routes_add_a_formula_line_and_the_day_shows_it(
    client, test_store_id,
):
    with db_session():
        _flag_on(test_store_id)
        _seller(test_store_id, 0.05)
    h = _admin(client, test_store_id)
    r = client.post(URL, headers=h, json={"name": "Lottery", "column": "sales"})
    assert r.status_code == 200, r.text
    r = client.post(URL, headers=h, json={
        "name": "Lottery commission", "column": "hidden",
        "source": "formula", "formula": "lottery * commission(lottery_sell)",
        "category": "revenue",
    })
    assert r.status_code == 200, r.text
    rows = {x["name"]: x for x in r.json()["lines"]}
    commission = rows["Lottery commission"]
    assert commission["code"] == "LOTTERY_COMMISSION"
    assert commission["column"] == "hidden"
    assert commission["source"] == "formula"
    assert rows["Lottery"]["used_by"] == "Lottery commission"
    assert rows["Cards"]["code"] == "CARDS"
    assert rows["Cards"]["category"] == "tender"
    # The register's Purchases line is the cost of goods (owner,
    # 2026-12-11: the P&L shows gross profit).
    assert rows["Cash purchases"]["category"] == "cogs"

    lottery = rows["Lottery"]["key"]
    r = client.patch(f"/api/v2/storebook/{DAY_ISO}", headers=h,
                     json={"values": {lottery: 100_000}})
    assert r.status_code == 200, r.text
    body = r.json()
    # 1,000.00 × what the store keeps of its lottery, 5 %.
    assert body["values"][commission["key"]] == 5_000
    hidden = next(c for c in body["layout"] if c["column"] == "hidden")
    field = hidden["sections"][0]["fields"][0]
    assert field["worked"] is True
    # A hidden line is in no column's total.
    assert body["totals"]["sales_cents"] == 100_000

    # A worked line cannot be typed.
    r = client.patch(f"/api/v2/storebook/{DAY_ISO}", headers=h,
                     json={"values": {commission["key"]: 5}})
    assert r.status_code == 422
    assert "worked out" in r.json()["detail"]


def test_a_formula_that_does_not_work_out_is_a_422(client, test_store_id):
    with db_session():
        _flag_on(test_store_id)
    h = _admin(client, test_store_id)
    r = client.post(URL, headers=h, json={
        "name": "Broken", "column": "sales", "source": "formula",
        "formula": "CARDS + NOPE",
    })
    assert r.status_code == 422
    assert "NOPE" in r.json()["detail"]
    r = client.post(URL, headers=h, json={
        "name": "Bad code", "column": "sales", "code": "9X",
    })
    assert r.status_code == 422


def test_the_commission_comes_from_the_stores_own_department(client, test_store_id):
    """Never from the type (5 %): that only starts a new department."""
    with db_session():
        _flag_on(test_store_id)
    h = _admin(client, test_store_id)
    client.post(URL, headers=h, json={"name": "Lottery", "column": "sales"})
    rows = client.post(URL, headers=h, json={
        "name": "Commission", "column": "hidden", "source": "formula",
        "formula": "LOTTERY * COMMISSION(lottery_sell)",
    }).json()["lines"]
    by_name = {x["name"]: x["key"] for x in rows}
    body = client.patch(f"/api/v2/storebook/{DAY_ISO}", headers=h, json={
        "values": {by_name["Lottery"]: 271_300},
    }).json()
    assert body["values"][by_name["Commission"]] == 0
    with db_session():
        _seller(test_store_id, 0.06)
    body = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=h).json()
    assert body["values"][by_name["Commission"]] == 16_278   # 2,713.00 × 6 %


def test_a_line_can_be_cost_of_goods(client, test_store_id):
    with db_session():
        _flag_on(test_store_id)
    h = _admin(client, test_store_id)
    r = client.post(URL, headers=h, json={
        "name": "Check purchases", "column": "tenders", "category": "cogs",
    })
    assert r.status_code == 200, r.text
    row = next(x for x in r.json()["lines"] if x["name"] == "Check purchases")
    assert row["category"] == "cogs"
    r = client.patch(f"{URL}/{row['key']}", headers=h, json={"category": "nope"})
    assert r.status_code == 422
