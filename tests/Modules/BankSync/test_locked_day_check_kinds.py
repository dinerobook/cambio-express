"""A check the bank clears may book on a locked day (owner, 2026-11-30)
— BankSync INVARIANTS rule 3, DailyBook INVARIANTS "Lock rules".

A check purchase, check expense or check payroll never moves the cash
drawer, so with `pl_transactions` on the bank row that clears it books
on (or comes off) the locked day it belongs to. The day's cash,
over/short and opening balance stay exactly as closed, and the day
stays locked. A cash kind is still refused, and so is everything with
the switch off.
"""
from datetime import date, datetime

import pytest

from tests._app import db, db_session
from tests.Modules.BankSync.test_bank_to_books import (
    _login, _report, _seed_account, _seed_txn,
)
from tests.Modules.Monthly.test_transactions_ledger import _flags

DAY = date(2026, 5, 6)


def _locked_day(store_id):
    """A closed day with cash on it, then locked. Returns the stored
    (over_short, forward_balance) as locked."""
    from api.Modules.DailyBook.Services import ensure_daily_report, lock_report
    with db_session():
        rpt = ensure_daily_report(db.session, store_id, DAY)
        rpt.taxable_sales = 300.0
        rpt.safe_balance = 250.0
        db.session.commit()
        lock_report(db.session, store_id, DAY)
        db.session.commit()
        rpt = _report(store_id, DAY)
        return rpt.over_short, rpt.forward_balance


def _categorize(client, tid, kind, headers):
    return client.post(
        f"/api/v2/bank/transactions/{tid}/categorize",
        json={"target_kind": kind}, headers=headers,
    )


@pytest.mark.parametrize("kind,column", [
    ("check_expense", "check_expense"),
    ("check_purchase", "check_purchases"),
    ("payroll_check", "payroll_check"),
])
def test_a_check_books_on_a_locked_day_without_moving_its_cash(
    client, test_store_id, kind, column,
):
    sid = test_store_id
    _flags(sid)
    over_short, opening = _locked_day(sid)
    with db_session():
        tid = _seed_txn(sid, _seed_account(sid), amount_cents=-12_500,
                        posted_at=datetime(2026, 5, 6, 10))
    resp = _categorize(client, tid, kind, _login(client, sid))
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["transaction"]["booked_on"] == "2026-05-06"
    with db_session():
        rpt = _report(sid, DAY)
        assert rpt.locked_at is not None
        assert abs(getattr(rpt, column) - 125.0) < 0.005
        assert rpt.over_short == over_short
        assert rpt.forward_balance == opening
        assert abs(rpt.computed_over_short - over_short) < 0.005


def test_a_cash_kind_is_still_refused_on_a_locked_day(client, test_store_id):
    sid = test_store_id
    _flags(sid)
    _locked_day(sid)
    with db_session():
        tid = _seed_txn(sid, _seed_account(sid), amount_cents=-4_000)
    resp = _categorize(client, tid, "cash_expense", _login(client, sid))
    assert resp.status_code == 409
    assert resp.get_json()["detail"]["code"] == "daily_book_locked"
    with db_session():
        assert _report(sid, DAY).cash_expense == 0


def test_a_stored_off_changes_nothing_the_check_still_books(client, test_store_id):
    """The P&L Transactions tab is permanent (owner, 2026-12-16): a
    store whose old switch row says off gets the check carve-out too."""
    sid = test_store_id
    _flags(sid, pl=False)
    _locked_day(sid)
    with db_session():
        tid = _seed_txn(sid, _seed_account(sid), amount_cents=-4_000)
    resp = _categorize(client, tid, "check_expense", _login(client, sid))
    assert resp.status_code == 200, resp.get_json()
    with db_session():
        assert abs(_report(sid, DAY).check_expense - 40.0) < 0.005


def test_a_check_line_comes_off_a_locked_day_too(client, test_store_id):
    """Untagging or re-tagging takes the check line back off; a cash
    line put there instead is still refused."""
    sid = test_store_id
    _flags(sid)
    _locked_day(sid)
    with db_session():
        tid = _seed_txn(sid, _seed_account(sid), amount_cents=-4_000)
    headers = _login(client, sid)
    assert _categorize(client, tid, "check_expense", headers).status_code == 200
    # check expense → check purchase: both check kinds, allowed.
    assert _categorize(client, tid, "check_purchase", headers).status_code == 200
    with db_session():
        rpt = _report(sid, DAY)
        assert rpt.check_expense == 0 and abs(rpt.check_purchases - 40.0) < 0.005
    # check purchase → cash expense: the new line moves cash, refused.
    assert _categorize(client, tid, "cash_expense", headers).status_code == 409
    resp = client.post(f"/api/v2/bank/transactions/{tid}/uncategorize", headers=headers)
    assert resp.status_code == 200
    with db_session():
        assert _report(sid, DAY).check_purchases == 0


def test_a_cash_line_already_on_a_locked_day_still_cannot_leave(client, test_store_id):
    from api.Modules.DailyBook.Services import lock_report
    sid = test_store_id
    _flags(sid)
    with db_session():
        tid = _seed_txn(sid, _seed_account(sid), amount_cents=-4_000)
    headers = _login(client, sid)
    assert _categorize(client, tid, "cash_expense", headers).status_code == 200
    with db_session():
        lock_report(db.session, sid, DAY)
        db.session.commit()
    assert _categorize(client, tid, "check_expense", headers).status_code == 409
    with db_session():
        assert abs(_report(sid, DAY).cash_expense - 40.0) < 0.005


def test_a_rule_books_a_check_on_a_locked_day(test_store_id):
    from api.Modules.BankSync.Models import BankRule, BankTransaction
    from api.Modules.BankSync.Services.applier import apply_rule_to_existing
    sid = test_store_id
    _flags(sid)
    _locked_day(sid)
    with db_session():
        a = _seed_account(sid)
        tid = _seed_txn(sid, a, amount_cents=-9_900, description="CHECK 1042")
        rule = BankRule(store_id=sid, desc_match_type="contains",
                        desc_match_value="CHECK", target_kind="check_expense",
                        auto_post=True, enabled=True, priority=10)
        db.session.add(rule)
        db.session.commit()
        rep = apply_rule_to_existing(db.session, rule)
        db.session.commit()
        assert (rep.tagged, rep.booked, rep.locked_skipped) == (1, 1, 0)
        assert db.session.get(BankTransaction, tid).daily_line_item_id is not None
        assert abs(_report(sid, DAY).check_expense - 99.0) < 0.005


def test_accept_on_the_transactions_tab_books_a_check_on_a_locked_day(
    client, test_store_id,
):
    """The owner's case: a cleared payroll check suggested from history
    on the Monthly P&L's Transactions tab, its day already closed."""
    sid = test_store_id
    _flags(sid)
    _locked_day(sid)
    with db_session():
        a = _seed_account(sid)
        _seed_txn(sid, a, amount_cents=-80_000, description="CHECK PAYROLL ANA",
                  posted_at=datetime(2026, 4, 6, 10), category_slug="payroll_check")
        tid = _seed_txn(sid, a, amount_cents=-80_000, description="CHECK PAYROLL ANA",
                        posted_at=datetime(2026, 5, 6, 10))
    resp = client.post(
        "/api/v2/monthly/2026/5/transactions/accept",
        json={"txn_ids": [tid]}, headers=_login(client, sid),
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["accepted"] == 1 and body["locked"] == 0
    with db_session():
        assert abs(_report(sid, DAY).payroll_check - 800.0) < 0.005
