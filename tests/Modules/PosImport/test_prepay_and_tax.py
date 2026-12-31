"""Two ways the Gilbarco import counted money twice in a day.

1. **Tax.** Passport's ``TransactionTotalNetAmount`` already includes
   tax (it equals ``TransactionTotalGrandAmount``), and the import
   booked it as gross_sales AND booked the tax on top. The pre-tax
   sale is Net − Tax, which is also the sum of the sale lines after
   promotions; ``TransactionTotalGrossAmount`` is before promotions.

2. **Prepaid fuel.** Passport writes the deposit when the customer
   pays, then a completion (``LinkedTransactionInfo``, reason
   fuelPrepay) restating the whole ticket once the pump stops. Both
   were summed. When a sale / refund completion exists the deposit
   leaves every money total and stays visible, marked superseded.

Fixtures are SYNTHETIC, shaped like real Passport 22.01 files — no
store data in the repo.
"""
import re
from datetime import date

import pytest

from api.Modules.PosImport.Services import (
    aggregate_events, commit_business_day,
    stage_journal_file, staged_events_for_day,
)
from api.Modules.PosImport.Services.agent import rebook_for_late_completion
from api.Modules.PosImport.Services.naxml import (
    LINK_REASON_FUEL_PREPAY, supersede_prepaid_deposits,
)
from tests._app import db, db_session
from tests._register_close import tender_variance_cents
from tests.Modules.PosImport.journal_fixtures import counted, parse_pjr
from tests.Modules.PosImport.test_agent import _issue_key, _agent_upload
from tests.Modules.PosImport.test_ingest import _map_codes, _mk_department
from tests.Modules.PosImport.test_naxml import _sale
from tests.conftest import login_admin

D = "2025-03-04"
D2 = "2025-03-05"
DAY = date(2025, 3, 4)
DAY2 = date(2025, 3, 5)


# ── Synthetic Passport files ────────────────────────────────


def _doc(event_xml: str, begin_time: str) -> str:
    return f"""<?xml version ="1.0" encoding="ISO-8859-1" standalone="no"?>
 <NAXML-POSJournal version="3.4" release="3.4.0">
  <TransmissionHeader><StoreLocationID>1</StoreLocationID></TransmissionHeader>
  <JournalReport>
   <JournalHeader><BeginTime>{begin_time}</BeginTime></JournalHeader>
   {event_xml}
  </JournalReport>
 </NAXML-POSJournal>"""


def _event(tag, *, txn, start, business_date, lines, gross, net, tax,
           register="1", link=None, suspended=False):
    day, clock = start.split(" ")
    link_xml = ""
    suspend_xml = f'<SuspendFlag value="{"yes" if suspended else "no"}"/>'
    if link is not None:
        l_register, l_txn, l_start = link
        l_day, l_clock = l_start.split(" ")
        link_xml = f"""<LinkedTransactionInfo>
      <OriginalStoreLocationID>1</OriginalStoreLocationID>
      <OriginalRegisterID>{l_register}</OriginalRegisterID>
      <OriginalTransactionID>{l_txn}</OriginalTransactionID>
      <OriginalEventStartDate>{l_day}</OriginalEventStartDate>
      <OriginalEventStartTime>{l_clock}</OriginalEventStartTime>
      <TransactionLinkReason>fuelPrepay</TransactionLinkReason>
     </LinkedTransactionInfo>"""
    return _doc(f"""<{tag}>
    <EventSequenceID>1</EventSequenceID>
    <TrainingModeFlag value="no"/>
    <CashierID>91</CashierID>
    <RegisterID>{register}</RegisterID>
    <TillID>1310</TillID>
    <OutsideSalesFlag value="no"/>
    <TransactionID>{txn}</TransactionID>
    <EventStartDate>{day}</EventStartDate>
    <EventStartTime>{clock}</EventStartTime>
    <BusinessDate>{business_date}</BusinessDate>
    {suspend_xml}
    {link_xml}
    <TransactionDetailGroup>{lines}</TransactionDetailGroup>
    <TransactionSummary>
     <TransactionTotalGrossAmount>{gross}</TransactionTotalGrossAmount>
     <TransactionTotalNetAmount>{net}</TransactionTotalNetAmount>
     <TransactionTotalTaxNetAmount>{tax}</TransactionTotalTaxNetAmount>
     <TransactionTotalGrandAmount direction="Collected">{net}</TransactionTotalGrandAmount>
    </TransactionSummary>
   </{tag}>""", begin_time=clock)


def _item(amount, *, status="normal", code="049000000443", merch="10"):
    return f"""<TransactionLine status="{status}"><ItemLine>
     <ItemCode><POSCode>{code}</POSCode>
      <POSCodeFormat format="upcA"></POSCodeFormat></ItemCode>
     <Description>COLA 20OZ</Description>
     <EntryMethod method="scan"></EntryMethod>
     <ActualSalesPrice>{amount}</ActualSalesPrice>
     <MerchandiseCode>{merch}</MerchandiseCode>
     <SalesQuantity>1</SalesQuantity>
     <SalesAmount>{amount}</SalesAmount>
    </ItemLine></TransactionLine>"""


def _prepay(amount, *, status="normal", pump="8"):
    return f"""<TransactionLine status="{status}"><FuelPrepayLine>
     <FuelPositionID>{pump}</FuelPositionID><SalesAmount>{amount}</SalesAmount>
    </FuelPrepayLine></TransactionLine>"""


def _fuel(amount, gallons, *, promotion=""):
    promo = (
        f"""<Promotion><PromotionID>1</PromotionID>
         <PromotionReason>combinationOffer</PromotionReason>
         <PromotionAmount>{promotion}</PromotionAmount></Promotion>"""
        if promotion else ""
    )
    return f"""<TransactionLine status="normal"><FuelLine>
     <FuelGradeID>001</FuelGradeID><FuelPositionID>8</FuelPositionID>
     <Description>UNLEAD REG</Description>
     <ActualSalesPrice>2.799</ActualSalesPrice>
     <MerchandiseCode>1024</MerchandiseCode>
     <SalesQuantity>{gallons}</SalesQuantity>
     <SalesAmount>{amount}</SalesAmount>{promo}
    </FuelLine></TransactionLine>"""


