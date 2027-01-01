"""The Dashboard's charts and the person's own choice of cards (owner,
2027-01-01)."""
from datetime import date, timedelta

import pytest

from api.Core.Clock import local_today
from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client, seed_transfer

SUMMARY = "/api/v2/dashboard/summary?one=1"
CARDS = "/api/v2/dashboard/cards"
MONTHS = "/api/v2/dashboard/profit-months?statement="


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _stored(user_id):
    from api.Modules.Tenancy.Models import User
    with db_session():
        return db.session.get(User, user_id).dashboard_cards


# ── The person's own cards ───────────────────────────────────


def test_a_person_changes_their_own_dashboard_only(client, test_store_id, test_admin_id):
    h = _h(login_admin(client, test_store_id))
    assert client.get(SUMMARY, headers=h).json()["cards"] == {"show": [], "hide": []}
    saved = client.put(CARDS, headers=h, json={"show": ["bank"], "hide": ["profit"]})
    assert saved.status_code == 200
    assert saved.json() == {"show": ["bank"], "hide": ["profit"]}
    assert client.get(SUMMARY, headers=h).json()["cards"] == saved.json()
    assert _stored(test_admin_id) == "bank,-profit"
    # Somebody else at the store still has the standard one.
    who, token = make_employee_client(test_store_id)
    assert who.get(SUMMARY, headers=_h(token)).json()["cards"] == {"show": [], "hide": []}


def test_back_to_standard_stores_nothing(client, test_store_id, test_admin_id):
    h = _h(login_admin(client, test_store_id))
    client.put(CARDS, headers=h, json={"show": ["bank"], "hide": []})
    assert client.put(CARDS, headers=h, json={"show": [], "hide": []}).json() == {"show": [], "hide": []}
    assert _stored(test_admin_id) is None


def test_every_card_turned_off_still_fits_and_repeats_count_once(
    client, test_store_id, test_admin_id,
):
    from api.Modules.Dashboard.Services.cards import CARD_KEYS
    h = _h(login_admin(client, test_store_id))
    body = {"show": ["bank", "bank"], "hide": list(CARD_KEYS)}
    assert client.put(CARDS, headers=h, json=body).json() == {
        "show": [], "hide": list(CARD_KEYS),
    }
    assert len(_stored(test_admin_id)) <= 400


@pytest.mark.parametrize("body", [
    {"show": ["payroll"], "hide": []}, {"show": [], "hide": ["<b>"]},
    {"show": [], "hide": [], "cards": []}, {"show": ["bank"] * 41, "hide": []}, {},
])
def test_an_unknown_card_is_refused(client, test_store_id, test_admin_id, body):
    h = _h(login_admin(client, test_store_id))
    assert client.put(CARDS, headers=h, json=body).status_code == 422
    assert _stored(test_admin_id) is None


def test_a_card_no_longer_made_is_skipped():
    from api.Modules.Dashboard.Services.cards import read_cards
    assert read_cards("gone,bank,-gone,-profit,") == {"show": ["bank"], "hide": ["profit"]}


def test_choosing_a_card_opens_nothing(test_store_id):
    """The figures stay with the card's own box."""
    who, token = make_employee_client(test_store_id, permissions={
        "dashboard": {"read": True}, "transfers": {"read": True},
    })
    assert who.put(CARDS, headers=_h(token), json={
        "show": ["profit", "transfers"], "hide": [],
    }).status_code == 200
    body = who.get(SUMMARY, headers=_h(token)).json()
    assert body["pl_month"] is None and body["transfer_days"] is None


def test_without_a_dashboard_box_there_is_nothing_to_choose(test_store_id):
    who, token = make_employee_client(test_store_id, permissions={"monthly": {"read": True}})
    assert who.put(CARDS, headers=_h(token), json={"show": ["bank"], "hide": []}).status_code == 403
    assert who.get(MONTHS + "monthly", headers=_h(token)).status_code == 403


