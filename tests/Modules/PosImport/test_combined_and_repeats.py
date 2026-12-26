"""Register files: combined files, the same transaction twice, and
what a ticket shows when it is opened (owner, 2026-12-16).

* **Combined files (CPJR).** Passport's "Combine PJR" option writes
  many events into one file. Every event is its own transaction
  (``<file>``, ``<file>#2``, ``<file>#3``…), booked once; a re-sent
  file changes nothing.
* **P11 — the same transaction twice.** A second file bringing a
  transaction already staged (same transaction number and
  event start) is never counted. Identical content is just "sent
  before"; other content is flagged and shown on the Developer tab.
* **P12 / P7 / card brand.** A line's promotion and price override,
  the ticket's loyalty program (a ``loyaltyOffer`` tender is its
  reward) and each card tender's brand are stored and returned by the
  ticket's detail. Display data only: no money total changes.

Fixtures are SYNTHETIC, shaped like real Passport 22.01 files — no
store data in the repo.
"""
from datetime import date

import pytest

from api.Modules.PosImport.Models import (
    PosJournalEvent, PosTransaction, PosTransactionLine, PosTransactionTender,
)
from api.Modules.PosImport.Services import (
    commit_business_day, parse_pjr_events, stage_journal_file,
    staged_events_for_day,
)
from api.Modules.PosImport.Services.agent import (
    redate_one_old_day, staged_events_with_prepay_keys,
)
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.Developer.test_developer_files import _impersonate

D = "2025-06-10"
D2 = "2025-06-11"
DAY = date(2025, 6, 10)
DAY2 = date(2025, 6, 11)

_LOYALTY = """<Extension><LoyaltyInfo>
     <LoyaltyID>XXXXXX0000</LoyaltyID>
     <LoyaltyEntryMethod>manual</LoyaltyEntryMethod>
     <LoyaltyProgramName>{name}</LoyaltyProgramName>
    </LoyaltyInfo></Extension>"""


def _wrap(*events: str, header_loyalty: str = "") -> bytes:
    header_ext = _LOYALTY.format(name=header_loyalty) if header_loyalty else ""
    return f"""<?xml version ="1.0" encoding="ISO-8859-1" standalone="no"?>
 <NAXML-POSJournal version="3.4" release="3.4.0">
  <TransmissionHeader><StoreLocationID>1</StoreLocationID></TransmissionHeader>
  <JournalReport>
   <JournalHeader><BeginDate>{D}</BeginDate><BeginTime>22:50:00</BeginTime>
    {header_ext}</JournalHeader>
   {"".join(events)}
  </JournalReport>
 </NAXML-POSJournal>""".encode("ISO-8859-1")


def _item(amount, *, regular="", promo="", override="", code="049000000443",
          merch="10", desc="COLA 20OZ"):
    promo_xml = (
        f"""<Promotion><PromotionID>13937</PromotionID>
         <PromotionReason>managerPromotion</PromotionReason>
         <PromotionAmount>{promo}</PromotionAmount></Promotion>"""
        if promo else ""
    )
    override_xml = (
        f"""<PriceOverride><PriceOverridePrice>{override}</PriceOverridePrice>
         <PriceOverrideApproverID/>
         <PriceOverrideReason>managerPromotion</PriceOverrideReason>
        </PriceOverride>"""
        if override else ""
    )
    return f"""<TransactionLine status="normal"><ItemLine>
     <ItemCode><POSCodeFormat format="upcA"></POSCodeFormat>
      <POSCode>{code}</POSCode></ItemCode>
     <Description>{desc}</Description>
     <EntryMethod method="scan"></EntryMethod>
     <ActualSalesPrice>{amount}</ActualSalesPrice>
     <MerchandiseCode>{merch}</MerchandiseCode>
     <SellingUnits>1</SellingUnits>
     {promo_xml}
     <RegularSellPrice>{regular or amount}</RegularSellPrice>
     {override_xml}
     <SalesQuantity>1</SalesQuantity>
     <SalesAmount>{amount}</SalesAmount>
    </ItemLine></TransactionLine>"""