def _lotto_cash(amount):
    return f"""<TransactionLine status="normal"><MerchandiseCodeLine>
     <MerchandiseCode>40</MerchandiseCode><Description>LOTTO CASH</Description>
     <SalesQuantity>1</SalesQuantity><SalesAmount>{amount}</SalesAmount>
    </MerchandiseCodeLine></TransactionLine>"""


def _tax(taxable, collected):
    return f"""<TransactionLine status="normal"><TransactionTax>
     <TaxLevelID>101</TaxLevelID>
     <TaxableSalesAmount>{taxable}</TaxableSalesAmount>
     <TaxCollectedAmount>{collected}</TaxCollectedAmount>
    </TransactionTax></TransactionLine>"""


def _tender(amount, *, code="cash", change=False):
    flag = "yes" if change else "no"
    return f"""<TransactionLine status="normal"><TenderInfo>
     <Tender><TenderCode>{code}</TenderCode>
      <TenderSubCode>generic</TenderSubCode></Tender>
     <TenderAmount>{amount}</TenderAmount><ChangeFlag value="{flag}"/>
    </TenderInfo></TransactionLine>"""


DEPOSIT_START = f"{D} 12:48:02"


def _deposit(*, start=DEPOSIT_START, business_date=D, txn="1475"):
    """$40 prepaid on pump 8 plus a $2.00 cola ($0.16 tax): $42.16
    cash. Gross 42.00, Net = Grand = 42.16."""
    return _event(
        "SaleEvent", txn=txn, start=start, business_date=business_date,
        lines=_prepay("40") + _item("2.00") + _tax("2.00", "0.16")
        + _tender("42.16"),
        gross="42.00", net="42.16", tax="0.16",
    )


def _completion(*, tag="SaleEvent", start=f"{D} 13:02:10",
                business_date=D, link_start=DEPOSIT_START, txn="1481"):
    """The pump stopped at $30: the whole ticket again, the prepay
    line cancelled, a $30 FuelLine, the same $42.16 tendered and
    $10.00 handed back."""
    return _event(
        tag, txn=txn, start=start, business_date=business_date,
        link=("1", "1475", link_start),
        lines=_prepay("40", status="cancel") + _item("2.00")
        + _fuel("30", "10.718") + _tax("2.00", "0.16")
        + _tender("42.16") + _tender("-10.00", change=True),
        gross="32.00", net="32.16", tax="0.16",
    )


# A pump sale with a $2.06 promotion and a taxed $10 item, paid by
# card: Gross 60.73 is before the promotion, the lines (58.67) after.
PROMO_SALE = _event(
    "SaleEvent", txn="3001", start=f"{D} 09:15:00", business_date=D,
    lines=_item("10.00") + _fuel("48.67", "17.388", promotion="-2.06")
    + _tax("10.00", "0.83") + _tender("59.50", code="creditCards"),
    gross="60.73", net="59.50", tax="0.83",
)


def _parse(doc, name):
    ev = parse_pjr(doc)
    ev.source_file = name
    return ev


def _store(slug):
    from api.Modules.Tenancy.Models import Store
    s = Store(name=slug, slug=slug, email=f"{slug}@x.com", plan="basic")
    db.session.add(s)
    db.session.commit()
    return s.id


def _map_all(sid, *codes):
    from api.Modules.DayClose.Models import Department
    from api.Modules.PosImport.Models import PosMerchandiseMap
    dept = Department(store_id=sid, name=f"Everything {sid}")
    db.session.add(dept)
    db.session.flush()
    for code in codes:
        db.session.add(PosMerchandiseMap(
            store_id=sid, merchandise_code=code, department_id=int(dept.id),
        ))
    db.session.flush()


def _stage(sid, name, doc):
    return stage_journal_file(
        db.session, sid, filename=name, content=doc.encode("ISO-8859-1"),
    )


def _close(sid, day):
    from api.Modules.DayClose.Models import RegisterClose
    return (
        db.session.query(RegisterClose)
        .filter_by(store_id=sid, report_date=day, source="gilbarco")
        .one()
    )


def _hourly(sid, day):
    from api.Modules.DayClose.Models import HourlySale
    return {
        int(r.hour): int(r.amount_cents)
        for r in db.session.query(HourlySale)
        .filter_by(store_id=sid, report_date=day, source="gilbarco")
        .all()
        if r.amount_cents
    }


# ── 1. Tax ──────────────────────────────────────────────────


def test_net_amount_carries_tax_so_sales_take_it_off():
    """Net − Tax is the pre-tax sale after promotions: equal to the
    lines, so departments add up to gross_sales and tenders to
    gross_sales + tax."""
    ev = parse_pjr(PROMO_SALE)
    assert ev.net_cents == ev.grand_total_cents == 5950
    assert ev.sales_cents == 5867
    assert sum(i.amount_cents for i in ev.items) == ev.sales_cents
    # Gross is before the promotion — the wrong pre-tax figure.
    assert ev.gross_cents == 6073

    agg = aggregate_events([ev])[0]
    assert agg.net_sales_cents == 5867
    assert agg.tax_cents == 83
    assert sum(agg.departments.values()) == agg.net_sales_cents
    assert agg.card_cents == agg.net_sales_cents + agg.tax_cents


def test_commit_books_pre_tax_gross_sales_and_balances_tenders():
    with db_session():
        sid = _store("tax-once")
        _map_all(sid, "10", "1024")
        commit_business_day(
            db.session, sid, DAY,
            events=[_parse(PROMO_SALE, "PJR-promo.xml")], created_by=None,
        )
        db.session.commit()
        close = _close(sid, DAY)
        assert close.gross_sales_cents == 5867
        assert close.sales_tax_cents == 83
        # Tenders − (gross + tax): the tax used to land here twice.
        assert tender_variance_cents(close) == 0
        # The hourly chart is on the same pre-tax basis.
        assert _hourly(sid, DAY) == {9: 5867}


