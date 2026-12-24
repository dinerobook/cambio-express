"""What the line-by-line audit of the Daily book found (2026-12-23):
one test per fault, each failing before its fix."""
from __future__ import annotations

from datetime import timedelta

import pytest

from api.Modules.StoreBook.Models import GALLONS_FIELD, StoreDailyEntry, line_key
from api.Modules.StoreBook.Services import (
    StoreBookError, get_cents, get_or_create_entry, month_summary,
    original_gallons, originals_for, set_cents, set_lock,
)
from api.Modules.StoreBook.Services.formulas import (
    FormulaError, parse, types_in, worked_day,
)
from api.Modules.StoreBook.Services.lines import add_line, update_line
from api.Modules.StoreBook.Services.register_day import (
    is_pending, pull_register_day, register_day,
)
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import (
    DAY, _h, _seed_reports, _setup_departments, _store,
)


def _pulled(slug, **kw):
    sid = _store(slug)
    _setup_departments(sid)
    _seed_reports(sid, **kw)
    entry = get_or_create_entry(db.session, sid, DAY)
    pull_register_day(db.session, entry)
    db.session.commit()
    return sid, entry


# ── Worked-out lines ────────────────────────────────────────────


def test_a_locked_day_keeps_what_its_formulas_gave():
    with db_session():
        sid = _store("ra-lock")
        base = add_line(db.session, sid, name="Tickets", column="sales", user_id=None)
        cut = add_line(db.session, sid, name="Cut", column="sales", user_id=None,
                       source="formula", formula="TICKETS * 0.05")
        entry = get_or_create_entry(db.session, sid, DAY)
        set_cents(entry, line_key(base.id), 10_000)
        set_lock(db.session, entry, locked=True, user_id=None)
        db.session.commit()
        update_line(db.session, sid, line_key(cut.id), formula="TICKETS * 0.5", user_id=None)
        db.session.commit()
        kept = worked_day(db.session, sid, entry)
        assert kept.values == {line_key(cut.id): 500}
        assert kept.totals == {"sales": 500}
        set_lock(db.session, entry, locked=False, user_id=None)
        db.session.commit()
        # Open again: worked out, and nothing left stored on the line.
        assert worked_day(db.session, sid, entry).values == {line_key(cut.id): 5_000}
        assert get_cents(entry, line_key(cut.id)) == 0
        assert get_cents(entry, line_key(base.id)) == 10_000


def test_a_worked_line_switched_off_stops_counting():
    with db_session():
        sid = _store("ra-off")
        add_line(db.session, sid, name="Tickets", column="sales", user_id=None)
        cut = add_line(db.session, sid, name="Cut", column="sales", user_id=None,
                       source="formula", formula="TICKETS * 0.05")
        entry = get_or_create_entry(db.session, sid, DAY)
        set_cents(entry, line_key(cut.id - 1), 10_000)
        update_line(db.session, sid, line_key(cut.id), hidden=True, user_id=None)
        db.session.commit()
        day = worked_day(db.session, sid, entry)
        assert not any(day.totals.values()) and set(day.values.values()) == {0}


@pytest.mark.parametrize("text", ["(" * 240 + "CARDS * 0" + ")" * 240, "CARDS * 9999999999 * 9999999999 * 9999999999"])
def test_a_slip_in_a_formula_never_breaks_the_day(text):
    with db_session():
        sid = _store("ra-slip")
        try:
            line = add_line(db.session, sid, name="Slip", column="sales",
                            user_id=None, source="formula", formula=text)
        except FormulaError:
            return
        entry = get_or_create_entry(db.session, sid, DAY)
        set_cents(entry, "cards", 99_999_999)
        assert worked_day(db.session, sid, entry).values[line_key(line.id)] == 0


def test_a_type_key_may_start_with_a_digit():
    assert types_in(parse("COMMISSION(3rd_party_cards) + 1")) == {"3rd_party_cards"}


def test_another_broken_line_does_not_block_a_save():
    from api.Modules.StoreBook.Models import StoreBookLine
    with db_session():
        sid = _store("ra-broken")
        bad = add_line(db.session, sid, name="Bad", column="sales", user_id=None,
                       source="formula", formula="CARDS * 2")
        db.session.get(StoreBookLine, bad.id).formula = "GONE * 2"
        db.session.commit()
        add_line(db.session, sid, name="Good", column="sales", user_id=None,
                 source="formula", formula="CARDS * 3")
        with pytest.raises(FormulaError):
            add_line(db.session, sid, name="Worse", column="sales", user_id=None,
                     source="formula", formula="GONE * 3")


