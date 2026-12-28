"""Generic store dashboard blocks (D-1, Cronysoft-style).

The summary gains three store-generic blocks:
  * ``sales``     — RegisterClose rollups (today/yesterday/MTD/
                    d7/d15/d30) + a zero-filled 14-day trend.
                    Present only with module_day_close.
  * ``purchases`` — PurchaseInvoice rollups + open-invoice count.
                    Present only with module_price_book.
  * ``clocked_in``— open TimeClockEntry rows joined to the roster.
                    Universal (the time clock isn't module-gated).
"""
from datetime import timedelta

from tests._app import db, db_session, store_today
from tests.conftest import login_admin
from api.Core.Clock import utc_now


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _set_type(test_store_id, business_type):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).business_type = business_type
        db.session.commit()


def _summary(client, token):
    resp = client.get(
        "/api/v2/dashboard/summary", headers=_headers(token),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _seed_register_close(store_id, day, cents):
    from api.Modules.DayClose.Models import RegisterClose
    with db_session():
        db.session.add(RegisterClose(
            store_id=store_id, report_date=day,
            register_label="Register 1", shift_label="",
            gross_sales_cents=cents,
        ))
        db.session.commit()


def test_sales_block_rollups_and_trend(client, test_store_id):
    _set_type(test_store_id, "cstore")
    today = store_today()
    _seed_register_close(test_store_id, today, 9_936_14)
    _seed_register_close(test_store_id, today - timedelta(days=1), 10_676_01)
    _seed_register_close(test_store_id, today - timedelta(days=10), 5_000_00)
    # Outside every window except d30.
    _seed_register_close(test_store_id, today - timedelta(days=20), 1_000_00)

    token = login_admin(client, test_store_id)
    sales = _summary(client, token)["sales"]
    assert sales is not None
    assert sales["today"] == 9936.14
    assert sales["yesterday"] == 10676.01
    assert sales["d7"] == 9936.14 + 10676.01
    assert sales["d15"] == 9936.14 + 10676.01 + 5000.00
    assert sales["d30"] == 9936.14 + 10676.01 + 5000.00 + 1000.00
    # Trend: 14 zero-filled days, oldest first, today last.
    assert len(sales["trend"]) == 14
    assert sales["trend"][-1] == {
        "date": today.isoformat(), "amount": 9936.14,
    }
    assert sales["trend"][0]["amount"] == 0.0


def test_purchases_block_and_open_invoices(client, test_store_id):
    _set_type(test_store_id, "cstore")
    today = store_today()
    from api.Modules.Catalog.Models import PurchaseInvoice, Vendor
    with db_session():
        v = Vendor(store_id=test_store_id, name="Core-Mark")
        db.session.add(v)
        db.session.flush()
        db.session.add(PurchaseInvoice(
            store_id=test_store_id, vendor_id=v.id,
            invoice_number="INV-1", invoice_date=today,
            subtotal_cents=3_000_00, tax_cents=300_00,
            other_cents=79_43, status="open", verified_at=utc_now(),
        ))
        # Nobody compared this one with its paper: owed, not bought yet.
        db.session.add(PurchaseInvoice(
            store_id=test_store_id, vendor_id=v.id,
            invoice_number="INV-3", invoice_date=today,
            subtotal_cents=500_00, status="open",
        ))
        # Free goods only: nothing to pay.
        db.session.add(PurchaseInvoice(
            store_id=test_store_id, vendor_id=v.id,
            invoice_number="INV-4", invoice_date=today, status="open",
            verified_at=utc_now(),
        ))
        db.session.add(PurchaseInvoice(
            store_id=test_store_id, vendor_id=v.id,
            invoice_number="INV-2",
            invoice_date=today - timedelta(days=10),
            subtotal_cents=1_000_00, status="paid",
            paid_on=today, verified_at=utc_now(),
        ))
        db.session.commit()

    token = login_admin(client, test_store_id)
    purchases = _summary(client, token)["purchases"]
    assert purchases is not None
    assert purchases["today"] == 3379.43
    assert purchases["d7"] == 3379.43
    assert purchases["d15"] == 3379.43 + 1000.00
    assert purchases["open_count"] == 2
    assert purchases["open_total"] == 3879.43


def test_clocked_in_lists_open_shifts_only(client, test_store_id):
    _set_type(test_store_id, "cstore")
    from api.Modules.Tenancy.Models import StoreEmployee
    from api.Modules.TimeClock.Models import TimeClockEntry
    with db_session():
        on = StoreEmployee(store_id=test_store_id, name="Dora Lazo")
        off = StoreEmployee(store_id=test_store_id, name="Sam Off")
        db.session.add_all([on, off])
        db.session.flush()
        db.session.add(TimeClockEntry(
            store_id=test_store_id, store_employee_id=on.id,
            clock_in_at=utc_now(),
        ))
        db.session.add(TimeClockEntry(
            store_id=test_store_id, store_employee_id=off.id,
            clock_in_at=utc_now(),
            clock_out_at=utc_now(),
        ))
        db.session.commit()

    token = login_admin(client, test_store_id)
    clocked = _summary(client, token)["clocked_in"]
    assert [r["name"] for r in clocked] == ["Dora Lazo"]
    assert clocked[0]["clock_in_at"]


def test_msb_hybrid_gets_no_retail_blocks(client, test_store_id):
    """Pre-pivot stores (msb_hybrid) have day_close/price_book off:
    no sales/purchases blocks, money-services payload intact."""
    _set_type(test_store_id, "msb_hybrid")
    token = login_admin(client, test_store_id)
    data = _summary(client, token)
    assert data["sales"] is None
    assert data["purchases"] is None
    assert isinstance(data["clocked_in"], list)
    assert "module_money_services" in data["modules"]


# ── The Daily book's sales (2026-12-23) ──────────────────────


def _seed_book_day(store_id, day, **cents):
    from api.Modules.StoreBook.Models import StoreDailyEntry
    with db_session():
        db.session.add(StoreDailyEntry(
            store_id=store_id, entry_date=day,
            **{f"{k}_cents": v for k, v in cents.items()},
        ))
        db.session.commit()


def test_a_store_that_types_its_book_by_hand_sees_its_sales(
    client, test_store_id,
):
    _set_type(test_store_id, "cstore")
    today = store_today()
    _seed_book_day(
        test_store_id, today - timedelta(days=1), taxable_sales=1_000_00,
        non_taxable_sales=300_00, sales_tax=82_50, fuel_amount=2_000_00,
        opening_balance=200_00, closing_cash=900_00,
    )
    sales = _summary(client, login_admin(client, test_store_id))["sales"]
    # Sales only: no tax, no opening cash, nothing of the Out column.
    assert sales["yesterday"] == 3300.0
    assert sales["today"] == 0.0
    assert sales["d7"] == sales["d15"] == sales["d30"] == 3300.0
    assert sales["trend"][-2]["amount"] == 3300.0


def test_a_day_on_the_book_and_on_a_register_close_counts_once(
    client, test_store_id,
):
    _set_type(test_store_id, "cstore")
    today = store_today()
    _seed_register_close(test_store_id, today, 1_000_00)
    # The person corrected the day: the saved figure wins.
    _seed_book_day(test_store_id, today, taxable_sales=980_00)
    # A sheet with no sales on it yet says nothing about them.
    _seed_register_close(test_store_id, today - timedelta(days=1), 700_00)
    _seed_book_day(
        test_store_id, today - timedelta(days=1), opening_balance=200_00,
    )
    sales = _summary(client, login_admin(client, test_store_id))["sales"]
    assert sales["today"] == 980.0
    assert sales["yesterday"] == 700.0
    assert sales["d7"] == 1680.0


def test_my_day_and_the_overview_show_the_same_sales(client, test_store_id):
    """"My day" read the register's closes only: a corrected or a
    hand-typed day was another figure, or no tile."""
    from tests.conftest import make_employee_client
    _set_type(test_store_id, "cstore")
    today = store_today()
    _seed_register_close(test_store_id, today, 900_00)
    _seed_book_day(test_store_id, today, taxable_sales=1_000_00)
    _emp, token = make_employee_client(test_store_id)
    mine = _summary(client, token)
    assert mine["view"] == "day"
    assert mine["store_sales"] == {"date": today.isoformat(), "amount": 1000.0}
    assert _summary(client, login_admin(client, test_store_id))["sales"]["today"] == 1000.0
