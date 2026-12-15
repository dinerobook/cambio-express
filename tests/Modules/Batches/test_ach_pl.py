"""An accepted ACH difference on the Monthly P&L (owner, 2026-12-15;
Batches CLAUDE.md "On the P&L").

A company that keeps a $300 bonus off the pull takes $300 less than
the daily book says. Accepting that pull, the person picks the P&L
line the difference goes on:

  * bank took less → an income line (MT commission suggested); more
    → an expense line; a line of the wrong kind is refused; on an
    exact pull a picked line books nothing;
  * the amount lands on that line in the bank row's month, and as
    its own counted row on the Transactions tab (Σ rows == line);
  * no line picked = no P&L money (as before); unmatch takes it off;
  * the daily book is never written; permissions unchanged.
"""
from tests._app import db, db_session
from tests.Modules.Batches.test_ach_auto import (  # noqa: F401 (fixtures)
    ACH, MON, _account, _h, _book_snapshot, _detail, _pinned_today, _pull, _pulls,
    _run, _schedule, _switch, _two_days, _txn, admin,
)
from tests.conftest import make_employee_client


def _report(client, headers, y=2026, m=11):
    r = client.get(f"/api/v2/monthly/{y}/{m}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["report"]


def _setup(client, sid, headers, bank_cents):
    _switch(sid)
    _two_days(sid)          # expected pull 1450.00
    acct = _account(sid)
    tid = _txn(sid, acct, bank_cents, MON)
    sched = _schedule(client, headers)["schedule"]
    _run(client, headers)
    key = {"schedule_id": sched["id"], "scheduled_on": MON.isoformat(),
           "bank_transaction_id": tid}
    return sched, tid, key


def test_the_popup_offers_lines_of_the_right_kind(client, test_store_id, admin):
    sched, _tid, _key = _setup(client, test_store_id, admin, -115_000)
    d = _detail(client, admin, sched["id"])
    income = [x["slug"] for x in d["income_lines"]]
    expense = [x["slug"] for x in d["expense_lines"]]
    assert "pl_mt_commission_in_bank" in income
    assert "pl_credit_card_fees" in expense
    assert not set(income) & set(expense)
    assert d["suggested_income"] == "pl_mt_commission_in_bank"
    assert all(x["label"] for x in d["income_lines"] + d["expense_lines"])


def test_a_bonus_kept_off_the_pull_lands_on_the_pl(client, test_store_id, admin):
    sid = test_store_id
    _sched, _tid, key = _setup(client, sid, admin, -115_000)   # $300 less
    before_book = _book_snapshot(sid)
    assert _report(client, admin)["mt_commission_in_bank"] == 0
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        **key, "note": "Intermex bonus", "pl_slug": "pl_mt_commission_in_bank"})
    assert r.status_code == 200, r.text
    p = r.json()["pull"]
    assert p["status"] == "accepted"
    assert p["pl_slug"] == "pl_mt_commission_in_bank" and p["pl_amount"] == 300.0
    assert _pull(_pulls(client, admin))["pl_amount"] == 300.0
    report = _report(client, admin)
    assert report["mt_commission_in_bank"] == 300.0
    # Another month is untouched.
    from api.Modules.BankSync.Services.charges import bank_pl_sums_for_month
    with db_session():
        assert bank_pl_sums_for_month(db.session, sid, 2026, 11)[
            "mt_commission_in_bank"] == 300.0
        assert "mt_commission_in_bank" not in bank_pl_sums_for_month(
            db.session, sid, 2026, 12)
    assert _book_snapshot(sid) == before_book


def test_a_bigger_pull_goes_on_an_expense_line(client, test_store_id, admin):
    _sched, _tid, key = _setup(client, test_store_id, admin, -147_500)  # $25 more
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        **key, "note": "ACH fee", "pl_slug": "pl_mt_commission_in_bank"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_pl_line"
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        **key, "note": "ACH fee", "pl_slug": "pl_other_expense_1"})
    assert r.status_code == 200, r.text
    assert _report(client, admin)["other_expense_1"] == 25.0


def test_refused_lines(client, test_store_id, admin):
    _sched, _tid, key = _setup(client, test_store_id, admin, -115_000)
    for slug in ("pl_credit_card_fees", "bank_charge", "nope", "mt_ach_intermex"):
        r = client.post(f"{ACH}/pull/accept", headers=admin,
                        json={**key, "note": "x", "pl_slug": slug})
        assert r.status_code == 422, slug
        assert r.json()["detail"]["code"] == "bad_pl_line", slug
    assert _report(client, admin)["mt_commission_in_bank"] == 0


def test_an_exact_pull_books_nothing_on_the_pl(client, test_store_id, admin):
    _switch(test_store_id)
    _two_days(test_store_id)
    acct = _account(test_store_id)
    # Two equal rows: nothing links by itself, a person picks one.
    tid = _txn(test_store_id, acct, -145_000, MON)
    _txn(test_store_id, acct, -145_000, MON)
    sched = _schedule(client, admin)["schedule"]
    _run(client, admin)
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={
        "schedule_id": sched["id"], "scheduled_on": MON.isoformat(),
        "bank_transaction_id": tid, "pl_slug": "pl_mt_commission_in_bank"})
    assert r.status_code == 200, r.text
    assert r.json()["pull"]["status"] == "reconciled"
    assert r.json()["pull"]["pl_slug"] == "" and r.json()["pull"]["pl_amount"] is None
    assert _report(client, admin)["mt_commission_in_bank"] == 0


