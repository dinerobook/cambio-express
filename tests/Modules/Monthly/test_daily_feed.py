"""Monthly P&L fed live from the daily books.

The reported bug: the P&L stayed empty for a month full of daily
book entries until someone opened Edit and pressed Save, and even
then it went stale on the next daily edit. These tests pin the fix
(INVARIANTS.md "Daily feed"):

* one day in either daily book is enough for the month to read;
* every figure is live — a day entered after a save shows without a
  re-save, and the GET never writes;
* a line the daily books have a figure for reads it (read-only,
  listed in `daily_fed`); a line they are silent on keeps what was
  typed; the bank feed still wins over both;
* a saved month with no daily entries keeps its saved figures;
* access and store isolation are unchanged.
"""
from datetime import date, datetime

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client


Y, M = 2026, 10


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _get(client, store_id, year=Y, month=M):
    return client.get(
        f"/api/v2/monthly/{year}/{month}",
        headers=_h(login_admin(client, store_id)),
    )


def _put(client, store_id, body, year=Y, month=M):
    return client.put(
        f"/api/v2/monthly/{year}/{month}", json=body,
        headers=_h(login_admin(client, store_id)),
    )


def _msb_day(store_id, d, **fields):
    from api.Modules.DailyBook.Models import DailyReport
    with db_session():
        db.session.add(DailyReport(store_id=store_id, report_date=d, **fields))
        db.session.commit()


def _store_day(store_id, d, **fields):
    from api.Modules.StoreBook.Models import StoreDailyEntry
    with db_session():
        db.session.add(StoreDailyEntry(store_id=store_id, entry_date=d, **fields))
        db.session.commit()


def _service(store_id, d, service, fees, company="Intermex", amount=100.0):
    from api.Modules.DailyBook.Models import MoneyServiceSummary
    with db_session():
        db.session.add(MoneyServiceSummary(
            store_id=store_id, report_date=d, company=company,
            service=service, amount=amount, fees=fees,
        ))
        db.session.commit()


def _transfers(store_id, d, fees, company="Intermex", amount=1000.0):
    from api.Modules.DailyBook.Models import MoneyTransferSummary
    with db_session():
        db.session.add(MoneyTransferSummary(
            store_id=store_id, report_date=d, company=company,
            amount=amount, fees=fees, federal_tax=10.0,
        ))
        db.session.commit()


def _saved_rows(store_id):
    from api.Modules.Monthly.Models import MonthlyFinancial
    with db_session():
        return db.session.query(MonthlyFinancial).filter_by(
            store_id=store_id,
        ).count()


# ── The reported bug: one day is enough ─────────────────────


def test_one_daily_book_day_shows_a_pl_without_saving(client, test_store_id):
    _msb_day(test_store_id, date(Y, M, 3),
             taxable_sales=500.0, cash_expense=40.0, check_cashing_fees=25.0)

    resp = _get(client, test_store_id)

    assert resp.status_code == 200, resp.text
    r = resp.get_json()["report"]
    assert r["saved"] is False and r["id"] is None
    assert r["days_entered"] == 1
    assert r["taxable_sales"] == 500.0
    assert r["check_cashing_fees"] == 25.0
    assert r["cash_expenses"] == 40.0
    assert r["total_income"] == 525.0
    assert r["total_expenses"] == 40.0
    assert r["net_profit"] == 485.0
    assert "taxable_sales" in r["daily_fed"]
    # Reading is a pure read: nothing was stored.
    assert _saved_rows(test_store_id) == 0


def test_a_month_with_nothing_in_it_is_still_404(client, test_store_id):
    _msb_day(test_store_id, date(Y, M - 1, 3), taxable_sales=1.0)
    resp = _get(client, test_store_id)
    assert resp.status_code == 404


def test_the_month_picker_lists_months_with_daily_entries(
    client, test_store_id,
):
    _msb_day(test_store_id, date(2026, 8, 30), taxable_sales=1.0)
    _store_day(test_store_id, date(2026, 9, 2), taxable_sales=1.0)
    _put(client, test_store_id, {"notes": "saved"}, year=2026, month=6)

    body = client.get(
        "/api/v2/monthly/months",
        headers=_h(login_admin(client, test_store_id)),
    ).get_json()

    pairs = [(m["year"], m["month"]) for m in body["months"]]
    assert pairs == [(2026, 9), (2026, 8), (2026, 6)]


