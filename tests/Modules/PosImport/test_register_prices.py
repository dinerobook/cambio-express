"""A sale's shelf price updates the price book by itself (owner,
2026-12-25: "agar xml arae ho toh price update kardo").

Synthetic files, modelled on the real Passport structure.
"""
import pytest

from tests._app import db, db_session

LINE = """<TransactionLine status="{status}"><ItemLine>
 <ItemCode><POSCodeFormat format="upcA"></POSCodeFormat><POSCode>{code}</POSCode></ItemCode>
 <Description>COLA</Description><ActualSalesPrice>{price}</ActualSalesPrice>
 <MerchandiseCode>400</MerchandiseCode><RegularSellPrice>{price}</RegularSellPrice>
 <SalesQuantity>1</SalesQuantity><SalesAmount>{price}</SalesAmount>{extra}
</ItemLine></TransactionLine>"""


def _file(day, time, *, code="049000006346", price="2.99", kind="SaleEvent",
          status="normal", extra="", training="no", txn=None):
    line = LINE.format(code=code, price=price, status=status, extra=extra)
    return f"""<?xml version="1.0" encoding="ISO-8859-1" standalone="no"?>
<NAXML-POSJournal version="3.4"><TransmissionHeader><StoreLocationID>1</StoreLocationID></TransmissionHeader>
<JournalReport><{kind}>
 <RegisterID>1</RegisterID><TransactionID>{txn or time.replace(":", "")}</TransactionID>
 <BusinessDate>{day}</BusinessDate>
 <EventStartDate>{day}</EventStartDate><EventStartTime>{time}</EventStartTime>
 <EventEndDate>{day}</EventEndDate><EventEndTime>{time}</EventEndTime>
 <TrainingModeFlag value="{training}"/>
 <TransactionDetailGroup>{line}</TransactionDetailGroup>
 <TransactionSummary><TransactionTotalGrossAmount>{price}</TransactionTotalGrossAmount>
 <TransactionTotalNetAmount>{price}</TransactionTotalNetAmount>
 <TransactionTotalTaxNetAmount>0</TransactionTotalTaxNetAmount></TransactionSummary>
</{kind}></JournalReport></NAXML-POSJournal>"""


@pytest.fixture
def item(test_store_id):
    """Cola at 2.49, typed on 1 Dec 2026 at noon in Austin (18:00 UTC)."""
    return _item(test_store_id)


def _item(store_id, code="049000006346", **fields):
    from datetime import datetime
    from api.Modules.Catalog.Services import create_item
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, store_id).timezone = "America/Chicago"
        row = create_item(db.session, store_id, {
            "pos_code": code, "name": "Cola", "price": 2.49, "cost": 1, **fields,
        })
        row.price_at = datetime(2026, 12, 1, 18)
        db.session.commit()
        return row.id


def _send(store_id, *files):
    from api.Modules.PosImport.Services import stage_journal_file
    with db_session():
        for xml in files:
            stage_journal_file(
                db.session, store_id, filename=f"PJR{abs(hash(xml))}.xml",
                content=xml.encode("ISO-8859-1"),
            )
        db.session.commit()


def _price(item_id):
    from api.Modules.Catalog.Models import PriceBookItem, PriceBookItemChange
    with db_session():
        rows = db.session.query(PriceBookItemChange).filter_by(
            item_id=item_id, source="register").order_by(PriceBookItemChange.id).all()
        return (
            db.session.get(PriceBookItem, item_id).price_cents,
            [(c.price_cents, c.cost_cents, c.changed_at.isoformat(), c.user_name) for c in rows],
        )


def test_a_newer_sale_brings_its_price(test_store_id, item):
    _send(test_store_id, _file("2026-12-02", "10:00:00"))
    assert _price(item) == (299, [(299, 100, "2026-12-02T16:00:00", "Register")])
    # The same price again is no change.
    _send(test_store_id, _file("2026-12-03", "10:00:00"))
    assert len(_price(item)[1]) == 1


def test_an_older_sale_changes_nothing(test_store_id, item):
    # 11:30 AM in Austin is before the price was typed at noon; read as
    # UTC it would be after neither.
    _send(test_store_id, _file("2026-12-01", "11:30:00"))
    assert _price(item) == (249, [])
    _send(test_store_id, _file("2026-12-01", "12:30:00", price="2.59"))
    assert _price(item)[0] == 259
    # A late file of an earlier hour.
    _send(test_store_id, _file("2026-12-01", "12:10:00", price="1.99"))
    assert _price(item)[0] == 259


@pytest.mark.parametrize("sale", [
    dict(kind="RefundEvent"), dict(status="cancel"), dict(training="yes"),
    dict(price="0.00"),
    dict(extra="<PriceOverride><PriceOverridePrice>1.00</PriceOverridePrice>"
               "<PriceOverrideReason>other</PriceOverrideReason></PriceOverride>"),
])
def test_what_says_nothing_about_the_shelf(test_store_id, item, sale):
    _send(test_store_id, _file("2026-12-02", "10:00:00", **sale))
    assert _price(item) == (249, [])


