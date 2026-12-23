"""A returned check and the bank row that took it back are one event
(owner, 2026-12-23; BankSync INVARIANTS "Returned checks";
``return_checks.py``).

  * the sync links a row that reads like a returned check to the one
    typed check (or whole batch) of its amount, and only when sure;
  * anything less asks, in Needs you, reason ``returned_check``;
  * the row never counts on the P&L: the check itself does, once;
  * typing the check after the bank row links it too;
  * a person links, adds, refuses, undoes; a rule never puts the row
    on a P&L line while a typed check waits for it;
  * a changed or deleted check lets go of the bank row;
  * both boxes gate it; store scope; audit; no daily book is written.
"""
from datetime import date, datetime

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client
from tests.Modules.Monthly.test_transactions_ledger import (
    _account, _bank, _h, _msb_day,
)

D = date(2026, 11, 9)
TXNS = "/api/v2/bank/transactions"
WORDS = "RETURNED DEPOSITED ITEM 5521"


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


@pytest.fixture
def acct(test_store_id):
    return _account(test_store_id)


def _check(sid, amount=200.0, on=D, batch=None, fee=0.0, name="Ana"):
    from api.Modules.ReturnChecks.Models import ReturnCheck
    with db_session():
        c = ReturnCheck(
            store_id=sid, bounced_on=on, customer_name=name, company_name="ACME",
            amount=amount, return_check_fee=fee, status="pending", batch_id=batch)
        db.session.add(c)
        db.session.commit()
        return c.id


def _batch(sid, on=D):
    from api.Modules.ReturnChecks.Models import ReturnCheckBatch
    with db_session():
        b = ReturnCheckBatch(store_id=sid, returned_on=on, reference="R1", notes="")
        db.session.add(b)
        db.session.commit()
        return b.id


def _txn(sid, acct, cents=-20_000, day=10, slug="", desc=WORDS):
    return _bank(sid, acct, cents, datetime(2026, 11, day, 10), slug, desc=desc)


def _run(sid):
    from api.Modules.BankSync.Services import engine
    with db_session():
        res = engine.run(db.session, sid)
        db.session.commit()
        return res


def _state(tid):
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.ReturnChecks.Models import ReturnCheck
    with db_session():
        t = db.session.get(BankTransaction, tid)
        ids = [i for (i,) in db.session.query(ReturnCheck.id).filter_by(
            bank_transaction_id=tid).order_by(ReturnCheck.id)]
        return (t.category_slug or ""), ids


def _row(client, headers, tid):
    rows = client.get(TXNS, headers=headers).get_json()["rows"]
    return next(r for r in rows if r["id"] == tid)


def _pl(client, headers):
    resp = client.get("/api/v2/monthly/2026/11", headers=headers)
    return resp.get_json()["report"]


# ── By itself ─────────────────────────────────────────────


def test_the_sync_links_the_one_check_it_can_be(client, test_store_id, admin, acct):
    from api.Modules.DailyBook.Models import DailyLineItem
    cid = _check(test_store_id)
    tid = _txn(test_store_id, acct)
    assert _run(test_store_id).returned == 1
    assert _state(tid) == ("returned_check", [cid])
    row = _row(client, admin, tid)
    assert (row["answer"], row["review_reason"]) == ("returned_check", "")
    lists = client.get(TXNS + "?tab=to_reconcile", headers=admin).get_json()
    assert lists["to_reconcile_count"] == 0 and lists["reconciled_count"] == 1
    assert client.get(
        f"/api/v2/return-checks/{cid}", headers=admin,
    ).get_json()["return_check"]["in_bank"] is True
    assert _run(test_store_id).returned == 0
    with db_session():
        assert db.session.query(DailyLineItem).count() == 0


def test_a_whole_batch_taken_out_as_one_amount(test_store_id, acct):
    b = _batch(test_store_id)
    a, c = _check(test_store_id, 120.0, batch=b), _check(test_store_id, 80.0, batch=b)
    tid = _txn(test_store_id, acct)
    assert _run(test_store_id).returned == 1
    assert _state(tid) == ("returned_check", [a, c])