def test_refund_magnitude_is_pre_tax_too():
    ev = parse_pjr(_sale(amount="-5.00", tax_collected="-0.41",
                         tendered="-5.41", change="0"))
    ev.kind = "refund"
    agg = aggregate_events([ev])[0]
    assert agg.net_sales_cents == -500
    assert agg.tax_cents == -41


# ── 2. Prepaid fuel: parsing ────────────────────────────────


def test_parse_reads_the_prepay_link():
    deposit = parse_pjr(_deposit())
    completion = parse_pjr(_completion())
    assert deposit.has_fuel_prepay is True
    assert deposit.link_reason == ""
    assert deposit.is_prepay_deposit is True

    assert completion.link_reason == LINK_REASON_FUEL_PREPAY
    assert completion.linked_register_id == "1"
    assert completion.linked_transaction_id == "1475"
    assert completion.linked_started_at.isoformat() == "2025-03-04T12:48:02"
    # Its own prepay line is the cancelled one.
    assert completion.has_fuel_prepay is False
    assert completion.completes_prepay is True
    # The two halves share one key; a plain sale has none.
    assert completion.prepay_key == deposit.prepay_key == (
        "1475|2025-03-04T12:48:02"
    )
    assert parse_pjr(PROMO_SALE).prepay_key == ""


# ── 2. Prepaid fuel: one day ────────────────────────────────


def test_completion_supersedes_its_deposit_in_the_day_totals():
    deposit = _parse(_deposit(), "PJR-dep.xml")
    completion = _parse(_completion(), "PJR-comp.xml")
    [agg] = aggregate_events([deposit, completion])

    assert deposit.superseded is True
    assert deposit.superseded_by_file == "PJR-comp.xml"
    assert completion.superseded is False
    # The ticket once, as pumped: $2 cola + $30 fuel, $0.16 tax,
    # $32.16 net cash.
    assert counted([deposit, completion]) == 1
    assert agg.net_sales_cents == 3200
    assert agg.tax_cents == 16
    assert agg.cash_cents == 3216
    assert agg.departments == {"10": 200, "1024": 3000}


def test_commit_counts_a_prepaid_ticket_once_everywhere():
    """Closes, hourly buckets, item movement — and both tickets kept
    in the transaction store, the deposit marked."""
    from api.Modules.PosImport.Models import PosItemDaySale, PosTransaction
    with db_session():
        sid = _store("prepay-once")
        _map_all(sid, "10", "1024")
        _stage(sid, "PJR-dep.xml", _deposit())
        _stage(sid, "PJR-comp.xml", _completion())
        commit_business_day(
            db.session, sid, DAY,
            events=staged_events_for_day(db.session, sid, DAY),
            created_by=None,
        )
        db.session.commit()

        close = _close(sid, DAY)
        assert close.gross_sales_cents == 3200
        assert close.sales_tax_cents == 16
        assert close.cash_total_cents == 3216
        assert tender_variance_cents(close) == 0
        assert _hourly(sid, DAY) == {13: 3200}
        [cola] = db.session.query(PosItemDaySale).filter_by(store_id=sid).all()
        assert (cola.quantity, cola.amount_cents) == (1.0, 200)

        rows = {
            t.source_file: t
            for t in db.session.query(PosTransaction).filter_by(store_id=sid)
        }
        assert set(rows) == {"PJR-dep.xml", "PJR-comp.xml"}
        assert rows["PJR-dep.xml"].superseded is True
        assert rows["PJR-dep.xml"].superseded_by_file == "PJR-comp.xml"
        comp = rows["PJR-comp.xml"]
        assert comp.superseded is False
        assert comp.linked_reason == "fuelPrepay"
        assert comp.linked_register_id == "1"
        assert comp.linked_transaction_no == "1475"
        assert comp.linked_started_at.isoformat() == "2025-03-04T12:48:02"


def test_refund_completion_supersedes_a_refund_deposit():
    """Lottery cash paid out on a ticket that also took a prepay: a
    RefundEvent pair, treated exactly like a sale pair."""
    def ticket(txn, *, start, prepay_status, fuel, link=None):
        return _event(
            "RefundEvent", txn=txn, start=start, business_date=D, link=link,
            lines=_lotto_cash("-50.00") + _prepay("20", status=prepay_status)
            + fuel + _tender("-30.00", change=True),
            gross="-30.00", net="-30.00", tax="0",
        )
    deposit = _parse(ticket(
        "2001", start=f"{D} 15:00:00", prepay_status="normal", fuel="",
    ), "PJR-rdep.xml")
    completion = _parse(ticket(
        "2003", start=f"{D} 15:06:00", prepay_status="cancel",
        fuel=_fuel("20", "7.145"), link=("1", "2001", f"{D} 15:00:00"),
    ), "PJR-rcomp.xml")
    [agg] = aggregate_events([deposit, completion])
    assert deposit.superseded is True
    assert counted([deposit, completion]) == 1
    assert agg.net_sales_cents == -3000
    assert agg.cash_cents == -3000
    assert agg.departments == {"40": -5000, "1024": 2000}


def test_void_completion_hands_all_the_money_back():
    """Passport sometimes writes the completion as a VoidEvent with
    normal lines: the ticket was voided and the customer got ALL the
    money back (owner, 2026-12-16, P13). The void supersedes the
    deposit, and as a void counts nothing itself: no sale, no cash, no
    gallons anywhere."""
    deposit = _parse(_deposit(), "PJR-dep.xml")
    void = _parse(_completion(tag="VoidEvent"), "PJR-void.xml")
    assert void.kind == "void" and void.completes_prepay is False
    assert void.voids_prepay is True
    aggs = aggregate_events([deposit, void])
    assert deposit.superseded is True
    assert deposit.superseded_by_file == "PJR-void.xml"
    assert deposit.prepay_voided is True
    assert counted([deposit, void]) == 0
    assert sum(a.net_sales_cents for a in aggs) == 0
    assert sum(a.cash_cents for a in aggs) == 0