# ── Live: entries after a save show without a re-save ───────


def test_a_day_entered_after_saving_shows_without_resaving(
    client, test_store_id,
):
    _msb_day(test_store_id, date(Y, M, 1), cash_purchases=100.0)
    assert _put(client, test_store_id, {"credit_card_fees": 30.0}).status_code == 200

    _msb_day(test_store_id, date(Y, M, 2), cash_purchases=50.0,
             taxable_sales=900.0)
    r = _get(client, test_store_id).get_json()["report"]

    assert r["saved"] is True and r["id"] is not None
    assert r["cash_purchases"] == 150.0
    assert r["taxable_sales"] == 900.0
    # The typed line the daily book cannot know is untouched.
    assert r["credit_card_fees"] == 30.0
    assert r["total_expenses"] == 180.0
    assert r["days_entered"] == 2


# ── Which book feeds which line ─────────────────────────────


def test_store_daily_book_feeds_sales_and_purchases(
    client, test_store_id,
):
    """Since 2026-12-10 the retail Daily book keeps only the register's
    own lines: its sales and its payouts (Purchases) reach the P&L, the
    rest of a store's money comes from its own lines (Retail P&L)."""
    _store_day(test_store_id, date(Y, M, 4),
               taxable_sales=1200.0, non_taxable_sales=300.0,
               paid_out_purchases=80.0, cards=500.0, closing_cash=900.0)

    r = _get(client, test_store_id).get_json()["report"]

    assert r["taxable_sales"] == 1200.0
    assert r["non_taxable"] == 300.0
    assert r["cash_purchases"] == 80.0
    for line in ("cash_expenses", "check_purchases", "check_expenses",
                 "check_payroll", "check_cashing_fees"):
        assert r[line] == 0.0, line


def test_both_books_on_one_day_add_up(client, test_store_id):
    _msb_day(test_store_id, date(Y, M, 5), taxable_sales=100.0)
    _store_day(test_store_id, date(Y, M, 5), taxable_sales=250.0)
    r = _get(client, test_store_id).get_json()["report"]
    assert r["taxable_sales"] == 350.0
    assert r["days_entered"] == 1


def test_services_box_fees_feed_their_lines(client, test_store_id):
    d = date(Y, M, 6)
    _msb_day(test_store_id, d, money_order_fees=2.0)
    _service(test_store_id, d, "bill_payment", 3.0)
    _service(test_store_id, d, "top_up", 1.5)
    _service(test_store_id, d, "recharge", 1.0)
    _service(test_store_id, d, "money_order", 4.0)
    _transfers(test_store_id, d, 12.0)
    _transfers(test_store_id, d, 8.0, company="Maxi")

    r = _get(client, test_store_id).get_json()["report"]

    # Bill pay and top-ups are paid inside the commission the bank
    # receives, so the daily book's fees never count as well (owner,
    # 2026-12-23).
    assert r["bill_payment_charge"] == r["phone_recargas"] == 0.0
    assert r["money_order_fees"] == 6.0
    # Amounts and federal tax pass through, and money transfer fees
    # come back as next month's commission deposit — not income here.
    assert "money_transfer_fees" not in r
    assert r["total_income"] == 6.0
    assert {"money_order_fees", "cash_purchases"} <= set(r["daily_fed"])
    assert not {"bill_payment_charge", "phone_recargas"} & set(r["daily_fed"])