@pytest.mark.parametrize("kw", [
    {"cents": -20_001},                       # another amount
    {"day": 25},                              # too far to be sure
    {"desc": "CHECK 2001"},                   # says nothing about a return
    {"desc": "RETURNED ITEM FEE"},            # the bank's own fee
    {"cents": 20_000},                        # money in
    {"slug": "internal_transfer"},            # already answered
])
def test_not_sure_is_never_linked_by_itself(test_store_id, acct, kw):
    _check(test_store_id)
    tid = _txn(test_store_id, acct, **kw)
    assert _run(test_store_id).returned == 0
    assert _state(tid)[1] == []


def test_two_checks_or_two_rows_of_one_amount_ask(client, test_store_id, admin, acct):
    a, b = _check(test_store_id), _check(test_store_id, name="Luis")
    tid = _txn(test_store_id, acct)
    _run(test_store_id)
    assert _state(tid) == ("", [])
    assert _row(client, admin, tid)["review_reason"] == "returned_check"
    got = client.get(f"{TXNS}/{tid}/return-checks", headers=admin).get_json()
    assert sorted(c["checks"][0]["id"] for c in got["candidates"]) == [a, b]
    assert got["linked"] == []


def test_two_rows_that_could_be_one_check_ask(test_store_id, acct):
    _check(test_store_id)
    t1, t2 = _txn(test_store_id, acct), _txn(test_store_id, acct, day=11)
    assert _run(test_store_id).returned == 0
    assert _state(t1)[1] == _state(t2)[1] == []


def test_typing_the_check_after_the_bank_row_links_it(client, test_store_id, admin, acct):
    tid = _txn(test_store_id, acct)
    _run(test_store_id)
    assert _row(client, admin, tid)["review_reason"] == "returned_check"
    resp = client.post("/api/v2/return-checks", headers=admin, json={
        "bounced_on": "2026-11-09", "customer_name": "Ana",
        "company_name": "ACME", "amount": 200.0})
    assert resp.status_code == 201
    rc = resp.get_json()["return_check"]
    assert rc["in_bank"] is True and _state(tid) == ("returned_check", [rc["id"]])


def test_typing_a_batch_after_the_bank_row_links_it(client, test_store_id, admin, acct):
    tid = _txn(test_store_id, acct)
    resp = client.post("/api/v2/return-checks/batches", headers=admin, json={
        "returned_on": "2026-11-09", "checks": [
            {"customer_name": "A", "company_name": "X", "amount": 150.0},
            {"customer_name": "B", "company_name": "X", "amount": 50.0}]})
    assert resp.status_code == 201, resp.text
    assert len(_state(tid)[1]) == 2


# ── Counted once ──────────────────────────────────────────


def test_a_lost_check_counts_once(client, test_store_id, admin, acct):
    _msb_day(test_store_id, date(2026, 11, 1), taxable_sales=1.0)
    cid = _check(test_store_id)
    _txn(test_store_id, acct)
    _run(test_store_id)
    before = _pl(client, admin)
    assert before["return_check_gl"] == 0 and before["total_expenses"] == 0
    client.post(f"/api/v2/return-checks/{cid}/mark-loss", json={"on": "2026-11-20"}, headers=admin)
    after = _pl(client, admin)
    assert after["return_check_gl"] == 200.0 and after["total_expenses"] == 200.0


def test_linking_takes_the_row_off_its_expense_line(client, test_store_id, admin, acct):
    """The owner's double: the bank row on an expense, the check
    written off too."""
    cid = _check(test_store_id)
    tid = _txn(test_store_id, acct, slug="pl_other_expense_1")
    client.post(f"/api/v2/return-checks/{cid}/mark-loss", json={"on": "2026-11-20"}, headers=admin)
    assert _pl(client, admin)["total_expenses"] == 400.0
    got = client.get("/api/v2/bank/reconcile/doubles", headers=admin).get_json()
    assert [(r["transaction"]["id"], r["candidate"]["checks"][0]["id"])
            for r in got["returned_checks"]] == [(tid, cid)]
    resp = client.post(f"{TXNS}/{tid}/return-checks", json={"check_ids": [cid]}, headers=admin)
    assert resp.status_code == 200, resp.text
    assert resp.get_json()["transaction"]["answer"] == "returned_check"
    assert _pl(client, admin)["total_expenses"] == 200.0
    got = client.get("/api/v2/bank/reconcile/doubles", headers=admin).get_json()
    assert got["returned_checks"] == []


