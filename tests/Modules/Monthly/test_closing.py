"""Closing a month (Monthly INVARIANTS "Closing a month"): the P&L keeps
the figures it was closed with, everywhere, until somebody holding the
box reopens it."""
from datetime import date

import pytest

from tests._app import db, db_session
from tests.conftest import make_employee_client
from tests.Modules.Monthly.test_tally import END, M, TODAY, World, Y
from tests.Modules.Monthly.test_transactions_ledger import _admin, _h

URL = f"/api/v2/monthly/{Y}/{M}"


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    from api.Modules.Monthly.Services import tally
    monkeypatch.setattr(tally, "FIRST_MONTH", (Y, M))
    monkeypatch.setattr("api.Modules.Monthly.Controllers.store_local_today", lambda *_: TODAY)


def _tallied(sid):
    """A month that tallies: $100.00 of sales, a $5.00 bank fee."""
    w = World(sid)
    w.cash += 10_000
    w.close(date(Y, M, 3), w.cash, taxable_sales=10_000)
    w.row(date(Y, M, 13), -500, "bank_charge_230")
    w.close(END, w.cash)
    w.balance(END, w.bank)
    return w


def _close(c, h, **body):
    return c.post(f"{URL}/close", json=body, headers=h)


def _get(c, h):
    r = c.get(URL, headers=h)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _audited(action):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        return [r.summary for r in db.session.query(OperatorAuditLog).filter_by(action=action)]


def test_a_closed_month_keeps_its_figures(client, test_store_id):
    w, h = _tallied(test_store_id), _admin(client, test_store_id)
    before = _get(client, h)
    assert (before["close"], before["can_close"]) == (None, True)
    r = _close(client, h)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["tallied"] is True and r.get_json()["changes"] == []
    assert _get(client, h)["report"] == before["report"]

    # A late bank fee, and an expense typed into a day of that month.
    w.row(date(Y, M, 20), -700, "bank_charge_230")
    w.entry(date(Y, M, 21), "cash_expense", 1_000)
    after = _get(client, h)
    assert after["report"]["net_profit"] == before["report"]["net_profit"] == 95.0
    assert after["report"]["bank_charges_total"] == 5.0
    # The cash counted that day did not go down, so it was over by it.
    assert after["close"]["changes"] == [
        {"line": "over_short", "name": "", "was": 0.0, "now": 10.0},
        {"line": "cash_expenses", "name": "", "was": 0.0, "now": 10.0},
        {"line": "bank_charges_total", "name": "", "was": 5.0, "now": 12.0},
    ]
    # The same figure on every page that shows the month.
    rng = client.get(f"/api/v2/monthly/range?from={Y}-{M:02d}-01&to={END}", headers=h).get_json()
    assert rng["report"]["net_profit"] == 95.0

    # Reopened, it reads live again.
    r = client.post(f"{URL}/reopen", headers=h)
    assert r.get_json() == {"reopened": True}
    again = _get(client, h)
    assert again["close"] is None and again["report"]["net_profit"] == 88.0
    assert client.post(f"{URL}/reopen", headers=h).get_json() == {"reopened": False}
    assert _audited("month_close") == ["closed"] and _audited("month_reopen") == ["reopened"]


def test_a_store_category_keeps_its_name_and_figure(client, test_store_id):
    from api.Modules.Monthly.Models import MonthlyPLCategory
    w, h = _tallied(test_store_id), _admin(client, test_store_id)
    with db_session():
        cats = [MonthlyPLCategory(store_id=test_store_id, name=n, section=s)
                for n, s in (("Ice sold", "income"), ("Pest control", "expense"))]
        db.session.add_all(cats)
        db.session.commit()
        ice, pest = (c.slug for c in cats)
    w.row(date(Y, M, 14), 2_000, ice)
    _set_balance(w)
    assert _close(client, h).status_code == 200
    with db_session():
        db.session.query(MonthlyPLCategory).filter_by(name="Ice sold").one().name = "Ice"
        db.session.commit()
    w.row(date(Y, M, 15), 500, ice)
    w.row(date(Y, M, 16), -300, pest)
    got = _get(client, h)
    assert [(c["name"], c["amount"]) for c in got["report"]["custom_lines"]] == [("Ice sold", 20.0)]
    assert got["report"]["net_profit"] == 115.0
    assert got["close"]["changes"] == [
        {"line": ice, "name": "Ice sold", "was": 20.0, "now": 25.0},
        {"line": pest, "name": "Pest control", "was": 0.0, "now": 3.0},
    ]
    # The tally names each with what it does to the money left.
    with db_session():
        from api.Modules.Monthly.Services.tally import tally_month
        t = tally_month(db.session, test_store_id, Y, M, today=TODAY)
    late = [(r.text, r.cents) for r in t.reasons if r.key == "after_closing"]
    assert sorted(late) == [("Ice sold", 500), ("Pest control", -300)]


