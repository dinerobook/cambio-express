"""The Monthly P&L is the money services' statement (owner, 2026-12-30:
two modules): the Retail Daily book is on the Retail P&L alone.

Each test is a row of ``api/Modules/RetailPL/SCENARIOS.md``."""
from __future__ import annotations

from datetime import date, datetime

from tests._app import db, db_session
from tests._expenses import Page, new_shop
from tests._modules import set_store_modules, turn_on_retail

MONTH = "/api/v2/monthly/2026/11"


def _msb_days(store_id):
    from api.Modules.DailyBook.Models import DailyReport, MoneyTransferSummary
    with db_session():
        db.session.add_all([
            DailyReport(
                store_id=store_id, report_date=date(2026, 11, 3),
                taxable_sales=900.0, cash_purchases=120.0, cash_expense=30.0,
                check_cashing_fees=12.0),
            DailyReport(
                store_id=store_id, report_date=date(2026, 11, 4),
                taxable_sales=100.0),
            MoneyTransferSummary(
                store_id=store_id, report_date=date(2026, 11, 3),
                company="Intermex", amount=1_000.0, fees=20.0, federal_tax=10.0),
        ])
        db.session.commit()


def _retail_days(store_id):
    from api.Modules.StoreBook.Models import StoreDailyEntry
    with db_session():
        # One on an MSB day, one on a day with no MSB sheet.
        for day in (date(2026, 11, 4), date(2026, 11, 20)):
            db.session.add(StoreDailyEntry(
                store_id=store_id, entry_date=day,
                taxable_sales_cents=500_000, paid_out_purchases_cents=200_000,
                typed_zeros="paid_out_purchases"))
        db.session.commit()


def _bank_fee(store_id):
    from api.Modules.BankSync.Models import BankTransaction, StripeBankAccount
    with db_session():
        account = StripeBankAccount(
            store_id=store_id, stripe_account_id=f"fca_apart_{store_id}",
            institution_name="Bank", last4="1234", enabled=True)
        db.session.add(account)
        db.session.flush()
        db.session.add(BankTransaction(
            store_id=store_id, stripe_bank_account_id=account.id,
            stripe_transaction_id=f"txn_apart_{store_id}", amount_cents=-4_500,
            description="SQUARE", category_slug="pl_credit_card_fees",
            posted_at=datetime(2026, 11, 9, 9), status="posted"))
        db.session.commit()


def _said(page):
    report = page.client.get(MONTH, headers=page.headers)
    ledger = page.client.get(
        f"{MONTH}/transactions?per_page=200", headers=page.headers)
    months = page.client.get("/api/v2/monthly/months", headers=page.headers)
    year = page.client.get(
        "/api/v2/monthly/range?from=2026-11-01&to=2026-11-30", headers=page.headers)
    out = []
    for answer in (report, ledger, months, year):
        assert answer.status_code == 200, answer.text
        out.append(answer.json())
    return out


def test_the_retail_book_is_not_on_the_monthly_pl(client):
    store_id = new_shop("msb_hybrid")
    turn_on_retail(store_id)
    page = Page(client, store_id)
    _msb_days(store_id)
    _bank_fee(store_id)
    before = _said(page)
    assert before[0]["report"]["taxable_sales"] == 1_000.0
    assert before[0]["report"]["days_entered"] == 2
    _retail_days(store_id)
    assert _said(page) == before
    pl = page.pl()
    assert (pl["sales_cents"], pl["cost_cents"]) == (1_000_000, 400_000)
    # A month only the Retail book has is no month of the Monthly P&L.
    from api.Modules.StoreBook.Models import StoreDailyEntry
    with db_session():
        db.session.add(StoreDailyEntry(
            store_id=store_id, entry_date=date(2026, 9, 5),
            taxable_sales_cents=100_00))
        db.session.commit()
    assert _said(page)[2] == before[2]
    assert client.get(
        "/api/v2/monthly/2026/9", headers=page.headers).status_code == 404


def test_a_money_services_month_does_not_move(client):
    """No Retail at all: every figure the hand count of its own book and
    bank, and Retail switched on moves none of them."""
    store_id = new_shop("msb_hybrid")
    page = Page(client, store_id)
    _msb_days(store_id)
    _bank_fee(store_id)
    said = _said(page)
    report = said[0]["report"]
    assert (report["taxable_sales"], report["cash_purchases"]) == (1_000.0, 120.0)
    assert (report["cash_expenses"], report["credit_card_fees"]) == (30.0, 45.0)
    assert report["check_cashing_fees"] == 12.0
    assert report["total_income"] == 1_000.0 + 12.0
    assert report["total_expenses"] == 120.0 + 30.0 + 45.0
    set_store_modules(store_id, "module_day_close", "module_price_book")
    assert _said(page) == said