def _fuel(amount, *, loyalty=""):
    promo = (
        f"""<Promotion><PromotionID type="10000001">CHEVRON</PromotionID>
         <PromotionReason>loyaltyDiscount</PromotionReason>
         <PromotionAmount>{loyalty}</PromotionAmount>
         <ProgramName>ChevronTexacoRewards</ProgramName></Promotion>"""
        if loyalty else ""
    )
    return f"""<TransactionLine status="normal"><FuelLine>
     <FuelGradeID>001</FuelGradeID><FuelPositionID>4</FuelPositionID>
     <Description>UNLD</Description>
     <ActualSalesPrice>2.699</ActualSalesPrice>
     <MerchandiseCode>1024</MerchandiseCode>
     {promo}
     <RegularSellPrice>2.799</RegularSellPrice>
     <SalesQuantity>14.82</SalesQuantity>
     <SalesAmount>{amount}</SalesAmount>
    </FuelLine></TransactionLine>"""


def _tender(amount, *, code="cash", brand=""):
    card = (
        f"""<Authorization><ProviderID>{brand}</ProviderID>
         <AuthorizedChargeAmount>{amount}</AuthorizedChargeAmount></Authorization>
        <AccountInfo><AccountID>XXXXXXXXXXXX1234</AccountID>
         <AccountName>{brand}</AccountName>
         <AccountFirstName>PAT</AccountFirstName></AccountInfo>"""
        if brand else ""
    )
    return f"""<TransactionLine status="normal"><TenderInfo>
     <Tender><TenderCode>{code}</TenderCode>
      <TenderSubCode>generic</TenderSubCode></Tender>
     <TenderAmount>{amount}</TenderAmount><ChangeFlag value="no"/>
     {card}
    </TenderInfo></TransactionLine>"""


def _sale(txn, clock, lines, total, *, day=D, register="1", loyalty=""):
    """A SaleEvent of no tax: its lines add up to ``total``."""
    ext = _LOYALTY.format(name=loyalty) if loyalty else ""
    return f"""<SaleEvent>
    <EventSequenceID>1</EventSequenceID>
    <CashierID>91</CashierID>
    <RegisterID>{register}</RegisterID>
    <TillID>1310</TillID>
    <OutsideSalesFlag value="no"/>
    <TransactionID>{txn}</TransactionID>
    <EventStartDate>{day}</EventStartDate>
    <EventStartTime>{clock}</EventStartTime>
    <EventEndDate>{day}</EventEndDate>
    <EventEndTime>{clock}</EventEndTime>
    <BusinessDate>{day}</BusinessDate>
    <TransactionDetailGroup>{lines}</TransactionDetailGroup>
    <TransactionSummary>
     <TransactionTotalGrossAmount>{total}</TransactionTotalGrossAmount>
     <TransactionTotalNetAmount>{total}</TransactionTotalNetAmount>
     <TransactionTotalTaxNetAmount>0</TransactionTotalTaxNetAmount>
     <TransactionTotalGrandAmount direction="Collected">{total}</TransactionTotalGrandAmount>
    </TransactionSummary>
    {ext}
   </SaleEvent>"""


def _plain(txn, clock, amount="3.00", *, day=D):
    return _sale(txn, clock, _item(amount) + _tender(amount), amount, day=day)


def _map(sid):
    """Departments "10" and "1024" mapped (those not mapped yet)."""
    from api.Modules.DayClose.Models import Department
    from api.Modules.PosImport.Models import PosMerchandiseMap
    have = {
        m.merchandise_code for m in
        db.session.query(PosMerchandiseMap).filter_by(store_id=sid)
    }
    dept = Department(store_id=sid, name=f"All {sid} {len(have)}")
    db.session.add(dept)
    db.session.flush()
    for code in ("10", "1024"):
        if code not in have:
            db.session.add(PosMerchandiseMap(
                store_id=sid, merchandise_code=code,
                department_id=int(dept.id),
            ))
    db.session.commit()


def _store(slug):
    from api.Modules.Tenancy.Models import Store
    s = Store(name=slug, slug=slug, email=f"{slug}@x.com", plan="basic")
    db.session.add(s)
    db.session.commit()
    _map(int(s.id))
    return int(s.id)


def _stage(sid, name, content):
    return stage_journal_file(db.session, sid, filename=name, content=content)


def _book(sid, day=DAY):
    commit_business_day(
        db.session, sid, day,
        events=staged_events_for_day(db.session, sid, day), created_by=None,
    )
    db.session.commit()


def _gross(sid, day=DAY):
    from api.Modules.DayClose.Models import RegisterClose
    return sum(
        int(r.gross_sales_cents) for r in db.session.query(RegisterClose)
        .filter_by(store_id=sid, source="gilbarco")
    )


def _txns(sid):
    return {
        t.source_file: t for t in
        db.session.query(PosTransaction).filter_by(store_id=sid)
    }


