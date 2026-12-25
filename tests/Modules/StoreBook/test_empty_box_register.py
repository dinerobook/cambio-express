"""An empty Daily book box takes the register's figure; a number typed by
hand stays, also when it differs (owner, 2026-12-24). It holds on the
sheet, on the Dashboard and on the Retail P&L, opened or not."""
from datetime import date, timedelta

import pytest

from api.Core.Clock import store_local_today
from api.Modules.PosImport.Models import PosJournalFile, PosMerchandiseMap
from api.Modules.PosImport.Services.agent import StageResult, fill_daily_book
from api.Modules.PosImport.Services.movement import MOVEMENT_KIND
from api.Modules.StoreBook.Models import (
    StoreBookAccount, StoreDailyEntry, StoreRegisterBookStart,
)
from api.Modules.StoreBook.Services import (
    find_entry, get_cents, get_or_create_entry, set_lock, typed_zeros,
    update_entry,
)
from api.Modules.Billing.Models import StoreFeatureOverride
from api.Modules.StoreBook.Services.register_day import (
    REGISTER_DAY_FLAG, is_pending, pull_register_day, register_day,
    take_register_days,
)
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import (
    DAY, DAY_ISO, _flag_on, _h, _line, _seed_reports, _setup_departments,
)


@pytest.fixture
def sid(test_store_id):
    with db_session():
        _flag_on(test_store_id)
        _setup_departments(test_store_id)
        _seed_reports(test_store_id)
    return test_store_id


def _pulled(store_id, day=DAY):
    entry = get_or_create_entry(db.session, store_id, day)
    pull_register_day(db.session, entry)
    return entry


def _patch(client, token, **body):
    r = client.patch(f"/api/v2/storebook/{DAY_ISO}", json=body, headers=_h(token))
    assert r.status_code == 200, r.text
    return r.get_json()


# ── The box ─────────────────────────────────────────────────


def test_an_emptied_box_takes_the_register_a_typed_number_stays(sid):
    with db_session():
        entry = _pulled(sid)
        lottery = _line(sid, "lottery_sell")
        update_entry(db.session, entry, {"cards": 56_000, lottery: 1})
        assert (entry.cards_cents, get_cents(entry, lottery)) == (56_000, 1)
        update_entry(db.session, entry, {"cards": None, lottery: None})
        assert (entry.cards_cents, get_cents(entry, lottery)) == (55_000, 30_000)
        # No register figure on this one: empty is empty.
        update_entry(db.session, entry, {"closing_cash": None})
        assert entry.closing_cash_cents == 0


def test_a_typed_zero_is_a_typed_number(client, sid):
    tok = login_admin(client, sid)
    client.post(f"/api/v2/storebook/{DAY_ISO}/register", headers=_h(tok))
    body = _patch(client, tok, values={"cards": 0})
    assert body["values"]["cards"] == 0 and body["typed_zeros"] == ["cards"]
    assert body["originals"]["cards"] == 55_000
    # Refresh, and the page opening the day again, leave it.
    assert body["register_day"]["pending"] is False
    body = client.post(
        f"/api/v2/storebook/{DAY_ISO}/register", headers=_h(tok)).get_json()
    assert body["values"]["cards"] == 0
    # "Use" and emptying the box both take the register's.
    body = client.post(f"/api/v2/storebook/{DAY_ISO}/restore",
                       json={"field_key": "cards"}, headers=_h(tok)).get_json()
    assert body["values"]["cards"] == 55_000 and body["typed_zeros"] == []
    _patch(client, tok, values={"cards": 0})
    body = _patch(client, tok, values={"cards": None})
    assert body["values"]["cards"] == 55_000 and body["typed_zeros"] == []


def test_a_zero_typed_before_the_register_came_stays(sid):
    with db_session():
        entry = get_or_create_entry(db.session, sid, DAY)
        update_entry(db.session, entry, {"cards": 0})
        pull_register_day(db.session, entry)
        assert entry.cards_cents == 0 and entry.sales_tax_cents == 4_100
        assert not is_pending(entry, register_day(db.session, sid, DAY))


def test_a_box_emptied_before_this_rule_fills_when_the_day_opens(sid):
    with db_session():
        entry = _pulled(sid)
        entry.cards_cents = 0
        db.session.flush()
        assert is_pending(entry, register_day(db.session, sid, DAY))
        pull_register_day(db.session, entry)
        assert entry.cards_cents == 55_000
        assert not is_pending(entry, register_day(db.session, sid, DAY))


def test_emptied_gallons_follow_the_money_beside_them(sid):
    with db_session():
        entry = _pulled(sid)
        update_entry(db.session, entry, {"fuel_gallons": 7})
        update_entry(db.session, entry, {"fuel_gallons": None})
        assert entry.fuel_gallons == 200.0
        # The money is the person's: the register's gallons are not its.
        update_entry(db.session, entry, {"fuel_amount": 61_000, "fuel_gallons": None})
        assert entry.fuel_gallons == 0
        # Both emptied: both the register's.
        update_entry(db.session, entry, {"fuel_amount": None, "fuel_gallons": None})
        assert (entry.fuel_amount_cents, entry.fuel_gallons) == (60_000, 200.0)
        update_entry(db.session, entry, {"fuel_gallons": 0})
        pull_register_day(db.session, entry)
        assert entry.fuel_gallons == 0 and typed_zeros(entry) == {"fuel_gallons"}


