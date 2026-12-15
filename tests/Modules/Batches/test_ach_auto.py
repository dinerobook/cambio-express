"""ACH auto-reconcile (owner, 2026-12-14; Batches CLAUDE.md).

A company's ACH calendar is set once (Intermex pulls on Monday for
Thursday and Friday). DineroBook works out each pull from the daily
book's Services box, finds it in the bank feed and reconciles it:

  * the calendar: weekday → bank day, holidays move the run;
  * switch off (``ach_auto_reconcile``) = nothing changes, writes 403;
  * an exact bank row reconciles by itself: batch made and Cleared,
    the bank row tagged "MT ACH" (moves to Reconciled);
  * a different amount waits for a person: accept needs a note;
  * unmatch takes the tag and the batch off and remembers the "no";
  * no bank row past the window = not seen; before = waiting;
  * money orders are their own pull;
  * an edit of a covered day after reconciling shows as changed;
  * THE DAILY BOOK IS NEVER WRITTEN, locked days included;
  * grant / deny / revoke on reads and writes; another store apart.
"""
from datetime import date, datetime, timedelta

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client

ACH = "/api/v2/batches/ach"
THU, FRI = date(2026, 11, 5), date(2026, 11, 6)
MON = date(2026, 11, 9)
GRID = "---00--"   # Thursday and Friday → Monday
# The store's "today" for every test here. The days above are fixed, and
# the pulls list shows only the last LIST_BACK_DAYS (35) days, so on the
# real calendar MON fell off the list after 14 Dec 2026 and every test
# that reads it failed. Pinned a few weeks after MON instead.
TODAY = date(2026, 12, 1)


@pytest.fixture(autouse=True)
def _pinned_today(monkeypatch):
    from api.Modules.Batches.Services import ach_auto
    monkeypatch.setattr(ach_auto, "store_local_today", lambda *_a, **_k: TODAY)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


def _switch(store_id, on=True, key="ach_auto_reconcile"):
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        row = db.session.query(StoreFeatureOverride).filter_by(
            store_id=store_id, flag_key=key).first()
        if row is None:
            db.session.add(StoreFeatureOverride(store_id=store_id, flag_key=key, enabled=on))
        else:
            row.enabled = on
        db.session.commit()


_N = [0]


def _account(store_id):
    from api.Modules.BankSync.Models import StripeBankAccount
    _N[0] += 1
    with db_session():
        a = StripeBankAccount(store_id=store_id, stripe_account_id=f"fca_ach_{_N[0]}",
                              institution_name="Bank", last4="0230", enabled=True)
        db.session.add(a)
        db.session.commit()
        return a.id


def _txn(store_id, acct, cents, day, desc="INTERMEX ACH DEBIT", slug=""):
    from api.Modules.BankSync.Models import BankTransaction
    _N[0] += 1
    with db_session():
        t = BankTransaction(
            store_id=store_id, stripe_bank_account_id=acct,
            stripe_transaction_id=f"txn_ach_{_N[0]}", amount_cents=cents,
            description=desc, category_slug=slug, status="posted",
            posted_at=datetime.combine(day, datetime.min.time()) + timedelta(hours=9),
        )
        db.session.add(t)
        db.session.commit()
        return t.id


def _book(store_id, day, *, company="Intermex", sends=0, fees=0, tax=0,
          commission=0, card=0, payouts=0, locked=False):
    """A day's daily book with one company's Money transfer row (cents)."""
    from api.Modules.DailyBook.Models import DailyReport, MoneyTransferSummary
    with db_session():
        rep = db.session.query(DailyReport).filter_by(store_id=store_id, report_date=day).first()
        if rep is None:
            rep = DailyReport(store_id=store_id, report_date=day)
            db.session.add(rep)
        if locked:
            rep.locked_at = datetime(2026, 11, 8, 12, 0)
        db.session.add(MoneyTransferSummary(
            store_id=store_id, report_date=day, company=company,
            amount_cents=sends, fees_cents=fees, federal_tax_cents=tax,
            commission_cents=commission, debit_card_cents=card or None,
            payouts_cents=payouts or None,
        ))
        db.session.commit()


def _service(store_id, day, service, amount, fees=0, count=None, company="Intermex"):
    from api.Modules.DailyBook.Models import DailyReport, MoneyServiceSummary
    with db_session():
        if db.session.query(DailyReport).filter_by(store_id=store_id, report_date=day).first() is None:
            db.session.add(DailyReport(store_id=store_id, report_date=day))
        db.session.add(MoneyServiceSummary(
            store_id=store_id, report_date=day, company=company, service=service,
            amount_cents=amount, fees_cents=fees, item_count=count,
        ))
        db.session.commit()


