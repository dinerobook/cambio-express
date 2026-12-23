"""What the store owes each transfer company on a day (month-end tally,
owner 2026-12-23; Batches CLAUDE.md "Owed to each company").

  * the sales days no pull has taken by that day, on every day between;
  * a pull off the book leaves its difference apart, less its P&L part;
  * a typed batch counts like a pull, the same money once;
  * no calendar, or before it = null, never $0;
  * random stores, counted by hand;
  * THE DAILY BOOK IS NEVER WRITTEN; grant / deny; another store apart.
"""
import random
from datetime import date, timedelta

import pytest

from tests._app import db, db_session
from tests.conftest import make_employee_client
from tests.Modules.Batches.test_ach_auto import (  # noqa: F401
    ACH, FRI, MON, THU, _account, _book, _book_snapshot, _pinned_today, _run,
    _schedule, _service, _two_days, _txn, admin,
)

SAT = FRI + timedelta(days=1)
TUE = MON + timedelta(days=1)
KEYS = ("owed", "late", "difference")


def _owed(client, headers, day):
    resp = client.get(f"{ACH}/owed?day={day.isoformat()}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _one(client, headers, day, company="Intermex", stream="transfers"):
    return next(r for r in _owed(client, headers, day)["companies"]
                if (r["company"], r["stream"]) == (company, stream))


def _figures(client, headers, day, **kw):
    row = _one(client, headers, day, **kw)
    return tuple(row[k] for k in KEYS)


def _batch(store_id, day, cents, company="Intermex"):
    from api.Modules.Batches.Models import ACHBatch
    with db_session():
        n = db.session.query(ACHBatch).count()
        db.session.add(ACHBatch(store_id=store_id, company=company, ach_date=day,
                                batch_ref=f"T-{store_id}-{n}", ach_amount_cents=cents))
        db.session.commit()


def _accept(client, headers, schedule, txn, **kw):
    return client.post(f"{ACH}/pull/accept", headers=headers, json={
        "schedule_id": schedule, "scheduled_on": MON.isoformat(),
        "bank_transaction_id": txn, **kw})


# ── A pull, day by day ─────────────────────────────────────


def test_owed_grows_with_the_book_and_falls_when_the_bank_pays(client, test_store_id, admin):  # noqa: F811
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(test_store_id)
    _txn(test_store_id, _account(test_store_id), -145_000, MON)
    before = _book_snapshot(test_store_id)
    assert _figures(client, admin, THU - timedelta(days=1)) == (0, 0, 0)
    # The bank row is there but nobody matched it yet: still owed.
    assert _figures(client, admin, MON) == (1450.0, 0, 0)
    assert _run(client, admin)["reconciled"] == 1
    assert _figures(client, admin, THU) == (960.0, 0, 0)
    assert _figures(client, admin, FRI) == (1450.0, 0, 0)
    assert _figures(client, admin, SAT) == (1450.0, 0, 0)     # the day before the pull
    row = _one(client, admin, SAT)
    assert row["oldest_day"] == THU.isoformat() and row["reason"] == ""
    assert _figures(client, admin, MON) == (0, 0, 0)
    assert _one(client, admin, MON)["oldest_day"] is None
    assert _book_snapshot(test_store_id) == before


def test_a_pull_that_never_came_is_owed_and_late(client, test_store_id, admin):  # noqa: F811
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(test_store_id)
    assert _figures(client, admin, TUE) == (1450.0, 0, 0)     # one bank day after still counts
    assert _figures(client, admin, TUE + timedelta(days=1)) == (1450.0, 1450.0, 0)


def test_a_sales_day_the_calendar_never_pulls_is_owed_never_late(client, test_store_id, admin):  # noqa: F811
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _book(test_store_id, SAT, sends=20_000)
    assert _figures(client, admin, SAT + timedelta(days=20)) == (200.0, 0, 0)


def test_more_paid_out_than_sent_means_the_company_owes(client, test_store_id, admin):  # noqa: F811
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _book(test_store_id, THU, sends=10_000, payouts=25_000)
    assert _figures(client, admin, THU) == (-150.0, 0, 0)


# ── A pull off the book ────────────────────────────────────


@pytest.mark.parametrize("bank, line, difference", [
    (-144_700, "ach_differences", 0),            # $3 less, on the P&L
    (-145_300, "ach_differences", 0),            # $3 more, on the P&L
    (-115_000, "pl_mt_commission_in_bank", 0),   # a $300 bonus, on the P&L
    (-115_000, "", 300.0),                       # accepted, said nowhere
    (-150_000, "", -50.0),
])
def test_an_accepted_difference_is_not_owed(
    client, test_store_id, admin, bank, line, difference,  # noqa: F811
):
    sched = _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(test_store_id)
    txn = _txn(test_store_id, _account(test_store_id), bank, MON)
    assert _run(client, admin)["review"] == 1
    # In review: a guess, so nothing is taken yet.
    assert _figures(client, admin, MON) == (1450.0, 0, 0)
    resp = _accept(client, admin, sched["schedule"]["id"], txn, note="ok", pl_slug=line)
    assert resp.status_code == 200, resp.text
    assert _figures(client, admin, MON) == (0, 0, difference)


def test_a_book_edited_after_a_person_accepted_shows(client, test_store_id, admin):  # noqa: F811
    from api.Modules.DailyBook.Models import MoneyTransferSummary
    sched = _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(test_store_id)
    txn = _txn(test_store_id, _account(test_store_id), -145_000, MON)
    assert _accept(client, admin, sched["schedule"]["id"], txn).status_code == 200
    with db_session():
        db.session.query(MoneyTransferSummary).filter_by(
            store_id=test_store_id, report_date=FRI).one().amount_cents += 20_000
        db.session.commit()
    assert _figures(client, admin, MON) == (0, 0, 200.0)


def test_a_bank_row_the_bank_took_back_took_nothing(client, test_store_id, admin):  # noqa: F811
    from api.Modules.BankSync.Models import BankTransaction
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(test_store_id)
    txn = _txn(test_store_id, _account(test_store_id), -145_000, MON)
    _run(client, admin)
    with db_session():
        db.session.get(BankTransaction, txn).status = "void"
        db.session.commit()
    assert _figures(client, admin, MON) == (1450.0, 0, 0)


# ── Typed batches, a second debit ──────────────────────────


def test_a_typed_batch_counts_like_a_pull(client, test_store_id, admin):  # noqa: F811
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(test_store_id)
    _batch(test_store_id, MON, 144_000)
    assert _figures(client, admin, SAT) == (1450.0, 0, 0)
    assert _figures(client, admin, MON) == (0, 0, 10.0)
    # Its own bank row, tagged by hand, is the same money.
    _txn(test_store_id, _account(test_store_id), -144_000, TUE, slug="mt_ach_intermex")
    assert _figures(client, admin, TUE) == (0, 0, 10.0)


def test_a_batch_far_from_the_book_does_not_settle_the_pull(client, test_store_id, admin):  # noqa: F811
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(test_store_id)
    _batch(test_store_id, MON, 5_000)
    assert _figures(client, admin, MON) == (1450.0, 0, -50.0)


def test_a_second_debit_tagged_by_hand_is_in_the_difference(client, test_store_id, admin):  # noqa: F811
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(test_store_id)
    acct = _account(test_store_id)
    _txn(test_store_id, acct, -145_000, MON)
    _run(client, admin)
    later = MON + timedelta(days=8)
    _txn(test_store_id, acct, -7_500, later, slug="mt_ach_intermex")
    _txn(test_store_id, acct, -9_900, later, slug="mt_ach_maxi")     # another company
    assert _figures(client, admin, later - timedelta(days=1)) == (0, 0, 0)
    assert _figures(client, admin, later) == (0, 0, -75.0)


def test_money_from_before_the_calendar_is_left_out(client, test_store_id, admin):  # noqa: F811
    _schedule(client, admin)                    # starts Thursday, first pull Monday
    _two_days(test_store_id)
    _batch(test_store_id, THU - timedelta(days=3), 80_000)
    _txn(test_store_id, _account(test_store_id), -80_000, THU - timedelta(days=20),
         slug="mt_ach_intermex")
    assert _figures(client, admin, MON) == (1450.0, 0, 0)


# ── Not known ──────────────────────────────────────────────


def test_before_the_calendar_can_say_it_is_null(client, test_store_id, admin):  # noqa: F811
    # Every day is pulled the next day; Start from is the Friday, so
    # Thursday's sales are still owed until Friday's run.
    _schedule(client, admin, grid="1234560", starts=FRI.isoformat())
    _two_days(test_store_id)
    body = _owed(client, admin, THU)
    row = body["companies"][0]
    assert (row["owed"], row["difference"], row["reason"]) == (None, None, "before_calendar")
    assert row["known_from"] == FRI.isoformat()
    assert body["complete"] is False and body["total"] == 0
    assert _one(client, admin, FRI)["owed"] == 490.0
    assert _owed(client, admin, FRI)["complete"] is True


def test_a_company_with_no_calendar_is_listed_as_not_known(client, test_store_id, admin):  # noqa: F811
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(test_store_id)
    _book(test_store_id, THU, company="Maxi", sends=30_000)
    _service(test_store_id, THU, "money_order", 40_000, count=2)
    body = _owed(client, admin, FRI)
    assert [(r["company"], r["stream"], r["owed"], r["reason"]) for r in body["companies"]] == [
        ("Intermex", "transfers", 1450.0, ""),
        ("Intermex", "money_orders", None, "no_calendar"),
        ("Maxi", "transfers", None, "no_calendar"),
    ]
    assert body["complete"] is False and body["total"] == 1450.0
    # Long gone from the book: nothing to ask about.
    assert len(_owed(client, admin, FRI + timedelta(days=60))["companies"]) == 1


def test_money_orders_are_their_own_pull(client, test_store_id, admin):  # noqa: F811
    start = (THU - timedelta(days=14)).isoformat()
    _schedule(client, admin, starts=start)
    _schedule(client, admin, starts=start, stream="money_orders", words="IMX MO")
    _two_days(test_store_id)
    _service(test_store_id, THU, "money_order", 40_000)
    _txn(test_store_id, _account(test_store_id), -40_000, MON, desc="IMX MO DEBIT")
    _run(client, admin)
    assert _figures(client, admin, FRI, stream="money_orders") == (400.0, 0, 0)
    assert _figures(client, admin, MON, stream="money_orders") == (0, 0, 0)
    assert _figures(client, admin, MON) == (1450.0, 0, 0)


def test_a_calendar_switched_off_keeps_its_past(client, test_store_id, admin):  # noqa: F811
    from api.Modules.Batches.Models import ACHSchedule
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(test_store_id)
    with db_session():
        db.session.query(ACHSchedule).filter_by(store_id=test_store_id).one().active = False
        db.session.commit()
    assert _figures(client, admin, FRI) == (1450.0, 0, 0)


# ── Who, and which store ───────────────────────────────────


def test_an_empty_store_owes_nothing(client, test_store_id, admin):  # noqa: F811
    assert _owed(client, admin, FRI) == {
        "day": FRI.isoformat(), "companies": [], "total": 0, "complete": True}


def test_a_stranger_is_refused(client):
    assert client.get(f"{ACH}/owed?day={FRI.isoformat()}").status_code == 401


def test_who_may_read_it(client, test_store_id, admin):  # noqa: F811
    url = f"{ACH}/owed?day={FRI.isoformat()}"
    employee, _ = make_employee_client(test_store_id, username_suffix="owed")
    assert employee.get(url).status_code == 403
    assert client.get(f"{ACH}/owed?day=2026-02-30", headers=admin).status_code == 422
    assert client.get(f"{ACH}/owed", headers=admin).status_code == 422


def test_another_store_is_apart(client, test_store_id, admin):  # noqa: F811
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Other", slug="owed-other", plan="basic", email="o@example.com")
        db.session.add(other)
        db.session.commit()
        other_id = other.id
    _schedule(client, admin, starts=(THU - timedelta(days=14)).isoformat())
    _two_days(other_id)
    _batch(other_id, MON, 100)
    _txn(other_id, _account(other_id), -100, MON, slug="mt_ach_intermex")
    assert _figures(client, admin, MON) == (0, 0, 0)


# ── Random stores, counted by hand ─────────────────────────


@pytest.mark.parametrize("seed", range(12))
def test_random_stores_tally(client, test_store_id, admin, seed):  # noqa: F811
    """Weeks of sales pulled the next bank day; each pull comes whole,
    is typed by hand, or never comes. Every day must equal a count made
    without the calendar code."""
    rng = random.Random(seed)
    start = date(2026, 10, 12)                             # a Monday, a bank holiday
    # Mon-Thu the next day; Fri, Sat, Sun on Monday.
    _schedule(client, admin, grid="1234000", starts=start.isoformat())
    acct = _account(test_store_id)
    sales: dict[date, int] = {}
    paid: dict[date, tuple[date, int]] = {}                # sales day → bank day, cents
    runs: dict[date, list[date]] = {}
    for n in range(35):
        d = start + timedelta(days=n)
        if rng.random() < 0.85:
            sales[d] = rng.randrange(20_000, 300_000)
            _book(test_store_id, d, sends=sales[d])
        run = d + timedelta(days=1 if d.weekday() < 4 else 7 - d.weekday())
        runs.setdefault(run, []).append(d)
    for run, days in runs.items():
        cents = sum(sales.get(d, 0) for d in days)
        bank_day = run + timedelta(days=1) if run == date(2026, 11, 11) else run
        how = rng.choice(["bank", "bank", "bank", "typed", "never"])
        if not cents or how == "never":
            continue
        if how == "bank":
            _txn(test_store_id, acct, -cents, bank_day)
        else:
            _batch(test_store_id, bank_day, cents)
        for d in days:
            paid[d] = (bank_day, cents)
    before = _book_snapshot(test_store_id)
    _run(client, admin)
    for n in range(2, 45, 3):
        day = start + timedelta(days=n)
        by_hand = sum(c for d, c in sales.items()
                      if d <= day and not (d in paid and paid[d][0] <= day))
        row = _one(client, admin, day)
        assert (round(row["owed"] * 100), row["difference"]) == (by_hand, 0), (seed, day)
    assert _book_snapshot(test_store_id) == before
