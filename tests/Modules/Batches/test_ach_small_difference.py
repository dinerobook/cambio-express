"""Reconcile's ACH answers (owner, 2026-12-16; Batches CLAUDE.md
"Reconcile's answers").

A pull a little off the daily book is accepted in one click onto its
own P&L line, "ACH differences", up to the store's small difference
($5.00 unless set in Settings → Money services):

  * bank took less → + on the line; more → − on the line; net profit
    moves by exactly that, and the Transactions tab still adds up;
  * bigger than the small difference → refused (``not_small``), the
    person picks another answer;
  * a picked line needs no note (it says why); no line still does;
  * the small difference is a Money services setting: grant, deny,
    revoke, $0 = always ask;
  * a company with an ACH calendar takes no typed batch (Q8); an
    older typed batch stays, and other companies are untouched;
  * the daily book is never written.
"""
from tests._app import db, db_session
from tests.Modules.Batches.test_ach_auto import (  # noqa: F401 (fixtures)
    ACH, MON, _account, _book_snapshot, _h, _run, _schedule, _switch, _two_days,
    _txn, admin,
)
from tests.conftest import make_employee_client

MONEY = "/api/v2/admin/money-services"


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
    return {"schedule_id": sched["id"], "scheduled_on": MON.isoformat(),
            "bank_transaction_id": tid}


def _accept(client, headers, key, **extra):
    return client.post(f"{ACH}/pull/accept", headers=headers,
                       json={**key, "pl_slug": "ach_differences", **extra})


def test_the_setup_says_the_small_difference(client, test_store_id, admin):
    _switch(test_store_id)
    assert client.get(f"{ACH}/setup", headers=admin).json()["small_difference"] == 5.0


def test_bank_took_less_lands_plus_on_ach_differences(client, test_store_id, admin):
    key = _setup(client, test_store_id, admin, -144_663)     # $3.37 less
    before_book = _book_snapshot(test_store_id)
    before = _report(client, admin)
    r = _accept(client, admin, key)                          # no note needed
    assert r.status_code == 200, r.text
    p = r.json()["pull"]
    assert p["status"] == "accepted"
    assert p["pl_slug"] == "ach_differences" and p["pl_amount"] == 3.37
    after = _report(client, admin)
    assert after["ach_differences"] == 3.37
    assert round(after["net_profit"] - before["net_profit"], 2) == 3.37
    assert _book_snapshot(test_store_id) == before_book


def test_bank_took_more_lands_minus(client, test_store_id, admin):
    key = _setup(client, test_store_id, admin, -145_250)     # $2.50 more
    before = _report(client, admin)
    assert _accept(client, admin, key).status_code == 200
    after = _report(client, admin)
    assert after["ach_differences"] == -2.5
    assert round(after["net_profit"] - before["net_profit"], 2) == -2.5


def test_bigger_than_small_is_refused(client, test_store_id, admin):
    key = _setup(client, test_store_id, admin, -115_000)     # $300 less
    r = _accept(client, admin, key)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_small"
    assert _report(client, admin)["ach_differences"] == 0
    # The big answer for "the bank took less": a company credit.
    r = _accept(client, admin, key, pl_slug="pl_mt_commission_in_bank")
    assert r.status_code == 200, r.text
    assert _report(client, admin)["mt_commission_in_bank"] == 300.0


def test_no_line_still_needs_a_note(client, test_store_id, admin):
    key = _setup(client, test_store_id, admin, -144_663)
    r = _accept(client, admin, key, pl_slug="")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "note_required"


def test_the_transactions_tab_adds_up_with_it(client, test_store_id, admin):
    from api.Modules.Billing.Models import StoreFeatureOverride
    from api.Modules.Monthly.Services import EXPENSE_FIELDS, INCOME_FIELDS
    sid = test_store_id
    with db_session():
        db.session.add(StoreFeatureOverride(store_id=sid, flag_key="bank_matching", enabled=True))
        db.session.commit()
    key = _setup(client, sid, admin, -145_250)
    _accept(client, admin, key)
    report = _report(client, admin)
    body = client.get("/api/v2/monthly/2026/11/transactions?per_page=200",
                      headers=admin).json()
    ach = [r for r in body["rows"] if r["source"] == "ach"]
    assert [(r["line"], r["amount"]) for r in ach] == [("ach_differences", -2.5)]
    by_line: dict[str, float] = {}
    for r in body["rows"]:
        if r["counted"]:
            by_line[r["line"]] = round(by_line.get(r["line"], 0) + r["amount"], 2)
    for line in (*INCOME_FIELDS, *EXPENSE_FIELDS):
        assert by_line.get(line, 0) == report[line], line
    assert body["net_profit"] == report["net_profit"]


