"""A person says which sales days a pull took (owner, 2026-12-30;
Batches CLAUDE.md "A person says which days a pull took").

The owner's own Christmas: the company takes Wednesday and Thursday on
Friday. Friday was Christmas, so that pull was due on Monday the 28th;
the company took it inside Tuesday's, which was then $16,054.95 off.

  * the days that add up are suggested, on the pull, on the empty one
    beside it and on the bank row in Reconcile, and never moved by
    themselves;
  * choosing them puts them in the pull, keeps its bank row and batch,
    takes the empty pull away; a pull that now adds up reconciles;
  * a day left out goes to the next pull; none left = it did not run;
  * back to the calendar's days = nothing kept;
  * a done pull keeps its days, and its days cannot be taken;
  * what is owed never moves by it; every day stays in ONE pull;
  * THE DAILY BOOK IS NEVER WRITTEN; grant / deny / other store / audit.
"""
import random
from datetime import date, timedelta

import pytest

from tests._app import db, db_session
from tests.conftest import make_employee_client
from tests.Modules.Batches.test_ach_auto import (  # noqa: F401
    ACH, _account, _book, _book_snapshot, _run, _schedule, _txn, admin,
)

# Monday first: Monday → Tuesday, Tuesday → Thursday, Wednesday and
# Thursday → Friday, Friday to Sunday → Tuesday.
VIA = "1344111"
XMAS_RUN = date(2026, 12, 25)          # its bank day is Monday the 28th
TUE = date(2026, 12, 29)
THU_RUN = date(2026, 12, 31)
START = date(2026, 12, 23)
SALES = {23: 624_800, 24: 981_000, 25: 0, 26: 900_000, 27: 578_374, 28: 600_000}
XMAS = [date(2026, 12, d) for d in (23, 24)]
TUESDAYS = [date(2026, 12, d) for d in (25, 26, 27, 28)]
ALL = XMAS + TUESDAYS
BANK = 3_683_869                       # what the bank took: $3.05 less


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    from api.Modules.Batches.Services import ach_auto
    monkeypatch.setattr(ach_auto, "store_local_today", lambda *_a, **_k: date(2026, 12, 30))


def _iso(days):
    return [d.isoformat() for d in days]


def _christmas(client, headers, sid, *, bank=BANK, tolerance=0.0):
    for d, cents in SALES.items():
        _book(sid, date(2026, 12, d), sends=cents, locked=d == 24)
    row = _txn(sid, _account(sid), -bank, TUE)
    sched = _schedule(client, headers, grid=VIA, starts=START.isoformat(),
                      tolerance=tolerance)["schedule"]["id"]
    _run(client, headers)
    return sched, row


def _get(client, headers, sched, run, status=200):
    r = client.get(f"{ACH}/pull?schedule_id={sched}&scheduled_on={run.isoformat()}",
                   headers=headers)
    assert r.status_code == status, r.text
    return r.json()


def _choose(client, headers, sched, run, days, status=200):
    r = client.put(f"{ACH}/pull/days", headers=headers, json={
        "schedule_id": sched, "scheduled_on": run.isoformat(), "days": _iso(days)})
    assert r.status_code == status, r.text
    return r.json()


def _listed(client, headers):
    return {p["scheduled_on"]: p for p in
            client.get(f"{ACH}/pulls", headers=headers).json()["pulls"]}


def _batches(client, headers):
    return client.get("/api/v2/batches", headers=headers).json()["rows"]


def _moved(sid):
    from api.Modules.Batches.Models import ACHSchedule
    with db_session():
        return db.session.query(ACHSchedule).filter_by(store_id=sid).one().moved_days


# ── The owner's Christmas ──────────────────────────────────


