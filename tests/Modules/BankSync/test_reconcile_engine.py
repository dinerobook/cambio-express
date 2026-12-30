"""The one reconcile engine (owner, 2026-12-16; BankSync INVARIANTS
"One engine").

With the store's ``reconcile_one_place`` on, every bank sync, "Match
now" and "Check now" run one order: ACH pulls, bank rules, ACH again
for a row a rule tagged "MT ACH", then the daily book match. Covered:

  * switch off = the old order exactly (a rule books the debit first);
  * switch on: the ACH pull takes its debit before a rule can book it,
    and the daily book is never written by it;
  * a debit a rule would tag is never taken on amount alone;
  * a rule's "MT ACH" tag is linked to its pull in the same run;
  * the sync runs the engine, only fresh rows may auto post, and a
    fault never fails the sync;
  * Match now / Check now run the whole order, audited, permissions
    unchanged (grant / deny);
  * each row's one answer and reason on the list, "" with it off;
  * another store's rows stay apart.
"""
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client

THU, FRI, MON = date(2026, 11, 5), date(2026, 11, 6), date(2026, 11, 9)
GRID = "---00--"
TODAY = date(2026, 12, 1)
TXNS = "/api/v2/bank/transactions"


@pytest.fixture(autouse=True)
def _pinned_today(monkeypatch):
    from api.Modules.Batches.Services import ach_auto
    monkeypatch.setattr(ach_auto, "store_local_today", lambda *_a, **_k: TODAY)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


def _switch(store_id, key, on=True):
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        row = db.session.query(StoreFeatureOverride).filter_by(
            store_id=store_id, flag_key=key).first()
        if row is None:
            db.session.add(StoreFeatureOverride(store_id=store_id, flag_key=key, enabled=on))
        else:
            row.enabled = on
        db.session.commit()


@pytest.fixture
def sid(test_store_id):
    _switch(test_store_id, "ach_auto_reconcile")
    return test_store_id


_N = [0]


def _account(store_id):
    from api.Modules.BankSync.Models import StripeBankAccount
    _N[0] += 1
    with db_session():
        a = StripeBankAccount(store_id=store_id, stripe_account_id=f"fca_eng_{_N[0]}",
                              institution_name="Bank", last4="0999", enabled=True)
        db.session.add(a)
        db.session.commit()
        return a.id


def _txn(store_id, acct, cents, day, desc="INTERMEX ACH DEBIT", slug=""):
    from api.Modules.BankSync.Models import BankTransaction
    _N[0] += 1
    with db_session():
        t = BankTransaction(
            store_id=store_id, stripe_bank_account_id=acct,
            stripe_transaction_id=f"txn_eng_{_N[0]}", amount_cents=cents,
            description=desc, category_slug=slug, status="posted",
            posted_at=datetime.combine(day, datetime.min.time()) + timedelta(hours=9),
        )
        db.session.add(t)
        db.session.commit()
        return t.id


def _two_days(store_id):
    """Expected Monday pull: 1060 + 530 = 1590.00."""
    from api.Modules.DailyBook.Models import DailyReport, MoneyTransferSummary
    with db_session():
        for day, sends, fees, tax in ((THU, 100_000, 5_000, 1_000), (FRI, 50_000, 2_500, 500)):
            db.session.add(DailyReport(store_id=store_id, report_date=day))
            db.session.add(MoneyTransferSummary(
                store_id=store_id, report_date=day, company="Intermex",
                amount_cents=sends, fees_cents=fees, federal_tax_cents=tax))
        db.session.commit()


def _schedule(store_id, words="INTERMEX"):
    from api.Modules.Batches.Models import ACHSchedule
    with db_session():
        db.session.add(ACHSchedule(
            store_id=store_id, company="Intermex", stream="transfers",
            pull_days=GRID, bank_words=words, parts="sends,fees,tax",
            tolerance_cents=0, starts_on=THU, active=True))
        db.session.commit()


def _rule(store_id, contains, target, *, auto_post=False):
    from api.Modules.BankSync.Models import BankRule
    with db_session():
        db.session.add(BankRule(
            store_id=store_id, enabled=True, priority=10,
            desc_match_type="contains", desc_match_value=contains,
            target_kind=target, auto_post=auto_post))
        db.session.commit()