def test_the_doubles_list_leaves_out_what_a_rule_is_sure_of(client, test_store_id, admin, acct):
    from api.Modules.BankSync.Models import BankTransaction
    _check(test_store_id)
    tid = _txn(test_store_id, acct, slug="pl_other_expense_1", desc="RENT")
    with db_session():
        db.session.get(BankTransaction, tid).matched_rule_id = 1
        db.session.commit()
    got = client.get("/api/v2/bank/reconcile/doubles", headers=admin).get_json()
    assert got["returned_checks"] == []


def _rule(sid, words, target):
    from api.Modules.BankSync.Models import BankRule
    with db_session():
        db.session.add(BankRule(
            store_id=sid, enabled=True, priority=1,
            desc_match_type="contains", desc_match_value=words,
            sign_filter="debit", target_kind=target))
        db.session.commit()


def _apply(tid):
    from api.Modules.BankSync.Models import BankTransaction, StripeBankAccount
    from api.Modules.BankSync.Services.applier import apply_rules_to_uncategorized_row
    with db_session():
        row = db.session.get(BankTransaction, tid)
        account = db.session.get(StripeBankAccount, row.stripe_bank_account_id)
        apply_rules_to_uncategorized_row(db.session, row, account, allow_auto_post=True)
        db.session.commit()


def test_a_rule_waits_while_a_typed_check_may_be_the_row(test_store_id, acct):
    _rule(test_store_id, "RETURNED", "pl_other_expense_1")
    _check(test_store_id)
    _check(test_store_id, name="Luis")
    held = _txn(test_store_id, acct)
    free = _txn(test_store_id, acct, cents=-777)
    _apply(held)
    _apply(free)
    assert _state(held)[0] == ""
    assert _state(free)[0] == "pl_other_expense_1"


# ── A person answers ──────────────────────────────────────


def test_a_row_with_no_words_asks_when_a_check_has_its_amount(client, test_store_id, admin, acct):
    cid = _check(test_store_id)
    near = _txn(test_store_id, acct, desc="WITHDRAWAL")
    far = _txn(test_store_id, acct, desc="WITHDRAWAL", day=28)
    assert _row(client, admin, near)["review_reason"] == "returned_check"
    assert _row(client, admin, far)["review_reason"] == "no_rule"
    resp = client.post(f"{TXNS}/{near}/return-checks", json={"check_ids": [cid]}, headers=admin)
    assert resp.status_code == 200
    # Sending it again changes nothing.
    resp = client.post(f"{TXNS}/{near}/return-checks", json={"check_ids": [cid]}, headers=admin)
    assert resp.status_code == 200
    got = client.get(f"{TXNS}/{near}/return-checks", headers=admin).get_json()
    assert [c["id"] for c in got["linked"]] == [cid]
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            action="link_returned_check").count() == 1


def test_what_cannot_be_linked(client, test_store_id, admin, acct):
    a, b, other = _check(test_store_id), _check(test_store_id), _check(test_store_id, 90.0)
    t1, t2 = _txn(test_store_id, acct), _txn(test_store_id, acct, day=11)
    credit = _txn(test_store_id, acct, cents=20_000)

    def post(tid, ids):
        r = client.post(f"{TXNS}/{tid}/return-checks", json={"check_ids": ids}, headers=admin)
        return r.status_code, (r.get_json().get("detail") or {})

    def code(tid, ids):
        status, detail = post(tid, ids)
        return status, detail["code"]

    assert code(t1, [other]) == (409, "amount_differs")
    assert code(credit, [a]) == (409, "wrong_direction")
    assert post(t1, [a])[0] == 200
    assert code(t2, [a]) == (409, "check_taken")
    assert code(t1, [b]) == (409, "already_linked")
    assert post(t1, [99999])[0] == 404
    assert client.post(
        f"{TXNS}/{t2}/return-checks", json={"check_ids": []}, headers=admin).status_code == 422


