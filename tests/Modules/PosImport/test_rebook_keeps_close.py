"""Booking a day again must never lose what a person typed on its
imported close.

A business day is booked again whenever its staged files change (a
late file, a prepay completed on the next day, the day close report
arriving). Each re-booking rebuilds the closes from the register's
files; it once wiped the drawer count and notes a cashier entered on
the imported close. The manual upload these tests also covered went
with the Register import page (owner, 2026-12-16).
"""
from tests._app import db, db_session
from tests.Modules.PosImport.test_agent import _agent_upload, _issue_key
from tests.Modules.PosImport.test_ingest import _book, _mk_department, _map_codes
from tests.Modules.PosImport.test_naxml import _sale
from tests.Modules.PosImport.test_transaction_persistence import (
    SALE_WITH_VOIDED_ITEM,
)
from tests.conftest import login_admin

DAY = "2025-12-08"
# Two different sales on the same business day, in different hours.
DOC_A = SALE_WITH_VOIDED_ITEM                       # 13:30, $3.00 cash
DOC_B = _sale(business_date=DAY, merch="10",
              event_dt="2025-12-08T09:15:00")       # 09:15, $2.99 cash


def _h(client, store_id):
    return {"Authorization": f"Bearer {login_admin(client, store_id)}"}


def _register_1(store_id):
    from api.Modules.DayClose.Models import RegisterClose
    with db_session():
        rc = db.session.query(RegisterClose).filter_by(
            store_id=store_id, register_label="Register 1",
        ).one()
        return rc.gross_sales_cents, rc.cash_counted, rc.notes


def _staged_day(client, store_id, *docs):
    h = _h(client, store_id)
    key = _issue_key(client, h)["key"]
    for name, doc in docs:
        assert _agent_upload(client, key, name, doc).status_code == 200
    dept = _mk_department(client, h, "Grocery")
    _map_codes(client, h, {"10": dept["id"]})
    _book(store_id, DAY)
    return key


def test_rebooking_keeps_cash_counted_and_typed_notes(client, test_store_id):
    from api.Modules.DayClose.Models import RegisterClose
    _staged_day(
        client, test_store_id, ("PJR-A.xml", DOC_A), ("PJR-B.xml", DOC_B),
    )
    with db_session():
        rc = db.session.query(RegisterClose).filter_by(
            store_id=test_store_id, register_label="Register 1",
        ).one()
        assert rc.notes.startswith("Imported from Gilbarco journal")
        rc.cash_counted = 3.00
        rc.notes = "Drawer short — manager notified"
        db.session.commit()
    for _ in range(2):
        _book(test_store_id, DAY)
    _, counted, notes = _register_1(test_store_id)
    assert counted == 3.00
    assert notes == "Drawer short — manager notified"


def test_rebooking_refreshes_an_untouched_import_note(client, test_store_id):
    key = _staged_day(client, test_store_id, ("PJR-A.xml", DOC_A))
    assert _register_1(test_store_id)[2] == (
        "Imported from Gilbarco journal — 1 sales"
    )
    assert _agent_upload(client, key, "PJR-B.xml", DOC_B).status_code == 200
    _book(test_store_id, DAY)
    _, counted, notes = _register_1(test_store_id)
    assert notes == "Imported from Gilbarco journal — 2 sales"
    assert counted is None


def test_is_import_note():
    from api.Modules.PosImport.Services.ingest import _is_import_note
    assert _is_import_note("")
    assert _is_import_note(None)
    assert _is_import_note("Imported from Gilbarco journal — 4 sales")
    assert _is_import_note(
        "Imported from Gilbarco journal — 4 sales, 1 refunds")
    assert not _is_import_note(
        "Imported from Gilbarco journal — 4 sales. Short $2")
    assert not _is_import_note("Cashier note")