# ── A line in use ───────────────────────────────────────────────


def test_a_used_line_stays_as_it_is_in_the_total():
    with db_session():
        sid = _store("ra-total")
        line = add_line(db.session, sid, name="Extra", column="sales", user_id=None)
        key = line_key(line.id)
        update_line(db.session, sid, key, in_total=False, user_id=None)
        update_line(db.session, sid, key, in_total=True, user_id=None)
        set_cents(get_or_create_entry(db.session, sid, DAY), key, 100)
        db.session.commit()
        with pytest.raises(StoreBookError, match="column total"):
            update_line(db.session, sid, key, in_total=False, user_id=None)


# ── The register's day ──────────────────────────────────────────


def test_money_for_a_line_switched_off_is_named_and_kept():
    with db_session():
        sid, entry = _pulled("ra-switched")
        had = get_cents(entry, "sales_tax")
        update_line(db.session, sid, "sales_tax", hidden=True, user_id=None)
        db.session.commit()
        figures = register_day(db.session, sid, DAY)
        assert [(i.code, i.amount_cents) for i in figures.unplaced if i.kind == "line"] == [
            ("sales_tax", had),
        ]
        assert not is_pending(entry, figures)
        pull_register_day(db.session, entry)
        assert get_cents(entry, "sales_tax") == had > 0
        # A new day is never given it.
        nxt = DAY + timedelta(days=1)
        _seed_reports(sid, day=nxt)
        other = get_or_create_entry(db.session, sid, nxt)
        pull_register_day(db.session, other)
        assert get_cents(other, "sales_tax") == 0


def test_gallons_that_come_later_wait_and_a_typed_figure_stays():
    with db_session():
        sid, entry = _pulled("ra-gallons", families=("TLM", "MCM", "MSM"))
        assert original_gallons(entry) is None
        _seed_reports(sid, families=("FGM",))
        assert is_pending(entry, register_day(db.session, sid, DAY))
        pull_register_day(db.session, entry)
        assert float(entry.fuel_gallons) == original_gallons(entry) == 200.0
        assert GALLONS_FIELD not in originals_for(entry)
        entry.fuel_gallons = 190
        assert not is_pending(entry, register_day(db.session, sid, DAY))
        pull_register_day(db.session, entry)
        assert float(entry.fuel_gallons) == 190


def test_one_row_however_many_make_the_day():
    with db_session():
        sid = _store("ra-one")
        a = get_or_create_entry(db.session, sid, DAY)
        assert get_or_create_entry(db.session, sid, DAY).id == a.id
        assert db.session.query(StoreDailyEntry).filter_by(store_id=sid).count() == 1


# ── The month ───────────────────────────────────────────────────


def test_the_months_sales_are_the_stores_sales():
    """Lottery and sales tax went into the month's "Sales"."""
    from api.Modules.DayClose.Models import Department
    from api.Modules.StoreBook.Services.accounts import targets_for
    with db_session():
        sid = _store("ra-month")
        _setup_departments(sid)
        dept = db.session.query(Department).filter_by(
            store_id=sid, department_type="lottery_sell").one()
        entry = get_or_create_entry(db.session, sid, DAY)
        for key, cents in {
            "taxable_sales": 10_000, "sales_tax": 800,
            targets_for(db.session, sid, [dept])[dept.id].line: 50_000,
        }.items():
            set_cents(entry, key, cents)
        db.session.commit()
        row = next(
            r for r in month_summary(db.session, sid, DAY.year, DAY.month)
            if r["entry_date"] == DAY.isoformat()
        )
    assert (row["sales_cents"], row["in_cents"]) == (10_000, 60_800)


# ── Over HTTP ───────────────────────────────────────────────────


def test_a_figure_no_store_could_have_is_refused(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    url = f"/api/v2/storebook/{DAY.isoformat()}"
    for cents in (10**19, -10**19):
        assert client.patch(
            url, headers=h, json={"values": {"cards": cents}},
        ).status_code == 422
