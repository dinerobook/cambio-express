"""Marking a returned check as a loss on a chosen day, and the Monthly
P&L's Returned checks line opened (owner, 2026-12-23): came back, paid
back, fee, written off, still owed. Monthly INVARIANTS "Returned check
gain/loss"."""
from datetime import date

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.Monthly.test_transactions_ledger import _h

URL = "/api/v2/return-checks"


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    import api.Modules.ReturnChecks.Services as svc
    monkeypatch.setattr(svc, "store_local_today", lambda *_a, **_k: date(2026, 12, 5))


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


def _check(sid, amount=100.0, on=date(2026, 11, 10), fee=0.0):
    from api.Modules.ReturnChecks.Models import ReturnCheck
    with db_session():
        c = ReturnCheck(store_id=sid, bounced_on=on, customer_name="Ana", company_name="X",
                        amount=amount, return_check_fee=fee, status="pending")
        db.session.add(c)
        db.session.commit()
        return c.id


def _month(client, h, m):
    return client.get(f"/api/v2/monthly/2026/{m}", headers=h).get_json()["report"]


@pytest.mark.parametrize("verb,status", [("mark-loss", "loss"), ("mark-fraud", "fraud")])
def test_the_loss_lands_in_the_month_picked(client, test_store_id, admin, verb, status):
    cid = _check(test_store_id)
    r = client.post(f"{URL}/{cid}/{verb}", json={"on": "2026-11-30"}, headers=admin)
    rc = r.get_json()["return_check"]
    assert (rc["status"], rc["status_changed_on"]) == (status, "2026-11-30")
    assert _month(client, admin, 11)["return_check_gl"] == 100.0


def test_no_date_is_today(client, test_store_id, admin):
    for body in ({}, None):
        cid = _check(test_store_id)
        kw = {} if body is None else {"json": body}
        r = client.post(f"{URL}/{cid}/mark-loss", headers=admin, **kw)
        assert r.get_json()["return_check"]["status_changed_on"] == "2026-12-05"


@pytest.mark.parametrize("on", ["2026-12-06", "2026-11-09", "not-a-day"])
def test_a_day_it_cannot_be(client, test_store_id, admin, on):
    cid = _check(test_store_id)
    r = client.post(f"{URL}/{cid}/mark-loss", json={"on": on}, headers=admin)
    assert r.status_code == 422
    assert client.get(f"{URL}/{cid}", headers=admin).get_json()["return_check"]["status"] == "pending"


def test_the_line_opened(client, test_store_id, admin):
    lost, paid, half = (_check(test_store_id), _check(test_store_id, fee=25.0),
                        _check(test_store_id, 80.0))
    client.post(f"{URL}/{lost}/mark-loss", json={"on": "2026-11-20"}, headers=admin)
    for cid, amount in ((paid, 125.0), (half, 30.0)):
        assert client.post(f"{URL}/{cid}/payments", headers=admin, json={
            "amount": amount, "paid_on": "2026-11-15"}).status_code == 201
    report = _month(client, admin, 11)
    assert report["returned_checks"] == {
        "returned": 280.0, "returned_count": 3, "paid_back": 130.0, "fees": 25.0,
        "written_off": 100.0, "owed": 50.0, "owed_count": 1,
    }
    rc = report["returned_checks"]
    assert report["return_check_gl"] == rc["written_off"] - rc["fees"] == 75.0
    ranged = client.get(
        "/api/v2/monthly/range?from=2026-11-01&to=2026-11-30", headers=admin,
    ).get_json()["report"]
    assert ranged["returned_checks"] == rc


def test_a_check_that_moves_nothing_still_shows(client, test_store_id, admin):
    """The owner: "even if I change anything on return checks it does
    not do anything"."""
    _check(test_store_id)
    report = client.get("/api/v2/monthly/range?from=2026-11-01&to=2026-11-30",
                        headers=admin).get_json()["report"]
    assert report["return_check_gl"] == 0
    assert report["returned_checks"]["owed"] == 100.0
    quiet = client.get("/api/v2/monthly/range?from=2026-10-01&to=2026-10-31",
                       headers=admin).get_json()["report"]
    assert quiet["returned_checks"] is None
