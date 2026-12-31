"""A department's discounts and refunds on lines of their own.

Owner, 2026-12-16 (P17): each department keeps its sales line and may
send its discounts (the register's DiscountAmount + PromotionAmount)
and its refunds (RefundAmount) to their own Daily book lines. The
department's lines always add up to its net sale:

    gross 1,000.00, discounts -50.00, refunds -20.00, net 930.00
    A both apart      sales 1,000.00   discounts -50.00  refunds -20.00
    B discounts only  sales   980.00   discounts -50.00
    C refunds only    sales   950.00                     refunds -20.00
    D neither         sales   930.00   (what every store had before)

Whether the register's ``SalesAmount`` is gross or already net
(Passport's "Calculate Net Sales for MCM and ISM") is read from the
day's MSM totalizer. The figures below are invented; they have the
shape of three days from a register that sends SalesAmount gross.
"""
from datetime import date, time
from types import SimpleNamespace

import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.PosImport.Models import (
    PosMerchandiseCodeMovement, PosMerchandiseMap, PosMiscSummaryMovement,
    PosTaxLevelMovement,
)
from api.Modules.StoreBook.Models import StoreBookAccount
from api.Modules.StoreBook.Services import StoreBookError
from api.Modules.StoreBook.Services.accounts import (
    FOLLOW_TYPE, MERCHANDISE, DepartmentAmounts, department_amounts,
    department_net_cents, mcm_reports_net, save_changes, targets_for,
)
from api.Modules.StoreBook.Services.lines import add_line, delete_line
from api.Modules.StoreBook.Services.register_day import (
    register_day, register_lines,
)
from tests._app import db, db_session
from tests._type_line import ensure_type_line
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import _flag_on, _h, _store

DAY = date(2026, 9, 14)
URL = "/api/v2/storebook/accounts"

GROSS = 100_000
DISCOUNT = -3_000   # DiscountAmount
PROMOTION = -2_000  # PromotionAmount: with DiscountAmount, -50.00
REFUND = -2_000
NET = 93_000
TAX = 7_000


def _mcm(sales, *, discount=0, promotion=0, refund=0):
    return SimpleNamespace(
        sales_amount_cents=sales, discount_amount_cents=discount,
        promotion_amount_cents=promotion, refund_amount_cents=refund,
    )


def _total(cents, begin=time(0, 0)):
    """One report's ``totalizer / sales / sales`` row."""
    return SimpleNamespace(
        begin_date=DAY, begin_time=begin, summary_code="totalizer",
        summary_sub_code="sales", summary_sub_code_modifier="sales",
        summary_amount_cents=cents,
    )


# ── The figures of one department ────────────────────────────


@pytest.mark.parametrize(("discount", "refund", "sales_line"), [
    (True, True, 100_000),   # A: gross
    (True, False, 98_000),   # B: gross less refunds
    (False, True, 95_000),   # C: gross less discounts
    (False, False, 93_000),  # D: the net, as before
])
def test_the_four_cases_always_add_up_to_the_net_sale(discount, refund, sales_line):
    for net_mcm, sales in ((False, GROSS), (True, NET)):
        amounts = department_amounts(_mcm(
            sales, discount=DISCOUNT, promotion=PROMOTION, refund=REFUND,
        ), net_mcm=net_mcm)
        assert amounts == DepartmentAmounts(GROSS, -5_000, -2_000)
        got = amounts.sales_line_cents(discount_apart=discount, refund_apart=refund)
        assert got == sales_line
        lines = got + (-5_000 if discount else 0) + (-2_000 if refund else 0)
        assert lines == amounts.net_cents == NET


def test_discount_amount_is_taken_off_now_beside_promotions():
    """Until now the department's figure left DiscountAmount in."""
    row = _mcm(GROSS, discount=DISCOUNT, promotion=PROMOTION, refund=REFUND)
    assert department_net_cents(row, net_mcm=False) == NET
    assert department_net_cents(_mcm(GROSS, discount=DISCOUNT), net_mcm=False) == 97_000


@pytest.mark.parametrize("net_mcm", [False, True])
def test_a_negative_department_keeps_its_sign(net_mcm):
    amounts = department_amounts(_mcm(-50_000), net_mcm=net_mcm)
    for discount in (True, False):
        for refund in (True, False):
            assert amounts.sales_line_cents(
                discount_apart=discount, refund_apart=refund,
            ) == -50_000
    assert amounts.net_cents == -50_000


