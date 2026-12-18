"""Transfers between the store's own accounts (owner, 2026-12-16;
BankSync INVARIANTS "One engine", step 1b; ``transfers.py``).

At Nizari both sides of a move between ••0210 and ••0230 start
"PC CU TRANSFER" and land the same day. Covered:

  * a pair (out of one account, into the other, same amount, same
    day) is tagged ``internal_transfer`` on both rows and points at
    each other; Reconcile shows both as Done "transfer" with the
    other account;
  * no pair: the same account, another amount, another day, rows
    without the words, rows already tagged or dismissed;
  * an unpaired transfer row stays in Needs you, reason
    ``transfer_alone`` (the money left the business), and still
    pairs on a later sync when its other side arrives;
  * a transfer row is never taken as an ACH pull on amount alone;
  * a person re-tagging or clearing one side lets the pair go, the
    other side returns to Needs you, and neither is paired again;
  * a store with no bank picked gets Nizari's words, a store on
    "another bank" none; another store's rows stay apart;
  * the daily book is never written and the P&L counts $0.
"""
from datetime import date, datetime, timedelta

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client

MON, TUE = date(2026, 11, 9), date(2026, 11, 10)
TODAY = date(2026, 12, 1)
TXNS = "/api/v2/bank/transactions"
WORDS = "PC CU TRANSFER TO SHARE 0230"


@pytest.fixture(autouse=True)
def _pinned_today(monkeypatch):
    from api.Modules.Batches.Services import ach_auto
    monkeypatch.setattr(ach_auto, "store_local_today", lambda *_a, **_k: TODAY)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


_N = [0]


def _account(store_id, last4):
    from api.Modules.BankSync.Models import StripeBankAccount
    _N[0] += 1
    with db_session():
        a = StripeBankAccount(store_id=store_id, stripe_account_id=f"fca_tr_{_N[0]}",
                              institution_name="Nizari", last4=last4, enabled=True)
        db.session.add(a)
        db.session.commit()
        return a.id


def _txn(store_id, acct, cents, day=MON, desc=WORDS, slug=""):
    from api.Modules.BankSync.Models import BankTransaction
    _N[0] += 1
    with db_session():
        t = BankTransaction(
            store_id=store_id, stripe_bank_account_id=acct,
            stripe_transaction_id=f"txn_tr_{_N[0]}", amount_cents=cents,
            description=desc, category_slug=slug, status="posted",
            posted_at=datetime.combine(day, datetime.min.time()) + timedelta(hours=10),
        )
        db.session.add(t)
        db.session.commit()
        return t.id


def _get(tid):
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        t = db.session.get(BankTransaction, tid)
        return (t.category_slug or ""), t.transfer_pair_id


def _run(store_id):
    from api.Modules.BankSync.Services import engine
    with db_session():
        res = engine.run(db.session, store_id)
        db.session.commit()
        return res


def _set_bank(store_id, bank):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, store_id).msb_bank = bank
        db.session.commit()


def _rows(client, headers, tab=""):
    resp = client.get(TXNS + (f"?tab={tab}" if tab else ""), headers=headers)
    assert resp.status_code == 200, resp.text
    return {r["id"]: r for r in resp.json()["rows"]}


@pytest.fixture
def accts(test_store_id):
    return _account(test_store_id, "0210"), _account(test_store_id, "0230")


# ── Pairing ────────────────────────────────────────────────


def test_a_transfer_pairs_with_its_other_side(test_store_id, accts):
    a, b = accts
    out = _txn(test_store_id, a, -250_000)
    into = _txn(test_store_id, b, 250_000, desc="PC CU TRANSFER FROM SHARE 0210")
    assert _run(test_store_id).transfers == 1
    assert _get(out) == ("internal_transfer", into)
    assert _get(into) == ("internal_transfer", out)
    # Idempotent: a second run makes nothing new.
    assert _run(test_store_id).transfers == 0


def test_reconcile_shows_both_sides_done_with_the_other_account(client, test_store_id, admin, accts):
    a, b = accts
    out = _txn(test_store_id, a, -10_000)
    into = _txn(test_store_id, b, 10_000)
    _run(test_store_id)
    rows = _rows(client, admin, tab="reconciled")
    assert (rows[out]["answer"], rows[out]["transfer_account"]) == ("transfer", "••0230")
    assert (rows[into]["answer"], rows[into]["transfer_account"]) == ("transfer", "••0210")
    assert out not in _rows(client, admin, tab="to_reconcile")  # not in Needs you


@pytest.mark.parametrize("case", ["same_account", "other_amount", "other_day",
                                  "no_words", "tagged", "dismissed", "both_out"])
def test_what_never_pairs(test_store_id, accts, case):
    from api.Modules.BankSync.Models import BankTransaction
    a, b = accts
    out = _txn(test_store_id, a, -10_000)
    kw: dict = {}
    other_acct, cents = b, 10_000
    if case == "same_account":
        other_acct = a
    elif case == "other_amount":
        cents = 10_001
    elif case == "other_day":
        kw["day"] = TUE
    elif case == "no_words":
        kw["desc"] = "ONLINE TRANSFER 0210"
    elif case == "tagged":
        kw["slug"] = "sales_tax_paid"
    elif case == "both_out":
        cents = -10_000
    into = _txn(test_store_id, other_acct, cents, **kw)
    if case == "dismissed":
        with db_session():
            db.session.get(BankTransaction, into).dismissed_at = datetime(2026, 11, 20)
            db.session.commit()
    assert _run(test_store_id).transfers == 0
    assert _get(out) == ("", None)