def _get(tid):
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        t = db.session.get(BankTransaction, tid)
        return (t.category_slug or ""), t.daily_line_item_id


def _lines(store_id):
    from api.Modules.DailyBook.Models import DailyLineItem
    with db_session():
        return db.session.query(DailyLineItem).filter_by(store_id=store_id).count()


def _pull_state(store_id):
    from api.Modules.Batches.Models import ACHPull
    with db_session():
        p = db.session.query(ACHPull).filter_by(store_id=store_id, scheduled_on=MON).first()
        return (p.state, p.bank_transaction_id) if p else None


def _run(store_id, fresh=()):
    from api.Modules.BankSync.Services import engine
    with db_session():
        res = engine.run(db.session, store_id, fresh_ids=fresh)
        db.session.commit()
        return res


# ── The order ──────────────────────────────────────────────


def test_switch_off_keeps_the_old_order_a_rule_books_the_debit_first(sid):
    """Before the engine: rules on the fresh row, then ACH. A store
    rule with auto post books the Intermex debit onto the daily book
    and the pull can no longer take it. Nothing here changed."""
    from api.Modules.BankSync.Services.applier import apply_rules_to_uncategorized_row
    from api.Modules.Batches.Services import ach_auto
    _two_days(sid)
    _schedule(sid)
    tid = _txn(sid, _account(sid), -159_000, MON)
    _rule(sid, "INTERMEX", "cash_expense", auto_post=True)
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        row = db.session.get(BankTransaction, tid)
        apply_rules_to_uncategorized_row(db.session, row, None, allow_auto_post=True)
        ach_auto.run_after_sync(db.session, sid)
        db.session.commit()
    slug, line = _get(tid)
    assert slug == "cash_expense" and line is not None
    assert _pull_state(sid) is None


def test_switch_on_the_pull_takes_its_debit_before_any_rule(sid):
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    tid = _txn(sid, _account(sid), -159_000, MON)
    _rule(sid, "INTERMEX", "cash_expense", auto_post=True)
    lines = _lines(sid)
    res = _run(sid, fresh=[tid])
    assert (res.ach_reconciled, res.ach_review, res.tagged) == (1, 0, 0)
    assert _get(tid) == ("mt_ach_intermex", None)
    assert _pull_state(sid) == ("reconciled", tid)
    assert _lines(sid) == lines          # the daily book is never written


def test_a_debit_a_rule_would_tag_is_never_taken_on_amount_alone(sid):
    """No bank words: the exact-amount fallback would take it, but a
    rule says it is rent, so it stays rent."""
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    tid = _txn(sid, _account(sid), -159_000, MON, desc="LANDLORD RENT")
    _rule(sid, "RENT", "pl_other_taxes")
    res = _run(sid)
    assert res.ach_reconciled == 0 and res.tagged == 1
    assert _get(tid) == ("pl_other_taxes", None)
    assert _pull_state(sid) is None


def test_the_same_debit_with_no_rule_is_still_found_by_amount(sid):
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    tid = _txn(sid, _account(sid), -159_000, MON, desc="ACH/EPAY 12345")
    assert _run(sid).ach_reconciled == 1
    assert _pull_state(sid) == ("reconciled", tid)


def test_a_rules_mt_ach_tag_is_linked_in_the_same_run(sid):
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    tid = _txn(sid, _account(sid), -159_000, MON, desc="IMX SETTLEMENT")
    _rule(sid, "IMX", "mt_ach_intermex")
    res = _run(sid)
    assert res.tagged == 1 and res.ach_reconciled == 1
    assert _pull_state(sid) == ("reconciled", tid)


def test_only_fresh_rows_may_auto_post(test_store_id):
    sid = test_store_id
    _switch(sid, "reconcile_one_place")
    acct = _account(sid)
    old = _txn(sid, acct, -4_000, MON, desc="OFFICE SUPPLY")
    new = _txn(sid, acct, -5_000, MON, desc="OFFICE SUPPLY 2")
    _rule(sid, "OFFICE", "cash_expense", auto_post=True)
    _run(sid, fresh=[new])
    assert _get(old)[0] == "cash_expense" and _get(old)[1] is None
    assert _get(new)[0] == "cash_expense" and _get(new)[1] is not None


