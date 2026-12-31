"""The dashboard summary with every list filled in.

``GET /dashboard/summary`` documents its shape
(``Dashboard.Requests``) while sending the dict it builds; conftest
checks every answer against it, but only rows that exist get checked.
These fill the lists no other test fills: ACH batches, bank accounts, a
day close's top departments, and today's transfers.
"""
from datetime import date

from tests._app import db, db_session
from tests._register_close import book_close
from tests.conftest import login_admin, seed_transfer


def _get(client, token):
    resp = client.get(
        "/api/v2/dashboard/summary",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_admin_summary_with_batches_and_bank_accounts(client, test_store_id):
    from api.Modules.BankSync.Models import StripeBankAccount
    from api.Modules.Batches.Models import ACHBatch
    with db_session():
        db.session.add(ACHBatch(
            store_id=test_store_id, ach_date=date(2026, 10, 1),
            company="Intermex", batch_ref="B-1", ach_amount=1500.0,
        ))
        db.session.add(StripeBankAccount(
            store_id=test_store_id, stripe_account_id="fca_1",
            display_name="Checking", institution_name="Chase",
            last4="1234",
        ))
        db.session.commit()
    data = _get(client, login_admin(client, test_store_id))
    assert data["recent_batches"][0]["ach_amount"] == 1500.0
    assert data["stripe_accounts"][0]["last4"] == "1234"


def test_admin_summary_with_a_day_close_by_department(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).business_type = "cstore"
        db.session.commit()
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    dept = client.post("/api/v2/dayclose/departments", headers=h,
                       json={"name": "Grocery"}).json()["department"]
    # A paid-out department is a minus line: it sold nothing.
    paid = client.post("/api/v2/dayclose/departments", headers=h,
                       json={"name": "Lottery (Cashed)"}).json()["department"]
    book_close(test_store_id, "2026-08-20", card_total=600.0,
               department_sales={dept["id"]: 1050.0, paid["id"]: -50.0})
    data = client.get("/api/v2/dashboard/summary", headers=h).json()
    assert data["top_departments"] == {
        "date": "2026-08-20", "rows": [{"name": "Grocery", "amount": 1050.0}],
    }


def test_todays_transfers_match_the_documented_shape(
    client, test_store_id, test_admin_id,
):
    from api.Core.Clock import local_today
    seed_transfer(test_store_id, test_admin_id, send_date=local_today(None))
    # The answer is checked against its schema by conftest.
    data = _get(client, login_admin(client, test_store_id))
    assert [t["sender_name"] for t in data["today_transfers"]] == ["Jane Doe"]
    assert data["totals"] == {
        "sent": 500.0, "paid_out": 0, "fees": 5.0, "count": 1,
    }
