"""Each bank account's balance, saved once a day (month-end tally,
owner 2026-12-23; BankSync INVARIANTS.md "Daily balances").

  * the day is the store's day of the bank's own time;
  * the last balance of a day wins, an older one never does;
  * a balance the bank did not give is not saved, never a $0;
  * the sync saves the one that is ready, asks for the next at most
    once a day, and never fails because of it;
  * reading: that day's, else the last before it, else null; another
    store apart; grant / deny.
"""
import importlib.util
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from api.Core.Clock import local_day_of, utc_now, utc_timestamp
from api.Modules.BankSync.Models import BankDailyBalance, StripeBankAccount
from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client

URL = "/api/v2/bank/balances"
FC = "stripe.financial_connections."
_N = [0]


def _store(timezone="America/Chicago"):
    from api.Modules.Tenancy.Models import Store
    _N[0] += 1
    s = Store(name="Bal", slug=f"bal-{_N[0]}", plan="basic", timezone=timezone,
              email=f"bal{_N[0]}@example.com")
    db.session.add(s)
    db.session.flush()
    return s


def _account(store_id, **kw):
    _N[0] += 1
    a = StripeBankAccount(store_id=store_id, stripe_account_id=f"fca_bal_{_N[0]}",
                          last4="0210", enabled=True, currency="usd", **kw)
    db.session.add(a)
    db.session.commit()
    return a


def _api(acct, cents=None, as_of=None, refresh=None, balance=None):
    bal = {"current": {"usd": cents}, "as_of": utc_timestamp(as_of)} if as_of else None
    return {"id": acct.stripe_account_id, "balance": bal or balance,
            "balance_refresh": refresh}


def _saved(acct):
    return [(b.balance_date, b.balance_cents) for b in
            db.session.query(BankDailyBalance).filter_by(
                stripe_bank_account_id=acct.id).order_by(BankDailyBalance.balance_date)]


def _upsert(acct, api):
    from api.Modules.BankSync.Services import upsert_fc_account
    upsert_fc_account(db.session, acct.store_id, api)
    db.session.commit()


# ── What is saved ──────────────────────────────────────────


def test_the_day_is_the_stores_day_of_the_banks_time():
    with db_session():
        a = _account(_store().id)
        # 05:30 UTC on Jan 1 is still 11:30 PM on Dec 31 in Texas.
        _upsert(a, _api(a, 118_000_00, datetime(2027, 1, 1, 5, 30)))
        _upsert(a, _api(a, 119_000_00, datetime(2027, 1, 1, 6, 30)))
        assert _saved(a) == [(date(2026, 12, 31), 118_000_00),
                             (date(2027, 1, 1), 119_000_00)]
    assert local_day_of(datetime(2027, 1, 1, 5, 30), None) == date(2027, 1, 1)


def test_the_last_balance_of_a_day_wins_and_an_older_one_never_does():
    with db_session():
        a = _account(_store().id)
        _upsert(a, _api(a, 100, datetime(2027, 1, 5, 15)))
        _upsert(a, _api(a, -250, datetime(2027, 1, 5, 20)))   # overdrawn
        _upsert(a, _api(a, 999, datetime(2027, 1, 5, 16)))
        assert _saved(a) == [(date(2027, 1, 5), -250)]


def test_a_zero_balance_is_a_balance():
    with db_session():
        a = _account(_store().id)
        _upsert(a, _api(a, 0, datetime(2027, 1, 5, 15)))
        assert _saved(a) == [(date(2027, 1, 5), 0)]


@pytest.mark.parametrize("balance", [
    {},                                                        # none given
    {"current": {"usd": 500}, "as_of": None},                  # no time
    {"current": {"usd": 500}, "as_of": "yesterday"},
    {"current": None, "as_of": 1791599400},                    # no amount
    {"current": {}, "as_of": 1791599400},
    {"current": {"eur": 500}, "as_of": 1791599400},            # not this money
    {"current": {"usd": "lots"}, "as_of": 1791599400},
])
def test_what_the_bank_did_not_say_is_not_saved(balance):
    with db_session():
        a = _account(_store().id)
        _upsert(a, _api(a, balance=balance))
        assert _saved(a) == []


# ── The sync ───────────────────────────────────────────────