def test_a_sale_completion_wins_over_a_void_naming_the_same_deposit():
    """The pump's sale completion carries the ticket; a void naming the
    same deposit then changes nothing."""
    deposit = _parse(_deposit(), "PJR-dep.xml")
    void = _parse(
        _completion(tag="VoidEvent", txn="1479", start=f"{D} 13:00:00"),
        "PJR-void.xml",
    )
    sale = _parse(_completion(), "PJR-comp.xml")
    [agg] = aggregate_events([deposit, void, sale])
    assert deposit.superseded_by_file == "PJR-comp.xml"
    assert deposit.prepay_voided is False
    assert agg.net_sales_cents == 3200


def test_voided_prepay_counts_nowhere_once_booked(test_store_id):
    """Booked: the deposit and the void are both listed, flagged
    "prepay voided", and the day holds neither (no close, no hourly
    bucket, no fuel)."""
    from api.Modules.PosImport.Models import PosTransaction

    with db_session():
        sid = _store("prepay-voided")
        _map_all(sid, "10", "1024")
        _stage(sid, "PJR-dep.xml", _deposit())
        assert _hourly(sid, DAY) != {}
        _stage(sid, "PJR-void.xml", _completion(tag="VoidEvent"))
        # The live preview took the deposit back out.
        assert _hourly(sid, DAY) == {}
        _stage(sid, "PJR-other.xml", _sale(business_date=D, merch="10"))
        commit_business_day(
            db.session, sid, DAY,
            events=staged_events_for_day(db.session, sid, DAY),
            created_by=None,
        )
        db.session.commit()
        assert _close(sid, DAY).gross_sales_cents == 299
        rows = {
            t.source_file: t for t in
            db.session.query(PosTransaction).filter_by(store_id=sid)
        }
        assert rows["PJR-dep.xml"].superseded is True
        assert rows["PJR-dep.xml"].prepay_voided is True
        assert rows["PJR-void.xml"].prepay_voided is True
        assert rows["PJR-other.xml"].prepay_voided is False


def test_deposit_without_a_completion_still_counts():
    deposit = _parse(_deposit(), "PJR-dep.xml")
    [agg] = aggregate_events([deposit])
    assert deposit.superseded is False
    assert agg.net_sales_cents == 4200


def test_completion_whose_deposit_is_missing_counts_normally():
    """The deposit fell before the export started: the completion
    is the ticket."""
    [agg] = aggregate_events([_parse(_completion(), "PJR-comp.xml")])
    assert agg.net_sales_cents == 3200
    assert agg.cash_cents == 3216


def test_chained_completion_supersedes_the_completion_it_restates():
    """Passport can complete a prepay twice: the pump stops, then
    the change goes back on a second completion naming the first.
    The ticket still counts once, from the last one."""
    deposit = _parse(_deposit(), "PJR-dep.xml")
    first = _event(
        "SaleEvent", txn="1481", start=f"{D} 13:02:10", business_date=D,
        link=("1", "1475", DEPOSIT_START),
        lines=_prepay("40", status="cancel") + _item("2.00")
        + _fuel("30", "10.718") + _tax("2.00", "0.16") + _tender("42.16"),
        gross="32.00", net="32.16", tax="0.16",
    )
    second = _event(
        "SaleEvent", txn="1483", start=f"{D} 13:04:00", business_date=D,
        link=("1", "1481", f"{D} 13:02:10"),
        lines=_prepay("40", status="cancel") + _item("2.00")
        + _fuel("30", "10.718") + _tax("2.00", "0.16")
        + _tender("42.16") + _tender("-10.00", change=True),
        gross="32.00", net="32.16", tax="0.16",
    )
    events = [deposit, _parse(first, "PJR-1.xml"), _parse(second, "PJR-2.xml")]
    [agg] = aggregate_events(events)
    assert [e.superseded for e in events] == [True, True, False]
    assert events[1].superseded_by_file == "PJR-2.xml"
    assert counted(events) == 1
    assert agg.net_sales_cents == 3200
    assert agg.cash_cents == 3216


def test_reused_ticket_number_is_not_mistaken_for_the_deposit():
    """Passport reuses transaction numbers; only the full identity
    (register + number + start date and time) pairs two files."""
    other = _parse(_deposit(start=f"{D} 08:00:00"), "PJR-other.xml")
    completion = _parse(_completion(), "PJR-comp.xml")
    assert supersede_prepaid_deposits([other, completion]) == 0
    assert other.superseded is False


def test_supersede_is_idempotent():
    deposit = _parse(_deposit(), "PJR-dep.xml")
    completion = _parse(_completion(), "PJR-comp.xml")
    assert supersede_prepaid_deposits([deposit, completion]) == 1
    assert supersede_prepaid_deposits([deposit, completion]) == 0
    assert deposit.superseded is True


# ── Prepaid fuel: tickets that restate a deposit with no link ──
#
# Found in two stores' real exports (owner, 2026-11-20: book the
# real figure). Passport writes the deposit SUSPENDED; the ticket
# that cancels the prepay names no deposit at all, and the middle
# ticket of a three-ticket chain names it by its own start time.


def _cash_prepay(txn, start, *, pump="4", amount="30", status="normal",
                 suspended=True, extra="", tendered=None, change=None):
    """A prepay ticket paid cash: the prepay line (normal = the
    deposit, cancel = the cancelling ticket), optional items, the
    cash handed over and any change back."""
    money = tendered or amount
    lines = _prepay(amount, status=status, pump=pump) + extra + _tender(money)
    if change:
        lines += _tender(change, change=True)
    net = f"{float(money) + float(change or 0):.2f}"
    return _event(
        "SaleEvent", txn=txn, start=start, business_date=D,
        lines=lines, gross=net, net=net, tax="0", suspended=suspended,
    )


