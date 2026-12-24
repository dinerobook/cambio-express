"""Departments: what the second read of every line found (2026-12-23).

* an import that changes a type never carries the old type's percent
  across, and asks what it never asked;
* ``COMMISSION(<type>)`` on a past day is what counted that day;
* one percent a day, the last one said;
* a percent alone is no answer to "In or Out?";
* names that look like something they are not;
* the audit log says what moved.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from api.Core.Clock import store_local_today
from api.Modules.DayClose.Models import Department, DepartmentCommission
from api.Modules.DayClose.Services import (
    create_department, delete_department, update_department,
)
from api.Modules.DayClose.Services.commission_dates import (
    commission_periods, rate_on,
)
from api.Modules.DayClose.Services.department_guess import (
    guess_kind, says_negative, says_what_is_kept,
)
from api.Modules.DayClose.Services.modisoft_departments import apply_rows
from api.Modules.StoreBook.Services.accounts import (
    NONE, department_places, stop_waiting,
)
from api.Modules.StoreBook.Services.formulas import _commissions
from tests._app import db, db_session
from tests._place_department import place_department
from tests.conftest import login_admin
from tests.Modules.RetailPL.test_retail_pl import _store

URL = "/api/v2/dayclose/departments"
MARCH = date(2026, 3, 10)


def _dept(sid, name, group, rate=None, **more):
    """One that was there long before today."""
    dept = create_department(
        db.session, sid, name=name, type_group=group, commission_rate=rate,
        answered=True, **more,
    )
    dept.created_at = datetime(2026, 1, 5)
    db.session.commit()
    return dept


def _place(dept):
    return department_places(db.session, int(dept.store_id), [dept])[int(dept.id)]


# ── The Modisoft import ────────────────────────────────────


def _imported(sid, **row):
    apply_rows(db.session, sid, [{
        "name": "Gift card", "pos_code": "7", "type_group": "services",
        "is_taxable": None, "tax_rate": None, "min_age": None, "nacs_code": None,
        "is_negative_sales": False, **row,
    }])
    db.session.commit()
    return db.session.query(Department).filter_by(store_id=sid).one()


@pytest.mark.parametrize("group, rate, before", [
    ("merchandise", None, 0), ("lottery", 0.05, 0.05),
])
def test_an_import_never_says_what_a_service_keeps(group, rate, before):
    with db_session():
        sid = _store(f"sc-import-{group}")
        dept = _dept(sid, "Gift card", group, rate, pos_codes=["7"])
        assert float(dept.commission_rate or 0) == before
        dept = _imported(sid)
        # Neither all of it nor the lottery's 5.
        assert dept.commission_rate is None and not dept.kind_answered


# ── COMMISSION(<type>) by day ──────────────────────────────


def _percent(sid, day, kind="lottery_sell"):
    return float(_commissions(db.session, sid, {kind})(day).get(kind, 0))


@pytest.mark.parametrize("then", ["joins", "leaves", "deleted"])
def test_a_past_day_keeps_the_percent_it_had(then):
    with db_session():
        sid = _store(f"sc-formula-{then}")
        today = store_local_today(db.session, sid)
        dept = _dept(sid, "Scratch", "lottery", 0.06)
        place_department(db.session, sid, dept, "in", user_id=None)
        assert _percent(sid, MARCH) == 0.06
        if then == "joins":
            other = create_department(
                db.session, sid, name="Scratch 2", type_group="lottery",
                commission_rate=0.01, answered=True,
            )
            place_department(db.session, sid, other, "in", user_id=None)
        elif then == "leaves":
            update_department(
                db.session, sid, dept.id, type_group="misc", answered=True,
            )
        else:
            delete_department(db.session, sid, int(dept.id))
        db.session.commit()
        assert _percent(sid, MARCH) == 0.06
        if then == "joins":
            assert _percent(sid, today + timedelta(days=1)) == 0.01


# ── One percent a day ──────────────────────────────────────


def test_two_rows_of_one_day_are_one_percent():
    with db_session():
        sid = _store("sc-twice")
        dept = _dept(sid, "Scratch", "lottery", 0.05)
        for since, rate in ((None, 0.05), (MARCH, 0.06), (MARCH, 0.07)):
            db.session.add(DepartmentCommission(
                store_id=sid, department_id=dept.id, since=since, rate=rate,
            ))
        db.session.commit()
        periods = commission_periods(db.session, sid)[int(dept.id)]
        assert [(p.rate, p.since) for p in periods] == [(0.05, None), (0.07, MARCH)]
        assert rate_on(periods, MARCH - timedelta(days=1)) == 0.05
        assert rate_on(periods, MARCH) == 0.07


# ── Waiting for its In or Out ──────────────────────────────


def test_a_percent_alone_leaves_it_waiting():
    with db_session():
        sid = _store("sc-waits")
        dept = _dept(sid, "Phone cards", "services", 0.10)
        assert _place(dept) == (NONE, True)
        for rate in (0.20, 1, 0):
            update_department(
                db.session, sid, dept.id, type_group="services",
                commission_rate=rate, answered=True,
            )
            db.session.commit()
            assert _place(dept) == (NONE, True), rate


def test_a_ready_made_line_leaves_what_goes_the_other_way_waiting():
    with db_session():
        sid = _store("sc-ready")
        supplies = _dept(sid, "Donations", "misc")
        coupon = _dept(sid, "Store coupon", "misc", is_negative_sales=True)
        from api.Modules.StoreBook.Services.type_lines import ensure_type_line
        ensure_type_line(db.session, sid, "misc")
        stop_waiting(db.session, sid, "misc")
        db.session.commit()
        assert _place(supplies)[0].startswith("line:")
        assert _place(coupon) == (NONE, True)


# ── Names ──────────────────────────────────────────────────


@pytest.mark.parametrize("name, kind, negative", [
    ("Discount Cigarettes", "merchandise", False),
    ("Gas Station Candy", None, False),
    ("Store Discount", "misc", True),
])
def test_a_word_in_the_middle_does_not_make_the_type(name, kind, negative):
    """None: a person is asked."""
    assert (guess_kind(name), says_negative(name)) == (kind, negative)


def test_only_a_fee_or_money_handed_on_says_what_is_kept():
    assert says_what_is_kept("Money Order Fee") and says_what_is_kept("Money Order")
    assert not says_what_is_kept("Gift card")


# ── The route ──────────────────────────────────────────────


def test_a_day_needs_its_percent_and_the_log_says_what_moved(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    dept = client.post(URL, headers=h, json={
        "name": "Scratch", "type_group": "lottery", "commission_rate": 0.05,
    }).json()["department"]
    at = f"{URL}/{dept['id']}"
    since = (date.today() - timedelta(days=10)).isoformat()
    refused = client.put(at, headers=h, json={"commission_since": since})
    assert refused.status_code == 422
    assert "commission_since needs commission_rate" in refused.text

    ok = client.put(at, headers=h, json={
        "name": "Lotto", "commission_rate": 0.06, "commission_since": since,
    })
    assert ok.status_code == 200, ok.text
    with db_session():
        said = db.session.query(OperatorAuditLog).filter_by(
            store_id=test_store_id, target_id=str(dept["id"]),
        ).order_by(OperatorAuditLog.id.desc()).first().summary
    assert "name Scratch -> Lotto" in said
    assert f"commission 5% -> 6% from {since}" in said
    assert "type" not in said and "tax" not in said