# ── Combined files ─────────────────────────────────────────


def test_parse_reads_every_event_of_a_combined_file():
    events = parse_pjr_events(_wrap(
        _plain("101", "08:00:00"), _plain("102", "08:05:00"),
        _plain("103", "08:10:00"),
    ))
    assert [e.transaction_id for e in events] == ["101", "102", "103"]


def test_a_combined_file_books_every_event_once():
    with db_session():
        sid = _store("cpjr-three")
        doc = _wrap(
            _plain("101", "08:00:00", "1.00"),
            _plain("102", "08:05:00", "2.00"),
            _plain("103", "08:10:00", "4.00"),
        )
        result = _stage(sid, "CPJR-1.xml", doc)
        assert result.file.event_kind == "combined"
        assert result.file.business_date == DAY
        _book(sid)
        rows = _txns(sid)
        assert set(rows) == {"CPJR-1.xml", "CPJR-1.xml#2", "CPJR-1.xml#3"}
        assert _gross(sid) == 700

        # Re-sent under the same name: a duplicate, nothing changes.
        assert _stage(sid, "CPJR-1.xml", doc).duplicate is True
        # Booked again: the same three, the same total.
        _book(sid)
        assert len(_txns(sid)) == 3
        assert _gross(sid) == 700


def test_a_one_event_file_keeps_its_own_name():
    with db_session():
        sid = _store("cpjr-one")
        _stage(sid, "PJR-1.xml", _wrap(_plain("101", "08:00:00")))
        _book(sid)
        assert set(_txns(sid)) == {"PJR-1.xml"}


def test_a_combined_file_across_a_day_close_books_each_day():
    with db_session():
        sid = _store("cpjr-two-days")
        _stage(sid, "CPJR-1.xml", _wrap(
            _plain("101", "22:40:00", "1.00", day=D),
            _plain("1", "23:10:00", "2.00", day=D2),
        ))
        assert staged_events_with_prepay_keys(db.session, sid, []) == []
        day1 = staged_events_for_day(db.session, sid, DAY)
        day2 = staged_events_for_day(db.session, sid, DAY2)
        assert [e.source_file for e in day1] == ["CPJR-1.xml"]
        assert [e.source_file for e in day2] == ["CPJR-1.xml#2"]


# ── P11: the same transaction twice ────────────────────────


def test_the_same_transaction_resent_under_a_new_name_counts_once():
    with db_session():
        sid = _store("repeat-same")
        _stage(sid, "PJR-a.xml", _wrap(_plain("101", "08:00:00", "5.00")))
        again = _stage(sid, "PJR-b.xml", _wrap(_plain("101", "08:00:00", "5.00")))
        assert again.repeats == 1 and again.differing == 0
        _book(sid)
        assert set(_txns(sid)) == {"PJR-a.xml"}
        assert _gross(sid) == 500
        row = db.session.query(PosJournalEvent).filter_by(
            store_id=sid, source_file="PJR-b.xml",
        ).one()
        assert row.repeat_of == "PJR-a.xml" and row.repeat_differs is False


def test_other_content_is_flagged_and_never_counted():
    with db_session():
        sid = _store("repeat-differs")
        _stage(sid, "PJR-a.xml", _wrap(_plain("101", "08:00:00", "20.00")))
        again = _stage(sid, "PJR-b.xml", _wrap(_plain("101", "08:00:00", "25.00")))
        assert again.repeats == 1 and again.differing == 1
        _book(sid)
        assert set(_txns(sid)) == {"PJR-a.xml"}
        assert _gross(sid) == 2000


def test_a_repeat_of_a_file_booked_before_the_index_is_found():
    """Files staged before events were indexed have no index row: the
    booked transaction (same number and start, same business day) is found."""
    with db_session():
        sid = _store("repeat-old")
        _stage(sid, "PJR-a.xml", _wrap(_plain("101", "08:00:00", "20.00")))
        _book(sid)
        db.session.query(PosJournalEvent).filter_by(store_id=sid).delete()
        db.session.commit()
        again = _stage(sid, "PJR-b.xml", _wrap(_plain("101", "08:00:00", "25.00")))
        assert again.repeats == 1 and again.differing == 1
        # A late file of a booked day would re-book it; a repeat never
        # marks the day.
        assert again.late_days == []
        _book(sid)
        assert set(_txns(sid)) == {"PJR-a.xml"}
        assert _gross(sid) == 2000