def test_cancelled_prepay_replaces_its_deposit():
    """$30 prepaid on pump 4, cancelled ($30 back), prepaid again and
    pumped: one $30 sale and $30 cash — not $60."""
    first = _parse(_cash_prepay("9913", f"{D} 11:35:52"), "PJR-1.xml")
    cancel = _parse(_cash_prepay(
        "9914", f"{D} 11:36:23", status="cancel", suspended=False,
        change="-30.00",
    ), "PJR-2.xml")
    again = _parse(_cash_prepay("9915", f"{D} 11:36:35"), "PJR-3.xml")
    pumped = _parse(_event(
        "SaleEvent", txn="9919", start=f"{D} 11:40:36", business_date=D,
        link=("1", "9915", f"{D} 11:36:35"),
        lines=_prepay("30", status="cancel", pump="4")
        + _fuel("30", "10.718") + _tender("30"),
        gross="30", net="30", tax="0",
    ), "PJR-4.xml")
    assert cancel.cancels_prepay is True
    assert first.cancels_prepay is False and pumped.cancels_prepay is False

    events = [first, cancel, again, pumped]
    [agg] = aggregate_events(events)
    assert [e.superseded for e in events] == [True, False, True, False]
    assert first.superseded_by_file == "PJR-2.xml"
    assert agg.net_sales_cents == 3000
    assert agg.cash_cents == 3000
    assert agg.departments == {"1024": 3000}


def test_cancelled_prepay_keeps_the_other_items_once():
    """$40 prepay plus a $2 cola; the prepay is cancelled and the $40
    handed back. The cola is the sale — once, in sales and in its
    department."""
    cola = _item("2.00")
    deposit = _parse(_cash_prepay(
        "1763", f"{D} 07:05:37", amount="40", extra=cola, tendered="42.00",
    ), "PJR-dep.xml")
    cancel = _parse(_cash_prepay(
        "1766", f"{D} 07:08:23", amount="40", status="cancel",
        suspended=False, extra=cola, tendered="42.00", change="-40.00",
    ), "PJR-cancel.xml")
    [agg] = aggregate_events([deposit, cancel])
    assert deposit.superseded is True
    assert counted([deposit, cancel]) == 1
    assert agg.net_sales_cents == 200
    assert agg.cash_cents == 200
    assert agg.departments == {"10": 200}


def test_cancel_written_as_a_refund_replaces_its_deposit():
    """$14 prepay with a $5 lottery cash on the ticket ($9 paid). The
    prepay is cancelled; the ticket now nets negative, so Passport
    writes the cancel as a REFUND: $9 tendered, $14 back. The real
    ticket is the $5 lottery cash, once."""
    deposit = _parse(_event(
        "SaleEvent", txn="3059", start=f"{D} 12:26:43", business_date=D,
        suspended=True,
        lines=_prepay("14", pump="1") + _lotto_cash("-5.00") + _tender("9"),
        gross="9", net="9", tax="0",
    ), "PJR-dep.xml")
    cancel = _parse(_event(
        "RefundEvent", txn="3062", start=f"{D} 12:28:50", business_date=D,
        lines=_prepay("14", status="cancel", pump="1") + _lotto_cash("-5.00")
        + _tender("9") + _tender("-14.00", change=True),
        gross="-5", net="-5", tax="0",
    ), "PJR-cancel.xml")
    assert cancel.kind == "refund" and cancel.cancels_prepay is True
    [agg] = aggregate_events([deposit, cancel])
    assert deposit.superseded is True
    assert agg.net_sales_cents == -500
    assert agg.cash_cents == -500
    assert agg.departments == {"40": -500}


@pytest.mark.parametrize("why, cancel_kwargs, cancel_txn_start", [
    ("another pump", {"pump": "5"}, f"{D} 11:36:23"),
    ("another amount", {"amount": "20"}, f"{D} 11:36:23"),
    ("other money", {"tendered": "50"}, f"{D} 11:36:23"),
    ("more than an hour later", {}, f"{D} 12:40:00"),
    ("before the deposit", {}, f"{D} 11:30:00"),
])
def test_cancel_that_does_not_restate_the_deposit_leaves_it(
    why, cancel_kwargs, cancel_txn_start,
):
    """Only a ticket that restates the deposit — same register, pump,
    amount and money, within the hour after it — replaces it."""
    deposit = _parse(_cash_prepay("9913", f"{D} 11:35:52"), "PJR-1.xml")
    kwargs = {"status": "cancel", "suspended": False, **cancel_kwargs}
    kwargs.setdefault("change", f"-{kwargs.get('tendered', kwargs.get('amount', '30'))}")
    cancel = _parse(_cash_prepay("9914", cancel_txn_start, **kwargs), "PJR-2.xml")
    supersede_prepaid_deposits([deposit, cancel])
    assert deposit.superseded is False, why


def test_cancel_on_another_register_leaves_the_deposit():
    deposit = _parse(_cash_prepay("9913", f"{D} 11:35:52"), "PJR-1.xml")
    cancel = _parse(_event(
        "SaleEvent", txn="9914", start=f"{D} 11:36:23", business_date=D,
        register="2",
        lines=_prepay("30", status="cancel", pump="4") + _tender("30")
        + _tender("-30.00", change=True),
        gross="0", net="0", tax="0",
    ), "PJR-2.xml")
    assert supersede_prepaid_deposits([deposit, cancel]) == 0


def test_a_deposit_that_is_not_suspended_is_not_paired_by_a_cancel():
    """Passport writes every deposit suspended; anything else is left
    as it was."""
    deposit = _parse(_cash_prepay("9913", f"{D} 11:35:52", suspended=False), "PJR-1.xml")
    cancel = _parse(_cash_prepay(
        "9914", f"{D} 11:36:23", status="cancel", suspended=False,
        change="-30.00",
    ), "PJR-2.xml")
    assert supersede_prepaid_deposits([deposit, cancel]) == 0