def test_another_spelling_of_the_barcode_is_the_same_item(test_store_id):
    item = _item(test_store_id, "04900000634")
    _send(test_store_id, _file("2026-12-02", "10:00:00"))
    assert _price(item)[0] == 299


def test_a_price_typed_at_the_register_is_left(test_store_id):
    item = _item(test_store_id, price_required=True)
    _send(test_store_id, _file("2026-12-02", "10:00:00"))
    assert _price(item) == (249, [])


def test_the_register_adds_no_item(test_store_id):
    from api.Modules.Catalog.Models import PriceBookItem
    _send(test_store_id, _file("2026-12-02", "10:00:00"))
    with db_session():
        assert db.session.query(PriceBookItem).count() == 0


# ── A price changed here, not at the register yet ──────────


def _set_price(item_id, dollars, when):
    from datetime import datetime
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.Catalog.Services.prices import By, set_price_and_cost
    with db_session():
        row = db.session.get(PriceBookItem, item_id)
        set_price_and_cost(
            db.session, row, price_cents=round(dollars * 100), cost_cents=100,
            by=By("check", "Sam"), at=datetime.fromisoformat(when),
        )
        db.session.commit()


def _at_register(store_id):
    from api.Modules.Catalog.Services.price_checks import at_the_register
    with db_session():
        return [
            (i.price_cents, i.register_price_cents)
            for i, _items in at_the_register(db.session, store_id)
        ]


def test_the_old_price_at_the_register_does_not_undo_a_new_one(test_store_id, item):
    _send(test_store_id, _file("2026-12-02", "10:00:00", price="2.49"))
    assert _at_register(test_store_id) == []
    _set_price(item, 2.69, "2026-12-02T18:00")
    # Known at once, and still so after more sales at the old price.
    assert _at_register(test_store_id) == [(269, 249)]
    _send(test_store_id, _file("2026-12-03", "10:00:00", price="2.49"))
    assert _price(item)[0] == 269
    assert _at_register(test_store_id) == [(269, 249)]
    # Changed at the register too: nothing left to do.
    _send(test_store_id, _file("2026-12-04", "10:00:00", price="2.69"))
    assert _at_register(test_store_id) == []
    # From then on a price changed at the register changes ours.
    _send(test_store_id, _file("2026-12-05", "10:00:00", price="2.79"))
    assert _price(item)[0] == 279


def test_an_item_the_register_has_not_sold_yet(test_store_id, item):
    _set_price(item, 2.69, "2026-12-02T18:00")
    # Nobody knows what the register asks before it sells one.
    assert _at_register(test_store_id) == []
    _send(test_store_id, _file("2026-12-03", "10:00:00", price="2.49"))
    assert _price(item)[0] == 269
    assert _at_register(test_store_id) == [(269, 249)]


@pytest.mark.parametrize("state, before, after", [
    ("", "11:59:00", "12:01:00"),
    ("TX", "11:59:00", "12:01:00"),
    ("NY", "12:59:00", "13:01:00"),
])
def test_a_store_with_no_timezone_takes_the_later_price(
    test_store_id, item, state, before, after,
):
    """The price was typed at noon in Austin, 1 PM in New York. With no
    timezone saved the register's clock is read in the store's state's,
    or US Central, as a cost's date is: read as UTC, every sale of that
    afternoon counted as older than the typed price."""
    from api.Modules.Tenancy.Models import Store
    with db_session():
        store = db.session.get(Store, test_store_id)
        store.timezone, store.state = "", state
        db.session.commit()
    _send(test_store_id, _file("2026-12-01", before, price="3.09"))
    assert _price(item)[0] == 249
    _send(test_store_id, _file("2026-12-01", after, price="2.79"))
    assert _price(item)[0] == 279


@pytest.mark.parametrize("zone, state", [
    ("America/Chicago", "TX"), ("America/New_York", ""), ("", "NY"), ("", ""),
])
def test_the_price_history_has_the_registers_own_time(
    client, test_store_id, item, zone, state,
):
    """Rung at 6:05:09 PM on the register: that is what the item's
    Price history says, with any timezone or none. What a person
    changed is a moment, and has no register time."""
    from api.Modules.Tenancy.Models import Store
    from tests.conftest import login_admin
    with db_session():
        store = db.session.get(Store, test_store_id)
        store.timezone, store.state = zone, state
        db.session.commit()
    _send(test_store_id, _file("2026-12-02", "18:05:09"))
    rows = client.get(
        f"/api/v2/catalog/items/{item}/changes",
        headers={"Authorization": f"Bearer {login_admin(client, test_store_id)}"},
    ).get_json()["rows"]
    assert {r["source"]: r["sold_at"] for r in rows} == {
        "register": "2026-12-02T18:05:09", "item": None,
    }
