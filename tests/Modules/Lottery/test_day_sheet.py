"""The lottery day sheet (owner, 2026-12-15).

The store types the lottery terminal's receipt; the sheet compares it
with the register's lottery departments and the difference (the lottery
over / short) joins the Daily book's.

The register's day (tests/Modules/StoreBook/test_register_day.py):
lotto sales 80.00 (dept 36), scratch-off sales 300.00 (dept 3), lotto
prizes 5.00 (dept 37), scratch-off prizes 120.00 (dept 6).
"""
from __future__ import annotations

from api.Modules.Lottery.Models import LotteryDaySheet
from api.Modules.Lottery.Services.day_sheet import (
    day_sheet, lottery_over_short, save_sheet,
)
from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client
from tests.Modules.StoreBook.test_register_day import (
    DAY, _seed_reports, _setup_departments, _store,
)

URL = f"/api/v2/lottery/sheet/{DAY.isoformat()}"
RECEIPT = {
    "online_sales": 8_100, "net_cashes": 500, "inst_cashes": 12_300,
    "settlements": 30_000, "adjustments": 0, "commissions": 1_000,
}


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _ready(slug, *, skip=()):
    sid = _store(slug)
    _setup_departments(sid, skip=skip)
    _seed_reports(sid, families=("MCM",))
    return sid


def test_the_receipt_against_the_register():
    with db_session():
        sid = _ready("ls-rows")
        save_sheet(db.session, sid, DAY, RECEIPT, user_id=None)
        db.session.commit()
        sheet = day_sheet(db.session, sid, DAY)
    rows = {r.key: (r.receipt_cents, r.register_cents, r.over_short_cents)
            for r in sheet.rows}
    assert rows == {
        # Money in: register − receipt (a ticket sold, never rung).
        "online_sales": (8_100, 8_000, -100),
        "settlements": (30_000, 30_000, 0),
        # Prizes out: receipt − register (a prize paid, never rung).
        "net_cashes": (500, 500, 0),
        "inst_cashes": (12_300, 12_000, 300),
    }
    assert sheet.over_short_cents == 200
    # What the receipt says the store owes the lottery.
    assert sheet.balance_cents == 8_100 - 500 - 12_300 + 30_000 - 1_000


def test_one_payout_department_compares_both_prizes_together():
    """A store that rings lotto and scratch-off prizes under one
    department (owner 8f / 8h: its choice)."""
    with db_session():
        sid = _ready("ls-one-payout", skip=("37",))
        save_sheet(db.session, sid, DAY, RECEIPT, user_id=None)
        db.session.commit()
        sheet = day_sheet(db.session, sid, DAY)
    payouts = [r for r in sheet.rows if r.key == "payouts"]
    assert [(r.receipt_cents, r.register_cents, r.over_short_cents) for r in payouts] == [
        (500 + 12_300, 12_000, 800),
    ]
    assert not any(r.key in ("net_cashes", "inst_cashes") for r in sheet.rows)


def test_the_registers_settlements_may_be_typed():
    """Owner 8i: not known where the register's figure for settlements
    comes from; for now it may be typed by hand."""
    with db_session():
        sid = _ready("ls-typed")
        save_sheet(db.session, sid, DAY, {**RECEIPT, "settlements_register": 27_500},
                   user_id=None)
        db.session.commit()
        row = next(r for r in day_sheet(db.session, sid, DAY).rows
                   if r.key == "settlements")
    assert (row.register_cents, row.over_short_cents, row.typed) == (27_500, -2_500, True)


def test_no_receipt_no_over_short():
    with db_session():
        sid = _ready("ls-empty")
        sheet = day_sheet(db.session, sid, DAY)
        assert not sheet.saved and sheet.over_short_cents == 0
        assert lottery_over_short(db.session, sid, DAY) is None
        # The register's figures still show, to type against.
        assert sheet.register["lotto_sell"] == 8_000


def test_the_routes_save_audit_and_refuse(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        _setup_departments(test_store_id)
        _seed_reports(test_store_id, families=("MCM",))
    h = _h(login_admin(client, test_store_id))
    first = client.get(URL, headers=h)
    assert first.status_code == 200, first.text
    assert first.json()["saved"] is False

    r = client.put(URL, headers=h, json=RECEIPT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["saved"] and body["over_short_cents"] == 200
    assert body["values"]["inst_cashes"] == 12_300
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            action="save_lottery_sheet").count() == 1
        assert db.session.query(LotteryDaySheet).filter_by(
            store_id=test_store_id).count() == 1

    # Saved again unchanged: no second audit row, still one sheet.
    assert client.put(URL, headers=h, json=RECEIPT).status_code == 200
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            action="save_lottery_sheet").count() == 1

    assert client.put(URL, headers=h, json={**RECEIPT, "net_cashes": -1}).status_code == 422
    assert client.put(URL, headers=h, json={**RECEIPT, "tips": 1}).status_code == 422
    assert client.get("/api/v2/lottery/sheet/2026-13-01", headers=h).status_code == 422


def test_saving_needs_lottery_create(client, test_store_id):
    _c, jwt_ = make_employee_client(test_store_id, permissions={
        "lottery": {"read": True},
    })
    assert client.get(URL, headers=_h(jwt_)).status_code == 200
    assert client.put(URL, headers=_h(jwt_), json=RECEIPT).status_code == 403


def test_the_daily_book_adds_the_lottery_over_short(client, test_store_id):
    """8j: the lottery over / short joins the Daily book's."""
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        _setup_departments(test_store_id)
        _seed_reports(test_store_id, families=("MCM",))
    h = _h(login_admin(client, test_store_id))
    day_url = f"/api/v2/storebook/{DAY.isoformat()}"
    assert client.get(day_url, headers=h).json()["lottery_over_short_cents"] is None
    assert client.put(URL, headers=h, json=RECEIPT).status_code == 200
    assert client.get(day_url, headers=h).json()["lottery_over_short_cents"] == 200

    # A store without the Lottery module gets none.
    from api.Core.Permissions.admin_modules import forget_store_modules
    with db_session():
        row = db.session.query(StoreFeatureOverride).filter_by(
            store_id=test_store_id, flag_key="module_lottery").first()
        if row is None:
            db.session.add(StoreFeatureOverride(
                store_id=test_store_id, flag_key="module_lottery", enabled=False))
        else:
            row.enabled = False
        db.session.commit()
    forget_store_modules(test_store_id)
    assert client.get(day_url, headers=h).json()["lottery_over_short_cents"] is None