# ── Gross or net: the day's MSM totalizer says ───────────────


def test_a_day_whose_sales_and_minus_amounts_make_the_totalizer_is_gross():
    """Promotions, refunds, or neither: SalesAmount plus the day's minus
    amounts is the totalizer, so SalesAmount is gross."""
    # Promotions: 2,150.40 + promotions -2.40 = 2,148.00.
    assert mcm_reports_net(
        [_mcm(215_040, promotion=-240)], [_total(214_800)],
    ) is False
    # Refunds: 1,875.25 + refunds -5.25 = 1,870.00.
    assert mcm_reports_net(
        [_mcm(187_525, refund=-525)], [_total(187_000)],
    ) is False
    # Nothing taken off; either reading is the same.
    assert mcm_reports_net([_mcm(246_010)], [_total(246_010)]) is False


def test_a_register_that_sends_net_sales_is_read_as_net():
    """Passport's "Calculate Net Sales" on: SalesAmount alone is the
    totalizer, so the minus amounts are not taken off a second time."""
    mcm = [_mcm(214_800, promotion=-240), _mcm(0, refund=0)]
    assert mcm_reports_net(mcm, [_total(214_800)]) is True
    assert department_net_cents(mcm[0], net_mcm=True) == 214_800
    # Two closes in one day: each report's total, repeats read once.
    assert mcm_reports_net(
        [_mcm(214_800, promotion=-240)],
        [_total(120_000), _total(120_000), _total(94_800, time(12, 0))],
    ) is True


def test_no_totalizer_or_no_match_keeps_the_gross_reading():
    mcm = [_mcm(214_800, promotion=-240)]
    assert mcm_reports_net(mcm, []) is False
    assert mcm_reports_net(mcm, [_total(1)]) is False


# ── On the Daily book ────────────────────────────────────────


def _header(store_id, seq):
    return dict(
        store_id=store_id, source_file="report.xml",
        report_sequence_number=1, primary_report_period=2,
        secondary_report_period=0, business_date=DAY,
        begin_date=DAY, begin_time=time(0, 0),
        end_date=DAY, end_time=time(23, 59), detail_seq=seq,
    )


def _department(store_id, number, name, kind, *, taxable=True, negative=False):
    dept = Department(
        store_id=store_id, name=name, department_type=kind,
        is_taxable=taxable, is_negative_sales=negative,
    )
    db.session.add(dept)
    db.session.flush()
    db.session.add(PosMerchandiseMap(
        store_id=store_id, merchandise_code=number, department_id=dept.id,
    ))
    ensure_type_line(db.session, store_id, kind, negative=negative)
    return int(dept.id)


def _seed(store_id, *, sales=GROSS, totalizer=NET, payout=None):
    """One department ``1`` (Grocery, taxable merchandise) with its
    discounts and refunds; TLM has them taken off. ``payout`` adds a
    lottery paid out department ``6`` of that (minus) amount."""
    db.session.add(PosMerchandiseCodeMovement(
        **_header(store_id, 1), merchandise_code="1", description="Grocery",
        sales_amount_cents=sales, discount_amount_cents=DISCOUNT,
        promotion_amount_cents=PROMOTION, refund_amount_cents=REFUND,
    ))
    untaxed = 0
    if payout is not None:
        db.session.add(PosMerchandiseCodeMovement(
            **_header(store_id, 2), merchandise_code="6",
            description="Lottery Paid Out", sales_amount_cents=payout,
        ))
        untaxed = payout
        totalizer += payout
    db.session.add(PosTaxLevelMovement(
        **_header(store_id, 1), tax_level_id="101", merchandise_code="0",
        taxable_sales_amount_cents=NET, tax_collected_amount_cents=TAX,
    ))
    db.session.add(PosTaxLevelMovement(
        **_header(store_id, 2), tax_level_id="103", merchandise_code="0",
        taxable_sales_amount_cents=untaxed, tax_collected_amount_cents=0,
    ))
    db.session.add(PosMiscSummaryMovement(
        **_header(store_id, 1), summary_code="totalizer",
        summary_sub_code="sales", summary_sub_code_modifier="sales",
        summary_amount_cents=totalizer,
    ))
    db.session.commit()


def _own(store_id, name, column="sales"):
    line = add_line(db.session, store_id, name=name, column=column, user_id=None)
    db.session.commit()
    return f"line:{line.id}"


