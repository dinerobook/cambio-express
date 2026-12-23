"""A pull "to review" is only the matcher's guess: the nearest bank row
it had seen. It is worked out afresh on every bank check, so the row that
is exactly the pull wins also when it comes days after a wrong one (seen
live 2026-12-23: a company's pull held Monday's row while the exact one
had come on Tuesday). What a person answered or changed is never touched.
Batches CLAUDE.md "A guess is looked at again".
"""
import random
from datetime import timedelta

import pytest

from tests._app import db, db_session
from tests.conftest import seed_transfer
from tests.Modules.Batches.test_ach_auto import (  # noqa: F401 (fixtures)
    ACH, FRI, MON, _account, _book, _book_snapshot, _pinned_today, _pull,
    _pulls, _run, _schedule, _service, _two_days, _txn, admin,
)
from tests.Modules.Batches.test_ach_typed_batch import (
    DAILY, URL, _edit, _key, _rows, _tag_of, _type,
)

TUE = MON + timedelta(days=1)
NOTHING = {"reconciled": 0, "review": 0}


@pytest.fixture
def guessed(client, test_store_id, admin):  # noqa: F811
    """The pull is 1,450.00; the bank has 604.50 so far."""
    sid = test_store_id
    _two_days(sid)
    sched = _schedule(client, admin)["schedule"]
    acct = _account(sid)
    wrong = _txn(sid, acct, -60_450, MON)
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    p = _pull(_pulls(client, admin))
    assert (p["status"], p["bank_amount"]) == ("review", 604.5)
    return sid, acct, sched, wrong, p["batch_id"]


def _tag(txn_id, slug):
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        db.session.get(BankTransaction, txn_id).category_slug = slug
        db.session.commit()


def test_the_exact_row_wins_when_it_comes_later(client, admin, guessed):  # noqa: F811
    sid, acct, _sched, wrong, batch_id = guessed
    book = _book_snapshot(sid)
    right = _txn(sid, acct, -145_000, TUE)
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    p = _pull(_pulls(client, admin))
    assert (p["status"], p["bank_transaction_id"], p["difference"]) == ("reconciled", right, 0)
    # The same batch, put right: a link to it still opens.
    rows = _rows(client, admin)
    assert len(rows) == 1
    row = next(iter(rows.values()))
    assert (row["id"], row["ach_amount"], row["ach_date"], row["status"], row["variance"]) == (
        batch_id, 1450.0, TUE.isoformat(), "Cleared", 0)
    assert _tag_of(right) == "mt_ach_intermex" and _tag_of(wrong) == ""
    assert _pulls(client, admin)["to_review"] == 0
    assert _run(client, admin) == NOTHING
    assert _book_snapshot(sid) == book


def test_the_same_guess_changes_nothing(client, admin, guessed):  # noqa: F811
    from api.Modules.Batches.Models import ACHPull
    sid, _acct, _sched, _wrong, batch_id = guessed

    def stored():
        with db_session():
            p = db.session.query(ACHPull).filter_by(store_id=sid).one()
            return p.id, p.batch_id, p.bank_transaction_id, p.matched_at

    before = stored()
    assert _run(client, admin) == NOTHING and _run(client, admin) == NOTHING
    assert stored() == before and before[1] == batch_id


def test_a_nearer_row_is_the_better_guess(client, admin, guessed):  # noqa: F811
    sid, acct, _sched, _wrong, batch_id = guessed
    _txn(sid, acct, -60_000, TUE)       # further off: nothing changes
    assert _run(client, admin) == NOTHING
    _txn(sid, acct, -144_000, TUE)
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    p = _pull(_pulls(client, admin))
    assert (p["status"], p["bank_amount"], p["batch_id"]) == ("review", 1440.0, batch_id)


def test_two_exact_rows_wait_for_a_person(client, admin, guessed):  # noqa: F811
    sid, acct, *_ = guessed
    _txn(sid, acct, -145_000, MON)
    _txn(sid, acct, -145_000, TUE)
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    p = _pull(_pulls(client, admin))
    assert (p["status"], p["bank_transaction_id"], p["batch_id"]) == ("review", None, None)
    assert _rows(client, admin) == {}


def test_a_guess_gives_its_row_to_the_pull_it_is(client, test_store_id, admin):  # noqa: F811
    """Tuesday's row was Friday's guess; the daily book entered later
    says it is Monday's pull."""
    sid = test_store_id
    acct = _account(sid)
    wed = MON + timedelta(days=2)
    _schedule(client, admin, grid=DAILY, starts=MON.isoformat())
    _book(sid, TUE, sends=90_000)                    # taken Wednesday
    row = _txn(sid, acct, -50_000, TUE)
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    assert _pull(_pulls(client, admin), on=wed)["status"] == "review"
    _book(sid, MON, sends=50_000)                    # taken Tuesday
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    p = _pull(_pulls(client, admin), on=TUE)
    assert (p["status"], p["bank_transaction_id"]) == ("reconciled", row)
    assert _pull(_pulls(client, admin), on=wed)["status"] == "not_seen"
    assert [b["ach_amount"] for b in _rows(client, admin).values()] == [500.0]


