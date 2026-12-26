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
