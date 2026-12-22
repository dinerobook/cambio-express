"""Opening balance shows the cash counted at the end of the sheet before
(2026-12-22): shown for the person to take, never put in the box."""
from datetime import date

from api.Modules.StoreBook.Services import get_or_create_entry
from tests._app import db, db_session
from tests.conftest import login_admin

URL = "/api/v2/storebook"


def _close(store_id, day, cents):
    entry = get_or_create_entry(db.session, store_id, day)
    entry.closing_cash_cents = cents
    db.session.commit()


def test_the_day_says_the_last_counted_cash(client, test_store_id):
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    body = client.get(f"{URL}/2026-09-10", headers=h).json()
    assert body["previous_closing"] is None
    with db_session():
        _close(test_store_id, date(2026, 9, 7), 41_250)
    body = client.get(f"{URL}/2026-09-10", headers=h).json()
    assert body["previous_closing"] == {"entry_date": "2026-09-07", "cents": 41_250}
    assert body["values"]["opening_balance"] == 0
    # The day itself is not the day before.
    assert client.get(f"{URL}/2026-09-07", headers=h).json()["previous_closing"] is None
    # The sheet before has no counted cash: nothing is offered, never an
    # older day's as if it were yesterday's.
    with db_session():
        _close(test_store_id, date(2026, 9, 9), 0)
    assert client.get(f"{URL}/2026-09-10", headers=h).json()["previous_closing"] is None