def test_the_dashboard_shows_the_batches_pages_figures(client, admin, guessed):  # noqa: F811
    sid, acct, *_ = guessed

    def both():
        card = client.get("/api/v2/dashboard/summary", headers=admin).json()["recent_batches"]
        page = client.get(URL, headers=admin).json()["rows"]
        assert card == [{k: b[k] for k in card[0]} for b in page[:5]]
        return {b["company"]: b["variance"] for b in card}

    assert both() == {"Intermex": -845.5}
    _txn(sid, acct, -145_000, TUE)
    _run(client, admin)
    assert _type(client, admin, 80, day=TUE, ref="B-1", company="Barri").status_code == 201
    assert both() == {"Intermex": 0, "Barri": 80.0}


def test_a_good_guess_is_not_handed_to_a_pull_further_off(
    client, test_store_id, admin,  # noqa: F811
):
    """Wednesday's row is $1 off; Tuesday's pull, whose book comes late,
    is $599 from it."""
    sid = test_store_id
    acct = _account(sid)
    wed = MON + timedelta(days=2)
    _schedule(client, admin, grid=DAILY, starts=MON.isoformat(), tolerance=0)
    _book(sid, TUE, sends=90_000)
    row = _txn(sid, acct, -89_900, TUE)
    _run(client, admin)
    _book(sid, MON, sends=30_000)
    assert _run(client, admin) == NOTHING
    body = _pulls(client, admin)
    assert _pull(body, on=wed)["bank_transaction_id"] == row
    assert _pull(body, on=TUE)["status"] == "not_seen"


def test_money_orders_do_not_take_the_transfers_guess(client, test_store_id, admin):  # noqa: F811
    sid = test_store_id
    acct = _account(sid)
    _two_days(sid)
    _schedule(client, admin)
    _schedule(client, admin, stream="money_orders")
    row = _txn(sid, acct, -144_900, MON)
    _run(client, admin)
    _service(sid, FRI, "money_order", 30_000)
    assert _run(client, admin) == NOTHING
    body = _pulls(client, admin)
    assert _pull(body)["bank_transaction_id"] == row
    assert _pull(body, stream="money_orders")["status"] == "not_seen"


def test_two_exact_rows_are_said_once_and_clear(client, admin, guessed):  # noqa: F811
    sid, acct, _sched, wrong, _b = guessed
    two = [_txn(sid, acct, -145_000, MON), _txn(sid, acct, -145_000, TUE)]
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    assert _run(client, admin) == NOTHING
    for t in (*two, wrong):
        _tag(t, "pl_rent")
    assert _run(client, admin) == NOTHING
    body = _pulls(client, admin)
    assert _pull(body)["status"] == "not_seen"


def test_a_row_a_rule_tags_is_no_guess(client, admin, guessed):  # noqa: F811
    """The store makes a rule for the row a guess holds: one bank check
    settles it, with nothing left to review."""
    from api.Modules.BankSync.Models import BankRule
    from api.Modules.BankSync.Services import engine
    from api.Modules.Batches.Models import ACHPull
    sid, _acct, _sched, wrong, _b = guessed
    with db_session():
        db.session.add(BankRule(store_id=sid, desc_match_type="contains",
                                desc_match_value="INTERMEX", target_kind="pl_rent"))
        db.session.commit()
        first = engine.run(db.session, sid)
        db.session.commit()
        assert (first.tagged, first.ach_review) == (1, 0)
        assert db.session.query(ACHPull).filter_by(store_id=sid).count() == 0
        again = engine.run(db.session, sid)
        db.session.commit()
        assert (again.tagged, again.ach_reconciled, again.ach_review) == (0, 0, 0)
    assert _rows(client, admin) == {} and _tag_of(wrong) == "pl_rent"


def test_two_exact_rows_a_rule_tags_leave_nothing(client, admin, guessed):  # noqa: F811
    from api.Modules.BankSync.Models import BankRule
    from api.Modules.BankSync.Services import engine
    from api.Modules.Batches.Models import ACHPull
    sid, acct, *_ = guessed
    _txn(sid, acct, -145_000, MON)
    _txn(sid, acct, -145_000, TUE)
    with db_session():
        db.session.add(BankRule(store_id=sid, desc_match_type="contains",
                                desc_match_value="INTERMEX", target_kind="pl_rent"))
        db.session.commit()
        for tagged in (3, 0):
            out = engine.run(db.session, sid)
            db.session.commit()
            assert (out.tagged, out.ach_reconciled, out.ach_review) == (tagged, 0, 0)
            assert db.session.query(ACHPull).filter_by(store_id=sid).count() == 0