def test_the_late_pull_is_explained_and_fixed_in_one_answer(client, test_store_id, admin):
    sid = test_store_id
    sched, row = _christmas(client, admin, sid)
    before = _book_snapshot(sid)
    batch = _batches(client, admin)[0]
    assert batch["expected_ach"] == 20_783.74 and batch["variance"] == 16_054.95
    assert batch["pull"] == {"schedule_id": sched, "scheduled_on": TUE.isoformat(),
                             "days": _iso(TUESDAYS)}
    assert _listed(client, admin)[XMAS_RUN.isoformat()]["status"] in ("waiting", "not_seen")

    # Said on Tuesday's pull, on the empty one, and on the bank row.
    want = {"scheduled_on": TUE.isoformat(), "days": _iso(ALL), "expected": 36_841.74,
            "bank_amount": 36_838.69, "bank_date": TUE.isoformat()}
    assert _get(client, admin, sched, TUE)["suggestion"] == want
    assert _get(client, admin, sched, XMAS_RUN)["suggestion"] == want
    line = next(r for r in client.get("/api/v2/bank/transactions?tab=to_reconcile",
                                      headers=admin).json()["rows"] if r["id"] == row)
    assert line["ach_pull"]["suggested_days"] == _iso(ALL)
    assert line["ach_pull"]["days"] == _iso(TUESDAYS)
    # Only said: another check moves nothing.
    _run(client, admin)
    assert _get(client, admin, sched, TUE)["pull"]["days"] == _iso(TUESDAYS)
    assert _moved(sid) is None

    got = _choose(client, admin, sched, TUE, ALL)["pull"]
    assert got["days"] == _iso(ALL) and got["expected"] == 36_841.74
    assert got["difference"] == -3.05 and got["status"] == "review"
    assert got["bank_transaction_id"] == row
    # The same batch, with its new days; the empty pull is gone.
    now = _batches(client, admin)
    assert [b["id"] for b in now] == [batch["id"]]
    assert now[0]["variance"] == -3.05
    assert now[0]["transfer_dates"] == "2026-12-23..2026-12-28"
    assert set(_listed(client, admin)) == {TUE.isoformat()}
    assert _get(client, admin, sched, TUE)["suggestion"] is None
    # The small difference is the one click it always was.
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        "schedule_id": sched, "scheduled_on": TUE.isoformat(),
        "bank_transaction_id": row, "pl_slug": "ach_differences"})
    assert r.status_code == 200 and r.json()["pull"]["status"] == "accepted"
    # Later checks leave it alone.
    _run(client, admin)
    assert _get(client, admin, sched, TUE)["pull"]["status"] == "accepted"
    assert _batches(client, admin)[0]["status"] == "Cleared"
    assert _book_snapshot(sid) == before


def test_days_that_add_up_exactly_reconcile_at_once(client, test_store_id, admin):
    sched, row = _christmas(client, admin, test_store_id, tolerance=5.0)
    got = _choose(client, admin, sched, TUE, ALL)["pull"]
    assert got["status"] == "reconciled" and got["bank_transaction_id"] == row
    batch, = _batches(client, admin)
    assert batch["status"] == "Cleared" and batch["reconciled"] is True


def test_a_pull_that_did_not_run_gives_its_days_to_the_next(client, test_store_id, admin):
    sid = test_store_id
    sched, row = _christmas(client, admin, sid)
    got = _choose(client, admin, sched, XMAS_RUN, [])["pull"]
    assert got["scheduled_on"] == TUE.isoformat() and got["days"] == _iso(ALL)
    assert got["bank_transaction_id"] == row
    _get(client, admin, sched, XMAS_RUN, status=422)          # no such pull now
    assert len(_batches(client, admin)) == 1


def test_a_day_left_out_goes_to_the_next_pull_and_can_come_back(
    client, test_store_id, admin,
):
    sid = test_store_id
    sched, _row = _christmas(client, admin, sid)
    _choose(client, admin, sched, TUE, TUESDAYS[:-1])
    listed = _listed(client, admin)
    assert listed[TUE.isoformat()]["days"] == _iso(TUESDAYS[:-1])
    assert date(2026, 12, 28).isoformat() in listed[THU_RUN.isoformat()]["days"]
    # Back in: the calendar's own days, so nothing is kept.
    _choose(client, admin, sched, TUE, TUESDAYS)
    assert _moved(sid) is None
    assert THU_RUN.isoformat() not in _listed(client, admin)


def test_the_choices_say_where_each_day_is(client, test_store_id, admin):
    sched, _row = _christmas(client, admin, test_store_id)
    choices = {c["day"]: c for c in _get(client, admin, sched, TUE)["day_choices"]}
    assert list(choices) == _iso(ALL)       # never before Start from
    assert choices["2026-12-23"] == {
        "day": "2026-12-23", "has_book": True, "total": 6248.0,
        "in_pull": False, "pull_day": "2026-12-28", "taken": False}
    assert choices["2026-12-26"]["in_pull"] is True


# ── Shorter than the calendar, and what is not suggested ───


def test_fewer_days_are_suggested_too(client, test_store_id, admin):
    sid = test_store_id
    # Monday's pull came by itself; on Tuesday the company took Friday
    # to Sunday and left Monday for later.
    sched, _row = _christmas(client, admin, sid, bank=900_000 + 578_374)
    _txn(sid, _account(sid), -sum(SALES[d.day] for d in XMAS), date(2026, 12, 28))
    _run(client, admin)
    assert _get(client, admin, sched, TUE)["suggestion"]["days"] == _iso(TUESDAYS[:-1])