def test_tagging_it_returned_check_finds_the_check(client, test_store_id, admin, acct):
    tid = _txn(test_store_id, acct, desc="WITHDRAWAL")
    resp = client.post(
        f"{TXNS}/{tid}/categorize", json={"target_kind": "returned_check"}, headers=admin)
    # No check typed: still a question, not done.
    got = resp.get_json()["transaction"]
    assert (got["answer"], got["review_reason"]) == ("to_review", "returned_check")
    assert client.get(TXNS + "?tab=to_reconcile", headers=admin).get_json()["total"] == 1
    _msb_day(test_store_id, date(2026, 11, 1), taxable_sales=1.0)
    body = client.get("/api/v2/monthly/2026/11/transactions", headers=admin).get_json()
    assert body["counts"]["review"] == 1
    cid = _check(test_store_id)
    assert _run(test_store_id).returned == 1
    assert _state(tid)[1] == [cid]


def test_not_a_returned_check_is_remembered(client, test_store_id, admin, acct):
    _check(test_store_id)
    _check(test_store_id)
    tid = _txn(test_store_id, acct)
    resp = client.post(f"{TXNS}/{tid}/return-checks/reject", headers=admin)
    got = resp.get_json()["transaction"]
    assert (got["answer"], got["review_reason"]) == ("to_review", "no_rule")
    _run(test_store_id)
    assert _state(tid) == ("", [])
    assert client.get(
        f"{TXNS}/{tid}/return-checks", headers=admin).get_json()["candidates"] == []


def test_not_a_returned_check_lets_the_rule_answer(client, test_store_id, admin, acct):
    _rule(test_store_id, "RETURNED", "pl_other_expense_1")
    _check(test_store_id)
    _check(test_store_id)
    tid = _txn(test_store_id, acct)
    client.post(f"{TXNS}/{tid}/return-checks/reject", headers=admin)
    assert _state(tid)[0] == "pl_other_expense_1"


def test_a_linked_row_is_undone_by_clearing_it(client, test_store_id, admin, acct):
    cid = _check(test_store_id)
    tid = _txn(test_store_id, acct)
    _run(test_store_id)
    assert client.post(
        f"{TXNS}/{tid}/return-checks/reject", headers=admin).status_code == 409
    client.post(f"{TXNS}/{tid}/uncategorize", headers=admin)
    assert _state(tid) == ("", [])
    _run(test_store_id)
    assert _state(tid) == ("", [])
    # Still free for its real row.
    t2 = _txn(test_store_id, acct, day=11)
    _run(test_store_id)
    assert _state(t2) == ("returned_check", [cid])


def test_retagging_a_linked_row_frees_its_check(client, test_store_id, admin, acct):
    _check(test_store_id)
    tid = _txn(test_store_id, acct)
    _run(test_store_id)
    client.post(f"{TXNS}/{tid}/categorize",
                json={"target_kind": "pl_accounting_charges"}, headers=admin)
    assert _state(tid) == ("pl_accounting_charges", [])


# ── The check changes ─────────────────────────────────────


def test_changing_the_amount_asks_again(client, test_store_id, admin, acct):
    cid = _check(test_store_id)
    tid = _txn(test_store_id, acct)
    _run(test_store_id)

    def put(amount, name="Ana"):
        client.put(f"/api/v2/return-checks/{cid}", headers=admin, json={
            "bounced_on": D.isoformat(), "customer_name": name,
            "company_name": "ACME", "amount": amount})
    put(200.0, name="Ana Maria")
    assert _state(tid)[1] == [cid]
    put(210.0)
    assert _state(tid)[1] == []
    assert _row(client, admin, tid)["review_reason"] == "returned_check"
    put(200.0)
    assert _state(tid)[1] == [cid]


def test_deleting_one_check_of_a_batch_lets_go_of_the_row(client, test_store_id, admin, acct):
    b = _batch(test_store_id)
    a = _check(test_store_id, 120.0, batch=b)
    _check(test_store_id, 80.0, batch=b)
    tid = _txn(test_store_id, acct)
    _run(test_store_id)
    assert client.delete(f"/api/v2/return-checks/{a}", headers=admin).status_code == 200
    assert _state(tid) == ("returned_check", [])
    assert _row(client, admin, tid)["answer"] == "to_review"


def test_a_row_the_bank_voids_frees_its_check(client, test_store_id, admin, acct):
    from api.Modules.BankSync.Models import BankTransaction
    cid = _check(test_store_id)
    t1 = _txn(test_store_id, acct)
    _run(test_store_id)
    with db_session():
        db.session.get(BankTransaction, t1).status = "void"
        db.session.commit()
    t2 = _txn(test_store_id, acct, day=11)
    _run(test_store_id)
    assert _state(t2)[1] == [cid] and _state(t1)[1] == []