def test_a_batch_typed_for_the_guessed_row_settles_in_one_run(
    client, test_store_id, admin,  # noqa: F811
):
    """Two batches on one bank row become theirs alone, at once."""
    sid = test_store_id
    _two_days(sid)
    _schedule(client, admin)
    row = _txn(sid, _account(sid), -144_000, MON)
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    assert _type(client, admin, 1440, another_pull=True).status_code == 201
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    rows = _rows(client, admin)
    assert list(rows) == ["HAND"] and rows["HAND"]["status"] == "Cleared"
    assert _pull(_pulls(client, admin))["bank_transaction_id"] == row
    assert _run(client, admin) == NOTHING


# ── What a person said stays ───────────────────────────────


def test_an_accepted_row_stays(client, admin, guessed):  # noqa: F811
    sid, acct, sched, wrong, _b = guessed
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        **_key(sched), "bank_transaction_id": wrong, "note": "part only"})
    assert r.status_code == 200, r.text
    _txn(sid, acct, -145_000, TUE)
    assert _run(client, admin) == NOTHING
    p = _pull(_pulls(client, admin))
    assert (p["status"], p["bank_transaction_id"]) == ("accepted", wrong)


def test_a_no_is_remembered_after_the_next_guess_goes(client, admin, guessed):  # noqa: F811
    sid, acct, sched, wrong, _b = guessed
    r = client.post(f"{ACH}/pull/unmatch", headers=admin, json=_key(sched))
    assert r.status_code == 200, r.text
    second = _txn(sid, acct, -70_000, TUE)
    assert _run(client, admin) == {"reconciled": 0, "review": 1}
    _tag(second, "pl_rent")             # they say what it really is
    assert _run(client, admin) == NOTHING
    p = _pull(_pulls(client, admin))
    assert p["bank_transaction_id"] is None and _tag_of(second) == "pl_rent"
    assert _rows(client, admin) == {}
    _tag(second, "")
    _run(client, admin)
    assert _pull(_pulls(client, admin))["bank_transaction_id"] == second != wrong


def test_a_row_tagged_as_something_else_is_no_guess(client, admin, guessed):  # noqa: F811
    _sid, _acct, _sched, wrong, _b = guessed
    _tag(wrong, "pl_rent")
    assert _run(client, admin) == NOTHING
    assert _rows(client, admin) == {} and _tag_of(wrong) == "pl_rent"
    assert _pull(_pulls(client, admin))["status"] == "not_seen"


@pytest.mark.parametrize("change", [
    {"notes": "called them"},
    {"status": "Cleared", "reconciled": True},
    {"status": "Held"}, {"status": "Returned"}, {"status": "Cleared"},
])
def test_a_batch_a_person_answered_on_stays(client, admin, guessed, change):  # noqa: F811
    sid, acct, _sched, wrong, batch_id = guessed
    row = next(iter(_rows(client, admin).values()))
    _edit(client, admin, row, **change)
    _txn(sid, acct, -145_000, TUE)
    _run(client, admin)
    row = next(b for b in _rows(client, admin).values() if b["id"] == batch_id)
    assert row["ach_amount"] == 604.5
    assert {k: row[k] for k in change} == change
    assert _pull(_pulls(client, admin))["bank_transaction_id"] == wrong


def test_a_batch_with_sends_on_it_stays(client, test_store_id, admin, guessed):  # noqa: F811
    from api.Modules.Tenancy.Models import User
    from api.Modules.Transfers.Models import Transfer
    _sid, _acct, _sched, wrong, _b = guessed
    ref = next(iter(_rows(client, admin)))
    with db_session():
        user = db.session.query(User).filter_by(store_id=test_store_id).first()
        tid = seed_transfer(test_store_id, user.id, send_amount=100.0)
        db.session.get(Transfer, tid).batch_id = ref
        db.session.commit()
    _tag(wrong, "pl_rent")
    assert _run(client, admin) == NOTHING
    assert list(_rows(client, admin)) == [ref]


def test_another_pull_near_the_amount_is_another_pull(client, admin, guessed):  # noqa: F811
    """They said it is another pull; only the exact amount says no."""
    _sid, _acct, _sched, _wrong, batch_id = guessed
    assert _type(client, admin, 1400, another_pull=True).status_code == 201
    assert _run(client, admin) == NOTHING
    rows = _rows(client, admin)
    assert rows["HAND"]["ach_amount"] == 1400.0 and batch_id in {b["id"] for b in rows.values()}


