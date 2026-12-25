"""Test helper: one register's close on a day.

Nobody types a register close (the routes went 2026-12-25): the
register's files make them (``PosImport.Services.ingest``). A test
that needs one books it through the same service call.
"""
from datetime import date

from tests._app import db, db_session


def book_close(store_id: int, day: str, **over) -> None:
    from api.Modules.DayClose.Services import upsert_register_close
    body = {
        "register_label": "Register 1", "shift_label": "",
        "gross_sales": 1000.0, "sales_tax": 80.0,
        "cash_total": 400.0, "card_total": 650.0, "other_total": 0.0,
        "cash_counted": None, **over,
    }
    with db_session():
        upsert_register_close(
            db.session, store_id, date.fromisoformat(day),
            created_by=None, **body,
        )
        db.session.commit()


def day_closes(client, headers, day: str) -> dict:
    resp = client.get(f"/api/v2/dayclose/day/{day}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()