def _set_balance(w):
    from api.Modules.BankSync.Models import BankDailyBalance
    with db_session():
        db.session.query(BankDailyBalance).filter_by(
            store_id=w.sid, balance_date=END).one().balance_cents = w.bank
        db.session.commit()


def test_after_closing_the_tally_names_the_change(client, test_store_id):
    w, h = _tallied(test_store_id), _admin(client, test_store_id)
    assert _close(client, h).status_code == 200
    w.row(date(Y, M, 20), -700, "bank_charge_230")
    _set_balance(w)
    b = client.get(f"{URL}/tally", headers=h).get_json()
    assert (b["net_profit"], b["gap"], b["unexplained"]) == (95.0, -7.0, 0.0)
    assert [(r["key"], r["amount"]) for r in b["reasons"]] == [("after_closing", -7.0)]


def test_nothing_changes_the_pl_of_a_closed_month(client, test_store_id):
    w, h = _tallied(test_store_id), _admin(client, test_store_id)
    entry = w.entry(date(Y, M, 5), "check_expense", 0)
    assert _close(client, h).status_code == 200
    for r in (
        client.put(URL, json={"figures": {"other_taxes": 9}}, headers=h),
        client.post(f"{URL}/transactions/accept", json={"entry_ids": []}, headers=h),
        client.put(f"/api/v2/monthly/entries/{entry}/category", json={"slug": ""}, headers=h),
    ):
        assert r.status_code == 409, r.get_json()
        assert r.get_json()["detail"]["code"] == "month_closed"
    # The month beside it is open.
    assert client.put(f"/api/v2/monthly/{Y}/{M + 1}", json={"figures": {"other_taxes": 9}},
                      headers=h).status_code == 200


def _code(r):
    assert r.status_code == 409, r.get_json()
    return r.get_json()["detail"]["code"]


def test_only_a_month_that_tallies(client, test_store_id):
    w, h = _tallied(test_store_id), _admin(client, test_store_id)
    w.row(date(Y, M, 12), -40_000, desc="WITHDRAWAL")
    _set_balance(w)
    assert _code(_close(client, h)) == "does_not_tally"
    # Saying "without a tally" is for a month that cannot have one.
    assert _code(_close(client, h, without_tally=True)) == "does_not_tally"
    assert _get(client, h)["close"] is None


def test_a_store_with_no_bank_says_so_first(client, test_store_id):
    from tests.Modules.Monthly.test_transactions_ledger import _msb_day
    h = _admin(client, test_store_id)
    _msb_day(test_store_id, date(Y, M, 2), taxable_sales=900.0)
    assert _code(_close(client, h)) == "no_tally"
    r = _close(client, h, without_tally=True)
    assert r.status_code == 200 and r.get_json()["tallied"] is False
    assert _audited("month_close") == ["closed without a tally"]
    assert _code(_close(client, h, without_tally=True)) == "already_closed"


def test_not_a_running_an_old_or_an_empty_month(client, test_store_id, monkeypatch):
    h = _admin(client, test_store_id)
    assert _code(_close(client, h)) == "empty"
    assert _code(client.post(f"/api/v2/monthly/{Y}/{M - 1}/close", json={}, headers=h)) == "not_yet"
    monkeypatch.setattr("api.Modules.Monthly.Controllers.store_local_today", lambda *_: END)
    assert _code(_close(client, h)) == "not_yet"


@pytest.mark.parametrize("held,status", [(True, 200), (False, 403)])
def test_it_has_its_own_box(client, test_store_id, held, status):
    _tallied(test_store_id)
    c, jwt = make_employee_client(test_store_id, permissions={
        "monthly": {"read": True, "update": True}, "month_close": {"update": held}})
    assert _close(c, _h(jwt)).status_code == status
    assert c.post(f"{URL}/reopen", headers=_h(jwt)).status_code == status


def test_a_stranger_is_refused(client):
    assert client.post(f"{URL}/close", json={}).status_code == 401
    assert client.post(f"{URL}/reopen").status_code == 401


def test_the_admin_holds_it_and_an_employee_does_not():
    from api.Core.Permissions import RBAC_DEFAULTS
    assert "month_close.update" in RBAC_DEFAULTS["admin"]
    assert "month_close.update" not in RBAC_DEFAULTS["employee"]


def test_one_store_never_closes_another(client, test_store_id):
    from api.Modules.Monthly.Services.closing import find_close
    _tallied(test_store_id)
    assert _close(client, _admin(client, test_store_id)).status_code == 200
    with db_session():
        assert find_close(db.session, test_store_id, Y, M) is not None
        assert find_close(db.session, test_store_id + 1, Y, M) is None