def _save(store_id, dept_id, **change):
    out = save_changes(
        db.session, store_id, [{"department_id": dept_id, **change}],
        user_id=None,
    )
    db.session.commit()
    return out


def _sales_total(values, lines):
    return sum(values.get(line, 0) for line in lines)


@pytest.mark.parametrize(("apart", "expect"), [
    ({"discount": True, "refund": True},
     {"sales": 100_000, "discount": -5_000, "refund": -2_000}),
    ({"discount": True, "refund": False},
     {"sales": 98_000, "discount": -5_000, "refund": 0}),
    ({"discount": False, "refund": True},
     {"sales": 95_000, "discount": 0, "refund": -2_000}),
    ({"discount": False, "refund": False},
     {"sales": 93_000, "discount": 0, "refund": 0}),
])
@pytest.mark.parametrize("net_register", [False, True])
def test_a_department_on_a_line_of_its_own(apart, expect, net_register):
    """Grocery put by hand on a Sales line of the store's own, its
    discounts and refunds on two more. Whatever the register's setting,
    the three lines hold the four cases and add up to the net sale."""
    with db_session():
        sid = _store(f"dr-line-{int(net_register)}-{len([v for v in apart.values() if v])}"
                     f"-{int(apart['discount'])}")
        dept = _department(sid, "1", "Grocery", "merchandise")
        sales_line = _own(sid, "Grocery sales")
        discount_line = _own(sid, "Discounts given")
        refund_line = _own(sid, "Refunds given")
        _seed(sid, sales=NET if net_register else GROSS)
        _save(
            sid, dept, line=sales_line, effect=1,
            discount_line=discount_line if apart["discount"] else None,
            refund_line=refund_line if apart["refund"] else None,
        )
        figures = register_day(db.session, sid, DAY)
        assert figures.ready, figures.problem
        values = figures.values
        assert values[sales_line] == expect["sales"]
        if apart["discount"]:
            assert values[discount_line] == expect["discount"]
        else:
            assert discount_line not in values
        if apart["refund"]:
            assert values[refund_line] == expect["refund"]
        else:
            assert refund_line not in values
        assert _sales_total(
            values, (sales_line, discount_line, refund_line),
        ) == NET
        # Taken out of the tax report's taxed total, net: nothing left.
        assert values["taxable_sales"] == 0
        lines = register_lines(db.session, sid)
        assert (discount_line in lines) == apart["discount"]
        assert (refund_line in lines) == apart["refund"]


def test_a_merchandise_department_with_its_own_refund_line_keeps_the_days_total():
    """Merchandise stays in the tax report split (net). Its refunds on
    a line of their own are added back to its Taxable side, so the In
    column still holds what the register sold."""
    with db_session():
        sid = _store("dr-merch")
        dept = _department(sid, "1", "Grocery", "merchandise")
        _seed(sid)
        before = register_day(db.session, sid, DAY).values
        assert before["taxable_sales"] == NET
        refunds = _own(sid, "Refunds given")
        _save(sid, dept, refund_line=refunds)
        after = register_day(db.session, sid, DAY)
        assert after.ready, after.problem
        assert after.values["taxable_sales"] == NET + 2_000
        assert after.values[refunds] == -2_000
        assert after.department_split["taxable_sales"] == NET + 2_000
        # The In column: taxable plus the refunds line, as before.
        assert sum(after.values.values()) == sum(before.values())


def test_a_refund_line_in_tenders_holds_a_plus_figure_and_keeps_in_minus_out():
    with db_session():
        sid = _store("dr-tenders")
        dept = _department(sid, "1", "Grocery", "merchandise")
        _seed(sid)
        refunds = _own(sid, "Refunds paid back", column="tenders")
        _save(sid, dept, refund_line=refunds, discount_line=None)
        values = register_day(db.session, sid, DAY).values
        assert values["taxable_sales"] == NET + 2_000
        assert values[refunds] == 2_000
        # In less Out from this department: its net sale, as before.
        assert values["taxable_sales"] - values[refunds] == NET