def test_one_cancel_replaces_only_the_latest_matching_deposit():
    """Two identical $30 prepays on pump 4, one cancel: it replaces
    the one just before it, the other still counts."""
    older = _parse(_cash_prepay("9910", f"{D} 11:20:00"), "PJR-0.xml")
    newer = _parse(_cash_prepay("9913", f"{D} 11:35:52"), "PJR-1.xml")
    cancel = _parse(_cash_prepay(
        "9914", f"{D} 11:36:23", status="cancel", suspended=False,
        change="-30.00",
    ), "PJR-2.xml")
    events = [older, newer, cancel]
    assert supersede_prepaid_deposits(events) == 1
    assert (older.superseded, newer.superseded) == (False, True)
    # A day's commit runs the matching three times: the cancel must
    # not move on to the older deposit once its own is replaced.
    assert supersede_prepaid_deposits(events) == 0
    assert supersede_prepaid_deposits(events) == 0
    assert (older.superseded, newer.superseded) == (False, True)
    [agg] = aggregate_events(events)
    assert agg.net_sales_cents == 3000  # the older $30 still counts


def test_chain_pairing_is_idempotent_too():
    """The own-time completion replaces one deposit, however often
    the matching runs, even with a second ticket of the same number
    within the hour."""
    twin = _parse(_event(
        "SaleEvent", txn="6844", start=f"{D} 15:20:00", business_date=D,
        suspended=True, lines=_prepay("100") + _tender("100"),
        gross="100", net="100", tax="0",
    ), "PJR-twin.xml")
    deposit = _parse(_event(
        "SaleEvent", txn="6844", start=f"{D} 15:57:39", business_date=D,
        suspended=True, lines=_prepay("100") + _tender("100"),
        gross="100", net="100", tax="0",
    ), "PJR-dep.xml")
    middle = _parse(_chain_middle(link_start=f"{D} 16:01:22"), "PJR-mid.xml")
    events = [twin, deposit, middle]
    assert supersede_prepaid_deposits(events) == 1
    assert supersede_prepaid_deposits(events) == 0
    assert (twin.superseded, deposit.superseded) == (False, True)


def _chain_middle(*, link_start):
    """The pump stopped at $27.34 on a $100 cash prepay; Passport
    wrote this completion suspended (change not yet handed back),
    naming the deposit with ``link_start`` as its start time."""
    return _event(
        "SaleEvent", txn="6846", start=f"{D} 16:01:22", business_date=D,
        link=("1", "6844", link_start), suspended=True,
        lines=_prepay("100", status="cancel") + _fuel("27.34", "10.685")
        + _tender("100"),
        gross="27.34", net="27.34", tax="0",
    )


def _chain_last():
    return _event(
        "SaleEvent", txn="6848", start=f"{D} 16:03:03", business_date=D,
        link=("1", "6846", f"{D} 16:01:22"),
        lines=_prepay("100", status="cancel") + _fuel("27.34", "10.685")
        + _tender("100") + _tender("-72.66", change=True),
        gross="27.34", net="27.34", tax="0",
    )


def test_chain_naming_the_deposit_by_its_own_time_counts_once():
    """$100 cash prepay, pumped $27.34, change given on a third
    ticket. The middle one names the deposit by its OWN start time;
    the sale is still $27.34 once, cash $27.34."""
    deposit = _parse(_event(
        "SaleEvent", txn="6844", start=f"{D} 15:57:39", business_date=D,
        suspended=True, lines=_prepay("100") + _tender("100"),
        gross="100", net="100", tax="0",
    ), "PJR-dep.xml")
    middle = _parse(_chain_middle(link_start=f"{D} 16:01:22"), "PJR-mid.xml")
    last = _parse(_chain_last(), "PJR-last.xml")
    events = [deposit, middle, last]
    [agg] = aggregate_events(events)
    assert [e.superseded for e in events] == [True, True, False]
    assert deposit.superseded_by_file == "PJR-mid.xml"
    assert counted(events) == 1
    assert agg.net_sales_cents == 2734
    assert agg.cash_cents == 2734


def test_own_time_link_never_reaches_a_reused_ticket_number():
    """Ticket 6844 from hours earlier is another sale: a completion
    naming 6844 by its own start time pairs only within the hour."""
    old = _parse(_event(
        "SaleEvent", txn="6844", start=f"{D} 09:00:00", business_date=D,
        suspended=True, lines=_prepay("100") + _tender("100"),
        gross="100", net="100", tax="0",
    ), "PJR-old.xml")
    middle = _parse(_chain_middle(link_start=f"{D} 16:01:22"), "PJR-mid.xml")
    assert supersede_prepaid_deposits([old, middle]) == 0
    assert old.superseded is False


def test_cancelled_prepay_is_booked_once_through_the_commit():
    """Staged files, booked day: the close, hourly chart and stored
    tickets all count the real $30, and the cancelled deposit is
    kept, marked, pointing at the ticket that replaced it."""
    from api.Modules.PosImport.Models import PosTransaction
    with db_session():
        sid = _store("prepay-cancel")
        _map_all(sid, "1024")
        _stage(sid, "PJR-1.xml", _cash_prepay("9913", f"{D} 11:35:52"))
        _stage(sid, "PJR-2.xml", _cash_prepay(
            "9914", f"{D} 11:36:23", status="cancel", suspended=False,
            change="-30.00",
        ))
        _stage(sid, "PJR-3.xml", _cash_prepay("9915", f"{D} 11:36:35"))
        _stage(sid, "PJR-4.xml", _event(
            "SaleEvent", txn="9919", start=f"{D} 11:40:36", business_date=D,
            link=("1", "9915", f"{D} 11:36:35"),
            lines=_prepay("30", status="cancel", pump="4")
            + _fuel("30", "10.718") + _tender("30"),
            gross="30", net="30", tax="0",
        ))
        commit_business_day(
            db.session, sid, DAY,
            events=staged_events_for_day(db.session, sid, DAY),
            created_by=None,
        )
        db.session.commit()

        close = _close(sid, DAY)
        assert close.gross_sales_cents == 3000
        assert close.cash_total_cents == 3000
        assert tender_variance_cents(close) == 0
        assert _hourly(sid, DAY) == {11: 3000}
        rows = {
            t.source_file: t
            for t in db.session.query(PosTransaction).filter_by(store_id=sid)
        }
        assert rows["PJR-1.xml"].superseded is True
        assert rows["PJR-1.xml"].superseded_by_file == "PJR-2.xml"
        assert rows["PJR-2.xml"].superseded is False