# ── The check's own page ──────────────────────────────────


def test_a_checks_bank_side(client, test_store_id, admin, acct):
    cid = _check(test_store_id)
    url = f"/api/v2/bank/return-checks/{cid}"
    assert client.get(url, headers=admin).get_json() == {"linked": None, "candidates": []}
    tid = _txn(test_store_id, acct, desc="WITHDRAWAL")
    got = client.get(url, headers=admin).get_json()
    assert [c["id"] for c in got["candidates"]] == [tid]
    client.post(f"{TXNS}/{tid}/return-checks", json={"check_ids": [cid]}, headers=admin)
    got = client.get(url, headers=admin).get_json()
    assert got["linked"]["id"] == tid and got["candidates"] == []
    assert client.get("/api/v2/bank/return-checks/9999", headers=admin).status_code == 404


# ── Access ────────────────────────────────────────────────


@pytest.mark.parametrize("bank,checks,read,write", [
    ({"read": True, "update": True}, {"read": True}, 200, 200),
    ({"read": True, "update": False}, {"read": True}, 200, 403),
    ({"read": True, "update": True}, {"read": False}, 403, 403),
    ({"read": False}, {"read": True}, 403, 403),
])
def test_both_boxes(test_store_id, acct, bank, checks, read, write):
    cid = _check(test_store_id)
    tid = _txn(test_store_id, acct)
    c, jwt = make_employee_client(test_store_id, username_suffix="rcbank", permissions={
        "bank_sync": bank, "return_checks": checks})
    h = _h(jwt)
    assert c.get(f"{TXNS}/{tid}/return-checks", headers=h).status_code == read
    assert c.get(f"/api/v2/bank/return-checks/{cid}", headers=h).status_code == read
    assert c.post(f"{TXNS}/{tid}/return-checks",
                  json={"check_ids": [cid]}, headers=h).status_code == write
    if write != 200:
        assert c.post(f"{TXNS}/{tid}/return-checks/reject", headers=h).status_code == write


def test_the_doubles_name_no_check_to_someone_without_returned_checks(test_store_id, acct):
    _check(test_store_id)
    _txn(test_store_id, acct, slug="pl_other_expense_1")
    c, jwt = make_employee_client(test_store_id, username_suffix="norc", permissions={
        "bank_sync": {"read": True, "update": True}, "return_checks": {"read": False}})
    got = c.get("/api/v2/bank/reconcile/doubles", headers=_h(jwt))
    assert got.status_code == 200 and got.get_json()["returned_checks"] == []


def test_another_stores_check_and_row_stay_apart(client, test_store_id, admin, acct):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name="Other rc", slug="other-rc", plan="trial")
        db.session.add(s)
        db.session.commit()
        other = s.id
    theirs = _check(other)
    tid = _txn(test_store_id, acct)
    assert _run(test_store_id).returned == 0
    assert client.post(f"{TXNS}/{tid}/return-checks",
                       json={"check_ids": [theirs]}, headers=admin).status_code == 404
    their_txn = _txn(other, _account(other, acct="fcacc_o"))
    assert client.get(f"{TXNS}/{their_txn}/return-checks", headers=admin).status_code == 404
    assert client.get(f"/api/v2/bank/return-checks/{theirs}", headers=admin).status_code == 404


# ── Schema ────────────────────────────────────────────────


def test_the_migration_adds_only_nullable_columns_the_models_have():
    import importlib.util
    from pathlib import Path

    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.ReturnChecks.Models import ReturnCheck, ReturnCheckPayment
    path = (Path(__file__).resolve().parents[3] / "alembic" / "versions"
            / "b5d8e1a3f7c2_returned_check_bank_link.py")
    assert "import api" not in path.read_text() and "from api" not in path.read_text()
    spec = importlib.util.spec_from_file_location(path.stem, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    models = {t.__tablename__: t.__table__
              for t in (ReturnCheck, ReturnCheckPayment, BankTransaction)}
    for table, column, _kind in m._COLUMNS:
        assert models[table].columns[column].nullable
    assert m._INDEX in {i.name for i in ReturnCheck.__table__.indexes}
