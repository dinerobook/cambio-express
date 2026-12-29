"""A register time shows as the register wrote it (owner, 2026-12-29).

The register's files carry the store's wall clock and no timezone. It
used to leave the server as UTC, worked out with the store's timezone:
a store with none saved showed every register time five or six hours
early. Every case: ``api/Modules/PosImport/SCENARIOS.md``.
"""
from datetime import date, datetime

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin

DAY = date(2026, 12, 28)
ZONES = ["", "America/Chicago", "America/New_York", "Asia/Karachi", "not/a-zone"]


START, END = "2026-12-28T23:01:40", "2026-12-28T23:02:15"
RECEIPT = "2026-12-28T23:02:16"


def _sale(store_id, no, ended, *, started=None, receipt=None, day=DAY):
    from api.Modules.PosImport.Models import PosTransaction, PosTransactionLine
    txn = PosTransaction(
        store_id=store_id, business_date=day, reporting_date=day,
        source_file=f"PJR{no}.xml", kind="sale", register_id="1",
        transaction_no=no, started_at=started or ended, ended_at=ended,
        receipt_at=receipt or ended, grand_total_cents=300, net_cents=300, gross_cents=300,
    )
    db.session.add(txn)
    db.session.flush()
    db.session.add(PosTransactionLine(
        store_id=store_id, transaction_id=txn.id, business_date=day,
        reporting_date=day, line_seq=1, status="normal", description="COLA",
        pos_code="0490", merchandise_code="1", quantity=1, amount_cents=300,
        regular_price_cents=300,
    ))
    return int(txn.id)


def _zone(store_id, zone):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, store_id).timezone = zone
        db.session.commit()


@pytest.fixture
def shop(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).business_type = "cstore"
        db.session.commit()
    token = login_admin(client, test_store_id)

    def get(path):
        resp = client.get(
            f"/api/v2/{path}", headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200, resp.text
        return resp.get_json()
    return get


def _times(get, txn_id, day="2026-12-28"):
    """The one sale's time on every page that shows it."""
    listed = get(f"posimport/transactions?start={day}&end={day}")["rows"][0]
    line = get(f"posimport/transaction-lines?start={day}&end={day}")["rows"][0]
    one = get(f"posimport/transactions/{txn_id}")["transaction"]
    tile = get("dashboard/summary")["recent_receipts"][0]
    return {
        "list": listed["ended_at"], "list start": listed["started_at"],
        "list receipt": listed["receipt_at"], "items": line["at"],
        "page": one["ended_at"], "page start": one["started_at"],
        "page receipt": one["receipt_at"], "dashboard": tile["ended_at"],
    }


def test_every_page_gets_the_registers_own_time(shop, test_store_id):
    """No timezone, any timezone, a changed one: 11:02:15 PM stays it."""
    with db_session():
        txn_id = _sale(
            test_store_id, "1", datetime.fromisoformat(END),
            started=datetime.fromisoformat(START),
            receipt=datetime.fromisoformat(RECEIPT),
        )
        db.session.commit()
    for zone in ZONES:
        _zone(test_store_id, zone)
        assert _times(shop, txn_id) == {
            "list": END, "list start": START, "list receipt": RECEIPT,
            "items": END, "dashboard": END,
            "page": END, "page start": START, "page receipt": RECEIPT,
        }, zone


@pytest.mark.parametrize("written", [
    datetime(2026, 11, 1, 1, 30),   # twice that night
    datetime(2026, 3, 8, 2, 30),    # never that night
])
def test_the_nights_the_clocks_change(shop, test_store_id, written):
    _zone(test_store_id, "America/Chicago")
    with db_session():
        txn_id = _sale(test_store_id, "1", written, day=written.date())
        db.session.commit()
    day = written.date().isoformat()
    assert set(_times(shop, txn_id, day).values()) == {written.isoformat()}


@pytest.mark.parametrize("zone", ZONES)
def test_the_date_shown_is_the_date_it_is_listed_under(shop, test_store_id, zone):
    _zone(test_store_id, zone)
    with db_session():
        _sale(test_store_id, "1", datetime(2026, 12, 28, 23, 59, 59))
        _sale(test_store_id, "2", datetime(2026, 12, 29, 0, 0))
        db.session.commit()
    for day in ("2026-12-28", "2026-12-29"):
        rows = shop(f"posimport/transactions?start={day}&end={day}")["rows"]
        assert [r["ended_at"][:10] for r in rows] == [day]


def _a_report_file(store_id):
    from api.Modules.PosImport.Models import PosTaxLevelMovement
    return db.session.query(PosTaxLevelMovement.source_file).filter_by(
        store_id=store_id).first()[0]


@pytest.mark.parametrize("zone", ZONES)
def test_the_day_closes_period(shop, test_store_id, zone):
    """The Daily book's "Register day: from ... to ...": the reports say
    11:59:45 PM on the 13th to 11:59:18 PM on the 14th."""
    from api.Modules.PosImport.Models import PosJournalFile
    from api.Modules.PosImport.Services.movement import MOVEMENT_KIND
    from tests.Modules.StoreBook.test_register_day import (
        DAY_ISO, _flag_on, _ready_store,
    )
    _zone(test_store_id, zone)
    _ready_store(test_store_id)
    came = datetime(2026, 9, 15, 5, 4)
    with db_session():
        _flag_on(test_store_id)
        db.session.add(PosJournalFile(
            store_id=test_store_id, filename=_a_report_file(test_store_id),
            event_kind=MOVEMENT_KIND, content_gz=b"", received_at=came,
        ))
        db.session.commit()
    day = shop(f"storebook/{DAY_ISO}")["register_day"]
    assert day["period_start"] == "2026-09-13T23:59:45"
    assert day["period_end"] == "2026-09-14T23:59:18"
    # When the file came is a real moment: naive UTC, like every other
    # timestamp the server sends.
    assert day["received_at"] == came.isoformat()


def test_no_time_stays_no_time():
    from api.Modules.PosImport.Services.transactions import register_clock
    assert register_clock(None) is None