# ── Nobody opens the day ────────────────────────────────────


def _arrived(store_id, filename="report.xml", kind=MOVEMENT_KIND, duplicate=False):
    fill_daily_book(db.session, store_id, StageResult(
        file=PosJournalFile(filename=filename, event_kind=kind), duplicate=duplicate,
    ))
    db.session.commit()
    return find_entry(db.session, store_id, DAY)


def test_the_day_close_fills_the_empty_boxes_as_it_arrives(client, sid):
    tok = login_admin(client, sid)
    _patch(client, tok, values={"cards": 12_345})
    with db_session():
        entry = _arrived(sid)
        assert entry.cards_cents == 12_345
        assert entry.taxable_sales_cents == 49_700
        assert get_cents(entry, _line(sid, "lottery_sell")) == 30_000
        # Said once in the log; the same reports again change nothing.
        from api.Modules.Audit.Models import OperatorAuditLog
        said = db.session.query(OperatorAuditLog).filter_by(
            store_id=sid, target_id=DAY_ISO, user_name="Register")
        assert said.count() == 1
        _arrived(sid)
        assert said.count() == 1


def test_what_does_not_fill_a_day(sid):
    with db_session():
        assert _arrived(sid, duplicate=True) is None
        assert _arrived(sid, filename="other.xml") is None
        assert _arrived(sid, kind="sale") is None
        entry = get_or_create_entry(db.session, sid, DAY)
        set_lock(db.session, entry, locked=True, user_id=None)
        assert _arrived(sid).taxable_sales_cents == 0          # locked
        set_lock(db.session, entry, locked=False, user_id=None)
        db.session.add(StoreRegisterBookStart(
            store_id=sid, from_date=DAY + timedelta(days=1)))
        db.session.flush()
        assert _arrived(sid).taxable_sales_cents == 0          # before the switch


def test_a_store_without_the_feed_is_left_alone(test_store_id):
    with db_session():
        _setup_departments(test_store_id)
        _seed_reports(test_store_id)
        assert _arrived(test_store_id) is None
        assert take_register_days(db.session, test_store_id) == []


def test_half_the_reports_fill_nothing_the_last_one_fills_all(test_store_id):
    with db_session():
        _flag_on(test_store_id)
        _setup_departments(test_store_id)
        _seed_reports(test_store_id, families=("TLM", "MCM", "FGM"))
        assert _arrived(test_store_id) is None
        _seed_reports(test_store_id, families=("MSM",))
        assert _arrived(test_store_id).taxable_sales_cents == 49_700


def test_the_upload_route_fills_the_day(client, sid, monkeypatch):
    import base64

    from api.Modules.PosImport.Services import issue_agent_key
    from tests.Modules.PosImport.movement_fixtures import mcm
    seen = []
    monkeypatch.setattr(
        "api.Modules.PosImport.Controllers.fill_daily_book",
        lambda _db, store_id, result: seen.append((store_id, result.file.filename)),
    )
    with db_session():
        _cred, key = issue_agent_key(db.session, sid, label="t")
        db.session.commit()
    r = client.post("/api/v2/posimport/agent/upload", headers={"X-Agent-Key": key}, json={
        "filename": "MCM1.xml",
        "content_base64": base64.b64encode(mcm().encode("ISO-8859-1")).decode(),
    })
    assert r.status_code == 200, r.text
    assert seen == [(sid, "MCM1.xml")]


def test_putting_a_number_on_a_department_fills_the_days_that_waited(
    client, test_store_id,
):
    sid = test_store_id
    with db_session():
        _flag_on(sid)
        _setup_departments(sid, skip=("2",))
        _seed_reports(sid)
        assert _arrived(sid) is None
    tok = login_admin(client, sid)
    r = client.post("/api/v2/dayclose/departments", headers=_h(tok), json={
        "name": "Snacks", "type_group": "merchandise", "is_taxable": False,
        "pos_codes": ["2"],
    })
    assert r.status_code == 201, r.text
    with db_session():
        assert find_entry(db.session, sid, DAY).taxable_sales_cents == 49_700