def test_a_person_answer_and_a_dismissed_row_stand(sid):
    from api.Modules.BankSync.Models import BankTransaction
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    acct = _account(sid)
    tagged = _txn(sid, acct, -159_000, MON, slug="pl_other_taxes")
    gone = _txn(sid, acct, -159_000, FRI + timedelta(days=4))
    with db_session():
        db.session.get(BankTransaction, gone).dismissed_at = datetime(2026, 11, 20)
        db.session.commit()
    _rule(sid, "INTERMEX", "cash_expense", auto_post=True)
    _run(sid, fresh=[gone])
    assert _get(tagged) == ("pl_other_taxes", None)
    assert _get(gone) == ("", None)
    assert _pull_state(sid) is None


def test_the_daily_book_match_runs_last(test_store_id):
    """A rule tags a deposit and the match links it to the entry the
    cashier typed: never booked twice."""
    sid = test_store_id
    _switch(sid, "reconcile_one_place")
    _switch(sid, "bank_matching")
    from api.Modules.DailyBook.Models import DailyLineItem, DailyReport
    with db_session():
        db.session.add(DailyReport(store_id=sid, report_date=MON))
        line = DailyLineItem(store_id=sid, report_date=MON, kind="check_deposit",
                             amount_cents=80_000, note="")
        db.session.add(line)
        db.session.commit()
        lid = line.id
    tid = _txn(sid, _account(sid), 80_000, MON, desc="DEPOSIT")
    _rule(sid, "DEPOSIT", "check_deposit", auto_post=True)
    res = _run(sid, fresh=[tid])
    assert res.tagged == 1
    slug, booked = _get(tid)
    assert slug == "check_deposit" and booked is None
    from api.Modules.BankSync.Models import BankDailyMatch
    with db_session():
        assert [m.daily_line_item_id for m in db.session.query(BankDailyMatch)
                .filter_by(bank_transaction_id=tid, state="matched")] == [lid]


# ── The sync ───────────────────────────────────────────────


def _stripe_sync(store_id, api_txns):
    from api.Modules.BankSync.Services import sync_bank_transactions
    from api.Modules.Tenancy.Models import Store
    lr = MagicMock()
    lr.auto_paging_iter = MagicMock(return_value=iter(api_txns))
    with db_session(), patch("stripe.financial_connections.Account.subscribe"), \
            patch("stripe.financial_connections.Account.refresh_account"), \
            patch("stripe.financial_connections.Transaction.list", return_value=lr):
        return sync_bank_transactions(db.session, db.session.get(Store, store_id))


def _api_txn(n, amount, desc, day=MON):
    return {"id": f"fc_eng_{n}", "amount": amount, "currency": "usd",
            "description": desc, "status": "posted",
            "transacted_at": int(datetime.combine(day, datetime.min.time()).timestamp()) + 3600 * 9}