def _sync(store, answers, *, refresh=None, txns=(), refresh_error=None):
    """One sync; ``answers``: account → what Stripe answers (or raises).
    Returns the balance refreshes asked for and the sync's answer."""
    from api.Modules.BankSync.Services import sync_bank_transactions
    asked = []

    def retrieve(fc_id):
        got = answers[fc_id]
        if isinstance(got, Exception):
            raise got
        return got

    def ask(fc_id, features):
        if features == ["balance"]:
            asked.append(fc_id)
            if refresh_error:
                raise refresh_error
    listed = MagicMock()
    listed.auto_paging_iter = MagicMock(side_effect=lambda: iter(txns))
    with patch(FC + "Account.subscribe"), \
            patch(FC + "Account.refresh_account", side_effect=ask), \
            patch(FC + "Account.retrieve", side_effect=retrieve), \
            patch(FC + "Transaction.list", return_value=listed):
        out = sync_bank_transactions(db.session, store)
    return asked, out


@pytest.fixture
def stripe_on(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")


def test_the_sync_saves_the_ready_balance_and_asks_for_the_next(stripe_on):
    yesterday = utc_now() - timedelta(days=1)
    with db_session():
        s = _store(timezone=None)
        a = _account(s.id)
        done = {"status": "succeeded", "last_attempted_at": utc_timestamp(yesterday),
                "next_refresh_available_at": utc_timestamp(yesterday)}
        asked, out = _sync(s, {a.stripe_account_id: _api(a, 4200, yesterday, done)})
        assert out == (0, 0, "")
        assert _saved(a) == [(yesterday.date(), 4200)]
        assert asked == [a.stripe_account_id]


@pytest.mark.parametrize("last, asks", [
    (None, True),
    ({"status": "failed", "last_attempted_at": -86400 * 2}, True),
    ({"status": "succeeded", "last_attempted_at": 0}, False),      # today already
    ({"status": "pending", "last_attempted_at": -86400 * 2}, False),
    ({"status": "succeeded", "last_attempted_at": -86400 * 2,
      "next_refresh_available_at": 3600}, False),                  # not allowed yet
])
def test_a_balance_is_asked_for_at_most_once_a_day(stripe_on, last, asks):
    now = utc_timestamp(utc_now())
    if last:
        last = {k: v if k == "status" else now + v for k, v in last.items()}
    with db_session():
        s = _store(timezone=None)
        a = _account(s.id)
        asked, _ = _sync(s, {a.stripe_account_id: _api(a, refresh=last)})
        assert bool(asked) is asks


def test_a_balance_fault_never_fails_the_sync_or_the_next_account(stripe_on):
    import stripe
    from api.Modules.BankSync.Models import BankTransaction
    when = datetime(2027, 1, 5, 15)
    with db_session():
        s = _store()
        bad, good = _account(s.id), _account(s.id)
        txn = {"id": f"txn_bal_{s.id}", "amount": -100, "currency": "usd",
               "description": "COFFEE", "status": "posted",
               "transacted_at": utc_timestamp(when)}
        asked, (new, _total, error) = _sync(
            s, {bad.stripe_account_id: stripe.error.StripeError("down"),
                good.stripe_account_id: _api(good, 700, when)},
            txns=[txn], refresh_error=stripe.error.StripeError("no"))
        assert (new, error) == (1, "")
        assert db.session.query(BankTransaction).filter_by(store_id=s.id).count() == 1
        assert _saved(bad) == [] and _saved(good) == [(date(2027, 1, 5), 700)]
        assert asked == [good.stripe_account_id]


# ── The webhook ────────────────────────────────────────────


def test_the_refreshed_balance_event_saves_it():
    from api.Modules.Billing.Services.webhook import handle_stripe_event

    def event(obj):
        handle_stripe_event(db.session, {
            "type": "financial_connections.account.refreshed_balance",
            "data": {"object": obj}})
    when = datetime(2027, 1, 31, 20)
    with db_session():
        s = _store()
        a, gone = _account(s.id), _account(s.id)
        gone.enabled, gone.disconnected_at = False, when
        db.session.commit()
        event(_api(a, 127_210_00, when))
        event(_api(gone, 5, when))
        event({"id": "fca_unknown", "balance": {"current": {"usd": 1}, "as_of": 1}})
        event({})
        assert _saved(a) == [(date(2027, 1, 31), 127_210_00)]
        # A late answer never connects an account again.
        assert _saved(gone) == [] and gone.enabled is False


# ── Reading a day ──────────────────────────────────────────


def _row(acct, day, cents):
    db.session.add(BankDailyBalance(
        store_id=acct.store_id, stripe_bank_account_id=acct.id, balance_date=day,
        balance_cents=cents, as_of=datetime.combine(day, datetime.min.time())))
    db.session.commit()


def test_reading_a_day(client, test_store_id):
    headers = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    with db_session():
        checking = _account(test_store_id, nickname="A checking")
        late = _account(test_store_id, nickname="B late")
        _account(test_store_id, nickname="C new")
        closed = _account(test_store_id, nickname="D closed",
                          disconnected_at=datetime(2027, 1, 20, 18))
        other = _account(_store().id, nickname="Other store")
        for day, cents in ((1, 118_000_00), (30, 1), (31, 127_210_00)):
            _row(checking, date(2027, 1, day), cents)
        _row(late, date(2027, 1, 29), 50_05)
        _row(closed, date(2027, 1, 10), 9_00)
        _row(other, date(2027, 1, 31), 77_00)

    def read(day):
        resp = client.get(f"{URL}?day={day}", headers=headers)
        assert resp.status_code == 200, resp.text
        return resp.json()

    body = read("2027-01-31")
    assert [(a["label"], a["balance"], a["balance_date"]) for a in body["accounts"]] == [
        ("A checking", 127_210.0, "2027-01-31"),
        ("B late", 50.05, "2027-01-29"),
        ("C new", None, None),               # unknown, not $0
    ]
    assert body["total"] == 127_260.05 and body["complete"] is False
    assert body["accounts"][0]["as_of"] == "2027-01-31T00:00:00"
    # On the 10th the closed account was still connected.
    assert ("D closed", 9.0) in [(a["label"], a["balance"]) for a in read("2027-01-10")["accounts"]]


def test_complete_when_every_account_has_that_day(client, test_store_id):
    headers = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    with db_session():
        _row(_account(test_store_id), date(2027, 1, 31), 100)
    body = client.get(f"{URL}?day=2027-01-31", headers=headers).json()
    assert body["complete"] is True and body["total"] == 1.0


def test_who_may_read_it(client, test_store_id):
    assert client.get(f"{URL}?day=2027-01-31").status_code == 401
    employee, _ = make_employee_client(test_store_id, username_suffix="bal")
    assert employee.get(f"{URL}?day=2027-01-31").status_code == 403
    headers = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    assert client.get(f"{URL}?day=2027-13-31", headers=headers).status_code == 422
    assert client.get(URL, headers=headers).status_code == 422


# ── The table ──────────────────────────────────────────────

_MIGRATION = (Path(__file__).resolve().parents[3] / "alembic" / "versions"
              / "d7a3f9c5e1b8_bank_daily_balance.py")


def test_migration_matches_the_model_and_is_additive():
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    text = _MIGRATION.read_text()
    assert "import api" not in text and "from api" not in text
    spec = importlib.util.spec_from_file_location("bdb_migration", _MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with sa.create_engine("sqlite://").begin() as conn:
        for table in ("tenancy_store", "bank_stripe_account"):
            conn.exec_driver_sql(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
        module.op = Operations(MigrationContext.configure(conn))
        module.upgrade()
        module.upgrade()  # a replay changes nothing
        cols = {c["name"]: c["nullable"] for c in
                sa.inspect(conn).get_columns("bank_daily_balance")}
        model = BankDailyBalance.__table__.columns
        assert cols == {c.name: c.nullable for c in model}
        module.downgrade()
        assert "bank_daily_balance" not in sa.inspect(conn).get_table_names()


def test_balances_purge_before_their_bank_account():
    from api.Modules.Billing.Services.retention import (
        STORE_OWNED_MODELS, _store_owned_models,
    )
    for names in (STORE_OWNED_MODELS, [m.__name__ for m, _ in _store_owned_models()]):
        assert names.index("BankDailyBalance") < names.index("StripeBankAccount")