def test_commission_lines_count_only_what_a_person_types(client, test_store_id):
    """The daily book's bill pay / top-up / Boost fees are never income
    on their own, saved copy included; a person's figure still wins."""
    from api.Modules.Monthly.Models import MonthlyFinancial
    d = date(Y, M, 6)
    _msb_day(test_store_id, d, boost_mobile=9.0)
    _service(test_store_id, d, "bill_payment", 3.0)
    with db_session():
        # What a save copied before the rule.
        db.session.add(MonthlyFinancial(
            store_id=test_store_id, year=Y, month=M,
            boost_mobile=9.0, bill_payment_charge=3.0))
        db.session.commit()
    r = _get(client, test_store_id).get_json()["report"]
    assert r["boost_mobile"] == r["bill_payment_charge"] == r["total_income"] == 0.0

    resp = _put(client, test_store_id, {"figures": {"bill_payment_charge": 40.0}})
    assert resp.status_code == 200, resp.text
    r = resp.get_json()["report"]
    assert r["bill_payment_charge"] == r["total_income"] == 40.0
    assert "bill_payment_charge" in r["own_lines"]


def test_a_month_with_no_daily_book_keeps_its_typed_bill_pay(client, test_store_id):
    resp = _put(client, test_store_id, {"bill_payment_charge": 25.0})
    assert resp.status_code == 200, resp.text
    assert resp.get_json()["report"]["total_income"] == 25.0


def test_other_months_and_other_stores_do_not_leak_in(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Other", slug="feed-other", email="o@x.com",
                      plan="basic")
        db.session.add(other); db.session.commit()
        other_id = other.id
    _msb_day(test_store_id, date(Y, M, 7), taxable_sales=10.0)
    _msb_day(test_store_id, date(Y, M + 1, 1), taxable_sales=999.0)
    _msb_day(other_id, date(Y, M, 7), taxable_sales=5000.0)
    _store_day(other_id, date(Y, M, 7), paid_out_purchases=5000.0)

    r = _get(client, test_store_id).get_json()["report"]

    assert r["taxable_sales"] == 10.0
    assert r["cash_purchases"] == 0.0


# ── Typed values, the bank feed and old months ──────────────


def test_a_typed_line_stands_until_the_daily_book_has_a_figure(
    client, test_store_id,
):
    _msb_day(test_store_id, date(Y, M, 8), cash_purchases=10.0)
    _put(client, test_store_id, {"taxable_sales": 7000.0, "non_taxable": 50.0})

    r = _get(client, test_store_id).get_json()["report"]
    assert r["taxable_sales"] == 7000.0
    assert "taxable_sales" not in r["daily_fed"]

    _msb_day(test_store_id, date(Y, M, 9), taxable_sales=640.0)
    r = _get(client, test_store_id).get_json()["report"]
    assert r["taxable_sales"] == 640.0
    assert "taxable_sales" in r["daily_fed"]
    assert r["non_taxable"] == 50.0


def test_a_stale_value_for_a_daily_fed_line_is_not_stored_as_typed(
    client, test_store_id,
):
    from api.Modules.Monthly.Models import MonthlyFinancial
    _msb_day(test_store_id, date(Y, M, 10), taxable_sales=640.0,
             cash_expense=12.0)

    resp = _put(client, test_store_id, {"taxable_sales": 1.0, "other_taxes": 9.0})

    assert resp.status_code == 200
    assert resp.get_json()["report"]["taxable_sales"] == 640.0
    with db_session():
        row = db.session.query(MonthlyFinancial).filter_by(
            store_id=test_store_id, year=Y, month=M,
        ).one()
        # Neither the stale 1.00 nor the daily books' sum (read live).
        assert float(row.taxable_sales) == 0.0
        assert float(row.cash_expenses) == 12.0
        assert float(row.other_taxes) == 9.0


def test_bank_feed_still_wins_over_the_daily_book(client, test_store_id):
    from api.Modules.BankSync.Models import BankTransaction, StripeBankAccount
    _msb_day(test_store_id, date(Y, M, 11), rebates_commissions=40.0)
    with db_session():
        a = StripeBankAccount(
            store_id=test_store_id, stripe_account_id="fcacc_feed",
            institution_name="Bank", last4="0230", enabled=True,
        )
        db.session.add(a); db.session.flush()
        db.session.add(BankTransaction(
            store_id=test_store_id, stripe_bank_account_id=a.id,
            stripe_transaction_id="txn_feed_1", amount_cents=15_000,
            description="REBATE", category_slug="pl_rebates_commissions",
            posted_at=datetime(Y, M, 12, 9), status="posted",
        ))
        db.session.commit()

    r = _get(client, test_store_id).get_json()["report"]

    assert r["rebates_commissions"] == 150.0
    assert "rebates_commissions" in r["bank_locked"]
    assert "rebates_commissions" not in r["daily_fed"]


