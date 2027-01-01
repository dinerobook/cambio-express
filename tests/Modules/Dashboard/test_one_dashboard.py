"""One Dashboard for everybody, each card by its own box (owner,
2026-12-30: "jis k pass role k ander permission hongi usko dikhenga").

``CARDS`` is the table of ``api/Modules/Dashboard/SCENARIOS.md`` written
out by hand; every login below is checked against it card by card, so a
card that shows to one person too many, or to one too few, fails here.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from api.Core.Clock import local_today, utc_now
from tests._app import db, db_session
from tests.conftest import (
    login_admin, make_employee_client, seed_transfer,
)

SUMMARY = "/api/v2/dashboard/summary?one=1"

MSB, RETAIL, SHELF = (
    "module_money_services", "module_day_close", "module_price_book",
)
MY_DAY, NUMBERS = "dashboard", "dashboard_overview"

# Card → (the module it needs, the boxes it needs, all of them).
CARDS: dict[str, tuple[str | None, set[str]]] = {
    "pl_month": (MSB, {"monthly"}),
    "retail_pl_month": (RETAIL, {"retail_pl"}),
    "sales": (RETAIL, {NUMBERS, "day_close"}),
    "top_departments": (RETAIL, {NUMBERS, "day_close"}),
    "recent_receipts": (RETAIL, {NUMBERS, "day_close"}),
    "register": (RETAIL, {"day_close"}),
    "purchases": (SHELF, {"purchases"}),
    "clocked_in": (None, {NUMBERS, "time_clock"}),
    "stripe_accounts": (None, {"bank_sync"}),
    "transfers_rollup": (MSB, {NUMBERS, "transfers"}),
    "transfer_days": (MSB, {NUMBERS, "transfers"}),
    "company_stats": (MSB, {NUMBERS, "transfers"}),
    "recent_transfers": (MSB, {NUMBERS, "transfers"}),
    "kpis.total_transfers": (MSB, {NUMBERS, "transfers"}),
    "kpis.today_transfers": (MSB, {"transfers"}),
    "today_transfers": (MSB, {MY_DAY, "transfers"}),
    "totals": (MSB, {MY_DAY, "transfers"}),
    "recent_batches": (MSB, {"batches"}),
    "kpis.pending_ach": (MSB, {"batches"}),
    "kpis.today_report_entered": (MSB, {NUMBERS, "daily_book"}),
}
BOXES = sorted(set().union(*(boxes for _, boxes in CARDS.values())) - {MY_DAY, NUMBERS})
# Not a card: what the payload says about itself.
# ``to_reconcile`` asks for more than View (``test_cards_and_charts``).
NOT_CARDS = {"view", "today", "modules", "kpis", "cards", "to_reconcile"}


def _expected(boxes: set[str], modules: set[str]) -> set[str]:
    cards = {
        card for card, (module, needs) in CARDS.items()
        if needs <= boxes and (module is None or module in modules)
    }
    # The day's store sales stand in for ``sales``, never beside it.
    if RETAIL in modules and "day_close" in boxes and NUMBERS not in boxes:
        cards.add("store_sales")
    return cards


def _shown(body: dict) -> set[str]:
    """The cards sent, an empty one too: the page draws "none yet" for
    an empty list, and nothing for null."""
    flat = {k: v for k, v in body.items() if k not in NOT_CARDS}
    flat |= {f"kpis.{k}": v for k, v in body["kpis"].items()}
    assert set(flat) == set(CARDS) | {"store_sales"}, "a card is not in CARDS"
    return {k for k, v in flat.items() if v is not None}


def _switch(store_id: int, flag: str, on: bool) -> None:
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        row = db.session.query(StoreFeatureOverride).filter_by(
            store_id=store_id, flag_key=flag,
        ).first()
        if row is None:
            row = StoreFeatureOverride(store_id=store_id, flag_key=flag)
            db.session.add(row)
        row.enabled = on
        db.session.commit()


@pytest.fixture
def full_store(test_store_id, test_admin_id):
    """A store with both businesses on and something for every card."""
    from api.Modules.BankSync.Models import StripeBankAccount
    from api.Modules.Batches.Models import ACHBatch
    from api.Modules.Catalog.Models import PurchaseInvoice, Vendor
    from api.Modules.DayClose.Models import Department
    from api.Modules.PosImport.Models import PosTransaction
    from api.Modules.Tenancy.Models import Store, StoreEmployee
    from api.Modules.TimeClock.Models import TimeClockEntry
    from tests._register_close import book_close

    today = local_today("")
    with db_session():
        db.session.get(Store, test_store_id).business_type = "cstore"
        db.session.commit()
    _switch(test_store_id, MSB, True)
    with db_session():
        sold = Department(store_id=test_store_id, name="Grocery")
        vendor = Vendor(store_id=test_store_id, name="Core-Mark")
        person = StoreEmployee(store_id=test_store_id, name="Dora Lazo")
        db.session.add_all([sold, vendor, person])
        db.session.flush()
        sold_id = sold.id
        db.session.add_all([
            PosTransaction(
                store_id=test_store_id, source_file="A.xml", kind="sale",
                transaction_no="1", register_id="1", cashier_id="3",
                business_date=today, gross_cents=12_00, net_cents=12_00,
                tax_cents=0, grand_total_cents=12_00,
                receipt_at=datetime(today.year, today.month, today.day, 9),
                ended_at=datetime(today.year, today.month, today.day, 9),
            ),
            PurchaseInvoice(
                store_id=test_store_id, vendor_id=vendor.id,
                invoice_number="INV-1", invoice_date=today,
                subtotal_cents=300_00, status="open", verified_at=utc_now(),
            ),
            TimeClockEntry(
                store_id=test_store_id, store_employee_id=person.id,
                clock_in_at=utc_now(),
            ),
            StripeBankAccount(
                store_id=test_store_id, stripe_account_id="fca_one",
                display_name="Checking", institution_name="Bank",
                last4="1234", enabled=True,
            ),
            ACHBatch(
                store_id=test_store_id, ach_date=today, company="Intermex",
                batch_ref="B-1", ach_amount=1500.0,
            ),
        ])
        db.session.commit()
    book_close(
        test_store_id, today.isoformat(), gross_sales=1050.0,
        department_sales={sold_id: 1050.0},
    )
    seed_transfer(test_store_id, test_admin_id, send_date=today)
    return test_store_id


def _get(client, token):
    return client.get(SUMMARY, headers={"Authorization": f"Bearer {token}"})


def _cards_of(store_id: int, boxes: set[str]) -> set[str]:
    who, token = make_employee_client(
        store_id, permissions={b: {"read": True} for b in boxes},
    )
    resp = _get(who, token)
    assert resp.status_code == 200, (sorted(boxes), resp.text)
    return _shown(resp.json())


ALL_ON = {MSB, RETAIL, SHELF}


@pytest.mark.parametrize("opens", [{MY_DAY}, {NUMBERS}, {MY_DAY, NUMBERS}],
                         ids=["my day", "numbers", "both"])
def test_each_box_shows_its_own_cards(full_store, opens):
    for box in BOXES:
        boxes = opens | {box}
        assert _cards_of(full_store, boxes) == _expected(boxes, ALL_ON), sorted(boxes)


def test_each_box_taken_away_takes_its_cards(full_store):
    every = {MY_DAY, NUMBERS, *BOXES}
    assert _cards_of(full_store, every) == set(CARDS)
    for box in sorted(every):
        left = every - {box}
        assert _cards_of(full_store, left) == _expected(left, ALL_ON), box


def test_the_same_boxes_are_the_same_page_whatever_the_role(client, full_store):
    from api.Core.Permissions import set_user_permissions
    from api.Modules.Tenancy.Models import User
    boxes = {NUMBERS, "monthly", "transfers"}
    with db_session():
        admin = User(store_id=full_store, username="one_admin@test.com",
                     full_name="Second Admin", role="admin")
        admin.set_password("emppass1234")
        db.session.add(admin)
        db.session.commit()
        uid = admin.id
    set_user_permissions(full_store, uid, {b: {"read": True} for b in boxes})
    token = client.post("/api/v2/auth/login", json={
        "username": "one_admin@test.com", "password": "emppass1234",
        "store_id": full_store,
    }).json()["access_token"]
    as_admin = _get(client, token).json()
    who, emp = make_employee_client(
        full_store, permissions={b: {"read": True} for b in boxes},
    )
    assert as_admin == _get(who, emp).json()


def test_an_admin_sees_every_card(client, full_store):
    body = _get(client, login_admin(client, full_store)).json()
    assert _shown(body) == set(CARDS)
    assert body["store_sales"] is None
    # The count over the list is the list's own.
    assert body["kpis"]["today_transfers"] == body["totals"]["count"] == 1


def test_an_employee_keeps_todays_work_only(full_store):
    who, token = make_employee_client(full_store)
    assert _shown(_get(who, token).json()) == {
        "store_sales", "register", "kpis.today_transfers",
        "today_transfers", "totals",
    }


def test_an_accountant_has_no_dashboard(full_store):
    who, token = make_employee_client(full_store, permissions={
        "reports": {"read": True}, "monthly": {"read": True},
    })
    resp = _get(who, token)
    assert resp.status_code == 403
    assert "net_profit" not in resp.text


def test_a_module_off_takes_its_cards_from_everyone(full_store):
    every = {MY_DAY, NUMBERS, *BOXES}
    _switch(full_store, MSB, False)
    assert _cards_of(full_store, every) == _expected(every, {RETAIL, SHELF})
    _switch(full_store, MSB, True)
    _switch(full_store, RETAIL, False)
    _switch(full_store, SHELF, False)
    assert _cards_of(full_store, every) == _expected(every, {MSB})


def test_switching_money_services_off_and_on(client, full_store):
    h = login_admin(client, full_store)
    before = _get(client, h).json()
    _switch(full_store, MSB, False)
    off = _get(client, h).json()
    assert _shown(off) == {c for c, (module, _) in CARDS.items() if module != MSB}
    # What waits in Reconcile is said once, on the first P&L card.
    assert before["retail_pl_month"]["to_reconcile"] is None
    assert off["retail_pl_month"]["to_reconcile"] == before["pl_month"]["to_reconcile"] == 0
    _switch(full_store, MSB, True)
    assert _get(client, h).json() == before
    _switch(full_store, MSB, False)
    assert _get(client, h).json() == off


def test_no_bank_card_with_bank_sync_off(full_store):
    boxes = {NUMBERS, "bank_sync"}
    assert _cards_of(full_store, boxes) == {"stripe_accounts"}
    _switch(full_store, "bank_sync", False)
    assert _cards_of(full_store, boxes) == set()


@pytest.mark.parametrize("business_type", ["cstore", "msb_hybrid"])
def test_a_brand_new_store_opens(client, test_store_id, business_type):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        store = db.session.get(Store, test_store_id)
        store.business_type, store.timezone = business_type, ""
        db.session.commit()
    body = _get(client, login_admin(client, test_store_id)).json()
    # Not mine is null; mine and empty is an empty list.
    msb = business_type == "msb_hybrid"
    mine, other = "pl_month", "retail_pl_month"
    if not msb:
        mine, other = other, mine
    assert body[mine]["days_entered"] == 0 and body[other] is None
    assert body["recent_receipts"] == (None if msb else [])
    assert body["recent_transfers"] == ([] if msb else None)
    assert body["kpis"]["total_transfers"] == (0 if msb else None)
    who, token = make_employee_client(test_store_id)
    assert _get(who, token).status_code == 200


def test_a_page_opened_before_the_deploy_still_works(full_store):
    """It asks without ``one`` and reads these without a check: a null
    is a crash there. Every other figure is the one today's page gets."""
    lists = ("recent_receipts", "clocked_in", "stripe_accounts", "company_stats",
             "recent_transfers", "recent_batches", "today_transfers")
    for opens, view in (({NUMBERS}, "overview"), ({MY_DAY}, "day")):
        for boxes in (opens, opens | set(BOXES)):
            who, token = make_employee_client(
                full_store, permissions={b: {"read": True} for b in boxes},
            )
            new = _get(who, token).json()
            old = who.get(SUMMARY.split("?")[0], headers={
                "Authorization": f"Bearer {token}",
            }).json()
            assert old["view"] == view
            assert set(old) == set(new)
            for card in lists:
                assert old[card] == (new[card] or []), (card, boxes)
            assert old["totals"] == (new["totals"] or {
                "sent": 0, "paid_out": 0, "fees": 0, "count": 0,
            })
            for kpi in ("total_transfers", "today_transfers", "pending_ach"):
                assert old["kpis"][kpi] == (new["kpis"][kpi] or 0), (kpi, boxes)
            rest = set(new) - {*lists, "totals", "kpis"}
            assert {k: old[k] for k in rest} == {k: new[k] for k in rest}