def test_two_same_transfers_pair_one_to_one(test_store_id, accts):
    a, b = accts
    outs = [_txn(test_store_id, a, -5_000) for _ in range(2)]
    ins = [_txn(test_store_id, b, 5_000) for _ in range(2)]
    assert _run(test_store_id).transfers == 2
    assert {_get(o)[1] for o in outs} == set(ins)


# ── No other side: the money left the business ─────────────


def test_an_unpaired_transfer_needs_a_person_and_pairs_later(client, test_store_id, admin, accts):
    a, b = accts
    out = _txn(test_store_id, a, -7_500)
    _run(test_store_id)
    row = _rows(client, admin)[out]
    assert (row["answer"], row["review_reason"]) == ("to_review", "transfer_alone")
    assert row["transfer_account"] == ""
    # The other side shows up in a later sync: they pair.
    into = _txn(test_store_id, b, 7_500)
    _run(test_store_id)
    assert _get(out) == ("internal_transfer", into)


def test_a_person_can_tag_an_unpaired_transfer_like_any_row(client, test_store_id, admin, accts):
    a, _b = accts
    out = _txn(test_store_id, a, -7_500)
    _run(test_store_id)
    resp = client.post(f"{TXNS}/{out}/categorize", headers=admin,
                       json={"target_kind": "pl_other_taxes", "post_to_daily": False})
    assert resp.status_code == 200, resp.text
    assert resp.json()["transaction"]["answer"] == "pl_line"


def test_a_transfer_row_is_never_an_ach_pull_on_amount(test_store_id, accts):
    from tests.Modules.BankSync.test_reconcile_engine import (
        MON as ACH_MON, _pull_state, _schedule, _switch, _two_days)
    _switch(test_store_id, "ach_auto_reconcile")
    _two_days(test_store_id)
    _schedule(test_store_id)
    a, _b = accts
    # The exact amount of the Intermex pull, but transfer words.
    out = _txn(test_store_id, a, -159_000, day=ACH_MON)
    _run(test_store_id)
    assert _get(out) == ("", None)
    state = _pull_state(test_store_id)
    assert state is None or state[1] is None


# ── A person lets a pair go ────────────────────────────────


@pytest.mark.parametrize("how", ["retag", "clear"])
def test_a_person_lets_the_pair_go_and_it_is_never_paired_again(client, test_store_id, admin, accts, how):
    a, b = accts
    out = _txn(test_store_id, a, -10_000)
    into = _txn(test_store_id, b, 10_000)
    _run(test_store_id)
    if how == "retag":
        resp = client.post(f"{TXNS}/{out}/categorize", headers=admin,
                           json={"target_kind": "pl_other_taxes", "post_to_daily": False})
    else:
        resp = client.post(f"{TXNS}/{out}/uncategorize", headers=admin)
    assert resp.status_code == 200, resp.text
    assert _get(into) == ("", 0)
    assert _get(out)[1] == 0
    _run(test_store_id)
    assert _get(into) == ("", 0)
    rows = _rows(client, admin)
    assert rows[into]["answer"] == "to_review"


def test_letting_a_pair_go_needs_the_bank_box(client, test_store_id, accts):
    a, b = accts
    out = _txn(test_store_id, a, -10_000)
    into = _txn(test_store_id, b, 10_000)
    _run(test_store_id)
    _c, deny = make_employee_client(test_store_id, permissions={
        "bank_sync": {"read": True, "update": False}})
    assert client.post(f"{TXNS}/{out}/uncategorize", headers=_h(deny)).status_code == 403
    assert _get(into) == ("internal_transfer", out)
    _c, grant = make_employee_client(test_store_id, permissions={
        "bank_sync": {"read": True, "update": True}})
    assert client.post(f"{TXNS}/{out}/uncategorize", headers=_h(grant)).status_code == 200
    assert _get(into) == ("", 0)


# ── Which banks, which stores ──────────────────────────────


def test_banks_words(test_store_id, accts):
    a, b = accts
    _set_bank(test_store_id, "other")
    out = _txn(test_store_id, a, -10_000)
    _txn(test_store_id, b, 10_000)
    assert _run(test_store_id).transfers == 0
    assert _get(out) == ("", None)
    _set_bank(test_store_id, "nizari")
    assert _run(test_store_id).transfers == 1


def test_another_store_stays_apart(test_store_id, accts):
    from tests.Modules.Notifications.test_bell import _second_store
    other = _second_store()
    a, _b = accts
    out = _txn(test_store_id, a, -10_000)
    theirs = _txn(other, _account(other, "0230"), 10_000)
    assert _run(test_store_id).transfers == 0
    assert _run(other).transfers == 0
    assert _get(out) == ("", None) and _get(theirs) == ("", None)


# ── The money: daily book never written, P&L counts $0 ─────


def test_a_pair_never_writes_the_daily_book_or_the_pl(test_store_id, accts):
    from api.Modules.BankSync.Services.charges import bank_pl_sums_for_month
    from api.Modules.DailyBook.Models import DailyLineItem
    a, b = accts
    _txn(test_store_id, a, -10_000)
    _txn(test_store_id, b, 10_000)
    with db_session():
        before = bank_pl_sums_for_month(db.session, test_store_id, 2026, 11)
    _run(test_store_id)
    with db_session():
        assert db.session.query(DailyLineItem).filter_by(store_id=test_store_id).count() == 0
        assert bank_pl_sums_for_month(db.session, test_store_id, 2026, 11) == before