def test_a_saved_month_without_daily_entries_keeps_its_figures(
    client, test_store_id,
):
    """A month saved before the daily book was used: its stored
    purchases / expenses must not read as zero now."""
    from api.Modules.Monthly.Models import MonthlyFinancial
    with db_session():
        db.session.add(MonthlyFinancial(
            store_id=test_store_id, year=2025, month=3,
            taxable_sales=900.0, cash_expenses=120.0, cash_payroll=300.0,
        ))
        db.session.commit()

    r = _get(client, test_store_id, year=2025, month=3).get_json()["report"]

    assert r["cash_expenses"] == 120.0
    assert r["cash_payroll"] == 300.0
    assert r["days_entered"] == 0
    assert r["daily_fed"] == []
    assert r["net_profit"] == 480.0


def test_an_invoice_alone_does_not_empty_a_saved_month(client, test_store_id):
    """A vendor paid from the register's cash made the day's only sheet:
    nobody kept that day, so the typed figures stay, saved again too."""
    from api.Modules.Monthly.Models import MonthlyFinancial
    from api.Modules.StoreBook.Models import StoreDailyEntry
    with db_session():
        db.session.add(MonthlyFinancial(
            store_id=test_store_id, year=2025, month=3,
            cash_purchases=700.0, cash_expenses=120.0, cash_payroll=300.0,
        ))
        db.session.add(StoreDailyEntry(
            store_id=test_store_id, entry_date=date(2025, 3, 4),
            paid_out_purchases_cents=10_000,
        ))
        db.session.commit()

    for _ in range(2):
        r = _get(client, test_store_id, year=2025, month=3).get_json()["report"]
        assert (r["days_entered"], r["daily_fed"]) == (0, [])
        assert (r["cash_purchases"], r["cash_expenses"], r["cash_payroll"]) == (
            700.0, 120.0, 300.0)
        _put(client, test_store_id, {"notes": "seen"}, year=2025, month=3)

    # With a day somebody kept, both books are read again.
    _store_day(test_store_id, date(2025, 3, 5), taxable_sales=50.0)
    r = _get(client, test_store_id, year=2025, month=3).get_json()["report"]
    assert (r["days_entered"], r["cash_purchases"]) == (1, 100.0)


def test_a_month_of_invoices_alone_is_not_on_the_list(test_store_id):
    from api.Modules.Monthly.Services import months_with_daily_entries
    from api.Modules.StoreBook.Models import StoreDailyEntry
    with db_session():
        db.session.add(StoreDailyEntry(
            store_id=test_store_id, entry_date=date(2025, 3, 4),
            paid_out_purchases_cents=10_000,
        ))
        db.session.commit()
        assert months_with_daily_entries(db.session, test_store_id) == set()
        db.session.query(StoreDailyEntry).update({"notes": "Closed early"})
        db.session.commit()
        assert months_with_daily_entries(
            db.session, test_store_id) == {(2025, 3)}


# ── Access ──────────────────────────────────────────────────


def test_employee_without_monthly_read_is_refused(test_store_id):
    _msb_day(test_store_id, date(Y, M, 13), taxable_sales=10.0)
    c, jwt = make_employee_client(test_store_id)
    resp = c.get(f"/api/v2/monthly/{Y}/{M}", headers=_h(jwt))
    assert resp.status_code == 403
    resp = c.get("/api/v2/monthly/months", headers=_h(jwt))
    assert resp.status_code == 403