def test_commit_lets_one_cancel_replace_only_one_deposit():
    """Through the commit (which runs the matching three times): an
    earlier identical $30 prepay that nothing cancelled stays a
    sale."""
    with db_session():
        sid = _store("prepay-cancel-once")
        _map_all(sid, "1024")
        _stage(sid, "PJR-0.xml", _cash_prepay("9910", f"{D} 11:20:00"))
        _stage(sid, "PJR-1.xml", _cash_prepay("9913", f"{D} 11:35:52"))
        _stage(sid, "PJR-2.xml", _cash_prepay(
            "9914", f"{D} 11:36:23", status="cancel", suspended=False,
            change="-30.00",
        ))
        commit_business_day(
            db.session, sid, DAY,
            events=staged_events_for_day(db.session, sid, DAY),
            created_by=None,
        )
        db.session.commit()
        close = _close(sid, DAY)
        assert close.gross_sales_cents == 3000
        assert close.cash_total_cents == 3000


# ── 2. Prepaid fuel: across business days ──────────────────


def _cross_day_completion():
    # Rung at 22:45 on D, the site closed the day at 22:50, the pump
    # stopped at 22:58 — Passport books the completion to D + 1.
    return _completion(start=f"{D} 22:58:00", business_date=D2,
                       link_start=f"{D} 22:45:00")


def _cross_day_deposit():
    return _deposit(start=f"{D} 22:45:00")


def test_staging_keys_both_halves_of_a_prepaid_ticket():
    from api.Modules.PosImport.Models import PosJournalFile
    with db_session():
        sid = _store("prepay-key")
        _stage(sid, "PJR-dep.xml", _cross_day_deposit())
        _stage(sid, "PJR-comp.xml", _cross_day_completion())
        _stage(sid, "PJR-sale.xml", _sale(business_date=D))
        keys = {
            f.filename: f.prepay_key
            for f in db.session.query(PosJournalFile).filter_by(store_id=sid)
        }
        assert keys == {
            "PJR-dep.xml": "1475|2025-03-04T22:45:00",
            "PJR-comp.xml": "1475|2025-03-04T22:45:00",
            "PJR-sale.xml": "",
        }


def test_commit_finds_a_completion_staged_on_the_next_day():
    with db_session():
        sid = _store("prepay-next-day")
        _map_all(sid, "10", "17", "1024")
        _stage(sid, "PJR-dep.xml", _cross_day_deposit())
        _stage(sid, "PJR-sale.xml", _sale(business_date=D))
        _stage(sid, "PJR-comp.xml", _cross_day_completion())

        commit_business_day(
            db.session, sid, DAY,
            events=staged_events_for_day(db.session, sid, DAY),
            created_by=None,
        )
        commit_business_day(
            db.session, sid, DAY2,
            events=staged_events_for_day(db.session, sid, DAY2),
            created_by=None,
        )
        db.session.commit()
        # D keeps only the ice bag; the prepaid ticket lands on D + 1.
        assert _close(sid, DAY).gross_sales_cents == 299
        assert _close(sid, DAY2).gross_sales_cents == 3200


def _events(*docs):
    """Parsed events with file names, as the staged files carry them."""
    events = []
    for i, doc in enumerate(docs):
        event = parse_pjr(doc.encode("ISO-8859-1"))
        event.source_file = f"PJR{i:04}.xml"
        events.append(event)
    return events


def test_one_set_of_events_holding_both_days_pairs_them():
    events = _events(
        _cross_day_deposit(), _sale(business_date=D), _cross_day_completion(),
    )
    by_day = {a.business_date: a for a in aggregate_events(events)}
    assert by_day[DAY].net_sales_cents == 299
    assert by_day[DAY2].net_sales_cents == 3200


# ── 2. Prepaid fuel: the site agent ────────────────────────


def test_live_hourly_counts_a_prepaid_ticket_once_in_either_order():
    with db_session():
        sid = _store("prepay-live")
        _stage(sid, "PJR-dep.xml", _deposit())
        assert _hourly(sid, DAY) == {12: 4200}
        _stage(sid, "PJR-comp.xml", _completion())
        assert _hourly(sid, DAY) == {13: 3200}

        sid2 = _store("prepay-live-reversed")
        _stage(sid2, "PJR-comp.xml", _completion())
        _stage(sid2, "PJR-dep.xml", _deposit())
        assert _hourly(sid2, DAY) == {13: 3200}


def _period_header(doc, begin="22:51:54"):
    """The header as on real files: BeginTime is the report period's
    start (the day close), not the event's time as ``_doc`` writes."""
    return re.sub(
        r"<BeginTime>[^<]*</BeginTime>", f"<BeginTime>{begin}</BeginTime>",
        doc,
    )


def test_hourly_reads_each_half_by_its_own_start_not_the_period():
    """Both halves carry the same period header; the deposit (12:48)
    and its completion (13:02) still land in their own hours, live
    and when the commit rebuilds the day."""
    with db_session():
        sid = _store("prepay-period-header")
        _map_all(sid, "10", "1024")
        _stage(sid, "PJR-dep.xml", _period_header(_deposit()))
        assert _hourly(sid, DAY) == {12: 4200}
        _stage(sid, "PJR-comp.xml", _period_header(_completion()))
        assert _hourly(sid, DAY) == {13: 3200}

        commit_business_day(
            db.session, sid, DAY,
            events=staged_events_for_day(db.session, sid, DAY),
            created_by=None,
        )
        db.session.commit()
        assert _hourly(sid, DAY) == {13: 3200}


