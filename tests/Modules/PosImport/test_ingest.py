"""PosImport booking (P1-9 PR2): aggregation, mapping gate, commit.

Synthetic NAXML fixtures only (see test_naxml). Files reach the
server one way since the Register import page went (owner,
2026-12-16): DineroBook Manager stages each one, and a business day
is booked from its staged files by ``commit_business_day``. The
invariants under test:

  * a day's events aggregate per (day, register), outside sales
    grouped under "Pay at pump", and the unmapped merchandise codes
    are listed,
  * booking is refused while any seen code is unmapped,
  * booking writes the business day into DayClose with
    source="gilbarco" and re-booking is idempotent (upsert),
  * a day with no activity is refused.
"""
from datetime import date

import pytest

from api.Modules.PosImport.Services import (
    PosImportError,
    aggregate_events,
    commit_business_day,
    mapping_status,
    parse_pjr,
    stage_journal_file,
    staged_events_for_day,
)
from tests._app import db, db_session
from tests.Modules.PosImport.test_naxml import FUEL_SALE, REFUND, _sale
from tests.conftest import login_admin


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _admin(client, test_store_id):
    return _headers(login_admin(client, test_store_id))


def _outside_fuel_sale() -> str:
    # FUEL_SALE with the pay-at-pump marker + synthetic register id.
    return (
        FUEL_SALE
        .replace("<RegisterID>2</RegisterID>",
                 "<RegisterID>10008</RegisterID>"
                 '<OutsideSalesFlag value="yes"/>')
    )


def _mk_department(client, h, name):
    resp = client.post("/api/v2/dayclose/departments", headers=h,
                       json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()["department"]


def _map_codes(client, h, mapping):
    """Map register merchandise codes to departments: the
    ``PosMerchandiseMap`` rows the Departments page keeps (a code is
    moved to the department given). The store is the department's."""
    from api.Modules.DayClose.Models import Department
    from api.Modules.PosImport.Models import PosMerchandiseMap

    with db_session():
        for code, dept_id in mapping.items():
            dept = db.session.get(Department, dept_id)
            assert dept is not None, dept_id
            row = (
                db.session.query(PosMerchandiseMap)
                .filter_by(store_id=dept.store_id, merchandise_code=code)
                .first()
            )
            if row is None:
                db.session.add(PosMerchandiseMap(
                    store_id=dept.store_id, merchandise_code=code,
                    department_id=dept_id,
                ))
            else:
                row.department_id = dept_id
        db.session.commit()
    return [
        {"merchandise_code": code, "department_id": dept_id}
        for code, dept_id in mapping.items()
    ]


def _stage_docs(store_id, prefix, *docs):
    """Stage register files as DineroBook Manager sends them."""
    with db_session():
        for i, doc in enumerate(docs):
            stage_journal_file(
                db.session, store_id, filename=f"{prefix}{i:04}.xml",
                content=doc.encode("ISO-8859-1"),
            )
        db.session.commit()


def _book(store_id, day):
    """Book one business day from its staged files, as the day roll
    does (``auto_commit_rolled_days``)."""
    d = date.fromisoformat(day)
    with db_session():
        result = commit_business_day(
            db.session, store_id, d,
            events=staged_events_for_day(db.session, store_id, d),
            created_by=None,
        )
        db.session.commit()
        return result


PAYLOAD_DOCS = (
    _sale(),                                   # reg 1 grocery-ish, 2.99 cash
    _sale(merch="4", amount="5.00", tax_collected="0.41",
          tender_code="creditCards", tendered="5.41", change="0"),
    REFUND,                                    # reg 1, −20 cash, code 17
)


def test_aggregates_and_flags_unmapped(client, test_store_id):
    events = [
        parse_pjr(doc.encode("ISO-8859-1"))
        for doc in (*PAYLOAD_DOCS, _outside_fuel_sale())
    ]
    days = aggregate_events(events)
    assert {a.business_date.isoformat() for a in days} == {"2024-10-14"}
    by_reg = {a.register_id: a for a in days}
    pump = next(a for a in days if a.fuel)
    reg1 = by_reg["1"]
    assert pump.net_sales_cents == 3000
    assert round(next(iter(pump.fuel.values())).gallons, 3) == 11.198
    assert reg1.net_sales_cents == 299 + 500 - 2000
    assert reg1.refunds_cents == 2000
    # Nothing mapped yet — every seen code is flagged.
    with db_session():
        _, unmapped = mapping_status(db.session, test_store_id, days)
    assert set(unmapped) == {"17", "4", "1024"}


def test_booking_blocks_until_mapped_then_books_day(client, test_store_id):
    h = _admin(client, test_store_id)
    _stage_docs(test_store_id, "ING-", *PAYLOAD_DOCS, _outside_fuel_sale())
    # Unmapped codes → refused, naming them.
    with pytest.raises(PosImportError) as refused:
        _book(test_store_id, "2024-10-14")
    assert "1024" in str(refused.value)

    groc = _mk_department(client, h, "Grocery")
    misc = _mk_department(client, h, "Misc")
    fuel = _mk_department(client, h, "Fuel")
    rows = _map_codes(client, h, {
        "17": misc["id"], "4": groc["id"], "1024": fuel["id"],
    })
    assert len(rows) == 3

    result = _book(test_store_id, "2024-10-14")
    assert result.closes_written == 2
    assert sorted(result.registers) == ["Pay at pump", "Register 1"]

    day = client.get(
        "/api/v2/dayclose/day/2024-10-14", headers=h,
    ).json()
    assert len(day["closes"]) == 2
    by_label = {c["register_label"]: c for c in day["closes"]}
    assert by_label["Pay at pump"]["source"] == "gilbarco"
    assert by_label["Pay at pump"]["gross_sales"] == 30.0
    assert by_label["Register 1"]["gross_sales"] == -12.01
    assert by_label["Register 1"]["cash_total"] == -16.76
    assert by_label["Register 1"]["card_total"] == 5.41
    # Departments: the refund pushed Misc below zero (2.99 − 20.00),
    # and its line is KEPT as a minus amount. Dropping it left the
    # departments adding up to more than the close.
    totals = {
        t["department_name"]: t["amount"]
        for t in day["department_totals"]
    }
    assert totals == {"Grocery": 5.0, "Fuel": 30.0, "Misc": -17.01}
    for close in day["closes"]:
        lines = round(sum(l["amount"] for l in close["department_sales"]), 2)
        assert lines == close["gross_sales"], close["register_label"]

    # Re-booking replaces (upsert) instead of stacking.
    _book(test_store_id, "2024-10-14")
    again = client.get(
        "/api/v2/dayclose/day/2024-10-14", headers=h,
    ).json()
    assert len(again["closes"]) == 2
    assert again["department_totals"] == day["department_totals"]


def test_a_day_with_no_activity_is_refused(client, test_store_id):
    _stage_docs(test_store_id, "ING-WRONG-", _sale())
    with pytest.raises(PosImportError) as refused:
        _book(test_store_id, "2020-01-01")
    assert "no activity" in str(refused.value)