def test_unmatch_takes_it_off(client, test_store_id, admin):
    key = _setup(client, test_store_id, admin, -144_663)
    _accept(client, admin, key)
    r = client.post(f"{ACH}/pull/unmatch", headers=admin, json={
        "schedule_id": key["schedule_id"], "scheduled_on": key["scheduled_on"]})
    assert r.status_code == 200, r.text
    assert _report(client, admin)["ach_differences"] == 0


def test_the_store_sets_its_small_difference(client, test_store_id, admin):
    key = _setup(client, test_store_id, admin, -144_663)     # $3.37 less
    assert client.get(MONEY, headers=admin).json()["settings"]["ach_small_difference"] == 5.0
    r = client.put(MONEY, headers=admin, json={"ach_small_difference": 2})
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["ach_small_difference"] == 2.0
    assert client.get(f"{ACH}/setup", headers=admin).json()["small_difference"] == 2.0
    r = _accept(client, admin, key)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_small"
    # $0 = always ask: nothing goes on the line in one click.
    client.put(MONEY, headers=admin, json={"ach_small_difference": 0})
    assert client.get(MONEY, headers=admin).json()["settings"]["ach_small_difference"] == 0.0
    assert _accept(client, admin, key).status_code == 422
    client.put(MONEY, headers=admin, json={"ach_small_difference": 10})
    assert _accept(client, admin, key).status_code == 200


def test_the_setting_refuses_bad_amounts(client, test_store_id, admin):
    for bad in (-1, 1001, "x"):
        r = client.put(MONEY, headers=admin, json={"ach_small_difference": bad})
        assert r.status_code == 422, bad


def test_only_money_services_update_sets_it(client, test_store_id, admin):
    view = {"money_services": {"read": True, "update": False}}
    c, jwt = make_employee_client(test_store_id, username_suffix="sd1", permissions=view)
    r = c.put(MONEY, headers=_h(jwt), json={"ach_small_difference": 50})
    assert r.status_code == 403
    edit = {"money_services": {"read": True, "update": True}}
    c2, jwt2 = make_employee_client(test_store_id, username_suffix="sd2", permissions=edit)
    r = c2.put(MONEY, headers=_h(jwt2), json={"ach_small_difference": 7.5})
    assert r.status_code == 200, r.text
    assert client.get(MONEY, headers=admin).json()["settings"]["ach_small_difference"] == 7.5


def test_one_click_needs_batches_update(client, test_store_id, admin):
    key = _setup(client, test_store_id, admin, -144_663)
    deny = {"batches": {"read": True, "create": False, "update": False, "delete": False}}
    c, jwt = make_employee_client(test_store_id, username_suffix="sd3", permissions=deny)
    assert _accept(c, _h(jwt), key).status_code == 403
    assert _report(client, admin)["ach_differences"] == 0


# ── No typed batch for a company with a calendar (Q8) ─────────────


def _typed(client, headers, company, ref):
    return client.post("/api/v2/batches", headers=headers, json={
        "ach_date": "2026-11-09", "company": company, "batch_ref": ref,
        "ach_amount": 100.0, "status": "Pending"})


def test_a_company_with_a_calendar_takes_no_typed_batch(client, test_store_id, admin):
    _switch(test_store_id)
    assert _typed(client, admin, "Intermex", "B-OLD").status_code == 201
    _schedule(client, admin)
    r = _typed(client, admin, "intermex", "B-NEW")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "has_calendar"
    # Another company still types its batches; the old one stays.
    assert _typed(client, admin, "Maxi", "B-MAXI").status_code == 201
    refs = {b["batch_ref"] for b in client.get("/api/v2/batches", headers=admin).json()["rows"]}
    assert {"B-OLD", "B-MAXI"} <= refs and "B-NEW" not in refs


def test_a_calendar_switched_off_lets_typing_back(client, test_store_id, admin):
    _switch(test_store_id)
    sched = _schedule(client, admin)["schedule"]
    body = {k: sched[k] for k in ("company", "stream", "pull_days", "bank_words",
                                   "parts", "tolerance", "starts_on")}
    r = client.put(f"{ACH}/schedules/{sched['id']}", headers=admin,
                   json={**body, "active": False})
    assert r.status_code == 200, r.text
    assert _typed(client, admin, "Intermex", "B-OFF").status_code == 201