def test_the_first_in_fills_the_days_already_taken_a_later_change_waits(
    client, test_store_id,
):
    """A department nobody placed is on no line. The first In puts its
    money on the days too; moving it later is seen when a day opens."""
    sid = test_store_id
    with db_session():
        _flag_on(sid)
        _setup_departments(sid)
        _seed_reports(sid)
        dept = db.session.query(PosMerchandiseMap).filter_by(
            store_id=sid, merchandise_code="41").one().department_id
        db.session.add(StoreBookAccount(
            store_id=sid, department_id=dept, line="waiting", effect=1))
        db.session.commit()
        entry = _arrived(sid)
        fee = _line(sid, "money_transfer_fee")
        assert get_cents(entry, fee) == 0 and entry.cards_cents == 55_000
    tok = login_admin(client, sid)

    def put(line):
        r = client.put("/api/v2/storebook/accounts", headers=_h(tok), json={
            "departments": [{"department_id": dept, "line": line, "effect": 1}],
            "payment_types": [],
        })
        assert r.status_code == 200, r.text

    put(fee)
    with db_session():
        assert get_cents(find_entry(db.session, sid, DAY), fee) == 900
        # The log names the person whose answer filled the day.
        from api.Modules.Audit.Models import OperatorAuditLog
        last = db.session.query(OperatorAuditLog).filter_by(
            store_id=sid, target_type="store_daily_entry", target_id=DAY_ISO,
        ).order_by(OperatorAuditLog.id.desc()).first()
        assert last.user_id is not None and last.user_name != "Register"
    put("none")
    with db_session():
        assert get_cents(find_entry(db.session, sid, DAY), fee) == 900


@pytest.mark.parametrize("made_days_ago", [0, 2, 40])
def test_a_new_lottery_department_fills_its_past_days_with_their_commission(
    client, test_store_id, made_days_ago,
):
    """Made on Departments, then In on the Chart of accounts: the days the register sent before get the sale on
    the Daily book and the percent on the Retail P&L."""
    from api.Modules.DayClose.Models import Department
    from api.Modules.RetailPL.Services import retail_pl
    from api.Modules.StoreBook.Models import StoreBookLine
    sid = test_store_id
    with db_session():
        _flag_on(sid)
        _setup_departments(sid, skip=("3",))
        day = store_local_today(db.session, sid) - timedelta(days=3)
        _seed_reports(sid, day=day)
    tok = login_admin(client, sid)
    r = client.post("/api/v2/dayclose/departments", headers=_h(tok), json={
        "name": "Lottery Sales", "type_group": "lottery",
        "commission_rate": 0.05, "pos_codes": ["3"],
    })
    assert r.status_code == 201, r.text
    dept_id = r.get_json()["department"]["id"]
    with db_session():
        dept = db.session.get(Department, dept_id)
        dept.created_at -= timedelta(days=made_days_ago)
        # The number was the last thing the day waited for.
        assert find_entry(db.session, sid, day).cards_cents == 55_000
        db.session.commit()
    r = client.put("/api/v2/storebook/accounts", headers=_h(tok), json={
        "departments": [{"department_id": dept_id, "line": "in", "effect": 1}],
        "payment_types": [],
    })
    assert r.status_code == 200, r.text
    with db_session():
        line = db.session.query(StoreBookLine).filter_by(
            store_id=sid).order_by(StoreBookLine.id.desc()).first()
        entry = find_entry(db.session, sid, day)
        assert get_cents(entry, f"line:{line.id}") == 30_000
        pl = retail_pl(db.session, sid, day, day)
        assert [(x.key, x.amount_cents) for x in pl.other_income] == [
            ("lottery_estimate", 1_500)]


# ── Where the day is read ───────────────────────────────────


def test_one_typed_box_hides_no_sales_on_the_dashboard_and_the_pl(
    client, test_store_id,
):
    sid = test_store_id
    with db_session():
        _flag_on(sid)
        _setup_departments(sid)
        day: date = store_local_today(db.session, sid)
        _seed_reports(sid, day=day)
        entry = get_or_create_entry(db.session, sid, day)
        update_entry(db.session, entry, {"taxable_sales": 50_000})
        db.session.commit()
        fill_daily_book(db.session, sid, StageResult(
            file=PosJournalFile(filename="report.xml", event_kind=MOVEMENT_KIND),
            duplicate=False))
        db.session.commit()
        assert db.session.query(StoreDailyEntry).filter_by(store_id=sid).count() == 1
        from api.Modules.RetailPL.Services import retail_pl
        from api.Modules.RetailPL.Services.day_sales import book_sales_by_day
        sales = book_sales_by_day(db.session, sid, day, day)[day]
        lines = {
            line.key: line.amount_cents
            for line in retail_pl(db.session, sid, day, day).sales
        }
    # Taxable is the hand's 500.00, the rest is the register's.
    assert lines["taxable_sales"] == 50_000
    assert lines["non_taxable_sales"] == 4_000
    assert sales >= 50_000 + 4_000 + 60_000


@pytest.mark.parametrize("why", ["feed off", "before the start"])
def test_a_day_the_register_takes_no_part_in_can_be_emptied(sid, why):
    """The register's old figure is not shown there, so it must not come
    back into the box (2026-12-24)."""
    with db_session():
        entry = _pulled(sid)
        assert entry.fuel_gallons > 0
        if why == "feed off":
            db.session.query(StoreFeatureOverride).filter_by(
                store_id=sid, flag_key=REGISTER_DAY_FLAG,
            ).delete()
            db.session.commit()
        else:
            db.session.query(StoreRegisterBookStart).filter_by(store_id=sid).delete()
            db.session.add(StoreRegisterBookStart(
                store_id=sid, from_date=DAY + timedelta(days=1),
            ))
            db.session.commit()
        update_entry(db.session, entry, {"cards": None, "fuel_gallons": None})
        assert (entry.cards_cents, entry.fuel_gallons) == (0, 0)
