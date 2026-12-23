"""A batch typed by hand beside a company's ACH calendar (owner,
2026-12-22: an automatic bank never stops typing; the same money counts
once; what the person saved stands). Batches CLAUDE.md "A typed batch
wins".

* one typed batch covers one pull, the one it fits best;
* the bank row is put on it: one batch, the person's figures untouched;
* a pull that already has a batch asks first; a second one can be added;
* an automatic batch a person changed is theirs;
* random stores: every pull has exactly one batch, whatever came first.
"""
import random
from datetime import date, timedelta

import pytest

from tests._app import db, db_session
from tests.conftest import make_employee_client
from tests.Modules.Batches.test_ach_auto import (  # noqa: F401 (fixtures)
    ACH, FRI, MON, THU, _account, _book, _book_snapshot, _detail, _h,
    _pinned_today, _pull, _pulls, _run, _schedule, _service, _two_days, _txn,
    admin,
)

URL = "/api/v2/batches"
DAILY = "1234000"     # each day on the next bank day; the weekend on Monday


def _type(client, h, amount, day=MON, ref="HAND", company="Intermex", **extra):
    return client.post(URL, headers=h, json={
        "ach_date": day.isoformat(), "company": company, "batch_ref": ref,
        "ach_amount": amount, "status": "Pending", **extra})


def _edit(client, h, row, **changes):
    keys = ("ach_date", "company", "batch_ref", "ach_amount", "transfer_dates",
            "status", "reconciled", "notes")
    r = client.put(f"{URL}/{row['id']}", headers=h,
                   json={**{k: row[k] for k in keys}, **changes})
    assert r.status_code == 200, r.text
    return r.json()["batch"]


def _rows(client, h):
    return {b["batch_ref"]: b for b in client.get(URL, headers=h).json()["rows"]}


def _more(sid, day, cents):
    """The day's daily book is edited: more sends."""
    from api.Modules.DailyBook.Models import MoneyTransferSummary
    with db_session():
        row = db.session.query(MoneyTransferSummary).filter_by(
            store_id=sid, report_date=day).one()
        row.amount_cents += cents
        db.session.commit()


def _tag_of(txn_id):
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        return db.session.get(BankTransaction, txn_id).category_slug or ""


def _key(sched, on=MON):
    return {"schedule_id": sched["id"], "scheduled_on": on.isoformat()}


# ── Typed first ────────────────────────────────────────────


def test_a_store_with_no_bank_types_its_batches(client, test_store_id, admin):
    _two_days(test_store_id)
    _schedule(client, admin)
    book = _book_snapshot(test_store_id)
    assert _type(client, admin, 1450).status_code == 201
    assert _pull(_pulls(client, admin))["status"] == "by_hand"
    assert _pulls(client, admin)["to_review"] == 0
    assert _book_snapshot(test_store_id) == book


@pytest.mark.parametrize("amount", [1450, 1400.25])
def test_the_bank_row_goes_on_the_typed_batch(client, test_store_id, admin, amount):
    """Also when it is not what the daily book says: their figure."""
    sid = test_store_id
    _two_days(sid)
    sched = _schedule(client, admin)["schedule"]
    _type(client, admin, amount, notes="from the statement")
    txn = _txn(sid, _account(sid), -round(amount * 100), MON)
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    rows = _rows(client, admin)
    assert list(rows) == ["HAND"]
    assert (rows["HAND"]["ach_amount"], rows["HAND"]["notes"]) == (amount, "from the statement")
    assert (rows["HAND"]["status"], rows["HAND"]["reconciled"], rows["HAND"]["auto"]) == (
        "Cleared", True, False)
    assert _tag_of(txn) == "mt_ach_intermex"
    # A second look, and an edit of the daily book, change nothing.
    _more(sid, FRI, 700)
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    assert _pull(_pulls(client, admin))["status"] == "reconciled"
    # "Not this one": the bank row is free again, the batch stays.
    r = client.post(f"{ACH}/pull/unmatch", headers=admin, json=_key(sched))
    assert r.status_code == 200, r.text
    row = _rows(client, admin)["HAND"]
    assert (row["status"], row["reconciled"], row["ach_amount"]) == ("Pending", False, amount)
    assert _tag_of(txn) == "" and _pull(_pulls(client, admin))["status"] == "by_hand"