def test_the_batch_they_typed_takes_the_pull_from_a_guess(client, admin, guessed):  # noqa: F811
    """They typed the real figure while ours was still the wrong one."""
    sid, acct, *_ = guessed
    assert _type(client, admin, 1450).status_code == 409
    assert _type(client, admin, 1450, another_pull=True).status_code == 201
    assert _run(client, admin) == NOTHING
    # Theirs is the pull's batch; ours, a guess, is gone.
    assert list(_rows(client, admin)) == ["HAND"]
    assert _pull(_pulls(client, admin))["status"] == "by_hand"
    _txn(sid, acct, -145_000, TUE)
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    rows = _rows(client, admin)
    assert list(rows) == ["HAND"] and rows["HAND"]["status"] == "Cleared"


def test_another_pull_of_another_amount_leaves_the_guess(client, admin, guessed):  # noqa: F811
    sid, acct, _sched, _wrong, batch_id = guessed
    assert _type(client, admin, 300, another_pull=True).status_code == 201
    assert _run(client, admin) == NOTHING
    assert {b["id"] for r, b in _rows(client, admin).items() if r != "HAND"} == {batch_id}
    _txn(sid, acct, -145_000, TUE)
    assert _run(client, admin) == {"reconciled": 1, "review": 0}
    rows = _rows(client, admin)
    assert rows.pop("HAND")["status"] == "Pending"
    assert [(b["id"], b["ach_amount"]) for b in rows.values()] == [(batch_id, 1450.0)]


# ── Whatever came first ────────────────────────────────────


def _answer(sid):
    """What every pull ended with: state, bank row, batch figures."""
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.Batches.Models import ACHBatch, ACHPull
    with db_session():
        q = db.session.query
        out = {}
        for p in q(ACHPull).filter_by(store_id=sid):
            b = db.session.get(ACHBatch, p.batch_id) if p.batch_id else None
            out[p.stream, p.scheduled_on] = (
                p.state, p.method, p.bank_transaction_id, p.expected_cents,
                b and (b.ach_amount_cents, b.ach_date, b.status, b.reconciled))
        assert q(ACHBatch).filter_by(store_id=sid).count() == sum(
            1 for v in out.values() if v[4])
        tags = {t.id: t.category_slug or "" for t in q(BankTransaction).filter_by(store_id=sid)}
        return out, tags


def _forget(sid):
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.Batches.Models import ACHBatch, ACHPull
    with db_session():
        for model in (ACHPull, ACHBatch):
            db.session.query(model).filter_by(store_id=sid).delete()
        db.session.query(BankTransaction).filter_by(store_id=sid).update({"category_slug": ""})
        db.session.commit()


@pytest.mark.parametrize("seed", range(12))
def test_random_stores_end_the_same_whatever_came_first(
    client, test_store_id, admin, monkeypatch, seed,  # noqa: F811
):
    """Bank rows and daily books in any order, a check after most of
    them: the end is what one look at everything gives."""
    from api.Modules.Batches.Services import ach_auto
    from api.Modules.Batches.Services import ach_calendar as cal
    rng = random.Random(seed)
    sid, acct, days = test_store_id, _account(test_store_id), 14
    grid = rng.choice([DAILY, "---00--", "2-4-0--", "----111"])
    _schedule(client, admin, grid=grid, starts=MON.isoformat())
    monkeypatch.setattr(ach_auto, "store_local_today",
                        lambda *_a, **_k: MON + timedelta(days=days + 7))
    orders = rng.random() < 0.5
    if orders:
        _schedule(client, admin, grid=grid, starts=MON.isoformat(), stream="money_orders")
    todo, expected = [], {}
    for n in range(days):
        day = MON + timedelta(days=n)
        pull = cal.scheduled_pull(grid, day)
        for what in ("book", "orders")[:1 + orders]:
            cents = rng.randint(1_000, 99_999)
            todo.append((what, day, cents))
            if pull is not None:
                expected[what, pull] = expected.get((what, pull), 0) + cents
    for (_what, pull), cents in expected.items():
        bank_day, first, last = cal.bank_window(pull)
        if rng.random() < 0.8:
            todo.append(("bank", rng.choice([bank_day, first, last]), cents))
        if rng.random() < 0.5:          # money of days the calendar misses
            todo.append(("bank", rng.choice([bank_day, first, last]),
                         rng.randint(1_000, 150_000)))
    rng.shuffle(todo)
    for what, day, cents in todo:
        if what == "book":
            _book(sid, day, sends=cents)
        elif what == "orders":
            _service(sid, day, "money_order", cents)
        else:
            _txn(sid, acct, -cents, day)
        if rng.random() < 0.8:
            _run(client, admin)
    _run(client, admin)
    assert _run(client, admin) == NOTHING, seed
    step_by_step = _answer(sid)
    _forget(sid)
    _run(client, admin)
    assert _answer(sid) == step_by_step, seed

