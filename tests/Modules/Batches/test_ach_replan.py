"""Editing a company's ACH schedule re-plans its pulls, and an
unmatched bank row can be picked again (owner, 2026-12-15:
"everything needs to work together"; Batches CLAUDE.md "Editing a
schedule").

  * new sales days → a stored pull with other days is let go and
    worked out again at once, its bank row picked up again;
  * new figures (parts) → an automatic match the figures no longer
    give is let go and worked out again; never a second batch;
  * a pull a person accepted for the same days stays and shows
    "changed"; they accept it again;
  * a daily book edit → the next bank check works an automatic match
    out again by itself; a person's accept shows "changed";
  * an unmatched row is offered in the picker; the matcher keeps off it;
  * the daily book is never written; a switched-off schedule is left;
  * the edit still needs batches.update.
"""
from api.Modules.Batches.Models import ACHBatch, ACHPull
from tests._app import db, db_session
from tests.Modules.Batches.test_ach_auto import (  # noqa: F401 (fixtures)
    ACH, FRI, GRID, MON, THU, _account, _book_snapshot, _detail, _h,
    _pinned_today, _pull, _pulls, _run, _schedule, _switch, _two_days, _txn,
    admin,
)
from tests.conftest import make_employee_client

ALL_PARTS = ["sends", "tax", "fees", "debit_card", "payouts",
             "bill_payment", "top_up", "recharge"]


def _edit(client, headers, sched, **over):
    body = {"company": sched["company"], "stream": sched["stream"],
            "pull_days": sched["pull_days"], "bank_words": sched["bank_words"],
            "parts": sched["parts"], "tolerance": sched["tolerance"],
            "starts_on": sched["starts_on"], "active": sched["active"], **over}
    r = client.put(f"{ACH}/schedules/{sched['id']}", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["schedule"]


def _batches(sid):
    with db_session():
        return db.session.query(ACHBatch).filter_by(store_id=sid).count()


def _key(sched, on=MON):
    return {"schedule_id": sched["id"], "scheduled_on": on.isoformat()}


def test_new_sales_days_rework_the_pull_and_pick_the_row_up_again(
    client, test_store_id, admin,
):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)                       # Thu 960 + Fri 490 = 1450
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON)
    # Set up wrong: only Thursday goes to Monday.
    sched = _schedule(client, admin, grid="---0---")["schedule"]
    _run(client, admin)
    p = _pull(_pulls(client, admin))
    assert p["status"] == "review" and p["days"] == [THU.isoformat()]
    # The person unmatches, then fixes the days.
    assert client.post(f"{ACH}/pull/unmatch", json=_key(sched),
                       headers=admin).status_code == 200
    before = _book_snapshot(sid)
    _edit(client, admin, sched, pull_days=GRID)
    p = _pull(_pulls(client, admin))
    assert p["days"] == [THU.isoformat(), FRI.isoformat()]
    assert p["expected"] == 1450.0
    assert p["status"] == "reconciled" and p["bank_transaction_id"] == tid
    assert _batches(sid) == 1
    assert _book_snapshot(sid) == before


def test_new_figures_rework_an_automatic_match_without_a_second_batch(
    client, test_store_id, admin,
):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON)
    sched = _schedule(client, admin)["schedule"]
    assert _run(client, admin)["reconciled"] == 1
    # Tax left out: the pull is now 1435, the bank still 1450.
    _edit(client, admin, sched, parts=[p for p in ALL_PARTS if p != "tax"])
    p = _pull(_pulls(client, admin))
    assert p["expected"] == 1435.0
    assert p["status"] == "review" and p["bank_transaction_id"] == tid
    assert _batches(sid) == 1
    # Put back: reconciled again, still one batch.
    _edit(client, admin, sched, parts=ALL_PARTS)
    p = _pull(_pulls(client, admin))
    assert p["status"] == "reconciled" and p["bank_transaction_id"] == tid
    assert _batches(sid) == 1


def test_a_persons_accept_stays_shows_changed_and_is_accepted_again(
    client, test_store_id, admin,
):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -146_240, MON)          # 12.40 more
    sched = _schedule(client, admin)["schedule"]
    _run(client, admin)
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        **_key(sched), "bank_transaction_id": tid, "note": "Fee change"})
    assert r.status_code == 200, r.text
    _edit(client, admin, sched, parts=[p for p in ALL_PARTS if p != "tax"])
    p = _pull(_pulls(client, admin))
    assert p["status"] == "changed" and p["note"] == "Fee change"
    assert p["bank_transaction_id"] == tid
    d = _detail(client, admin, sched["id"])
    assert d["reason"] == "changed" and tid in [c["id"] for c in d["candidates"]]
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        **_key(sched), "bank_transaction_id": tid, "note": "Tax left out"})
    assert r.status_code == 200, r.text
    assert r.json()["pull"]["status"] == "accepted"
    assert r.json()["pull"]["expected"] == 1435.0
    assert _batches(sid) == 1
    # Done and unchanged: closed again.
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        **_key(sched), "bank_transaction_id": tid, "note": "x"})
    assert r.status_code == 409