def test_nothing_is_suggested_when_no_days_add_up(client, test_store_id, admin):
    sched, _row = _christmas(client, admin, test_store_id, bank=2_500_000)
    assert _get(client, admin, sched, TUE)["suggestion"] is None
    assert _get(client, admin, sched, XMAS_RUN)["suggestion"] is None


def test_a_small_difference_is_no_reason_to_move_days(client, test_store_id, admin):
    sched, _row = _christmas(client, admin, test_store_id, bank=2_078_374 - 139)
    assert _get(client, admin, sched, TUE)["suggestion"] is None


# ── A done pull keeps its days ─────────────────────────────


def test_a_done_pull_keeps_its_days(client, test_store_id, admin):
    sid = test_store_id
    sched, _row = _christmas(client, admin, sid)
    _txn(sid, _account(sid), -sum(SALES[d.day] for d in XMAS), date(2026, 12, 28))
    _run(client, admin)
    done = _get(client, admin, sched, XMAS_RUN)
    assert done["pull"]["status"] == "reconciled" and done["day_choices"] == []
    # Not its own, not by another pull, and not suggested.
    r = _choose(client, admin, sched, XMAS_RUN, XMAS[:1], status=409)
    assert r["detail"]["code"] == "already_reconciled"
    r = _choose(client, admin, sched, TUE, ALL, status=409)
    assert r["detail"]["code"] == "day_taken"
    detail = _get(client, admin, sched, TUE)
    assert detail["suggestion"] is None
    assert [c["taken"] for c in detail["day_choices"]] == [True, True, False, False, False, False]
    # Unmatched, they are free again.
    r = client.post(f"{ACH}/pull/unmatch", headers=admin, json={
        "schedule_id": sched, "scheduled_on": XMAS_RUN.isoformat()})
    assert r.status_code == 200
    _choose(client, admin, sched, TUE, ALL)
    assert _get(client, admin, sched, TUE)["pull"]["days"] == _iso(ALL)


def test_a_batch_typed_for_the_other_pull_holds_its_days(client, test_store_id, admin):
    sid = test_store_id
    sched, _row = _christmas(client, admin, sid)
    r = client.post("/api/v2/batches", headers=admin, json={
        "ach_date": "2026-12-28", "company": "Intermex", "batch_ref": "typed",
        "ach_amount": 16_058.00})
    assert r.status_code == 201, r.text
    r = _choose(client, admin, sched, TUE, ALL, status=409)
    assert r["detail"]["code"] == "day_taken"
    assert _get(client, admin, sched, TUE)["suggestion"] is None


def test_a_batch_a_person_changed_keeps_its_words_and_takes_the_days(
    client, test_store_id, admin,
):
    sid = test_store_id
    sched, row = _christmas(client, admin, sid)
    b = _batches(client, admin)[0]
    r = client.put(f"/api/v2/batches/{b['id']}", headers=admin, json={
        "ach_date": b["ach_date"], "company": b["company"], "batch_ref": b["batch_ref"],
        "ach_amount": b["ach_amount"], "transfer_dates": "mine", "notes": "late"})
    assert r.status_code == 200, r.text
    _choose(client, admin, sched, TUE, ALL)
    now, = _batches(client, admin)
    assert (now["id"], now["transfer_dates"], now["notes"]) == (b["id"], "mine", "late")
    assert now["expected_ach"] == 36_841.74 and now["pull"]["days"] == _iso(ALL)


# ── The rest of the app reads the same days ────────────────


def test_the_daily_book_pill_and_what_is_owed_follow(client, test_store_id, admin):
    sid = test_store_id
    sched, _row = _christmas(client, admin, sid)

    def owed():
        r = client.get(f"{ACH}/owed?day=2026-12-30", headers=admin).json()
        return next(c for c in r["companies"] if c["company"] == "Intermex")

    before = owed()
    _choose(client, admin, sched, TUE, ALL)
    pill, = client.get(f"{ACH}/day?day=2026-12-23", headers=admin).json()["states"]
    assert pill["scheduled_on"] == TUE.isoformat() and pill["status"] == "review"
    # Moving days pays nobody: only the pull's bank row does.
    assert owed()["owed"] == before["owed"]