def test_a_batch_the_person_cleared_stays_cleared(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    sched = _schedule(client, admin)["schedule"]
    _type(client, admin, 1450, status="Cleared", reconciled=True)
    _txn(sid, _account(sid), -145_000, MON)
    _run(client, admin)
    client.post(f"{ACH}/pull/unmatch", headers=admin, json=_key(sched))
    assert _rows(client, admin)["HAND"]["reconciled"] is True


def test_a_bank_row_for_another_amount_is_left_to_the_person(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    sched = _schedule(client, admin)["schedule"]
    _type(client, admin, 1400)
    txn = _txn(sid, _account(sid), -145_000, MON)
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    assert _tag_of(txn) == "" and list(_rows(client, admin)) == ["HAND"]
    # They pick it: still one batch, with their amount.
    r = client.post(f"{ACH}/pull/accept", headers=admin,
                    json={**_key(sched), "bank_transaction_id": txn, "note": ""})
    assert r.status_code == 200, r.text
    rows = _rows(client, admin)
    assert list(rows) == ["HAND"] and rows["HAND"]["ach_amount"] == 1400.0
    assert rows["HAND"]["reconciled"] is True


def test_a_row_the_bank_calls_something_else(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    _schedule(client, admin)
    _type(client, admin, 1400)
    _txn(sid, _account(sid), -140_000, MON, desc="EPAY 4471")
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    assert list(_rows(client, admin)) == ["HAND"]


# ── One batch, one pull ────────────────────────────────────


def test_one_batch_covers_one_pull_of_a_company_that_pulls_daily(client, test_store_id, admin):
    sid = test_store_id
    for n in range(4):
        _book(sid, MON + timedelta(days=n), sends=10_000 * (n + 1))
    _schedule(client, admin, grid=DAILY, starts=MON.isoformat())
    # Wednesday's pull, typed on Wednesday; its neighbours are not it.
    assert _type(client, admin, 200, day=MON + timedelta(days=2)).status_code == 201
    status = {p["scheduled_on"][-2:]: p["status"] for p in _pulls(client, admin)["pulls"]}
    assert status == {"10": "not_seen", "11": "by_hand", "12": "not_seen", "13": "not_seen"}
    # Typed a day late, but for Tuesday's exact amount: Tuesday's.
    _type(client, admin, 100, day=MON + timedelta(days=2), ref="LATE")
    status = {p["scheduled_on"][-2:]: p["status"] for p in _pulls(client, admin)["pulls"]}
    assert status == {"10": "by_hand", "11": "by_hand", "12": "not_seen", "13": "not_seen"}


def test_a_money_order_pull_only_when_the_amount_says_so(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    _service(sid, THU, "money_order", 30_000, fees=500, count=2)
    _schedule(client, admin)
    _schedule(client, admin, stream="money_orders")
    _type(client, admin, 1200, ref="T")
    body = _pulls(client, admin)
    assert _pull(body)["status"] == "by_hand"
    assert _pull(body, stream="money_orders")["status"] != "by_hand"
    _type(client, admin, 300, ref="MO")
    body = _pulls(client, admin)
    assert _pull(body, stream="money_orders")["bank_amount"] == 300.0
    assert _pull(body)["bank_amount"] == 1200.0


# ── The pull already has a batch ───────────────────────────


def test_a_pull_with_a_batch_asks_first(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    _schedule(client, admin)
    _txn(sid, _account(sid), -145_000, MON)
    _run(client, admin)
    r = _type(client, admin, 1450)
    assert r.status_code == 409
    there = r.json()["detail"]
    assert {k: there[k] for k in ("code", "batch_ref", "ach_date", "ach_amount")} == {
        "code": "pull_has_batch", "batch_ref": "ACH-INTERMEX-20261109",
        "ach_date": "2026-11-09", "ach_amount": 1450.0}
    assert there["batch_id"] == _rows(client, admin)["ACH-INTERMEX-20261109"]["id"]
    assert list(_rows(client, admin)) == ["ACH-INTERMEX-20261109"]
    # A second pull the same day is the person's to say. It stands
    # alone and hides no other pull.
    assert _type(client, admin, 80, another_pull=True).status_code == 201
    assert _pull(_pulls(client, admin))["status"] == "reconciled"
    # Another company, and another week, are never asked about.
    assert _type(client, admin, 9, ref="B", company="Maxi").status_code == 201
    assert _type(client, admin, 9, ref="C", day=MON + timedelta(days=7)).status_code == 201


def test_a_second_batch_hides_no_neighbour(client, test_store_id, admin):
    sid = test_store_id
    _book(sid, MON, sends=10_000)
    _book(sid, MON + timedelta(days=1), sends=20_000)
    _schedule(client, admin, grid=DAILY, starts=MON.isoformat())
    _txn(sid, _account(sid), -10_000, MON + timedelta(days=1))
    _run(client, admin)
    assert _type(client, admin, 55, day=MON + timedelta(days=1)).status_code == 409
    _type(client, admin, 55, day=MON + timedelta(days=1), another_pull=True)
    status = {p["scheduled_on"][-2:]: p["status"] for p in _pulls(client, admin)["pulls"]}
    assert status == {"10": "reconciled", "11": "not_seen"}


def test_a_store_with_no_bank_is_asked_too(client, test_store_id, admin):
    """The batch there is a typed one, with no bank row yet."""
    sid = test_store_id
    for n in range(3):
        _book(sid, MON + timedelta(days=n), sends=10_000 * (n + 1))
    _schedule(client, admin, grid=DAILY, starts=MON.isoformat())
    tue = MON + timedelta(days=1)
    _type(client, admin, 100, day=tue, ref="A")
    r = _type(client, admin, 100, day=tue, ref="B")
    assert r.status_code == 409 and r.json()["detail"]["batch_ref"] == "A"
    assert _type(client, admin, 55, day=tue, ref="C", another_pull=True).status_code == 201
    # C is nobody's pull: Wednesday's real row finds its own.
    _txn(sid, _account(sid), -20_000, MON + timedelta(days=2))
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    assert set(_rows(client, admin)) == {"A", "C", "ACH-INTERMEX-20261111"}


def test_moving_a_batch_onto_a_pull_that_has_one_asks(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    _schedule(client, admin)
    _txn(sid, _account(sid), -145_000, MON)
    _run(client, admin)
    row = _type(client, admin, 1450, day=MON + timedelta(days=14)).json()["batch"]
    body = {k: row[k] for k in ("company", "batch_ref", "ach_amount", "status")}
    r = client.put(f"{URL}/{row['id']}", headers=admin, json={**body, "ach_date": MON.isoformat()})
    assert r.status_code == 409 and r.json()["detail"]["batch_ref"] == "ACH-INTERMEX-20261109"
    r = client.put(f"{URL}/{row['id']}", headers=admin,
                   json={**body, "ach_date": MON.isoformat(), "another_pull": True})
    assert r.status_code == 200, r.text
    # A change that moves no money, or on a pull's own batch, asks nothing.
    _edit(client, admin, _rows(client, admin)["HAND"], notes="x")
    _edit(client, admin, _rows(client, admin)["ACH-INTERMEX-20261109"], ach_amount=1449)


# ── A typed batch that is not this pull ────────────────────


def _typed_before(sid, cents, day, ref, company="Intermex"):
    """A batch from before the calendar was set up."""
    from api.Modules.Batches.Models import ACHBatch
    with db_session():
        db.session.add(ACHBatch(store_id=sid, company=company, batch_ref=ref, ach_date=day,
                                ach_amount_cents=cents, status="Pending"))
        db.session.commit()


def test_an_older_batch_is_not_the_calendars_first_pull(client, test_store_id, admin):
    """Monday's sales were typed by hand; the calendar starts Tuesday."""
    sid = test_store_id
    tue, wed = MON + timedelta(days=1), MON + timedelta(days=2)
    _book(sid, MON, sends=30_000)
    _book(sid, tue, sends=20_000)
    acct = _account(sid)
    old = _txn(sid, acct, -30_000, tue)
    _txn(sid, acct, -20_000, wed)
    _typed_before(sid, 30_000, tue, "OLD")
    _schedule(client, admin, grid=DAILY, starts=tue.isoformat())
    _run(client, admin)
    rows = _rows(client, admin)
    assert rows["OLD"]["status"] == "Pending" and _tag_of(old) == ""
    assert rows["ACH-INTERMEX-20261111"]["ach_amount"] == 200.0
    assert _pull(_pulls(client, admin), on=wed)["bank_amount"] == 200.0


@pytest.mark.parametrize("both", [False, True])
def test_a_money_order_batch_a_dollar_off(client, test_store_id, admin, both):
    sid = test_store_id
    _two_days(sid)
    _service(sid, THU, "money_order", 30_000, fees=500, count=2)
    _schedule(client, admin)
    _schedule(client, admin, stream="money_orders")
    _type(client, admin, 299, ref="MO")
    if both:
        assert _type(client, admin, 1450, ref="T").status_code == 201
    acct = _account(sid)
    _txn(sid, acct, -145_000, MON)
    _txn(sid, acct, -29_900, MON)
    assert _run(client, admin) == {"reconciled": 2, "review": 0}
    body = _pulls(client, admin)
    assert _pull(body)["bank_amount"] == 1450.0
    assert _pull(body, stream="money_orders")["bank_amount"] == 299.0
    assert set(_rows(client, admin)) == {"MO", "T" if both else "ACH-INTERMEX-20261109"}


def test_a_small_second_pull_is_not_the_pull(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    _schedule(client, admin)
    _type(client, admin, 80, ref="ADJ")
    acct = _account(sid)
    small = _txn(sid, acct, -8_000, MON)
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    assert _tag_of(small) == ""
    # The batch the daily book gives is not in the way of it either.
    _txn(sid, acct, -145_000, MON)
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    rows = _rows(client, admin)
    assert set(rows) == {"ADJ", "ACH-INTERMEX-20261109"}
    assert rows["ADJ"]["status"] == "Pending"
    assert _pull(_pulls(client, admin))["bank_amount"] == 1450.0


def test_the_real_batch_takes_the_pull_from_a_small_one(client, test_store_id, admin):
    _two_days(test_store_id)
    _schedule(client, admin)
    _type(client, admin, 80, ref="ADJ")
    assert _type(client, admin, 1450, ref="REAL").status_code == 201
    assert _pull(_pulls(client, admin))["bank_amount"] == 1450.0


def test_both_amounts_in_the_bank_wait_for_the_person(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    _schedule(client, admin)
    _type(client, admin, 1400)
    acct = _account(sid)
    _txn(sid, acct, -140_000, MON)
    _txn(sid, acct, -145_000, MON)
    assert _run(client, admin) == {"reconciled": 0, "review": 0}
    assert list(_rows(client, admin)) == ["HAND"]


def test_no_daily_book_the_typed_amount_is_the_pull(client, test_store_id, admin):
    sid = test_store_id
    _schedule(client, admin)
    _type(client, admin, 80, ref="ADJ")
    _type(client, admin, 1450, ref="REAL", another_pull=True)
    _txn(sid, _account(sid), -145_000, MON)
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    rows = _rows(client, admin)
    assert rows["REAL"]["reconciled"] is True and rows["ADJ"]["reconciled"] is False


def test_the_daily_book_entered_late_says_which_row_it_was(client, test_store_id, admin):
    sid = test_store_id
    _schedule(client, admin)
    _type(client, admin, 80, ref="ADJ")
    acct = _account(sid)
    small = _txn(sid, acct, -8_000, MON)
    big = _txn(sid, acct, -145_000, MON)
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    _two_days(sid)
    _run(client, admin)
    assert _pull(_pulls(client, admin))["bank_amount"] == 1450.0
    rows = _rows(client, admin)
    assert (rows["ADJ"]["status"], rows["ADJ"]["ach_amount"]) == ("Pending", 80.0)
    assert (_tag_of(small), _tag_of(big)) == ("", "mt_ach_intermex")


def test_the_day_decides_while_its_daily_book_is_missing(client, test_store_id, admin):
    sid = test_store_id
    # The week after: Wednesday the 11th is a bank holiday.
    mon = MON + timedelta(days=7)
    tue, wed = mon + timedelta(days=1), mon + timedelta(days=2)
    _book(sid, mon, sends=100_000)
    _schedule(client, admin, grid=DAILY, starts=MON.isoformat())
    assert _type(client, admin, 1000, day=tue, ref="TUE").status_code == 201
    # Within a tenth of Tuesday's, but it is Wednesday's.
    assert _type(client, admin, 1040, day=wed, ref="WED").status_code == 201
    _txn(sid, _account(sid), -104_000, wed)
    _run(client, admin)
    body = _pulls(client, admin)
    assert _pull(body, on=wed)["status"] == "reconciled"
    assert (_pull(body, on=tue)["status"], _pull(body, on=tue)["bank_amount"]) == ("by_hand", 1000.0)


@pytest.mark.parametrize("cents", [144_900, 145_000])
def test_accepting_the_pull_leaves_a_small_batch_alone(client, test_store_id, admin, cents):
    sid = test_store_id
    _two_days(sid)
    sched = _schedule(client, admin)["schedule"]
    _type(client, admin, 80, ref="ADJ")
    txn = _txn(sid, _account(sid), -cents, MON)
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        **_key(sched), "bank_transaction_id": txn, "note": "a dollar off"})
    assert r.status_code == 200, r.text
    rows = _rows(client, admin)
    assert (rows["ADJ"]["status"], rows["ADJ"]["reconciled"]) == ("Pending", False)
    assert rows["ACH-INTERMEX-20261109"]["ach_amount"] == cents / 100


def test_both_amounts_wait_whatever_the_bank_calls_them(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    _schedule(client, admin)
    _type(client, admin, 1400)
    acct = _account(sid)
    _txn(sid, acct, -140_000, MON, desc="EPAY 1")
    _txn(sid, acct, -145_000, MON, desc="EPAY 2")
    assert _run(client, admin) == {"reconciled": 0, "review": 0}


def test_two_pulls_on_one_bank_day_take_a_batch_each(client, test_store_id, admin):
    """Veterans Day moves Wednesday's run to Thursday. No daily book."""
    thu = MON + timedelta(days=3)
    _schedule(client, admin, grid=DAILY, starts=MON.isoformat())
    assert _type(client, admin, 500, day=thu, ref="ONE").status_code == 201
    assert _type(client, admin, 700, day=thu, ref="TWO").status_code == 201
    assert _type(client, admin, 900, day=thu, ref="THREE").status_code == 409


def test_moving_a_pulls_own_batch_onto_another_pull_asks(client, test_store_id, admin):
    sid = test_store_id
    days = [MON + timedelta(days=n) for n in range(8)]
    _book(sid, days[0], sends=10_000)
    _book(sid, days[3], sends=30_000)
    _schedule(client, admin, grid=DAILY, starts=MON.isoformat())
    acct = _account(sid)
    _txn(sid, acct, -10_000, days[1])
    _txn(sid, acct, -30_000, days[4])
    assert _run(client, admin) == {"reconciled": 2, "review": 0}
    row = _rows(client, admin)["ACH-INTERMEX-20261110"]
    body = {k: row[k] for k in ("company", "batch_ref", "status")}
    r = client.put(f"{URL}/{row['id']}", headers=admin,
                   json={**body, "ach_amount": 300, "ach_date": days[4].isoformat()})
    assert r.status_code == 409 and r.json()["detail"]["batch_ref"] == "ACH-INTERMEX-20261113"


def test_many_typed_batches_cost_no_query_each(client, test_store_id, admin):
    from sqlalchemy import event
    sid = test_store_id
    _schedule(client, admin, grid=DAILY, starts=(MON - timedelta(days=40)).isoformat())

    def queries(url):
        seen = []

        def count(*_a):
            seen.append(1)
        with db_session():
            engine = db.session.get_bind()
        event.listen(engine, "before_cursor_execute", count)
        try:
            assert client.get(url, headers=admin).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", count)
        return len(seen)

    day = f"{ACH}/day?day={MON.isoformat()}"
    _typed_before(sid, 1_000, MON, "B0")
    before = queries(day), queries(f"{ACH}/pulls")
    for n in range(1, 25):
        _typed_before(sid, 1_000 + n, MON - timedelta(days=n), f"B{n}")
    after = queries(day), queries(f"{ACH}/pulls")
    assert after[0] <= before[0] + 5 and after[1] <= before[1] + 5, (before, after)


# ── An automatic batch a person changed ────────────────────


def test_a_changed_automatic_batch_is_never_rewritten_or_deleted(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    sched = _schedule(client, admin)["schedule"]
    _txn(sid, _account(sid), -145_000, MON)
    _run(client, admin)
    row = _rows(client, admin)["ACH-INTERMEX-20261109"]
    _edit(client, admin, row, ach_amount=1449, notes="mine")
    _more(sid, FRI, 10_000)
    _run(client, admin)
    row = _rows(client, admin)["ACH-INTERMEX-20261109"]
    assert (row["ach_amount"], row["notes"], row["auto"]) == (1449.0, "mine", True)
    assert _pull(_pulls(client, admin))["status"] == "changed"
    client.post(f"{ACH}/pull/unmatch", headers=admin, json=_key(sched))
    row = _rows(client, admin)["ACH-INTERMEX-20261109"]
    assert (row["ach_amount"], row["reconciled"]) == (1449.0, False)


def test_an_edited_batch_keeps_its_bank_row_when_the_days_change(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    sched = _schedule(client, admin)["schedule"]
    txn = _txn(sid, _account(sid), -145_000, MON)
    _run(client, admin)
    _edit(client, admin, _rows(client, admin)["ACH-INTERMEX-20261109"], ach_amount=1449)
    body = {k: sched[k] for k in ("company", "stream", "bank_words", "parts",
                                  "tolerance", "starts_on", "active")}
    r = client.put(f"{ACH}/schedules/{sched['id']}", headers=admin,
                   json={**body, "pull_days": "---0---"})
    assert r.status_code == 200, r.text
    row = _rows(client, admin)["ACH-INTERMEX-20261109"]
    assert (row["ach_amount"], row["reconciled"], row["auto"]) == (1449.0, True, True)
    assert _tag_of(txn) == "mt_ach_intermex"
    assert _pull(_pulls(client, admin))["status"] == "changed"


def test_a_review_with_a_note_finishes_when_the_book_is_put_right(client, test_store_id, admin):
    sid = test_store_id
    _two_days(sid)
    _schedule(client, admin)
    _txn(sid, _account(sid), -150_000, MON)
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    _edit(client, admin, _rows(client, admin)["ACH-INTERMEX-20261109"], notes="asked them")
    _more(sid, FRI, 5_000)
    _run(client, admin)
    assert _pull(_pulls(client, admin))["status"] == "reconciled"
    row = _rows(client, admin)["ACH-INTERMEX-20261109"]
    assert (row["notes"], row["reconciled"]) == ("asked them", True)


def test_ticking_its_status_makes_it_nobodys(client, test_store_id, admin):
    """Only a figure or a word of theirs: a status is not one."""
    sid = test_store_id
    _two_days(sid)
    _schedule(client, admin)
    _txn(sid, _account(sid), -145_000, MON)
    _run(client, admin)
    _edit(client, admin, _rows(client, admin)["ACH-INTERMEX-20261109"], status="Disputed")
    _more(sid, FRI, 10_000)          # the book no longer gives it
    _run(client, admin)
    rows = _rows(client, admin)
    assert len(rows) == 1 and next(iter(rows.values()))["status"] == "Pending"


# ── Credits, access, another store ─────────────────────────


def test_a_typed_batch_stays_in_the_credit_chain(client, test_store_id, admin):
    from api.Modules.Transfers.Models import Transfer
    sid = test_store_id
    _two_days(sid)
    _schedule(client, admin)
    _type(client, admin, 1450, ref="M1")
    _type(client, admin, 0, ref="M2", day=MON + timedelta(days=7))
    with db_session():
        db.session.add(Transfer(
            store_id=sid, send_date=THU, company="Intermex", service_type="Money Transfer",
            sender_name="S", send_amount=100.0, fee=5.0, federal_tax=0.0, batch_id="M1",
            status="Sent", payment_method="debit_card"))
        db.session.commit()
    before = _rows(client, admin)
    assert before["M2"]["card_credit"] == 105.0
    _txn(sid, _account(sid), -145_000, MON)
    _run(client, admin)
    after = _rows(client, admin)
    for ref in ("M1", "M2"):
        for key in ("card_credit", "expected_ach", "variance", "transfers_total"):
            assert after[ref][key] == before[ref][key], (ref, key)


def test_typing_needs_the_batches_right(client, test_store_id, admin):
    _schedule(client, admin)
    c, jwt = make_employee_client(
        test_store_id, permissions={"batches": {"read": True, "create": False}})
    assert _type(c, _h(jwt), 10).status_code == 403


def test_another_stores_batch_covers_nothing(client, test_store_id, admin):
    from api.Modules.Batches.Models import ACHBatch
    from api.Modules.Tenancy.Models import Store
    _two_days(test_store_id)
    _schedule(client, admin)
    with db_session():
        other = Store(name="Other", slug="typed-batch-other", plan="basic")
        db.session.add(other)
        db.session.flush()
        db.session.add(ACHBatch(store_id=other.id, company="Intermex", batch_ref="THEIRS",
                                ach_date=MON, ach_amount_cents=145_000))
        db.session.commit()
    assert _pull(_pulls(client, admin))["status"] == "not_seen"


# ── Random stores ──────────────────────────────────────────


@pytest.mark.parametrize("seed", range(16))
def test_random_stores_have_one_batch_a_pull(client, test_store_id, admin, monkeypatch, seed):
    from api.Modules.Batches.Services import ach_auto
    from api.Modules.Batches.Services import ach_calendar as cal
    rng = random.Random(seed)
    sid = test_store_id
    acct = _account(sid)
    grid = rng.choice([DAILY, "---00--", "2-4-0--"])
    _schedule(client, admin, grid=grid, starts=MON.isoformat())
    start, days = MON, 21
    expected: dict[date, int] = {}
    for n in range(days):
        day = start + timedelta(days=n)
        pull = cal.scheduled_pull(grid, day)
        cents = rng.randint(1_000, 99_999)
        _book(sid, day, sends=cents)
        if pull is not None:
            expected[pull] = expected.get(pull, 0) + cents
    # What happens to each pull, and on which day.
    todo = []
    typed: dict[date, tuple[str, int]] = {}
    in_bank: dict[date, int] = {}
    for pull, cents in expected.items():
        bank_day, first, last = cal.bank_window(pull)
        if rng.random() < 0.75:
            # The bank cannot take a day's money before that day is over.
            sold = max(d for d in cal.covered_days(grid, pull, start))
            on = rng.choice([bank_day, bank_day, last] + ([first] if first > sold else []))
            todo.append((on, 1, "bank", pull, cents, on))
        if rng.random() < 0.6:
            wrong = rng.random() < 0.3
            on = bank_day if wrong else rng.choice([bank_day, first, last])
            todo.append((on + timedelta(days=rng.randint(0, 4)), 0, "type", pull,
                         cents + (rng.randint(1, min(900, cents // 11)) if wrong else 0), on))
    today = [start]
    monkeypatch.setattr(ach_auto, "store_local_today", lambda *_a, **_k: today[0])
    auto: set[date] = set()

    def linked():
        from api.Modules.Batches.Models import ACHPull
        with db_session():
            return {p.scheduled_on: (p.batch_id, p.batch_origin, p.state)
                    for p in db.session.query(ACHPull).filter_by(store_id=sid)}

    for day, _o, what, pull, cents, on in sorted(todo, key=lambda t: t[:2]):
        today[0] = max(today[0], day)
        if what == "bank":
            _txn(sid, acct, -cents, on)
            in_bank[pull] = cents
        else:
            r = _type(client, admin, cents / 100, day=on, ref=f"H{pull}")
            assert r.status_code == (409 if pull in auto else 201), (seed, pull, r.text)
            if r.status_code == 201:
                typed[pull] = (f"H{pull}", cents)
        if rng.random() < 0.7:
            _run(client, admin)
            auto = {p for p, (b, _w, _s) in linked().items() if b}
    today[0] = start + timedelta(days=days + 7)
    _run(client, admin)

    links, rows = linked(), _rows(client, admin)
    # One batch for every pull that was typed or came from the bank.
    assert len(rows) == len(set(typed) | set(in_bank)), seed
    for pull, (ref, cents) in typed.items():
        assert round(rows[ref]["ach_amount"] * 100) == cents, (seed, pull)
        same = in_bank.get(pull) == cents
        assert rows[ref]["reconciled"] is same, (seed, pull)
        assert (pull in links) is same, (seed, pull)
    for pull in set(in_bank) - set(typed):
        assert links[pull][1:] == (None, "reconciled"), (seed, pull)
    status = {date.fromisoformat(p["scheduled_on"]): p["status"]
              for p in _pulls(client, admin)["pulls"]}
    for pull in expected:
        want = ("reconciled" if pull in links else "by_hand" if pull in typed else "not_seen")
        assert status.get(pull, want) == want, (seed, pull)