def test_signed_out_is_refused(client):
    assert client.put(CARDS, json={"show": ["bank"], "hide": []}).status_code == 401
    assert client.get(MONTHS + "monthly").status_code == 401


# ── Transfers by day and company ─────────────────────────────


def test_transfer_days_add_up_to_the_period_totals(client, test_store_id, test_admin_id):
    from api.Modules.Transfers.Models import Transfer
    today = local_today("")
    for back, amount in ((0, 100.0), (0, 50.25), (6, 20.0), (7, 10.0), (29, 5.0), (30, 999.0)):
        seed_transfer(test_store_id, test_admin_id,
                      send_date=today - timedelta(days=back), send_amount=amount)
    gone = seed_transfer(test_store_id, test_admin_id, send_date=today, send_amount=700.0)
    with db_session():
        row = db.session.get(Transfer, gone if isinstance(gone, int) else gone.id)
        row.status = "Canceled"
        db.session.commit()
    body = client.get(SUMMARY, headers=_h(login_admin(client, test_store_id))).json()
    days = body["transfer_days"]
    assert [d["date"] for d in days] == [
        (today - timedelta(days=b)).isoformat() for b in (29, 7, 6, 0)]
    assert days[-1]["count"] == 2 and days[-1]["total"] == 150.25
    assert body["transfers_rollup"] == {
        "today": 150.25, "d7": 170.25, "d15": 180.25, "d30": 185.25}


# ── The profit card's past months ────────────────────────────


def _month(store_id, first, sales):
    from api.Modules.Monthly.Models import MonthlyFinancial
    with db_session():
        db.session.add(MonthlyFinancial(
            store_id=store_id, year=first.year, month=first.month, taxable_sales=sales,
        ))
        db.session.commit()


def test_past_months_are_the_monthly_pls_own(client, test_store_id):
    last = local_today("").replace(day=1) - timedelta(days=1)
    _month(test_store_id, last, 1000.0)
    h = _h(login_admin(client, test_store_id))
    months = client.get(MONTHS + "monthly", headers=h).json()["months"]
    page = client.get(f"/api/v2/monthly/{last.year}/{last.month}", headers=h).json()
    assert len(months) == 5
    assert months[-1] == {"year": last.year, "month": last.month,
                          "net_profit": page["report"]["net_profit"]}
    # Nothing entered is not a profit of zero.
    assert [m["net_profit"] for m in months[:-1]] == [None] * 4


def test_past_months_cross_the_year(test_store_id):
    from api.Modules.Dashboard.Services.profit_months import profit_months
    with db_session():
        out = profit_months(db.session, test_store_id, "monthly", date(2027, 1, 31))
    assert [(m["year"], m["month"]) for m in out] == [
        (2026, 8), (2026, 9), (2026, 10), (2026, 11), (2026, 12)]


def test_past_months_need_the_statements_own_box_and_module(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    who, token = make_employee_client(test_store_id, permissions={
        "dashboard": {"read": True}, "retail_pl": {"read": True},
    })
    assert who.get(MONTHS + "monthly", headers=_h(token)).status_code == 403
    # No Retail at a money services store.
    assert who.get(MONTHS + "retail", headers=_h(token)).status_code == 404
    with db_session():
        db.session.get(Store, test_store_id).business_type = "cstore"
        db.session.commit()
    answer = who.get(MONTHS + "retail", headers=_h(token))
    assert answer.status_code == 200
    assert [m["net_profit"] for m in answer.json()["months"]] == [None] * 5
    assert who.get(MONTHS + "other", headers=_h(token)).status_code == 422


def test_bank_rows_to_reconcile_need_no_pl_box(test_store_id):
    boxes = {"dashboard": {"read": True}, "bank_sync": {"read": True, "update": True}}
    who, token = make_employee_client(test_store_id, permissions=boxes)
    assert who.get(SUMMARY, headers=_h(token)).json()["to_reconcile"] == 0
    who, token = make_employee_client(test_store_id, permissions={"dashboard": {"read": True}})
    assert who.get(SUMMARY, headers=_h(token)).json()["to_reconcile"] is None
