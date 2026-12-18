"""Looking at a day saves nothing; the month calendar counts the
lottery like the day page (2026-12-17).

  GET /api/v2/storebook/{day}  never writes (invariant 17). Before, it
      created the day's row, so stepping through future days put $0.00
      days on the month calendar.
  GET /api/v2/storebook/month  each row carries the Lottery day
      sheet's over / short, which the day page adds to its own.
"""
from api.Modules.StoreBook.Models import StoreDailyEntry
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import (
    DAY, _seed_reports, _setup_departments,
)

FUTURE = "2031-03-14"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _rows(store_id):
    with db_session():
        return db.session.query(StoreDailyEntry).filter_by(
            store_id=store_id,
        ).count()


def test_opening_a_day_saves_nothing(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    before = _rows(test_store_id)
    r = client.get(f"/api/v2/storebook/{FUTURE}", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["entry_date"] == FUTURE
    assert body["is_locked"] is False and body["updated_at"] is None
    assert body["totals"]["over_short_cents"] == 0
    assert all(v == 0 for v in body["values"].values())
    assert _rows(test_store_id) == before

    month = client.get(
        "/api/v2/storebook/month?year=2031&month=3", headers=h,
    ).json()
    assert [r["entry_date"] for r in month["rows"]] == []


def test_the_first_write_makes_the_day(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    client.get(f"/api/v2/storebook/{FUTURE}", headers=h)
    r = client.patch(
        f"/api/v2/storebook/{FUTURE}", headers=h,
        json={"values": {"taxable_sales": 12_345}},
    )
    assert r.status_code == 200, r.text
    month = client.get(
        "/api/v2/storebook/month?year=2031&month=3", headers=h,
    ).json()
    assert [(r["entry_date"], r["sales_cents"]) for r in month["rows"]] == [
        (FUTURE, 12_345),
    ]
    # Opened again: the stored day, not a blank one.
    again = client.get(f"/api/v2/storebook/{FUTURE}", headers=h).json()
    assert again["values"]["taxable_sales"] == 12_345


def test_locking_an_unopened_day_makes_it(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    r = client.post(
        f"/api/v2/storebook/{FUTURE}/lock", headers=h, json={"locked": True},
    )
    assert r.status_code == 200, r.text
    assert r.json()["is_locked"] is True
    assert client.get(
        f"/api/v2/storebook/{FUTURE}", headers=h,
    ).json()["is_locked"] is True


def test_the_month_row_carries_the_lottery_over_short(client, test_store_id):
    with db_session():
        _setup_departments(test_store_id)
        _seed_reports(test_store_id, families=("MCM",))
    h = _h(login_admin(client, test_store_id))
    day = DAY.isoformat()
    url = f"/api/v2/storebook/month?year={DAY.year}&month={DAY.month}"
    client.patch(
        f"/api/v2/storebook/{day}", headers=h,
        json={"values": {"closing_cash": 100}},
    )

    def row():
        return next(
            r for r in client.get(url, headers=h).json()["rows"]
            if r["entry_date"] == day
        )

    # No receipt typed: nothing to add.
    assert row()["lottery_over_short_cents"] is None
    receipt = {
        "online_sales": 8_100, "net_cashes": 500, "inst_cashes": 12_300,
        "settlements": 30_000, "adjustments": 0, "commissions": 1_000,
    }
    assert client.put(
        f"/api/v2/lottery/sheet/{day}", headers=h, json=receipt,
    ).status_code == 200
    # The same figure the day page adds to its own.
    assert row()["lottery_over_short_cents"] == 200
    assert client.get(
        f"/api/v2/storebook/{day}", headers=h,
    ).json()["lottery_over_short_cents"] == 200