@pytest.mark.parametrize(("txn", "clock", "register", "counts"), [
    ("101", "08:00:00", "2", 1),   # the register makes no difference
    ("101", "08:00:01", "1", 2),   # the number comes again later
    ("102", "08:00:00", "1", 2),   # two begin in the same second
])
def test_a_transaction_is_its_number_and_its_start_to_the_second(
    txn, clock, register, counts,
):
    """Owner, 2026-12-26: "transaction id + date + time even second"."""
    lines = _item("3.00") + _tender("3.00")
    with db_session():
        sid = _store(f"key-{txn}-{clock[-2:]}-{register}")
        _stage(sid, "PJR-a.xml", _wrap(_plain("101", "08:00:00")))
        again = _stage(sid, "PJR-b.xml", _wrap(
            _sale(txn, clock, lines, "3.00", register=register)))
        assert again.repeats == 2 - counts
        _book(sid)
        assert len(_txns(sid)) == counts
        assert _gross(sid) == 300 * counts


def test_a_repeat_inside_one_combined_file_counts_once():
    with db_session():
        sid = _store("repeat-in-file")
        result = _stage(sid, "CPJR-1.xml", _wrap(
            _plain("101", "08:00:00", "1.00"),
            _plain("101", "08:00:00", "1.00"),
        ))
        assert result.repeats == 1
        _book(sid)
        assert set(_txns(sid)) == {"CPJR-1.xml"}
        assert _gross(sid) == 100