def test_a_negative_department_stays_negative():
    """A lottery payout (-500.00) with discount and refund lines set:
    its line holds 500.00 paid out, as before, never flipped."""
    with db_session():
        sid = _store("dr-negative")
        _department(sid, "1", "Grocery", "merchandise")
        payout = _department(
            sid, "6", "Lottery Paid Out", "lottery_cash",
            taxable=False, negative=True,
        )
        _seed(sid, payout=-50_000)
        target = targets_for(
            db.session, sid, [db.session.get(Department, payout)],
        )[payout]
        before = register_day(db.session, sid, DAY).values[target.line]
        discounts = _own(sid, "Discounts given")
        refunds = _own(sid, "Refunds given")
        _save(sid, payout, discount_line=discounts, refund_line=refunds)
        values = register_day(db.session, sid, DAY).values
        assert values[target.line] == before
        assert target.effect * -50_000 == before
        assert values[discounts] == 0 and values[refunds] == 0


def test_a_switched_off_or_deleted_line_leaves_them_in_the_sales():
    with db_session():
        sid = _store("dr-off")
        _flag_on(sid)
        dept = _department(sid, "1", "Grocery", "merchandise")
        sales_line = _own(sid, "Grocery sales")
        _seed(sid)
        # The built-in Refunds line is kept out of the total: never a place.
        with pytest.raises(StoreBookError):
            _save(sid, dept, refund_line="refunds")
        db.session.rollback()
        # Pay-ins starts switched off: the discounts stay in the sales.
        _save(sid, dept, line=sales_line, discount_line="pay_ins")
        values = register_day(db.session, sid, DAY).values
        assert values[sales_line] == NET
        assert "pay_ins" not in values
        # A line the store deletes is in use while a department's
        # refunds go to it.
        refunds = _own(sid, "Refunds given")
        _save(sid, dept, line=sales_line, refund_line=refunds)
        with pytest.raises(StoreBookError):
            delete_line(db.session, sid, refunds)
        db.session.rollback()


# ── Saving ───────────────────────────────────────────────────


def test_only_discounts_apart_keeps_the_department_on_its_type():
    with db_session():
        sid = _store("dr-save")
        dept = _department(sid, "1", "Grocery", "merchandise")
        discounts = _own(sid, "Discounts given")
        changed = _save(sid, dept, discount_line=discounts)
        assert changed == [f"Grocery: discounts to {discounts}"]
        row = db.session.query(StoreBookAccount).filter_by(department_id=dept).one()
        assert (row.line, row.discount_line, row.refund_line) == (
            FOLLOW_TYPE, discounts, None)
        target = targets_for(
            db.session, sid, [db.session.get(Department, dept)],
        )[dept]
        assert (target.line, target.discount_line) == (MERCHANDISE, discounts)

        # A change that leaves the field out keeps it.
        _save(sid, dept, line="merchandise")
        assert db.session.query(StoreBookAccount).one().discount_line == discounts
        # Back in the sales: no row at all, the type decides.
        assert _save(sid, dept, discount_line=None) == [
            "Grocery: discounts to sales"]
        assert db.session.query(StoreBookAccount).count() == 0
        with pytest.raises(StoreBookError):
            _save(sid, dept, discount_line="line:999999")


def test_the_page_shows_and_saves_the_two_lines(client, test_store_id):
    with db_session():
        _flag_on(test_store_id)
        dept = _department(test_store_id, "1", "Grocery", "merchandise")
        discounts = _own(test_store_id, "Discounts given")
        refunds = _own(test_store_id, "Refunds paid back", column="tenders")
        _seed(test_store_id)
    h = _h(login_admin(client, test_store_id))
    body = client.get(URL, headers=h).json()
    grocery = {d["name"]: d for d in body["departments"]}["Grocery"]
    assert (grocery["discount_line"], grocery["refund_line"]) == (None, None)
    assert grocery["last_amount_cents"] == NET
    assert grocery["last_discount_cents"] == -5_000
    assert grocery["last_refund_cents"] == -2_000

    r = client.put(URL, headers=h, json={"departments": [
        {"department_id": dept, "line": None,
         "discount_line": discounts, "refund_line": refunds},
    ]})
    assert r.status_code == 200, r.text
    body = r.json()
    grocery = {d["name"]: d for d in body["departments"]}["Grocery"]
    assert (grocery["discount_line"], grocery["refund_line"]) == (discounts, refunds)
    assert grocery["line"] == "merchandise"
    values = body["last_close"]["values"]
    assert values[discounts] == -5_000
    assert values[refunds] == 2_000
    assert values["taxable_sales"] == GROSS

    bad = client.put(URL, headers=h, json={"departments": [
        {"department_id": dept, "refund_line": "closing_cash"},
    ]})
    assert bad.status_code == 422