def test_sync_runs_the_engine_and_a_fresh_ach_debit_is_never_booked(sid, monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    _account(sid)
    _rule(sid, "INTERMEX", "cash_expense", auto_post=True)
    lines = _lines(sid)
    new_rows, total, err = _stripe_sync(sid, [_api_txn(1, -159_000, "INTERMEX ACH DEBIT")])
    assert (new_rows, total, err) == (1, 1, "")
    state, tid = _pull_state(sid)
    assert state == "reconciled"
    assert _get(tid) == ("mt_ach_intermex", None)
    assert _lines(sid) == lines


def test_sync_with_the_engine_on_still_tags_by_rule(test_store_id, monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    sid = test_store_id
    _switch(sid, "reconcile_one_place")
    _account(sid)
    _rule(sid, "OFFICE", "cash_expense", auto_post=True)
    assert _stripe_sync(sid, [_api_txn(2, -4_000, "OFFICE DEPOT")])[0] == 1
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        row = db.session.query(BankTransaction).filter_by(
            store_id=sid, stripe_transaction_id="fc_eng_2").one()
        assert row.category_slug == "cash_expense" and row.daily_line_item_id is not None


def test_an_engine_fault_never_fails_the_sync(test_store_id, monkeypatch):
    from api.Modules.BankSync.Services import engine
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    sid = test_store_id
    _switch(sid, "reconcile_one_place")
    _account(sid)

    def boom(*_a, **_k):
        raise RuntimeError("engine broke")

    monkeypatch.setattr(engine, "run", boom)
    assert _stripe_sync(sid, [_api_txn(3, 5_000, "ATM DEPOSIT")]) == (1, 1, "")
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        assert db.session.query(BankTransaction).filter_by(
            store_id=sid, stripe_transaction_id="fc_eng_3").count() == 1


# ── The buttons ────────────────────────────────────────────


def test_match_now_runs_the_whole_order_and_is_audited(client, sid, admin):
    from api.Modules.Audit.Models import OperatorAuditLog
    _switch(sid, "reconcile_one_place")
    _switch(sid, "bank_matching")
    _two_days(sid)
    _schedule(sid)
    tid = _txn(sid, _account(sid), -159_000, MON)
    resp = client.post("/api/v2/bank/reconcile/run", headers=admin)
    assert resp.status_code == 200, resp.text
    assert _pull_state(sid) == ("reconciled", tid)
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            store_id=sid, action="reconcile_bank").count() == 1


def test_check_now_runs_the_rules_too(client, sid, admin):
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    tid = _txn(sid, _account(sid), -159_000, MON, desc="IMX SETTLEMENT")
    _rule(sid, "IMX", "mt_ach_intermex")
    resp = client.post("/api/v2/batches/ach/run", headers=admin)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"reconciled": 1, "review": 0}
    assert _pull_state(sid) == ("reconciled", tid)


def test_check_now_runs_rules_with_no_switch_even_a_stored_off(client, sid, admin):
    """One place is permanent: an old stored off is ignored."""
    _two_days(sid)
    _schedule(sid)
    tid = _txn(sid, _account(sid), -4_000, MON, desc="OFFICE DEPOT")
    _rule(sid, "OFFICE", "pl_other_taxes")
    _switch(sid, "reconcile_one_place", on=False)
    assert client.post("/api/v2/batches/ach/run", headers=admin).status_code == 200
    assert _get(tid) == ("pl_other_taxes", None)


def test_buttons_keep_their_permissions(client, sid):
    _switch(sid, "reconcile_one_place")
    _switch(sid, "bank_matching")
    _c, deny = make_employee_client(sid, permissions={
        "bank_sync": {"read": True, "update": False},
        "batches": {"read": True, "update": False},
    })
    assert client.post("/api/v2/bank/reconcile/run", headers=_h(deny)).status_code == 403
    assert client.post("/api/v2/batches/ach/run", headers=_h(deny)).status_code == 403
    _c, grant = make_employee_client(sid, permissions={
        "bank_sync": {"read": True, "update": True},
        "batches": {"read": True, "update": True},
    })
    assert client.post("/api/v2/bank/reconcile/run", headers=_h(grant)).status_code == 200
    assert client.post("/api/v2/batches/ach/run", headers=_h(grant)).status_code == 200


# ── Each row's one answer ──────────────────────────────────


def _rows(client, headers):
    resp = client.get(TXNS, headers=headers)
    assert resp.status_code == 200, resp.text
    return {r["id"]: r for r in resp.json()["rows"]}


def test_each_row_says_its_one_answer_and_why(client, sid, admin):
    from api.Modules.BankSync.Models import BankTransaction
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    acct = _account(sid)
    off = _txn(sid, acct, -159_500, MON)                       # amount off
    pl = _txn(sid, acct, -2_000, MON, desc="X", slug="pl_other_taxes")
    tag = _txn(sid, acct, -3_000, MON, desc="Y", slug="sales_tax_paid")
    none = _txn(sid, acct, -4_000, MON, desc="Z")
    gone = _txn(sid, acct, -5_000, MON, desc="W")
    with db_session():
        db.session.get(BankTransaction, gone).dismissed_at = datetime(2026, 11, 20)
        db.session.commit()
    _run(sid)
    rows = _rows(client, admin)
    assert rows[off]["answer"] == "to_review"
    assert rows[off]["review_reason"] == "ach_amount_off"
    from api.Modules.Batches.Models import ACHSchedule
    with db_session():
        sched_id = db.session.query(ACHSchedule.id).filter_by(store_id=sid).scalar()
    assert rows[off]["ach_pull"] == {
        "schedule_id": sched_id, "company": "Intermex", "stream": "transfers",
        "scheduled_on": MON.isoformat(), "state": "review", "expected_cents": 159_000,
        # The daily book days the pull is made of (Thu + Fri).
        "days": ["2026-11-05", "2026-11-06"], "suggested_days": []}
    assert (rows[pl]["answer"], rows[pl]["review_reason"]) == ("pl_line", "")
    assert rows[tag]["answer"] == "tag"
    assert (rows[none]["answer"], rows[none]["review_reason"]) == ("to_review", "no_rule")
    assert rows[gone]["answer"] == "dismissed"
    assert rows[pl]["ach_pull"] is None