def test_the_developer_tab_shows_a_repeat_with_other_content(
    client, test_store_id,
):
    from tests._unique import unique
    stamp = unique()
    first, second, same = (
        f"PJR-first-{stamp}.xml", f"PJR-second-{stamp}.xml",
        f"PJR-same-{stamp}.xml",
    )
    txn = str(stamp % 100000)
    with db_session():
        a = int(_stage(test_store_id, first, _wrap(
            _plain(txn, "09:00:00", "20.00"))).file.id)
        b = int(_stage(test_store_id, second, _wrap(
            _plain(txn, "09:00:00", "25.00"))).file.id)
        c = int(_stage(test_store_id, same, _wrap(
            _plain(txn, "09:00:00", "20.00"))).file.id)
        db.session.commit()
    headers = _impersonate(client, test_store_id)

    resp = client.get(
        "/api/v2/developer/files?status=different&per_page=100",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    rows = {r["id"]: r for r in body["rows"]}
    assert b in rows and a not in rows and c not in rows
    assert rows[b]["repeat"] == "different"
    assert rows[b]["repeat_of_id"] == a
    assert rows[b]["repeat_of_file"] == first
    assert body["summary"]["different_content"] >= 1

    every = client.get(
        "/api/v2/developer/files?status=imported&per_page=100",
        headers=headers,
    ).json()["rows"]
    by_id = {r["id"]: r for r in every}
    assert by_id[c]["repeat"] == "same"
    assert by_id[a]["repeat"] == ""

    detail = client.get(f"/api/v2/developer/files/{b}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["same_transaction"] == [
        {"id": a, "filename": first, "role": "first", "differs": True},
    ]
    first_page = client.get(
        f"/api/v2/developer/files/{a}", headers=headers,
    ).json()
    assert {
        (r["id"], r["role"], r["differs"])
        for r in first_page["same_transaction"]
    } == {(b, "repeat", True), (c, "repeat", False)}


def test_deleting_files_takes_their_index_rows(client, test_store_id):
    """A booked day's files deleted on the Developer tab leave no index
    rows behind (SQLite enforces no cascade)."""
    from api.Modules.Developer.Services import delete_files
    with db_session():
        sid = _store("repeat-delete")
        _stage(sid, "PJR-a.xml", _wrap(_plain("101", "08:00:00")))
        _book(sid)
        _stage(sid, "PJR-z.xml", _wrap(_plain("1", "08:00:00", day=D2)))
        delete_files(db.session, sid, DAY, DAY)
        db.session.commit()
        names = {
            r.source_file for r in
            db.session.query(PosJournalEvent).filter_by(store_id=sid)
        }
        assert names == {"PJR-z.xml"}


# ── P12 / P7 / card brand: the ticket's detail ─────────────


def _detail_ticket():
    """$2.99 cola (shelf $3.49, keyed at $2.99), a $4.00 juice with a
    $2.98 manager promotion, $40 of fuel with a $1.48 Chevron Rewards
    discount; paid $1.00 Cartzie reward, $45.99 AMEX. The JournalHeader
    names another program — never read."""
    lines = (
        _item("2.99", regular="3.49", override="2.99", desc="COLA")
        + _item("4.00", regular="3.49", promo="-2.98", desc="JUICE",
                code="898999012698")
        + _fuel("40.00", loyalty="-1.48")
        + _tender("1.00", code="loyaltyOffer")
        + _tender("45.99", code="creditCards", brand="AMEX")
    )
    return _wrap(
        _sale("555", "07:25:35", lines, "46.99", loyalty="CARTZIE"),
        header_loyalty="CHEVRON REWARDS",
    )


def test_promotion_override_loyalty_and_card_brand_are_stored():
    with db_session():
        sid = _store("detail-store")
        _stage(sid, "PJR-d.xml", _detail_ticket())
        _book(sid)
        txn = _txns(sid)["PJR-d.xml"]
        assert txn.loyalty_program == "CARTZIE"
        lines = {
            l.description: l for l in
            db.session.query(PosTransactionLine).filter_by(transaction_id=txn.id)
        }
        assert lines["COLA"].price_override_cents == 299
        assert lines["COLA"].price_override_reason == "managerPromotion"
        assert lines["COLA"].promotion_cents is None
        assert lines["JUICE"].promotion_cents == -298
        assert lines["JUICE"].promotion_reason == "managerPromotion"
        assert lines["JUICE"].promotion_id == "13937"
        assert lines["JUICE"].price_override_cents is None
        assert lines["UNLD"].promotion_reason == "loyaltyDiscount"
        assert lines["UNLD"].promotion_cents == -148
        tenders = {
            t.code: t for t in
            db.session.query(PosTransactionTender).filter_by(transaction_id=txn.id)
        }
        assert tenders["creditCards"].card_brand == "AMEX"
        assert tenders["loyaltyOffer"].card_brand is None
        # Lines stay net: the money is exactly the ticket's.
        assert _gross(sid) == 4699


def test_the_detail_route_returns_them(client, test_store_id):
    from tests._unique import unique
    name = f"PJR-detail-{unique()}.xml"
    with db_session():
        sid = test_store_id
        _map(sid)
        _stage(sid, name, _detail_ticket())
        _book(sid)
        txn_id = int(_txns(sid)[name].id)
    token = login_admin(client, sid)
    resp = client.get(
        f"/api/v2/posimport/transactions/{txn_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    tx = resp.json()["transaction"]
    assert tx["loyalty_program"] == "CARTZIE"
    assert tx["prepay_voided"] is False
    lines = {l["description"]: l for l in tx["lines"]}
    assert lines["COLA"]["price_override"] == 2.99
    assert lines["COLA"]["regular_price"] == 3.49
    assert lines["JUICE"]["promotion"] == -2.98
    assert lines["JUICE"]["promotion_reason"] == "managerPromotion"
    assert lines["JUICE"]["price_override"] is None
    tenders = {t["code"]: t for t in tx["tenders"]}
    assert tenders["creditCards"]["card_brand"] == "AMEX"
    assert tenders["loyaltyOffer"]["card_brand"] == ""


def test_old_days_rebook_and_pick_up_the_new_columns():
    """A day booked before (its rows without the new columns, marked
    "not dated by its period" by the migration) is booked again by the
    re-booking lane and gets them."""
    with db_session():
        sid = _store("detail-rebook")
        _stage(sid, "PJR-d.xml", _detail_ticket())
        _book(sid)
        db.session.query(PosTransactionTender).filter_by(store_id=sid).update(
            {PosTransactionTender.card_brand: None},
        )
        db.session.query(PosTransaction).filter_by(store_id=sid).update(
            {PosTransaction.loyalty_program: None,
             PosTransaction.dated_by_period: False},
        )
        # Received long ago: not a day still receiving files.
        from datetime import timedelta
        from api.Core.Clock import utc_now
        from api.Modules.PosImport.Models import PosJournalFile
        db.session.query(PosJournalFile).filter_by(store_id=sid).update(
            {PosJournalFile.received_at: utc_now() - timedelta(hours=1)},
        )
        db.session.commit()
        assert redate_one_old_day(db.session, sid) == DAY
        db.session.commit()
        txn = _txns(sid)["PJR-d.xml"]
        assert txn.loyalty_program == "CARTZIE"
        assert {
            t.card_brand for t in
            db.session.query(PosTransactionTender).filter_by(transaction_id=txn.id)
        } == {"AMEX", None}