def test_employee_granted_monthly_read_sees_the_live_month(
    client, test_store_id,
):
    from tests.Modules.Admin.test_access_roles import (
        _assign, _create_role, _matrix,
    )
    _msb_day(test_store_id, date(Y, M, 14), taxable_sales=10.0)
    c, jwt = make_employee_client(test_store_id, username_suffix="bookkeeper")
    from api.Modules.Tenancy.Models import User
    with db_session():
        uid = db.session.query(User).filter(
            User.username.like("bookkeeper_%"),
        ).one().id
    role = _create_role(client, test_store_id, "Books", _matrix(monthly=["read"]))
    _assign(client, test_store_id, uid, role["id"])

    from tests.conftest import login_employee
    with db_session():
        username = db.session.get(User, uid).username
    resp = c.get(f"/api/v2/monthly/{Y}/{M}",
                 headers=_h(login_employee(c, test_store_id, username)))
    assert resp.status_code == 200
    assert resp.get_json()["report"]["taxable_sales"] == 10.0


@pytest.mark.parametrize("path", [f"/api/v2/monthly/{Y}/{M}", "/api/v2/monthly/months"])
def test_superadmin_is_refused(client, path):
    from tests.conftest import login_superadmin
    resp = client.get(path, headers=_h(login_superadmin(client)))
    assert resp.status_code == 403


# ── Over/short is income (owner's rule, 2026-10-21) ──────────


def test_daily_over_short_is_income(client, test_store_id):
    """The drawer's over/short comes from the daily book and counts
    as income: an over adds, a short takes back."""
    _msb_day(test_store_id, date(Y, M, 3), taxable_sales_cents=100000,
             over_short_cents=4000, safe_balance_cents=50000)
    _msb_day(test_store_id, date(Y, M, 4), over_short_cents=-1500,
             forward_balance_cents=50000, safe_balance_cents=50000)
    r = _get(client, test_store_id).get_json()["report"]
    assert r["over_short"] == 25.0
    assert "over_short" in r["daily_fed"]
    assert r["total_income"] == 1025.0
    assert r["total_expenses"] == 0.0
    assert r["net_profit"] == 1025.0


def test_typed_over_short_stands_until_the_daily_book_has_one(
    client, test_store_id,
):
    """2b rule: with no daily over/short the typed figure is used
    (and is income); once the days carry one it wins, read-only."""
    assert _put(client, test_store_id, {"over_short": 30.0}).status_code == 200
    _msb_day(test_store_id, date(Y, M, 5), taxable_sales_cents=10000,
             forward_balance_cents=40000)
    r = _get(client, test_store_id).get_json()["report"]
    assert r["over_short"] == 30.0
    assert "over_short" not in r["daily_fed"]
    assert r["total_income"] == 130.0

    _msb_day(test_store_id, date(Y, M, 6), over_short_cents=700,
             safe_balance_cents=50000)
    r = _get(client, test_store_id).get_json()["report"]
    assert r["over_short"] == 7.0
    assert "over_short" in r["daily_fed"]
    assert r["total_income"] == 107.0


# ── Returned check line is always the workflow's live figure ──


def test_a_stale_saved_returned_check_figure_is_not_shown(
    client, test_store_id,
):
    """The reported bug: a month saved under the old rule (full
    paybacks counted as a gain) carried -11,579.75. The workflow now
    says 0 for a full payback, and the P&L must show 0 — not fall
    back to the stale stored figure."""
    from api.Modules.Monthly.Models import MonthlyFinancial
    from api.Modules.ReturnChecks.Models import ReturnCheck, ReturnCheckPayment
    with db_session():
        db.session.add(MonthlyFinancial(
            store_id=test_store_id, year=Y, month=M,
            taxable_sales=500.0, return_check_gl=-11579.75,
        ))
        rc = ReturnCheck(
            store_id=test_store_id, bounced_on=date(Y, M, 2),
            customer_name="C", amount=11579.75, status="recovered",
            status_changed_on=date(Y, M, 9),
        )
        db.session.add(rc)
        db.session.flush()
        db.session.add(ReturnCheckPayment(
            return_check_id=rc.id, amount=11579.75, paid_on=date(Y, M, 9),
        ))
        db.session.commit()
    r = _get(client, test_store_id).get_json()["report"]
    assert r["return_check_gl"] == 0.0
    assert r["total_expenses"] == 0.0
    assert r["net_profit"] == 500.0