def test_an_ach_row_and_a_row_on_the_books(client, sid, admin):
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    acct = _account(sid)
    ach = _txn(sid, acct, -159_000, MON)
    booked = _txn(sid, acct, -4_000, MON, desc="OFFICE")
    _rule(sid, "OFFICE", "cash_expense", auto_post=True)
    _run(sid, fresh=[booked])
    rows = _rows(client, admin)
    assert rows[ach]["answer"] == "ach" and rows[ach]["ach_pull"]["state"] == "reconciled"
    assert rows[booked]["answer"] == "on_books"


def test_every_row_carries_an_answer_with_no_switch(client, sid, admin):
    _switch(sid, "reconcile_one_place", on=False)
    _txn(sid, _account(sid), -4_000, MON, desc="Z")
    for r in _rows(client, admin).values():
        assert (r["answer"], r["review_reason"]) == ("to_review", "no_rule")


def test_another_store_is_untouched(client, sid, admin):
    from tests.Modules.Notifications.test_bell import _second_store
    other = _second_store()
    _switch(other, "reconcile_one_place")
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    theirs = _txn(other, _account(other), -159_000, MON)
    _run(sid)
    assert _get(theirs) == ("", None)
    assert theirs not in _rows(client, admin)


# ── Expected: on the books, not in the bank yet ────────────

EXPECTED = "/api/v2/bank/reconcile/expected"


@pytest.fixture
def pinned_clock(monkeypatch):
    import api.Core.Clock as clock
    monkeypatch.setattr(clock, "store_local_today", lambda *_a, **_k: TODAY)


def _line(store_id, day, kind, cents):
    from api.Modules.DailyBook.Models import DailyLineItem, DailyReport
    with db_session():
        if db.session.query(DailyReport).filter_by(store_id=store_id, report_date=day).first() is None:
            db.session.add(DailyReport(store_id=store_id, report_date=day))
        line = DailyLineItem(store_id=store_id, report_date=day, kind=kind,
                             amount_cents=cents, note="")
        db.session.add(line)
        db.session.commit()
        return line.id


def test_expected_is_on_with_no_switch(client, sid, admin, pinned_clock):
    _switch(sid, "reconcile_one_place", on=False)
    resp = client.get(EXPECTED, headers=admin)
    assert resp.status_code == 200
    assert resp.json() == {"enabled": True, "rows": []}
    body = client.get(TXNS, headers=admin).json()
    assert (body["one_place"], body["expected_count"]) == (True, 0)


def test_expected_lists_pulls_and_unmatched_deposits(client, sid, admin, pinned_clock):
    _switch(sid, "reconcile_one_place")
    _switch(sid, "bank_matching")
    _two_days(sid)
    _schedule(sid)
    late = _line(sid, TODAY - timedelta(days=20), "check_deposit", 50_000)
    fresh = _line(sid, TODAY - timedelta(days=2), "held_check_deposit", 30_000)
    _line(sid, TODAY - timedelta(days=60), "check_deposit", 1_000)   # too old
    # A cash drop goes to the office, not the bank (owner, 2026-12-19).
    _line(sid, TODAY - timedelta(days=2), "drop", 9_000)
    _line(sid, TODAY - timedelta(days=3), "cash_expense", 2_000)     # never expected
    taken = _line(sid, TODAY - timedelta(days=4), "check_deposit", 7_000)
    acct = _account(sid)
    tid = _txn(sid, acct, 7_000, TODAY - timedelta(days=3), desc="DEPOSIT", slug="check_deposit")
    from api.Modules.BankSync.Models import BankDailyMatch
    with db_session():
        db.session.add(BankDailyMatch(store_id=sid, bank_transaction_id=tid,
                                      daily_line_item_id=taken, state="matched"))
        db.session.commit()
    resp = client.get(EXPECTED, headers=admin)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["enabled"] is True
    entries = {r["entry_id"]: r for r in body["rows"] if r["kind"] == "entry"}
    assert set(entries) == {late, fresh}
    assert entries[late]["status"] == "not_seen" and entries[late]["amount"] == 500.0
    assert entries[late]["label"] == "Check deposit"
    assert entries[fresh]["status"] == "waiting" and entries[fresh]["entry_kind"] == "held_check_deposit"
    pulls = [r for r in body["rows"] if r["kind"] == "ach_pull"]
    mon = next(r for r in pulls if r["pull"]["scheduled_on"] == MON.isoformat())
    assert mon["status"] == "not_seen" and mon["label"] == "Intermex"
    assert mon["amount"] == 1590.0 and mon["pull"]["expected"] == 1590.0
    assert client.get(TXNS, headers=admin).json()["expected_count"] == len(body["rows"])
    assert client.get(TXNS, headers=admin).json()["one_place"] is True