def test_no_line_picked_is_no_pl_money(client, test_store_id, admin):
    _sched, _tid, key = _setup(client, test_store_id, admin, -115_000)
    r = client.post(f"{ACH}/pull/accept", headers=admin, json={**key, "note": "x"})
    assert r.status_code == 200, r.text
    assert r.json()["pull"]["pl_slug"] == "" and r.json()["pull"]["pl_amount"] is None
    assert _report(client, admin)["mt_commission_in_bank"] == 0


def test_unmatch_takes_it_off_the_pl(client, test_store_id, admin):
    from api.Modules.Batches.Models import ACHPull
    sched, _tid, key = _setup(client, test_store_id, admin, -115_000)
    client.post(f"{ACH}/pull/accept", headers=admin, json={
        **key, "note": "bonus", "pl_slug": "pl_mt_commission_in_bank"})
    r = client.post(f"{ACH}/pull/unmatch", headers=admin, json={
        "schedule_id": sched["id"], "scheduled_on": MON.isoformat()})
    assert r.status_code == 200, r.text
    assert _report(client, admin)["mt_commission_in_bank"] == 0
    with db_session():
        row = db.session.query(ACHPull).filter_by(store_id=test_store_id).one()
        assert row.pl_slug is None and row.pl_cents is None


def test_the_transactions_tab_lists_it_and_still_adds_up(
    client, test_store_id, admin,
):
    from api.Modules.Billing.Models import StoreFeatureOverride
    from api.Modules.Monthly.Services import EXPENSE_FIELDS, INCOME_FIELDS
    sid = test_store_id
    with db_session():
        for k in ("pl_transactions", "bank_matching"):
            db.session.add(StoreFeatureOverride(store_id=sid, flag_key=k, enabled=True))
        db.session.commit()
    _sched, tid, key = _setup(client, sid, admin, -115_000)
    client.post(f"{ACH}/pull/accept", headers=admin, json={
        **key, "note": "Intermex bonus", "pl_slug": "pl_mt_commission_in_bank"})
    report = _report(client, admin)
    body = client.get("/api/v2/monthly/2026/11/transactions?per_page=200",
                      headers=admin).json()
    rows = body["rows"]
    ach = [r for r in rows if r["source"] == "ach"]
    assert len(ach) == 1
    assert ach[0]["amount"] == 300.0 and ach[0]["counted"] is True
    assert ach[0]["line"] == "mt_commission_in_bank" and ach[0]["status"] == "ach"
    assert ach[0]["description"] == "Intermex bonus"
    assert ach[0]["day"] == MON.isoformat()
    by_line: dict[str, float] = {}
    for r in rows:
        if r["counted"]:
            by_line[r["line"]] = round(by_line.get(r["line"], 0) + r["amount"], 2)
    for line in (*INCOME_FIELDS, *EXPENSE_FIELDS):
        assert by_line.get(line, 0) == report[line], line
    assert body["net_profit"] == report["net_profit"]
    # The "Bank" source filter lists it (it is bank money).
    banked = client.get("/api/v2/monthly/2026/11/transactions?per_page=200&source=bank",
                        headers=admin).json()["rows"]
    assert any(r["source"] == "ach" for r in banked)
    daily = client.get("/api/v2/monthly/2026/11/transactions?per_page=200&source=daily",
                       headers=admin).json()["rows"]
    assert not any(r["source"] == "ach" for r in daily)
    # The bank row itself (tagged MT ACH) is not P&L money.
    bank = next(r for r in rows if r["source"] == "bank" and r["txn_id"] == tid)
    assert bank["counted"] is False


def test_an_employee_without_batches_update_cannot_put_it_on_the_pl(
    client, test_store_id, admin,
):
    _sched, _tid, key = _setup(client, test_store_id, admin, -115_000)
    deny = {"batches": {"read": True, "create": False, "update": False, "delete": False}}
    c, jwt = make_employee_client(test_store_id, permissions=deny)
    r = c.post(f"{ACH}/pull/accept", headers=_h(jwt), json={
        **key, "note": "bonus", "pl_slug": "pl_mt_commission_in_bank"})
    assert r.status_code == 403
    assert _report(client, admin)["mt_commission_in_bank"] == 0


def test_granted_batches_update_an_employee_can(client, test_store_id, admin):
    _sched, _tid, key = _setup(client, test_store_id, admin, -115_000)
    grant = {"batches": {"read": True, "create": False, "update": True, "delete": False}}
    c, jwt = make_employee_client(test_store_id, username_suffix="g", permissions=grant)
    r = c.post(f"{ACH}/pull/accept", headers=_h(jwt), json={
        **key, "note": "bonus", "pl_slug": "pl_mt_commission_in_bank"})
    assert r.status_code == 200, r.text
    assert _report(client, admin)["mt_commission_in_bank"] == 300.0