def test_completion_after_the_day_was_booked_rebooks_it(client, test_store_id):
    """Auto-commit books D the moment D + 1's first file lands — here
    before the pump stopped. The completion then re-books D without
    the deposit; D + 1 counts the ticket when it is booked."""
    from api.Modules.Audit.Models import OperatorAuditLog
    from api.Modules.PosImport.Models import PosTransaction

    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    key = _issue_key(client, h)["key"]
    dept = _mk_department(client, h, "Everything")
    _map_codes(client, h, {"10": dept["id"], "17": dept["id"],
                           "1024": dept["id"]})

    assert _agent_upload(client, key, "P-001.xml", _cross_day_deposit()).status_code == 200
    _agent_upload(client, key, "P-002.xml", _sale(business_date=D))
    # First D + 1 file: D rolls and auto-books with the deposit.
    _agent_upload(client, key, "P-003.xml", _sale(business_date=D2))
    with db_session():
        assert _close(test_store_id, DAY).gross_sales_cents == 4200 + 299

    resp = _agent_upload(client, key, "P-004.xml", _cross_day_completion())
    assert resp.status_code == 200, resp.text
    with db_session():
        close = _close(test_store_id, DAY)
        assert close.gross_sales_cents == 299
        assert tender_variance_cents(close) == 0
        deposit = (
            db.session.query(PosTransaction)
            .filter_by(store_id=test_store_id, source_file="P-001.xml").one()
        )
        assert deposit.superseded is True
        assert deposit.superseded_by_file == "P-004.xml"
        audit = (
            db.session.query(OperatorAuditLog)
            .filter_by(store_id=test_store_id, target_id=D,
                       action="commit_pos_import_auto")
            .order_by(OperatorAuditLog.id)
            .all()
        )
        assert len(audit) == 2
        assert "re-booked" in audit[-1].summary

    with db_session():
        commit_business_day(
            db.session, test_store_id, DAY2,
            events=staged_events_for_day(db.session, test_store_id, DAY2),
            created_by=None,
        )
        db.session.commit()
        assert _close(test_store_id, DAY2).gross_sales_cents == 299 + 3200


def test_rebook_is_refused_when_the_day_holds_upload_only_tickets():
    """A day booked from an old manual upload (or whose files were
    deleted on the Developer tab) holds tickets that are not staged;
    re-booking from staged files would drop them."""
    with db_session():
        sid = _store("prepay-rebook-refused")
        _map_all(sid, "10", "17", "1024")
        _stage(sid, "PJR-dep.xml", _cross_day_deposit())
        [unstaged] = _events(_sale(business_date=D))
        unstaged.source_file = "upload-0123456789abcdef.xml"
        commit_business_day(
            db.session, sid, DAY,
            events=staged_events_for_day(db.session, sid, DAY) + [unstaged],
            created_by=None,
        )
        result = _stage(sid, "PJR-comp.xml", _cross_day_completion())
        assert result.rebook_days == [DAY]
        assert rebook_for_late_completion(db.session, sid, DAY) is None
        db.session.commit()
        assert _close(sid, DAY).gross_sales_cents == 4200 + 299


def _closes_of(sid):
    from api.Modules.DayClose.Models import RegisterClose
    return db.session.query(RegisterClose).filter_by(store_id=sid).count()


def test_no_rebook_when_the_deposit_day_is_not_booked():
    with db_session():
        sid = _store("prepay-no-rebook")
        _stage(sid, "PJR-dep.xml", _cross_day_deposit())
        _stage(sid, "PJR-comp.xml", _cross_day_completion())
        assert rebook_for_late_completion(db.session, sid, DAY) is None
        assert _closes_of(sid) == 0


# ── 2. Prepaid fuel: the transaction viewer ────────────────


@pytest.fixture()
def booked_pair(test_store_id):
    with db_session():
        _map_all(test_store_id, "10", "1024")
        _stage(test_store_id, "PJR-dep.xml", _deposit())
        _stage(test_store_id, "PJR-comp.xml", _completion())
        commit_business_day(
            db.session, test_store_id, DAY,
            events=staged_events_for_day(db.session, test_store_id, DAY),
            created_by=None,
        )
        db.session.commit()
        from api.Modules.PosImport.Models import PosTransaction
        return {
            t.source_file: int(t.id)
            for t in db.session.query(PosTransaction)
            .filter_by(store_id=test_store_id)
        }


def test_viewer_lists_the_deposit_flagged_and_out_of_the_total(
    client, test_store_id, booked_pair,
):
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    resp = client.get(
        f"/api/v2/posimport/transactions?start={D}&end={D}", headers=h,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    flags = {r["id"]: r["superseded"] for r in body["rows"]}
    assert flags == {
        booked_pair["PJR-dep.xml"]: True, booked_pair["PJR-comp.xml"]: False,
    }
    assert body["total"] == 2
    # $32.16 rung once — not $74.32.
    assert body["total_grand"] == pytest.approx(32.16)


def test_viewer_detail_links_the_two_halves(client, test_store_id, booked_pair):
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    dep = client.get(
        f"/api/v2/posimport/transactions/{booked_pair['PJR-dep.xml']}",
        headers=h,
    ).json()["transaction"]
    assert dep["superseded"] is True
    assert dep["superseded_by_id"] == booked_pair["PJR-comp.xml"]
    assert dep["linked_id"] is None

    comp = client.get(
        f"/api/v2/posimport/transactions/{booked_pair['PJR-comp.xml']}",
        headers=h,
    ).json()["transaction"]
    assert comp["superseded"] is False
    assert comp["superseded_by_id"] is None
    assert comp["linked_reason"] == "fuelPrepay"
    assert comp["linked_transaction_no"] == "1475"
    assert comp["linked_id"] == booked_pair["PJR-dep.xml"]