def _book_snapshot(store_id):
    """Every daily book row of the store, as plain values."""
    from api.Modules.DailyBook.Models import (
        DailyLineItem, DailyReport, MoneyServiceSummary, MoneyTransferSummary,
    )
    out = []
    with db_session():
        for model in (DailyReport, MoneyTransferSummary, MoneyServiceSummary, DailyLineItem):
            for r in db.session.query(model).filter_by(store_id=store_id).order_by(model.id):
                out.append((model.__name__, tuple(
                    (c.name, getattr(r, c.name)) for c in model.__table__.columns)))
    return out


def _schedule(client, headers, *, company="Intermex", stream="transfers",
              grid=GRID, parts=None, tolerance=0.0, starts=THU.isoformat(),
              words="INTERMEX", expect=201):
    body = {"company": company, "stream": stream, "pull_days": grid,
            "bank_words": words, "tolerance": tolerance, "starts_on": starts,
            "parts": parts or (["sends", "tax", "fees", "debit_card", "payouts",
                                "bill_payment", "top_up", "recharge"]
                               if stream == "transfers" else ["mo_amount", "mo_charge"])}
    resp = client.post(f"{ACH}/schedules", json=body, headers=headers)
    assert resp.status_code == expect, resp.text
    return resp.json()


def _pulls(client, headers):
    resp = client.get(f"{ACH}/pulls", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _pull(body, company="Intermex", on=MON, stream="transfers"):
    return next(p for p in body["pulls"] if p["company"] == company
                and p["scheduled_on"] == on.isoformat() and p["stream"] == stream)


def _two_days(sid):
    # Thursday: 1000 + 50 fee + 10 tax, 100 on card, commission 5
    # (left out). Friday: 500 + 25 + 5, a 40 payout.
    # Expected pull = 1060 - 100 + 530 - 40 = 1450.00
    _book(sid, THU, sends=100_000, fees=5_000, tax=1_000, commission=500, card=10_000)
    _book(sid, FRI, sends=50_000, fees=2_500, tax=500, payouts=4_000)


def _run(client, headers):
    resp = client.post(f"{ACH}/run", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


# ── The calendar ───────────────────────────────────────────


def test_calendar_maps_sales_days_to_bank_days():
    from api.Modules.Batches.Services import ach_calendar as cal
    assert cal.scheduled_pull(GRID, THU) == MON
    assert cal.scheduled_pull(GRID, FRI) == MON
    assert cal.scheduled_pull(GRID, MON) is None
    assert cal.covered_days(GRID, MON, THU) == [THU, FRI]
    assert cal.covered_days(GRID, MON, FRI) == [FRI]          # start day
    # A Monday holiday (MLK day 2026-01-19) moves the run to Tuesday.
    bank_day, first, last = cal.bank_window(date(2026, 1, 19))
    assert bank_day == date(2026, 1, 20)
    assert first == date(2026, 1, 16) and last == date(2026, 1, 21)
    assert date(2026, 11, 26) in cal.bank_holidays(2026)      # Thanksgiving
    assert date(2027, 7, 5) in cal.bank_holidays(2027)        # Jul 4 on Sunday
    assert cal.valid_pull_days(GRID)
    assert not cal.valid_pull_days("-------")
    assert not cal.valid_pull_days("---00-")
    assert not cal.valid_pull_days("---09--")


# ── Switch off ─────────────────────────────────────────────


def test_switch_off_changes_nothing(client, test_store_id, admin):
    sid = test_store_id
    assert client.get(f"{ACH}/setup", headers=admin).json() == {
        "enabled": False, "companies": [], "schedules": [], "parts": [],
        "default_parts": {}}
    assert _pulls(client, admin) == {"enabled": False, "pulls": [], "to_review": 0}
    resp = client.get(f"{ACH}/day?day={THU.isoformat()}", headers=admin)
    assert resp.json() == {"enabled": False, "states": []}
    r = client.post(f"{ACH}/schedules", json={
        "company": "Intermex", "pull_days": GRID, "parts": ["sends"],
        "starts_on": THU.isoformat()}, headers=admin)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "ach_auto_off"
    assert client.post(f"{ACH}/run", headers=admin).status_code == 403
    from api.Modules.Batches.Services.ach_auto import run_after_sync
    with db_session():
        run_after_sync(db.session, sid)
        db.session.commit()
    assert client.get("/api/v2/batches", headers=admin).json()["rows"] == []


# ── Exact match ────────────────────────────────────────────


def test_exact_pull_reconciles_itself_and_never_touches_the_daily_book(
    client, test_store_id, admin,
):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    # Thursday is locked: reconciling moves no money, so it still runs.
    _book(sid, THU, company="Maxi", sends=1, locked=True)
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON)
    _schedule(client, admin)
    before = _book_snapshot(sid)

    assert _run(client, admin) == {"reconciled": 1, "review": 0}

    assert _book_snapshot(sid) == before
    p = _pull(_pulls(client, admin))
    assert p["status"] == "reconciled" and p["expected"] == 1450.0
    assert p["bank_transaction_id"] == tid and p["difference"] == 0.0
    assert p["days"] == [THU.isoformat(), FRI.isoformat()]
    rows = client.get("/api/v2/batches", headers=admin).json()["rows"]
    assert len(rows) == 1
    b = rows[0]
    assert b["auto"] is True and b["ach_state"] == "reconciled"
    assert b["status"] == "Cleared" and b["reconciled"] is True
    assert b["ach_amount"] == 1450.0 and b["expected_ach"] == 1450.0
    assert b["variance"] == 0.0 and b["company"] == "Intermex"
    assert b["transfer_dates"] == "2026-11-05..2026-11-06"
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        t = db.session.get(BankTransaction, tid)
        assert t.category_slug == "mt_ach_intermex"
        assert t.daily_line_item_id is None
    # The tagged row leaves the Bank page's To reconcile tab.
    resp = client.get("/api/v2/bank/transactions?tab=to_reconcile", headers=admin)
    assert tid not in [r["id"] for r in resp.json()["rows"]]
    # Running again changes nothing.
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    assert _book_snapshot(sid) == before


def test_bank_words_and_window_decide_the_candidates(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    _txn(sid, acct, -145_000, MON, desc="MAXI PAYMENT")              # wrong words
    _txn(sid, acct, -145_000, MON + timedelta(days=5))               # too late
    _txn(sid, acct, 145_000, MON)                                    # a deposit
    _txn(sid, acct, -145_000, MON, slug="check_expense")             # tagged else
    _schedule(client, admin)
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    assert _pull(_pulls(client, admin))["status"] == "not_seen"


def test_any_of_several_bank_words_counts(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON, desc="ACH DEBIT INTMX SETTLEMENT")
    _schedule(client, admin, words="INTERMEX, intmx")
    assert _run(client, admin)["reconciled"] == 1
    assert _pull(_pulls(client, admin))["bank_transaction_id"] == tid


def test_a_row_tagged_for_the_company_counts_whatever_its_words(
    client, test_store_id, admin,
):
    # The owner tagged the debit "MT ACH — Viamerica" on the Bank page
    # (or a bank rule did): it is that company's pull even when the
    # bank calls it something else.
    sid = test_store_id
    _switch(sid)
    _book(sid, THU, company="Viamerica", sends=100_000)
    acct = _account(sid)
    other = _txn(sid, acct, -100_000, MON, desc="VIA AMER CORP")
    tagged = _txn(sid, acct, -100_000, MON, desc="VIA AMER CORP", slug="mt_ach_viamerica")
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, sid).companies = "Intermex,Viamerica"
        db.session.commit()
    _schedule(client, admin, company="Viamerica", words="")
    assert _run(client, admin)["reconciled"] == 1
    p = _pull(_pulls(client, admin), company="Viamerica")
    assert p["bank_transaction_id"] == tagged != other


def test_one_debit_for_the_exact_amount_is_the_pull_whatever_its_words(
    client, test_store_id, admin,
):
    # The owner's ViaAmerica: the bank writes "ACH/Viamericas - ePay",
    # which does not carry "viaamerica". One untagged debit for the
    # exact amount, to the cent, naming no other company, is the pull.
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    _txn(sid, acct, -145_001, MON, desc="SOMETHING ELSE")       # a cent off
    _txn(sid, acct, -145_000, MON, desc="MAXI PAYMENT")          # names Maxi
    tid = _txn(sid, acct, -145_000, MON, desc="ACH/Viamericas - ePay")
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, sid).companies = "Intermex,Maxi,Barri"
        db.session.commit()
    _schedule(client, admin, words="")
    assert _run(client, admin)["reconciled"] == 1
    p = _pull(_pulls(client, admin))
    assert p["bank_transaction_id"] == tid and p["status"] == "reconciled"
    assert p["method"] == "amount"


