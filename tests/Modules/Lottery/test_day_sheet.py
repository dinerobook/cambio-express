"""The lottery day sheet (owner, 2026-12-15).

The store types the lottery terminal's receipt; the sheet compares it
with the register's lottery departments and the difference (the lottery
over / short) joins the Daily book's.

The register's day (tests/Modules/StoreBook/test_register_day.py):
lotto sales 80.00 (dept 36), scratch-off sales 300.00 (dept 3), lotto
prizes 5.00 (dept 37), scratch-off prizes 120.00 (dept 6).
"""
from __future__ import annotations

from datetime import datetime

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
        assert not sheet.saved and sheet.over_short_cents is None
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


# ── What the 2026-12-23 audit found ─────────────────────────────


def _saved(sid, **changed):
    save_sheet(db.session, sid, DAY, {**RECEIPT, **changed}, user_id=None)
    db.session.commit()


def test_no_register_report_is_no_short():
    """A receipt alone was compared with a register of nothing: a day
    without a report showed the whole receipt as money missing."""
    with db_session():
        no_report = _store("ls-no-report")
        _setup_departments(no_report)
        no_lottery = _ready("ls-no-lottery", skip=("36", "3", "37", "6"))
        for sid in (no_report, no_lottery):
            _saved(sid)
            sheet = day_sheet(db.session, sid, DAY)
            assert {r.register_cents for r in sheet.rows} == {None}
            assert sheet.over_short_cents is None
            assert lottery_over_short(db.session, sid, DAY) is None
            # A register figure typed by hand is compared, alone.
            _saved(sid, settlements_register=29_000)
            assert lottery_over_short(db.session, sid, DAY) == -1_000


def test_a_deleted_department_leaves_past_days():
    from api.Modules.DayClose.Models import Department
    from api.Modules.DayClose.Services import delete_department, update_department
    from api.Modules.StoreBook.Services import get_or_create_entry, set_lock
    with db_session():
        sid = _ready("ls-deleted")
        _saved(sid)
        ids = {
            str(d.department_type): int(d.id)
            for d in db.session.query(Department).filter_by(store_id=sid)
        }
        delete_department(db.session, sid, ids["lottery_sell"])
        db.session.commit()
        assert lottery_over_short(db.session, sid, DAY) == 200
        # A locked day keeps a department's old type too; an open one
        # follows the correction.
        entry = get_or_create_entry(db.session, sid, DAY)
        set_lock(db.session, entry, locked=True, user_id=None)
        update_department(db.session, sid, ids["lotto_sell"], department_type="merchandise")
        db.session.commit()
        assert lottery_over_short(db.session, sid, DAY) == 200
        set_lock(db.session, entry, locked=False, user_id=None)
        db.session.commit()
        # Nothing left to hold the online sales against.
        assert lottery_over_short(db.session, sid, DAY) == 300


def test_a_locked_day_refuses_the_receipt(client, test_store_id):
    with db_session():
        _setup_departments(test_store_id)
        _seed_reports(test_store_id, families=("MCM",))
    h = _h(login_admin(client, test_store_id))
    assert client.put(URL, headers=h, json=RECEIPT).json()["is_locked"] is False
    lock = f"/api/v2/storebook/{DAY.isoformat()}/lock"
    assert client.post(lock, headers=h, json={"locked": True}).status_code == 200
    r = client.put(URL, headers=h, json={"commissions": 1})
    assert r.status_code == 409 and "locked" in r.json()["detail"]
    assert client.delete(URL, headers=h).status_code == 409
    assert client.get(URL, headers=h).json()["is_locked"] is True


def test_only_the_figures_sent_are_saved(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    client.put(URL, headers=h, json={**RECEIPT, "settlements_register": 100})
    body = client.put(URL, headers=h, json={"net_cashes": 700}).json()
    assert body["values"] == {
        **{k: v for k, v in RECEIPT.items()}, "net_cashes": 700,
    }
    assert body["settlements_register"] == 100
    assert client.put(
        URL, headers=h, json={"settlements_register": None},
    ).json()["settlements_register"] is None


def test_a_receipt_on_the_wrong_day_is_taken_off(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    h = _h(login_admin(client, test_store_id))
    client.put(URL, headers=h, json=RECEIPT)
    r = client.delete(URL, headers=h)
    assert r.status_code == 200
    assert r.json()["saved"] is False and set(r.json()["values"].values()) == {0}
    assert client.delete(URL, headers=h).status_code == 200     # nothing left
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            action="clear_lottery_sheet").count() == 1
    _c, reader = make_employee_client(test_store_id, permissions={
        "lottery": {"read": True},
    })
    assert client.delete(URL, headers=_h(reader)).status_code == 403


def test_a_day_closed_with_no_lottery_department_stays_that_way(client, test_store_id):
    """The numbers are written down with the receipt, "none" too: a
    department added after the day was locked is not read into it."""
    from api.Modules.StoreBook.Services import get_or_create_entry
    with db_session():
        sid = _store("ls-none-kept")
        _seed_reports(sid, families=("MCM",))
        save_sheet(db.session, sid, DAY, RECEIPT, user_id=None)
        entry = get_or_create_entry(db.session, sid, DAY)
        entry.locked_at = datetime(2026, 9, 15)
        db.session.commit()
        before = day_sheet(db.session, sid, DAY).over_short_cents
        assert db.session.query(LotteryDaySheet).filter_by(
            store_id=sid,
        ).one().register_codes == "{}"
        _setup_departments(sid)
        after = day_sheet(db.session, sid, DAY)
    assert after.over_short_cents == before
    assert not any(r.register_cents for r in after.rows)


def test_saving_nothing_starts_no_receipt():
    with db_session():
        sid = _ready("ls-nothing")
        assert save_sheet(
            db.session, sid, DAY, dict.fromkeys(RECEIPT), user_id=None,
        ) == []
        db.session.commit()
        assert db.session.query(LotteryDaySheet).filter_by(store_id=sid).count() == 0


def test_a_type_with_no_department_has_nothing_to_compare():
    """Scratch-off typed under another type: its $300.00 settlements
    read as $300.00 short (2026-12-24)."""
    with db_session():
        sid = _ready("ls-one-type", skip=("3", "37", "6"))
        save_sheet(db.session, sid, DAY, RECEIPT, user_id=None)
        db.session.commit()
        sheet = day_sheet(db.session, sid, DAY)
    rows = {r.key: (r.own_cents, r.over_short_cents) for r in sheet.rows}
    assert rows == {
        "online_sales": (8_000, -100), "settlements": (None, None),
        "payouts": (None, None),
    }
    assert sheet.over_short_cents == -100
