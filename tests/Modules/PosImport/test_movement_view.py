"""Reading a day back out of the movement tables (G-7).

The register's day close reports feed the Daily book, the Fuel book
and the bells through ``day_report_rows``, ``summarise_fuel`` and
``msm_roles`` (``Services/movement_ingest.py``). The page that showed
them as sent went with the Register import page (owner, 2026-12-16);
the readers stay. Under test:

  * fuel per grade adds sales over positions and tiers, but reads each
    pump meter once per position — tiers never multiply it, and with
    two reports in a day the later reading wins,
  * MSM rows come back in file order with subtotal / part roles, and
    the subtotal equals its parts (summing both would double),
  * only business-day reports are read (a shift report never double
    counts), by the books' day (``book_date``).
"""
from datetime import date

import pytest

from api.Modules.PosImport.Models import (
    PosFuelGradeMovement, PosMerchandiseCodeMovement, PosMiscSummaryMovement,
)
from api.Modules.PosImport.Services.movement_ingest import (
    day_report_rows, msm_roles, summarise_fuel,
)
from tests._app import db, db_session
from tests.Modules.PosImport.movement_fixtures import (
    fgm, fgm_detail, fgm_tier, mcm, movement_doc, msm,
)
from tests.Modules.PosImport.test_agent import (
    _admin, _agent_upload, _issue_key,
)

# The fixtures' default period runs 23:59:45 on the 5th to 23:59:18 on
# the 6th: its books' day is the 6th.
BOOK_DAY = date(2025, 12, 6)


@pytest.fixture
def agent_key(client, test_store_id):
    return _issue_key(client, _admin(client, test_store_id))["key"]


def _rows(store_id, model, day=BOOK_DAY):
    with db_session():
        rows = day_report_rows(db.session, model, store_id, day)
        db.session.expunge_all()
        return rows


def test_fuel_meters_count_once_per_position(client, test_store_id, agent_key):
    _agent_upload(client, agent_key, "FGM1.xml", fgm())
    g1, g2 = summarise_fuel(_rows(test_store_id, PosFuelGradeMovement))
    assert g1.grade_id == "001"
    assert g1.sales_volume == pytest.approx(12.345 + 20.5 + 5.25 + 1.0)
    assert g1.sales_amount_cents == 4012 + 6175 + 1575 + 250
    # Two positions, two tiers each: each meter counted ONCE.
    assert g1.positions == 2
    assert g1.meter_volume == pytest.approx(41250.25 + 1000.10)
    assert g1.meter_amount_cents == 9876040 + 250020
    assert (g2.grade_id, g2.sales_volume, g2.sales_amount_cents) == (
        "002", 10.5, 3512,
    )
    assert (g2.meter_volume, g2.meter_amount_cents, g2.positions) == (
        500.5, 150075, 1,
    )


def test_msm_subtotal_and_parts_never_add_up_twice(
    client, test_store_id, agent_key,
):
    _agent_upload(client, agent_key, "MSM1.xml", msm())
    rows = _rows(test_store_id, PosMiscSummaryMovement)
    roles = msm_roles(rows)
    assert [
        (r.summary_code, r.summary_sub_code, r.summary_sub_code_modifier, role)
        for r, role in zip(rows, roles)
    ] == [
        ("safeDrop", "total", None, ""),
        ("payouts", "total", None, ""),
        ("payouts", "vendorPay", None, "subtotal"),
        ("payouts", "vendorPay", "3", "part"),
        ("payouts", "vendorPay", "3", "part"),
        ("payouts", "vendorPay", "3", "part"),
        # Leaves with no subtotal stay plain rows, even repeated ones.
        ("totalizer", "sales", "mdseOnly", ""),
        ("totalizer", "sales", "mdseOnly", ""),
        ("fuelSalesByGrade", "fuel", "1", ""),
    ]
    payouts = [
        (r, role) for r, role in zip(rows, roles) if r.summary_code == "payouts"
    ]
    total = next(
        r.summary_amount_cents for r, _ in payouts
        if r.summary_sub_code == "total"
    )
    subtotal = next(
        r.summary_amount_cents for r, role in payouts if role == "subtotal"
    )
    parts = sum(r.summary_amount_cents for r, role in payouts if role == "part")
    # payouts/total = vendorPay subtotal = its parts…
    assert total == subtotal == parts == -15000
    # …and adding the subtotal AND its parts is the "2x" BACKLOG G-7
    # asked about.
    assert subtotal + parts == 2 * total


def test_the_later_report_holds_the_meter(client, test_store_id, agent_key):
    early = movement_doc("FGM", fgm_detail("001", "1", "100", "300", [
        fgm_tier("0001", "5", "15"), fgm_tier("0002", "5", "16"),
    ]), begin_time="06:00:00", end_date="2025-12-05", end_time="14:00:00")
    late = movement_doc("FGM", fgm_detail("001", "1", "110", "331", [
        fgm_tier("0001", "10", "31"),
    ]), begin_time="14:00:01", end_date="2025-12-05", end_time="22:00:00")
    _agent_upload(client, agent_key, "FGM-late.xml", late)
    _agent_upload(client, agent_key, "FGM-early.xml", early)
    [grade] = summarise_fuel(
        _rows(test_store_id, PosFuelGradeMovement, date(2025, 12, 5)),
    )
    assert grade.sales_volume == 20.0
    assert grade.sales_amount_cents == 6200
    assert grade.positions == 1
    assert grade.meter_volume == 110.0
    assert grade.meter_amount_cents == 33100


def test_only_day_reports_are_read(client, test_store_id, agent_key):
    _agent_upload(client, agent_key, "MCM-day.xml", mcm())
    _agent_upload(client, agent_key, "MCM-shift.xml", mcm(primary_period="1"))
    _agent_upload(client, agent_key, "FGM-shift.xml", fgm(primary_period="1"))
    rows = _rows(test_store_id, PosMerchandiseCodeMovement)
    assert [r.source_file for r in rows] == ["MCM-day.xml", "MCM-day.xml"]
    assert [r.sales_amount_cents for r in rows] == [846, 2000]
    assert _rows(test_store_id, PosFuelGradeMovement) == []