def test_another_company_on_the_schedule_starts_with_no_moved_days(
    client, test_store_id, admin,
):
    sid = test_store_id
    sched, _row = _christmas(client, admin, sid)
    _choose(client, admin, sched, TUE, ALL)
    assert _moved(sid)
    body = {"company": "Intermex", "stream": "transfers", "pull_days": VIA,
            "bank_words": "", "tolerance": 0, "starts_on": START.isoformat(),
            "parts": ["sends"], "active": True}
    r = client.put(f"{ACH}/schedules/{sched}", headers=admin, json=body)
    assert r.status_code == 200 and _moved(sid)       # the person's word stays
    r = client.put(f"{ACH}/schedules/{sched}", headers=admin, json={**body, "company": "Maxi"})
    assert r.status_code == 200, r.text
    assert _moved(sid) is None


def test_every_day_stays_in_one_pull_whatever_is_chosen(client, test_store_id, admin):
    """Random picks, one after another: each sales day in exactly one
    pull, no batch doubled, the daily book untouched."""
    from api.Modules.Batches.Models import ACHSchedule
    from api.Modules.Batches.Services import ach_auto as ach

    sid = test_store_id
    sched, _row = _christmas(client, admin, sid)
    before = _book_snapshot(sid)
    rnd = random.Random(20261230)
    for _ in range(25):
        run = date.fromisoformat(rnd.choice(sorted(_listed(client, admin))))
        detail = _get(client, admin, sched, run)
        free = [date.fromisoformat(c["day"]) for c in detail["day_choices"] if not c["taken"]]
        _choose(client, admin, sched, run, [d for d in free if rnd.random() < 0.6])
        with db_session():
            s = db.session.get(ACHSchedule, sched)
            runs = ach.runs_of(s, START, date(2027, 1, 31))
            held = [d for r in runs for d in ach.days_of(s, r)]
            assert len(held) == len(set(held))
            assert set(ALL) <= set(held)
            assert all(ach.run_of(s, d) in runs for d in ALL)
            for p in ach._pulls_by_key(db.session, sid).values():
                assert ach.parse_days(p.covered_days) == ach.days_of(s, p.scheduled_on)
        assert len(_batches(client, admin)) <= 1
    assert _book_snapshot(sid) == before


# ── Refusals, grant and deny ───────────────────────────────


def test_a_day_that_is_not_near_is_refused(client, test_store_id, admin):
    sched, _row = _christmas(client, admin, test_store_id)
    for day in (START - timedelta(days=1), date(2026, 12, 31)):
        r = _choose(client, admin, sched, TUE, [*TUESDAYS, day], status=422)
        assert r["detail"]["code"] == "bad_days"
    r = _choose(client, admin, sched, date(2026, 12, 30), TUESDAYS, status=422)
    assert r["detail"]["code"] == "not_scheduled"
    _choose(client, admin, 999_999, TUE, TUESDAYS, status=404)
    r = client.put(f"{ACH}/pull/days", headers=admin, json={
        "schedule_id": sched, "scheduled_on": TUE.isoformat(), "days": ["soon"]})
    assert r.status_code == 422


def test_changing_days_needs_the_batches_box_and_is_audited(client, test_store_id, admin):
    from api.Modules.Audit.Models import OperatorAuditLog

    sid = test_store_id
    sched, _row = _christmas(client, admin, sid)
    reader, jwt = make_employee_client(sid, username_suffix="days_no", permissions={
        "batches": {"read": True, "update": False}})
    no = {"Authorization": f"Bearer {jwt}"}
    _choose(reader, no, sched, TUE, ALL, status=403)
    assert _get(reader, no, sched, TUE)["pull"]["days"] == _iso(TUESDAYS)
    writer, jwt = make_employee_client(sid, username_suffix="days_yes", permissions={
        "batches": {"read": True, "update": True}})
    _choose(writer, {"Authorization": f"Bearer {jwt}"}, sched, TUE, ALL)
    with db_session():
        row = db.session.query(OperatorAuditLog).filter_by(
            store_id=sid, action="change_days").one()
        assert row.target_type == "ach_pull" and "2026-12-23" in row.summary


# ── Stored text ────────────────────────────────────────────


def test_many_days_fit_the_column_and_read_back():
    from api.Modules.Batches.Services import ach_auto as ach

    start = date(2026, 12, 1)
    few = [start + timedelta(days=n) for n in range(10)]
    many = [start + timedelta(days=n) for n in range(14)]
    assert ".." not in ach._iso_days(few) and ach.parse_days(ach._iso_days(few)) == few
    assert len(ach._iso_days(many)) <= ach.MAX_DAYS_TEXT
    assert ach.parse_days(ach._iso_days(many)) == many
    gap = [*many[:4], *many[6:]]
    assert ach._dates_text(gap) == "2026-12-01..2026-12-04, 2026-12-07..2026-12-14"
    assert len(ach._dates_text(many[::2])) <= 60
