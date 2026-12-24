"""Money that moved on one side only by a given day (`tally_sides.py`):
each kind has the sign that puts it back, it leaves the list once both
sides are in, and a bank row nobody answered is asked about, not
guessed."""
from datetime import date, datetime

from tests._app import db, db_session
from tests.Modules.Monthly.test_transactions_ledger import _account, _bank, _entry, _flags

START, END = date(2026, 11, 1), date(2026, 11, 30)


def _match(sid, txn, entry, state="matched"):
    from api.Modules.BankSync.Models import BankDailyMatch
    with db_session():
        db.session.add(BankDailyMatch(
            store_id=sid, bank_transaction_id=txn, daily_line_item_id=entry, state=state))
        db.session.commit()


def _transit(sid, as_of=END, since=START):
    from api.Modules.Monthly.Services.tally_sides import in_transit
    with db_session():
        return in_transit(db.session, sid, as_of, since=since)


def _asks(sid, as_of=END):
    from api.Modules.Monthly.Services.tally_sides import asks
    with db_session():
        return asks(db.session, sid, as_of, since=START)


def test_each_kind_is_put_back_with_its_own_sign(test_store_id):
    sid = test_store_id
    for kind in ("check_deposit", "from_bank", "check_purchase", "check_expense",
                 "payroll_check"):
        _entry(sid, END, kind, 100.01)
    # The office is the store's own cash; cash spent has no bank side.
    _entry(sid, END, "drop", 500.0)
    _entry(sid, END, "cash_expense", 20.0)
    got = {s.kind: s.cents for s in _transit(sid)}
    assert got == {"check_deposit": 10001, "from_bank": -10001, "check_purchase": -10001,
                   "check_expense": -10001, "payroll_check": -10001}


def test_a_deposit_is_in_transit_until_the_bank_has_it(test_store_id):
    sid = test_store_id
    acct = _account(sid)
    entry = _entry(sid, END, "check_deposit", 1000.0)
    txn = _bank(sid, acct, 100_000, datetime(2026, 12, 2, 9), "check_deposit")
    _match(sid, txn, entry)
    (side,) = _transit(sid)
    assert (side.cents, side.bank_day) == (100_000, date(2026, 12, 2))
    assert _transit(sid, as_of=date(2026, 12, 1)) == [side]
    assert _transit(sid, as_of=date(2026, 12, 2)) == []
    # Not yet entered the day before: neither side has it.
    assert _transit(sid, as_of=date(2026, 11, 29)) == []


def test_the_bank_dated_it_before_the_book(test_store_id):
    sid = test_store_id
    acct = _account(sid)
    entry = _entry(sid, date(2026, 12, 1), "check_deposit", 40.0)
    _match(sid, _bank(sid, acct, 4_000, datetime(2026, 11, 30, 23), "check_deposit"), entry)
    (side,) = _transit(sid)
    assert side.cents == -4_000
    assert _transit(sid, as_of=date(2026, 12, 1)) == []


def test_an_entry_the_feed_booked_counts_as_in_the_bank(test_store_id):
    from api.Modules.BankSync.Models import BankTransaction
    sid = test_store_id
    acct = _account(sid)
    entry = _entry(sid, date(2026, 11, 5), "from_bank", 5000.0)
    txn = _bank(sid, acct, -500_000, datetime(2026, 11, 5, 9), "from_bank")
    with db_session():
        db.session.get(BankTransaction, txn).daily_line_item_id = entry
        db.session.commit()
    assert _transit(sid) == []


def test_a_rejected_match_is_no_other_side(test_store_id):
    sid = test_store_id
    acct = _account(sid)
    entry = _entry(sid, date(2026, 11, 5), "check_expense", 60.0)
    _match(sid, _bank(sid, acct, -6_000, datetime(2026, 11, 6, 9), "ignore"), entry, "rejected")
    (side,) = _transit(sid)
    assert (side.cents, side.bank_day) == (-6_000, None)


def test_before_the_start_and_other_stores_stay_out(test_store_id):
    from api.Modules.Tenancy.Models import Store
    sid = test_store_id
    with db_session():
        other = Store(name="Other", slug="tally-other", email="t@x.com", plan="basic")
        db.session.add(other)
        db.session.commit()
        oid = other.id
    _entry(sid, date(2026, 10, 31), "check_expense", 60.0)
    _entry(oid, date(2026, 11, 5), "check_expense", 70.0)
    assert _transit(sid) == []


def test_unanswered_bank_rows_are_asked_about_largest_first(test_store_id):
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    small = _bank(sid, acct, -5_000, datetime(2026, 11, 3, 9), desc="PC CU TRANSFER")
    big = _bank(sid, acct, -400_000, datetime(2026, 11, 30, 23, 59), desc="WITHDRAWAL")
    _bank(sid, acct, -900, datetime(2026, 11, 4), "pl_credit_card_fees")
    _bank(sid, acct, -999_999, datetime(2026, 12, 1), desc="NEXT MONTH")
    # Tagged as cash for the store, and no cash ever came in.
    alone = _bank(sid, acct, -70_000, datetime(2026, 11, 9), "from_bank")
    got = _asks(sid)
    assert [a.transaction_id for a in got] == [big, alone, small]
    assert [a.cents for a in got] == [-400_000, -70_000, -5_000]