def test_a_pull_found_in_the_bank_leaves_expected(client, sid, admin, pinned_clock):
    _switch(sid, "reconcile_one_place")
    _two_days(sid)
    _schedule(sid)
    _txn(sid, _account(sid), -159_000, MON)
    _run(sid)
    rows = client.get(EXPECTED, headers=admin).json()["rows"]
    assert MON.isoformat() not in [r["pull"]["scheduled_on"] for r in rows if r["pull"]]


def test_expected_lists_entries_even_with_matching_stored_off(
    client, sid, admin, pinned_clock,
):
    """Bank matching is permanent, so an old stored off changes nothing."""
    _switch(sid, "reconcile_one_place")
    _switch(sid, "bank_matching", on=False)
    _line(sid, TODAY - timedelta(days=2), "check_deposit", 30_000)
    assert [r["entry_kind"] for r in client.get(EXPECTED, headers=admin).json()["rows"]
            if r["kind"] == "entry"] == ["check_deposit"]


def test_expected_needs_bank_read_and_ach_rows_need_batches_read(client, sid, pinned_clock):
    _switch(sid, "reconcile_one_place")
    _switch(sid, "bank_matching")
    _two_days(sid)
    _schedule(sid)
    _line(sid, TODAY - timedelta(days=2), "check_deposit", 30_000)
    _c, none = make_employee_client(sid, permissions={"bank_sync": {"read": False}})
    assert client.get(EXPECTED, headers=_h(none)).status_code == 403
    _c, bank_only = make_employee_client(sid, permissions={
        "bank_sync": {"read": True}, "batches": {"read": False}})
    kinds = {r["kind"] for r in client.get(EXPECTED, headers=_h(bank_only)).json()["rows"]}
    assert kinds == {"entry"}
    _c, both = make_employee_client(sid, permissions={
        "bank_sync": {"read": True}, "batches": {"read": True}})
    kinds = {r["kind"] for r in client.get(EXPECTED, headers=_h(both)).json()["rows"]}
    assert kinds == {"entry", "ach_pull"}


def test_a_cash_drop_never_waits_for_the_bank(client, sid, admin, pinned_clock):
    """A cash drop is money dropped in the office (owner, 2026-12-19):
    it tallies the daily book against the companies' reports and is
    never waiting for a bank row, however old."""
    _switch(sid, "reconcile_one_place")
    for days in (2, 20):
        _line(sid, TODAY - timedelta(days=days), "drop", 30_000)
    body = client.get(EXPECTED, headers=admin).json()
    assert [r for r in body["rows"] if r["kind"] == "entry"] == []
    assert client.get(TXNS, headers=admin).json()["expected_count"] == len(body["rows"])


def test_expected_never_shows_another_store(client, sid, admin, pinned_clock):
    from tests.Modules.Notifications.test_bell import _second_store
    other = _second_store()
    _switch(sid, "reconcile_one_place")
    _switch(sid, "bank_matching")
    _switch(other, "bank_matching")
    _line(other, TODAY - timedelta(days=2), "check_deposit", 30_000)
    assert client.get(EXPECTED, headers=admin).json()["rows"] == []