def test_a_daily_book_edit_after_reconciling_is_accepted_again(
    client, test_store_id, admin,
):
    from api.Modules.DailyBook.Models import MoneyTransferSummary
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON)
    sched = _schedule(client, admin)["schedule"]
    _run(client, admin)
    with db_session():
        row = db.session.query(MoneyTransferSummary).filter_by(
            store_id=sid, report_date=FRI).first()
        row.fees_cents = 3_000                    # +5.00
        db.session.commit()
    assert _pull(_pulls(client, admin))["status"] == "changed"
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        **_key(sched), "bank_transaction_id": tid, "note": "Fee fixed later"})
    assert r.status_code == 200, r.text
    assert r.json()["pull"]["status"] == "accepted"
    assert _batches(sid) == 1


def test_a_switched_off_schedule_is_left_alone(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON)
    sched = _schedule(client, admin)["schedule"]
    _run(client, admin)
    _edit(client, admin, sched, active=False)
    with db_session():
        pull = db.session.query(ACHPull).filter_by(store_id=sid).one()
        assert pull.state == "reconciled" and pull.bank_transaction_id == tid


def test_another_companys_pulls_are_not_touched(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    _txn(sid, acct, -145_000, MON)
    sched = _schedule(client, admin)["schedule"]
    maxi = _schedule(client, admin, company="Maxi", words="MAXI")["schedule"]
    _run(client, admin)
    with db_session():
        before = [(p.company, p.state, p.bank_transaction_id)
                  for p in db.session.query(ACHPull).filter_by(store_id=sid)]
    _edit(client, admin, maxi, parts=["sends"])
    with db_session():
        after = [(p.company, p.state, p.bank_transaction_id)
                 for p in db.session.query(ACHPull).filter_by(store_id=sid)]
    assert after == before
    assert sched["company"] == "Intermex"


def test_editing_needs_batches_update(client, test_store_id, admin):
    sid = test_store_id
    _switch(sid)
    sched = _schedule(client, admin)["schedule"]
    deny = {"batches": {"read": True, "create": False, "update": False, "delete": False}}
    c, jwt = make_employee_client(sid, permissions=deny)
    body = {**{k: sched[k] for k in ("company", "stream", "bank_words", "parts",
                                      "tolerance", "starts_on", "active")},
            "pull_days": "---0---"}
    r = c.put(f"{ACH}/schedules/{sched['id']}", json=body, headers=_h(jwt))
    assert r.status_code == 403


def test_a_daily_book_edit_rechecks_an_automatic_match_by_itself(
    client, test_store_id, admin,
):
    from api.Modules.DailyBook.Models import MoneyTransferSummary
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON)
    _schedule(client, admin)
    _run(client, admin)
    before_fees = None
    with db_session():
        row = db.session.query(MoneyTransferSummary).filter_by(
            store_id=sid, report_date=FRI).first()
        before_fees = row.fees_cents
        row.fees_cents = 3_000                    # +5.00
        db.session.commit()
    # The next bank check (every sync runs it) works it out again.
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    p = _pull(_pulls(client, admin))
    assert p["status"] == "review" and p["expected"] == 1455.0
    assert p["bank_transaction_id"] == tid
    # The cashier fixes the typo back: reconciled again by itself.
    with db_session():
        row = db.session.query(MoneyTransferSummary).filter_by(
            store_id=sid, report_date=FRI).first()
        row.fees_cents = before_fees
        db.session.commit()
    assert _run(client, admin)["reconciled"] == 1
    assert _pull(_pulls(client, admin))["status"] == "reconciled"
    assert _batches(sid) == 1


def test_a_pull_older_than_the_matcher_reaches_is_kept(
    client, test_store_id, admin, monkeypatch,
):
    from datetime import timedelta

    from api.Modules.Batches.Services import ach_auto
    sid = test_store_id
    _switch(sid)
    _two_days(sid)
    acct = _account(sid)
    tid = _txn(sid, acct, -145_000, MON)
    sched = _schedule(client, admin)["schedule"]
    _run(client, admin)
    later = MON + timedelta(days=ach_auto.LOOKBACK_DAYS + 1)
    monkeypatch.setattr(ach_auto, "store_local_today", lambda *_a, **_k: later)
    _edit(client, admin, sched, parts=[p for p in ALL_PARTS if p != "tax"])
    _run(client, admin)
    with db_session():
        pull = db.session.query(ACHPull).filter_by(store_id=sid).one()
        assert pull.state == "reconciled" and pull.bank_transaction_id == tid