def test_two_debits_for_the_exact_amount_wait_for_a_person(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    _txn(sid, acct, -145_000, MON, desc="ACH/Viamericas - ePay")
    _txn(sid, acct, -145_000, MON, desc="RENT PAYMENT")
    _schedule(client, admin, words="")
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    assert _pull(_pulls(client, admin))["bank_transaction_id"] is None


def test_company_ach_tags_sit_with_the_other_ach_tags(client, test_store_id, admin):
    from api.Modules.BankSync.Services.categories import bank_category_groups
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).companies = "Intermex,ViaAmerica"
        db.session.commit()
        other = dict(bank_category_groups(db.session, test_store_id))["Other (no daily-book impact)"]
        slugs = [s for s, _l in other]
        assert slugs.index("mt_ach_viaamerica") == slugs.index("mt_ach_barri") + 1


def test_accepting_a_row_by_hand_learns_the_banks_word(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    # A dollar off, so the exact-amount rule does not take it.
    tid = _txn(sid, acct, -145_100, MON, desc="ACH DEBIT INTMXUSA PPD 88123")
    sched = _schedule(client, admin)["schedule"]
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    r = client.post(f"{ACH}/pull/accept", json={
        "schedule_id": sched["id"], "scheduled_on": MON.isoformat(),
        "bank_transaction_id": tid, "note": "Fee"}, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["learned_word"] == "INTMXUSA"
    assert r.json()["pull"]["status"] == "accepted"
    setup = client.get(f"{ACH}/setup", headers=admin).json()
    assert setup["schedules"][0]["bank_words"] == "INTERMEX, INTMXUSA"
    # Next week's debit with the same wording reconciles by itself.
    nxt = MON + timedelta(days=7)
    _book(sid, THU + timedelta(days=7), sends=10_000)
    _txn(sid, acct, -10_000, nxt, desc="RENT PAYMENT")   # same amount: amount alone can't tell
    mine = _txn(sid, acct, -10_000, nxt, desc="ACH DEBIT INTMXUSA PPD 99001")
    assert _run(client, admin)["reconciled"] == 1
    assert _pull(_pulls(client, admin), on=nxt)["bank_transaction_id"] == mine


def test_a_known_word_or_boilerplate_teaches_nothing(client, test_store_id, admin):
    from api.Modules.Batches.Services.ach_auto import learned_word
    assert learned_word("ACH DEBIT WEB PPD 12345") == ""
    assert learned_word("Electronic Withdrawal VIAMERICAS INC") == "VIAMERICAS"
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON)   # "INTERMEX ACH DEBIT"
    sched = _schedule(client, admin, words="")["schedule"]
    r = client.post(f"{ACH}/pull/accept", json={
        "schedule_id": sched["id"], "scheduled_on": MON.isoformat(),
        "bank_transaction_id": tid}, headers=admin)
    assert r.status_code == 200 and r.json()["learned_word"] == ""
    assert client.get(f"{ACH}/setup", headers=admin).json()["schedules"][0]["bank_words"] == ""


def test_two_exact_rows_wait_for_a_person(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    a = _txn(sid, acct, -145_000, MON)
    _txn(sid, acct, -145_000, MON + timedelta(days=1))
    _schedule(client, admin)
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    p = _pull(_pulls(client, admin))
    assert p["status"] == "review" and p["bank_transaction_id"] is None
    body = _pulls(client, admin)
    assert body["to_review"] == 1
    sched_id = p["schedule_id"]
    r = client.post(f"{ACH}/pull/accept", json={
        "schedule_id": sched_id, "scheduled_on": MON.isoformat(),
        "bank_transaction_id": a}, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["pull"]["status"] == "reconciled"


def test_tolerance_lets_a_small_difference_through(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    _txn(sid, acct, -145_050, MON)
    _schedule(client, admin, tolerance=1.0)
    assert _run(client, admin)["reconciled"] == 1
    assert _pull(_pulls(client, admin))["difference"] == 0.5


# ── A person ───────────────────────────────────────────────


def test_a_different_amount_waits_and_is_accepted_with_a_note(
    client, test_store_id, admin,
):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -146_240, MON)
    sched = _schedule(client, admin)["schedule"]
    before = _book_snapshot(sid)
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    p = _pull(_pulls(client, admin))
    assert p["status"] == "review" and p["bank_transaction_id"] == tid
    assert p["difference"] == 12.4
    rows = client.get("/api/v2/batches", headers=admin).json()["rows"]
    assert rows[0]["status"] == "Pending" and rows[0]["reconciled"] is False
    assert rows[0]["variance"] == 12.4
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        assert db.session.get(BankTransaction, tid).category_slug == ""

    detail = client.get(f"{ACH}/pull?schedule_id={sched['id']}&scheduled_on={MON.isoformat()}",
                        headers=admin)
    assert detail.status_code == 200, detail.text
    d = detail.json()
    assert [x["total"] for x in d["days"]] == [960.0, 490.0]
    assert d["days"][0]["parts"]["debit_card"] == -100.0
    assert d["days"][0]["has_book"] is True
    assert tid in [c["id"] for c in d["candidates"]]

    key = {"schedule_id": sched["id"], "scheduled_on": MON.isoformat(),
           "bank_transaction_id": tid}
    r = client.post(f"{ACH}/pull/accept", json=key, headers=admin)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "note_required"
    r = client.post(f"{ACH}/pull/accept", json={**key, "note": "Fee change"}, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["pull"]["status"] == "accepted"
    assert r.json()["pull"]["note"] == "Fee change"
    rows = client.get("/api/v2/batches", headers=admin).json()["rows"]
    assert rows[0]["status"] == "Cleared" and rows[0]["ach_state"] == "accepted"
    with db_session():
        assert db.session.get(BankTransaction, tid).category_slug == "mt_ach_intermex"
    r = client.post(f"{ACH}/pull/accept", json={**key, "note": "x"}, headers=admin)
    assert r.status_code == 409
    assert _book_snapshot(sid) == before


def test_unmatch_takes_off_the_tag_and_batch_and_remembers_the_no(
    client, test_store_id, admin,
):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON)
    sched = _schedule(client, admin)["schedule"]
    _run(client, admin)
    key = {"schedule_id": sched["id"], "scheduled_on": MON.isoformat()}
    r = client.post(f"{ACH}/pull/unmatch", json=key, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["pull"]["status"] == "review"
    assert r.json()["pull"]["bank_transaction_id"] is None
    assert client.get("/api/v2/batches", headers=admin).json()["rows"] == []
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        assert db.session.get(BankTransaction, tid).category_slug == ""
    # The "no" is remembered: the matcher does not link it again, but
    # the person can still pick it (owner, 2026-12-15).
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    d = client.get(f"{ACH}/pull?schedule_id={sched['id']}&scheduled_on={MON.isoformat()}",
                   headers=admin).json()
    assert tid in [c["id"] for c in d["candidates"]]
    r = client.post(f"{ACH}/pull/accept", json={**key, "bank_transaction_id": tid},
                    headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["pull"]["status"] == "reconciled"
    client.post(f"{ACH}/pull/unmatch", json=key, headers=admin)
    assert client.post(f"{ACH}/pull/unmatch", json=key, headers=admin).status_code == 409


def test_a_tag_the_person_set_stays_on_unmatch(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON, slug="mt_ach_intermex")
    sched = _schedule(client, admin)["schedule"]
    assert _run(client, admin)["reconciled"] == 1
    client.post(f"{ACH}/pull/unmatch", json={
        "schedule_id": sched["id"], "scheduled_on": MON.isoformat()}, headers=admin)
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        assert db.session.get(BankTransaction, tid).category_slug == "mt_ach_intermex"


def test_accept_refuses_a_bank_row_that_cannot_be_the_pull(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    deposit = _txn(sid, acct, 145_000, MON)
    booked = _txn(sid, acct, -145_000, MON, slug="check_expense")
    sched = _schedule(client, admin)["schedule"]
    for bad in (deposit, booked, 999_999):
        r = client.post(f"{ACH}/pull/accept", json={
            "schedule_id": sched["id"], "scheduled_on": MON.isoformat(),
            "bank_transaction_id": bad, "note": "x"}, headers=admin)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_bank_row"
    r = client.post(f"{ACH}/pull/accept", json={
        "schedule_id": sched["id"], "scheduled_on": (MON + timedelta(days=1)).isoformat(),
        "bank_transaction_id": deposit, "note": "x"}, headers=admin)
    assert r.json()["detail"]["code"] == "not_scheduled"


# ── Live states ────────────────────────────────────────────


def test_waiting_not_seen_and_changed(client, test_store_id, admin):
    from api.Modules.Batches.Services import ach_auto
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    _schedule(client, admin)
    with db_session():
        views = {v.scheduled_on: v for v in ach_auto.list_pulls(
            db.session, sid, today=date(2026, 11, 9))}
        assert views[MON].status == "waiting"
        views = {v.scheduled_on: v for v in ach_auto.list_pulls(
            db.session, sid, today=date(2026, 11, 11))}
        assert views[MON].status == "not_seen"

    acct = _account(sid)
    _txn(sid, acct, -145_000, MON)
    _run(client, admin)
    # A covered day edited after the pull was reconciled.
    from api.Modules.DailyBook.Models import MoneyTransferSummary
    with db_session():
        row = db.session.query(MoneyTransferSummary).filter_by(
            store_id=sid, report_date=FRI).first()
        row.fees_cents = 3_000
        db.session.commit()
    p = _pull(_pulls(client, admin))
    assert p["status"] == "changed"
    assert p["expected"] == 1455.0 and p["reconciled_expected"] == 1450.0


def _detail(client, headers, sched_id, on=MON):
    r = client.get(f"{ACH}/pull?schedule_id={sched_id}&scheduled_on={on.isoformat()}",
                   headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_typed_batch_covers_the_pull_and_nothing_is_matched_twice(
    client, test_store_id, admin,
):
    # The owner reconciled Monday's Intermex by hand before switching
    # this on, then moved Start from back: no second batch appears.
    from api.Modules.Batches.Models import ACHBatch
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    _txn(sid, acct, -145_000, MON)
    with db_session():
        db.session.add(ACHBatch(store_id=sid, company="intermex", batch_ref="HAND-1",
                                ach_date=MON, ach_amount_cents=145_000, status="Cleared"))
        db.session.commit()
    sched = _schedule(client, admin)["schedule"]
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    p = _pull(_pulls(client, admin))
    assert p["status"] == "by_hand" and p["bank_amount"] == 1450.0
    with db_session():
        assert db.session.query(ACHBatch).filter_by(store_id=sid).count() == 1
    assert _detail(client, admin, sched["id"])["reason"] == "by_hand"
    # Not a "to check" item in the bell either.
    assert _pulls(client, admin)["to_review"] == 0


def test_the_pull_says_why_it_is_not_reconciled(client, test_store_id, admin):
    from api.Modules.Batches.Services import ach_auto
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    sched = _schedule(client, admin, words="INTERMEX, INTMX")["schedule"]

    # Nothing in the bank with the words, and not one exact debit.
    _txn(sid, acct, -99_000, MON, desc="ACH/Viamericas - ePay")
    d = _detail(client, admin, sched["id"])
    assert d["reason"] == "no_words"
    assert d["words"] == ["intermex", "intmx"]
    assert (d["window_first"], d["window_last"]) == ("2026-11-06", "2026-11-10")
    assert d["candidates"][0]["description"] == "ACH/Viamericas - ePay"

    # Still inside the bank's window: not due yet.
    with db_session():
        view, _c = ach_auto.pull_detail(db.session, sid, sched["id"], MON, today=MON)
        assert ach_auto.explain(view) == "not_due"

    # A debit with the words, a little off.
    _txn(sid, acct, -146_000, MON)
    _run(client, admin)
    assert _detail(client, admin, sched["id"])["reason"] == "amount_off"


def test_a_missing_daily_book_day_is_named_first(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _book(sid, THU, sends=100_000)        # Friday never saved
    sched = _schedule(client, admin)["schedule"]
    d = _detail(client, admin, sched["id"])
    assert d["reason"] == "no_book"
    assert [x["has_book"] for x in d["days"]] == [True, False]


def test_two_exact_debits_say_so(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    _txn(sid, acct, -145_000, MON)
    _txn(sid, acct, -145_000, MON + timedelta(days=1))
    sched = _schedule(client, admin)["schedule"]
    _run(client, admin)
    assert _detail(client, admin, sched["id"])["reason"] == "two_rows"


def test_daily_book_pill_reads_each_company(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    _txn(sid, acct, -145_000, MON)
    _schedule(client, admin)
    _run(client, admin)
    before = _book_snapshot(sid)
    body = client.get(f"{ACH}/day?day={FRI.isoformat()}", headers=admin).json()
    assert body["enabled"] is True
    (s,) = body["states"]
    assert s["company"] == "Intermex" and s["status"] == "reconciled"
    assert s["bank_date"] == MON.isoformat() and s["scheduled_on"] == MON.isoformat()
    # A day the company does not pull, or before the start: nothing.
    assert client.get(f"{ACH}/day?day={MON.isoformat()}", headers=admin).json()["states"] == []
    assert client.get(f"{ACH}/day?day=2026-10-30", headers=admin).json()["states"] == []
    assert _book_snapshot(sid) == before


def test_money_orders_are_their_own_pull(client, test_store_id, admin):
    from api.Modules.Tenancy.Models import Store
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    with db_session():
        db.session.get(Store, sid).money_order_charges = '{"Intermex": 0.30}'
        db.session.commit()
    # 10 money orders of $500 face value: pulled 500 + 10 × 0.30.
    _service(sid, THU, "money_order", 50_000, fees=2_000, count=10)
    # A bill payment goes with the transfers: 1450 + 100 + 2 = 1552.
    _service(sid, FRI, "bill_payment", 10_000, fees=200)
    acct = _account(sid)
    t_tr = _txn(sid, acct, -155_200, MON)
    t_mo = _txn(sid, acct, -50_300, MON, desc="INTERMEX MO SETTLEMENT")
    _schedule(client, admin)
    _schedule(client, admin, stream="money_orders")
    assert _run(client, admin) == {"reconciled": 2, "review": 0}
    body = _pulls(client, admin)
    assert _pull(body)["bank_transaction_id"] == t_tr
    mo = _pull(body, stream="money_orders")
    assert mo["bank_transaction_id"] == t_mo and mo["expected"] == 503.0
    refs = sorted(r["batch_ref"] for r in client.get("/api/v2/batches", headers=admin).json()["rows"])
    assert refs == ["ACH-INTERMEX-20261109", "ACH-INTERMEX-20261109-MO"]


def test_auto_batches_stay_out_of_the_card_credit_chain(client, test_store_id, admin):
    from api.Modules.Batches.Models import ACHBatch
    from api.Modules.Transfers.Models import Transfer
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    _txn(sid, acct, -145_000, MON)
    _schedule(client, admin)
    with db_session():
        db.session.add(ACHBatch(store_id=sid, ach_date=date(2026, 11, 2),
                                company="Intermex", batch_ref="M1", ach_amount=0))
        db.session.add(ACHBatch(store_id=sid, ach_date=date(2026, 11, 16),
                                company="Intermex", batch_ref="M2", ach_amount=0))
        db.session.add(Transfer(store_id=sid, send_date=date(2026, 11, 1), company="Intermex",
                                service_type="Money Transfer", sender_name="S",
                                send_amount=100.0, fee=5.0, federal_tax=0.0, batch_id="M1",
                                status="Sent", payment_method="debit_card"))
        db.session.commit()
    _run(client, admin)
    rows = {r["batch_ref"]: r for r in client.get("/api/v2/batches", headers=admin).json()["rows"]}
    # M1's card send is credited on M2, the auto batch between them
    # takes no part.
    assert rows["M2"]["card_credit"] == 105.0 and rows["M2"]["card_credit_from"] == "M1"
    assert rows["ACH-INTERMEX-20261109"]["card_credit"] == 0.0


# ── The schedule ───────────────────────────────────────────


def test_setup_lists_companies_parts_and_schedules(client, test_store_id, admin):
    _switch(test_store_id)
    sched = _schedule(client, admin, words="")["schedule"]
    body = client.get(f"{ACH}/setup", headers=admin).json()
    assert body["enabled"] is True
    assert body["companies"] == ["Intermex", "Maxi", "Barri"]
    assert body["schedules"] == [sched]
    assert "commission" not in body["default_parts"]["transfers"]
    assert {p["key"]: p["sign"] for p in body["parts"]}["commission"] == -1
    r = client.put(f"{ACH}/schedules/{sched['id']}", headers=admin, json={
        "company": "intermex", "pull_days": "1111111", "parts": ["sends", "commission"],
        "starts_on": "2026-11-01", "active": False, "tolerance": 0.25})
    assert r.status_code == 200, r.text
    s = r.json()["schedule"]
    assert s["company"] == "Intermex" and s["parts"] == ["sends", "commission"]
    assert s["active"] is False and s["tolerance"] == 0.25


@pytest.mark.parametrize("change,code", [
    ({"company": "Nobody"}, "unknown_company"),
    ({"pull_days": "-------"}, "bad_pull_days"),
    ({"parts": ["mo_amount"]}, "bad_parts"),
    ({"parts": ["nope"]}, "bad_parts"),
])
def test_schedule_refuses_bad_values(client, test_store_id, admin, change, code):
    _switch(test_store_id)
    body = {"company": "Intermex", "pull_days": GRID, "parts": ["sends"],
            "starts_on": THU.isoformat(), **change}
    r = client.post(f"{ACH}/schedules", json=body, headers=admin)
    assert r.status_code == 422 and r.json()["detail"]["code"] == code


def test_schedule_duplicate_and_delete(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    s = _schedule(client, admin)["schedule"]
    r = client.post(f"{ACH}/schedules", json={
        "company": "INTERMEX", "pull_days": GRID, "parts": ["sends"],
        "starts_on": THU.isoformat()}, headers=admin)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "duplicate"
    _schedule(client, admin, stream="money_orders")       # another stream is fine
    # With a matched pull it cannot be deleted, only switched off.
    _two_days(sid)
    _txn(sid, _account(sid), -145_000, MON)
    _run(client, admin)
    r = client.delete(f"{ACH}/schedules/{s['id']}", headers=admin)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "in_use"
    m = _schedule(client, admin, company="Maxi")["schedule"]
    assert client.delete(f"{ACH}/schedules/{m['id']}", headers=admin).json() == {"ok": True}
    assert client.delete(f"{ACH}/schedules/{m['id']}", headers=admin).status_code == 404


def test_writes_are_audited(client, test_store_id, admin):
    from api.Modules.Audit.Models import OperatorAuditLog
    _switch(test_store_id)
    _schedule(client, admin)
    _run(client, admin)
    with db_session():
        actions = {(a.target_type, a.action) for a in db.session.query(OperatorAuditLog)}
    assert ("ach_pull", "create") in actions and ("ach_pull", "run") in actions


def test_bank_picker_lists_an_ach_tag_for_every_company(client, test_store_id, admin):
    from api.Modules.BankSync.Services.categories import (
        bank_category_label, is_valid_bank_category,
    )
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).companies = "Intermex,Viamericas"
        db.session.commit()
        assert is_valid_bank_category(db.session, "mt_ach_viamericas", test_store_id)
        assert is_valid_bank_category(db.session, "mt_ach_intermex", test_store_id)
        assert bank_category_label("mt_ach_viamericas") == "MT ACH — Viamericas"


# ── Who may ────────────────────────────────────────────────


def test_reads_need_batches_read_and_writes_batches_update(client, test_store_id):
    sid = test_store_id
    _switch(sid)
    deny_update = {"batches": {"read": True, "create": False, "update": False, "delete": False}}
    c, jwt = make_employee_client(sid, permissions=deny_update)
    h = _h(jwt)
    assert c.get(f"{ACH}/setup", headers=h).status_code == 200
    assert c.get(f"{ACH}/pulls", headers=h).status_code == 200
    body = {"company": "Intermex", "pull_days": GRID, "parts": ["sends"],
            "starts_on": THU.isoformat()}
    assert c.post(f"{ACH}/schedules", json=body, headers=h).status_code == 403
    assert c.post(f"{ACH}/run", headers=h).status_code == 403
    assert c.post(f"{ACH}/pull/unmatch", json={"schedule_id": 1, "scheduled_on": MON.isoformat()},
                  headers=h).status_code == 403

    grant = {"batches": {"read": True, "create": False, "update": True, "delete": False}}
    c2, jwt2 = make_employee_client(sid, username_suffix="emp2", permissions=grant)
    assert c2.post(f"{ACH}/schedules", json=body, headers=_h(jwt2)).status_code == 201

    no_read = {"batches": {"read": False, "create": False, "update": False, "delete": False}}
    c3, jwt3 = make_employee_client(sid, username_suffix="emp3", permissions=no_read)
    for path in ("/setup", "/pulls", f"/day?day={THU.isoformat()}"):
        assert c3.get(f"{ACH}{path}", headers=_h(jwt3)).status_code == 403


def test_revoking_update_takes_effect_at_once(client, test_store_id):
    from api.Core.Permissions import set_user_permissions
    from api.Modules.Tenancy.Models import User
    sid = test_store_id
    _switch(sid)
    grant = {"batches": {"read": True, "create": False, "update": True, "delete": False}}
    c, jwt = make_employee_client(sid, username_suffix="rv", permissions=grant)
    assert c.post(f"{ACH}/run", headers=_h(jwt)).status_code == 200
    with db_session():
        uid = db.session.query(User).filter(User.username.like("rv_%")).first().id
    set_user_permissions(sid, uid, {"batches": {"read": True, "create": False,
                                                "update": False, "delete": False}})
    assert c.post(f"{ACH}/run", headers=_h(jwt)).status_code == 403


def test_another_stores_bank_rows_and_schedules_stay_apart(client, test_store_id, admin):
    from api.Modules.Tenancy.Models import Store
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    with db_session():
        other = Store(name="Other", slug="other-ach", email="o@x.com", plan="trial")
        db.session.add(other)
        db.session.commit()
        oid = other.id
    _txn(oid, _account(oid), -145_000, MON)
    s = _schedule(client, admin)["schedule"]
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    from api.Modules.Batches.Models import ACHSchedule
    with db_session():
        db.session.add(ACHSchedule(store_id=oid, company="Intermex", stream="transfers",
                                   pull_days=GRID, bank_words="", parts="sends",
                                   tolerance_cents=0, starts_on=THU, active=True))
        db.session.commit()
        foreign = db.session.query(ACHSchedule).filter_by(store_id=oid).first().id
    assert client.get(f"{ACH}/pull?schedule_id={foreign}&scheduled_on={MON.isoformat()}",
                      headers=admin).status_code == 404
    assert client.delete(f"{ACH}/schedules/{foreign}", headers=admin).status_code == 404
    assert [x["id"] for x in client.get(f"{ACH}/setup", headers=admin).json()["schedules"]] == [s["id"]]


def test_sync_hook_runs_the_matcher_and_never_fails_the_sync(client, test_store_id, admin):
    from api.Modules.Batches.Services import ach_auto
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    _txn(sid, _account(sid), -145_000, MON)
    _schedule(client, admin)
    with db_session():
        ach_auto.run_after_sync(db.session, sid)
        db.session.commit()
    assert _pull(_pulls(client, admin))["status"] == "reconciled"
