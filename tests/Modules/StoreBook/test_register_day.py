"""The register's day close on the store daily book.

``register_day`` turns a business day's reports (TLM / MCM / FGM /
MSM rows in PosImport's movement tables) into daily book lines;
``pull_register_day`` and ``POST /storebook/{day}/register`` take
them onto the sheet. The figures below are invented, in the shapes
three real days had: every sales line adds up to the register's
payment types plus the lottery paid out, to the cent.
"""
from datetime import date, time, timedelta

import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.PosImport.Models import (
    PosFuelGradeMovement,
    PosMerchandiseCodeMovement,
    PosMerchandiseMap,
    PosMiscSummaryMovement,
    PosTaxLevelMovement,
)
from api.Modules.StoreBook.Models import FIELD_COLUMN, StoreBookLine, line_id_of
from api.Modules.StoreBook.Services import (
    DayLockedError, get_cents, get_or_create_entry, originals_for, set_lock,
    update_entry,
)
from api.Modules.StoreBook.Services.type_lines import (
    type_line_targets,
)
from api.Modules.StoreBook.Services.register_day import (
    PROBLEM_DEPARTMENTS, PROBLEM_SHIFTS, PROBLEM_TAX_SPLIT, PROBLEM_WAITING,
    REGISTER_DAY_FLAG, RegisterDayNotReady, is_pending,
    pull_register_day, register_day, register_day_enabled, register_lines,
)
from tests._app import db, db_session
from tests._type_line import ensure_type_line
from tests.conftest import login_admin

DAY = date(2026, 9, 14)
DAY_ISO = DAY.isoformat()

# number → (name, type, sales cents, quantity). 38 is set up but sold
# nothing today, so the register's department report leaves it out.
DEPARTMENTS = {
    "1": ("Taxable Items", "merchandise", 50_000, 31),
    "2": ("Non-Taxable", "merchandise", 4_000, 9),
    "3": ("Lottery Paid In", "lottery_sell", 30_000, 20),
    "6": ("Lottery Paid Out", "lottery_cash", -12_000, 7),
    "36": ("Lotto Paid In", "lotto_sell", 8_000, 8),
    "37": ("Lotto Paid Out", "lotto_cash", -500, 1),
    "4": ("Money Order", "money_order", 40_000, 2),
    "7": ("Money Order Fee", "money_order_fee", 300, 2),
    "39": ("Money Transfer", "money_transfer", 25_000, 1),
    "41": ("Money Trans Fee", "money_transfer_fee", 900, 1),
    "38": ("Check Cash", "check_cash_fee", None, 0),
    "1024": ("Fuel 1", "fuel", 60_000, 40),
}
# tax level → (sales, tax collected). 101 is the taxed one; its sales
# are $3.00 under department 1 because the tax report takes a refund
# off and the department report does not.
TAX_LEVELS = {
    "99": (60_000, 0),      # fuel
    "101": (49_700, 4_100),  # taxed goods
    "102": (66_200, 0),     # money orders, transfers and their fees
    "103": (25_500, 0),     # lottery, net of what was paid out
    "104": (4_000, 0),      # non-taxed goods
}
PAYMENT_TYPES = {
    "1": 100_000, "3": 30_000, "4": 25_000, "6": 500,
    "202": 34_000, "203": 20_000,
}

# The register's own lines.
BUILTIN_EXPECTED = {
    "taxable_sales": 49_700,
    "non_taxable_sales": 4_000,
    "sales_tax": 4_100,
    "fuel_amount": 60_000,
    "paid_out_purchases": 20_000,
    "cards": 55_000,
    "gas_pos_cards": 54_000,
}
# The store's line for each department type (a person makes
# it), keyed by type. The two cashed types have a line each,
# in Tenders, as plus figures.
TYPE_EXPECTED = {
    "lottery_sell": 30_000,
    "lotto_sell": 8_000,
    "lottery_cash": 12_000,
    "lotto_cash": 500,
    "money_order": 40_000,
    "money_order_fee": 300,
    "money_transfer": 25_000,
    "money_transfer_fee": 900,
    "check_cash_fee": 0,
}


def _line(store_id, kind):
    """The key of the store's line for department type ``kind``
    (``line:<id>``), None when it has none."""
    found = type_line_targets(db.session, store_id).get(kind)
    return found[0] if found else None


def expected(store_id):
    """What the day close puts on the sheet of ``store_id``."""
    return {
        **BUILTIN_EXPECTED,
        **{_line(store_id, kind): cents for kind, cents in TYPE_EXPECTED.items()},
    }


def column_of(key):
    """``sales`` / ``tenders`` / ``deposit`` for a built-in or own line."""
    line_id = line_id_of(key)
    if line_id is None:
        return FIELD_COLUMN[key]
    return db.session.get(StoreBookLine, line_id).column


def _store(slug):
    from api.Modules.Tenancy.Models import Store
    s = Store(name=slug, slug=slug, email=f"{slug}@x.com", plan="basic")
    db.session.add(s)
    db.session.commit()
    return s.id


def _header(store_id, seq, *, day=DAY, begin=time(23, 59, 45), secondary=0):
    """A day report the way an 11:59 PM store sends it: BusinessDate is
    the day BEFORE (the date the period began), and the books file it
    under ``day``, the date that holds most of it."""
    start = day - timedelta(days=1)
    return dict(
        store_id=store_id, source_file="report.xml",
        report_sequence_number=1, primary_report_period=2,
        secondary_report_period=secondary, business_date=start,
        begin_date=start, begin_time=begin,
        end_date=day, end_time=time(23, 59, 18), detail_seq=seq,
    )


def _setup_departments(store_id, *, skip=()):
    for number, (name, kind, _cents, _qty) in DEPARTMENTS.items():
        if number in skip:
            continue
        # The register's department 2 is the untaxed one.
        dept = Department(
            store_id=store_id, name=name, department_type=kind,
            is_taxable=number != "2",
        )
        db.session.add(dept)
        db.session.flush()
        db.session.add(PosMerchandiseMap(
            store_id=store_id, merchandise_code=number,
            department_id=dept.id,
        ))
        # The line a person makes for the type (department_line).
        ensure_type_line(db.session, store_id, kind)
    place_payment_types(store_id)
    db.session.commit()


# What this store said its payment numbers are (Chart of accounts,
# Payment types). 6 is left unset: the day lists it as not placed.
PAYMENT_PLACES = {"1": "cash", "3": "card", "4": "card", "202": "pump", "203": "pump"}


def place_payment_types(store_id):
    from api.Modules.StoreBook.Services.payment_types import save_payment_types
    save_payment_types(db.session, store_id, [
        {"code": code, "place": place, "name": ""}
        for code, place in PAYMENT_PLACES.items()
    ], user_id=None)


def _seed_reports(store_id, *, families=("TLM", "MCM", "MSM", "FGM"), **kw):
    """The day's reports as rows. ``kw`` reaches ``_header`` (another
    day, another report of the same day)."""
    if "TLM" in families:
        for seq, (level, (sales, tax)) in enumerate(TAX_LEVELS.items(), 1):
            db.session.add(PosTaxLevelMovement(
                **_header(store_id, seq, **kw), tax_level_id=level,
                merchandise_code="0", taxable_sales_amount_cents=sales,
                tax_collected_amount_cents=tax,
            ))
    if "MCM" in families:
        seq = 0
        for number, (name, _kind, cents, qty) in DEPARTMENTS.items():
            if cents is None:
                continue
            seq += 1
            db.session.add(PosMerchandiseCodeMovement(
                **_header(store_id, seq, **kw), merchandise_code=number,
                description=name, sales_amount_cents=cents,
                sales_quantity=float(qty), transaction_count=qty,
            ))
    if "FGM" in families:
        for seq, (volume, cents) in enumerate(
            ((150.5, 45_000), (49.5, 15_000)), 1,
        ):
            db.session.add(PosFuelGradeMovement(
                **_header(store_id, seq, **kw), fuel_grade_id="001",
                fuel_position_id=str(seq), price_tier_code="1",
                sales_volume=volume, sales_amount_cents=cents,
            ))
    if "MSM" in families:
        rows = [
            # The subtotal, its repeat under vendorPay, then the parts.
            ("payouts", "total", None, -20_000),
            ("payouts", "vendorPay", None, -20_000),
            ("payouts", "vendorPay", "3", -12_000),
            ("payouts", "vendorPay", "3", -8_000),
            ("totalizer", "sales", "sales", 205_400),
            # Never read: Gas POS cards is the pump payment numbers.
            ("totalizer", "sales", "outsideFuelSales", 53_000),
            # The register repeats some totalizer rows.
            ("totalizer", "sales", "mdseOnly", 145_400),
            ("totalizer", "sales", "mdseOnly", 145_400),
            ("safeLoan", "MOP", "1", 20_000),
        ] + [("sales", "MOP", code, cents) for code, cents in PAYMENT_TYPES.items()]
        for seq, (code, sub, modifier, cents) in enumerate(rows, 1):
            db.session.add(PosMiscSummaryMovement(
                **_header(store_id, seq, **kw), summary_code=code,
                summary_sub_code=sub, summary_sub_code_modifier=modifier,
                summary_amount_cents=cents,
            ))
    db.session.commit()


def _flag_on(store_id):
    from api.Modules.Billing.Models import StoreFeatureOverride
    db.session.add(StoreFeatureOverride(
        store_id=store_id, flag_key=REGISTER_DAY_FLAG, enabled=True,
    ))
    db.session.commit()


# ── The figures ─────────────────────────────────────────────


def test_a_day_close_fills_every_register_line():
    with db_session():
        sid = _store("rd-full")
        _setup_departments(sid)
        _seed_reports(sid)
        figures = register_day(db.session, sid, DAY)
        assert figures.ready and figures.problem == ""
        assert figures.values == expected(sid)
        assert figures.unmapped == []


def test_department_sums_are_shown_beside_the_tax_report_split():
    """Owner, 2026-12-15: Taxable / Non tax come from the day close's
    tax report; a button shows what the merchandise departments add up
    to by their taxable setup, and never replaces the report's figure.
    Department 1 sold 500.00 but the tax report took a 3.00 refund off."""
    with db_session():
        sid = _store("rd-split")
        _setup_departments(sid)
        _seed_reports(sid)
        figures = register_day(db.session, sid, DAY)
        assert figures.values["taxable_sales"] == 49_700
        assert figures.values["non_taxable_sales"] == 4_000
        assert figures.department_split == {
            "taxable_sales": 50_000, "non_taxable_sales": 4_000,
        }


def test_the_sales_lines_add_up_to_what_the_register_took():
    """Sales column = every payment type + the lottery paid out. If
    this breaks, a line is counted twice or dropped."""
    with db_session():
        sid = _store("rd-ties")
        _setup_departments(sid)
        _seed_reports(sid)
        values = register_day(db.session, sid, DAY).values
        sales = sum(v for k, v in values.items() if column_of(k) == "sales")
        paid_out = (
            values[_line(sid, "lottery_cash")] + values[_line(sid, "lotto_cash")]
        )
        assert sales == sum(PAYMENT_TYPES.values()) + paid_out


def test_taxable_comes_from_the_tax_report_not_the_departments():
    """Department 1 sold $500.00 before a $3.00 refund; the tax report
    already took the refund off."""
    with db_session():
        sid = _store("rd-tax")
        _setup_departments(sid)
        _seed_reports(sid)
        assert register_day(db.session, sid, DAY).values["taxable_sales"] == 49_700


def test_payouts_are_read_once_not_subtotal_plus_parts():
    with db_session():
        sid = _store("rd-payouts")
        _setup_departments(sid)
        _seed_reports(sid)
        assert (
            register_day(db.session, sid, DAY).values["paid_out_purchases"]
            == 20_000
        )


def test_an_unknown_payment_type_is_reported_and_put_on_no_line():
    with db_session():
        sid = _store("rd-mop")
        _setup_departments(sid)
        _seed_reports(sid)
        figures = register_day(db.session, sid, DAY)
        # 3 + 4 only: type 6 is not guessed into Cards.
        assert figures.values["cards"] == 55_000
        assert [
            (i.kind, i.code, i.amount_cents) for i in figures.unplaced
        ] == [("payment_type", "6", 500)]


def test_a_type_the_store_never_set_up_is_not_a_register_line():
    """No check cashing department at all: the register says nothing
    about check fees, so the line stays a hand-typed one. A department
    that only sold nothing today is still a $0.00 register line."""
    with db_session():
        sid = _store("rd-types")
        _setup_departments(sid, skip=("38",))
        _seed_reports(sid)
        assert _line(sid, "check_cash_fee") is None
        values = register_day(db.session, sid, DAY).values
        assert len(values) == len(BUILTIN_EXPECTED) + len(TYPE_EXPECTED) - 1
    with db_session():
        sid = _store("rd-types-zero")
        _setup_departments(sid)
        _seed_reports(sid)
        values = register_day(db.session, sid, DAY).values
        assert values[_line(sid, "check_cash_fee")] == 0


def test_a_department_with_no_line_is_reported():
    with db_session():
        sid = _store("rd-service")
        _setup_departments(sid)
        dept = (
            db.session.query(Department)
            .filter_by(store_id=sid, name="Money Order Fee").one()
        )
        dept.department_type = "service"
        db.session.commit()
        _seed_reports(sid)
        figures = register_day(db.session, sid, DAY)
        assert figures.ready
        # Its type's line has no department left on it.
        assert _line(sid, "money_order_fee") not in figures.values
        assert [(i.kind, i.code, i.name, i.amount_cents) for i in figures.unplaced] == [
            ("department", "7", "Money Order Fee", 300),
            ("payment_type", "6", "", 500),
        ]
        # Still not merchandise: it stays out of Non tax.
        assert figures.values["non_taxable_sales"] == 4_000


def test_no_reports_means_no_register_data():
    with db_session():
        sid = _store("rd-none")
        figures = register_day(db.session, sid, DAY)
        assert not figures.has_data and not figures.ready
        assert figures.values == {}


def test_only_shift_closes_leave_the_day_empty_and_say_so():
    """Passport can send Shift Closes alone. They are never added up
    into a day, and the day must not look like the register sent
    nothing at all; the Store Close then fills it, once."""
    with db_session():
        sid = _store("rd-shifts")
        _setup_departments(sid)
        _seed_reports(sid, secondary=1)
        _seed_reports(sid, secondary=2, begin=time(14, 0))
        figures = register_day(db.session, sid, DAY)
        assert not figures.has_data and not figures.ready
        assert figures.problem == PROBLEM_SHIFTS
        assert figures.values == {}
        entry = get_or_create_entry(db.session, sid, DAY)
        assert not is_pending(entry, figures)
        with pytest.raises(RegisterDayNotReady):
            pull_register_day(db.session, entry)
        # Another store's or another day's shifts say nothing here.
        assert register_day(
            db.session, sid, DAY + timedelta(days=5)).problem == ""

        _seed_reports(sid)
        figures = register_day(db.session, sid, DAY)
        assert figures.ready and figures.problem == ""
        assert figures.values == expected(sid)
        assert figures.period_count == 1


def test_a_missing_report_waits_instead_of_half_filling():
    with db_session():
        sid = _store("rd-waiting")
        _setup_departments(sid)
        _seed_reports(sid, families=("TLM", "MCM"))
        figures = register_day(db.session, sid, DAY)
        assert figures.has_data and not figures.ready
        assert figures.problem == PROBLEM_WAITING
        assert figures.values == {}


def test_a_department_number_not_set_up_blocks_the_day():
    with db_session():
        sid = _store("rd-unmapped")
        _setup_departments(sid, skip=("3", "38"))
        _seed_reports(sid)
        figures = register_day(db.session, sid, DAY)
        assert not figures.ready and figures.problem == PROBLEM_DEPARTMENTS
        assert figures.values == {}
        assert [(i.code, i.name, i.amount_cents) for i in figures.unmapped] == [
            ("3", "Lottery Paid In", 30_000),
        ]


def test_a_department_switched_off_long_ago_stops_no_day():
    """Deleted since 2026-12-10 for every list, but the days go on as
    they were until its number is set up again."""
    with db_session():
        sid = _store("rd-switched-off")
        _setup_departments(sid)
        _seed_reports(sid)
        before = register_day(db.session, sid, DAY)
        dept = db.session.query(Department).join(
            PosMerchandiseMap, PosMerchandiseMap.department_id == Department.id,
        ).filter(
            Department.store_id == sid, PosMerchandiseMap.merchandise_code == "3",
        ).one()
        dept.is_active = False
        db.session.commit()
        after = register_day(db.session, sid, DAY)
        assert before.ready and after.ready
        assert after.values == before.values


def test_taxed_non_merchandise_is_refused_not_guessed():
    """Everything typed as lottery, nothing left untaxed to take it
    from: the split would go negative, so the day is not filled."""
    with db_session():
        sid = _store("rd-split")
        _setup_departments(sid)
        for dept in db.session.query(Department).filter_by(store_id=sid):
            dept.department_type = "lottery_sell"
        db.session.commit()
        _seed_reports(sid)
        figures = register_day(db.session, sid, DAY)
        assert not figures.ready and figures.problem == PROBLEM_TAX_SPLIT


def test_the_period_is_the_registers_own_clock():
    """An 11:59 PM store: the close that BEGAN on the 13th (its
    BusinessDate) is almost all the 14th, so the books file it there
    (owner, 2026-12-15)."""
    with db_session():
        sid = _store("rd-period")
        _setup_departments(sid)
        _seed_reports(sid)
        figures = register_day(db.session, sid, DAY)
        assert figures.period_start.isoformat() == "2026-09-13T23:59:45"
        assert figures.period_end.isoformat() == "2026-09-14T23:59:18"
        assert figures.period_count == 1
        # Nothing under the BusinessDate itself.
        assert not register_day(db.session, sid, date(2026, 9, 13)).has_data


def test_two_closes_on_one_day_are_added_and_counted():
    """A skipped close then a close just after midnight can put two
    register closes on one day: added together, and the page is told."""
    with db_session():
        sid = _store("rd-two")
        _setup_departments(sid)
        _seed_reports(sid, families=("TLM", "MCM", "MSM"))
        # A second close that began just after midnight on DAY itself:
        # half of it is no day yet, so nothing is put on the book.
        from api.Modules.PosImport.Models import (
            PosMerchandiseCodeMovement as Mcm, PosMiscSummaryMovement as Msm,
            PosTaxLevelMovement as Tlm,
        )
        head = dict(
            store_id=sid, source_file="second.xml", report_sequence_number=2,
            primary_report_period=2, secondary_report_period=0,
            business_date=DAY, begin_date=DAY, begin_time=time(0, 0, 13),
            end_date=DAY, end_time=time(1, 0, 0), detail_seq=1,
        )
        db.session.add(Tlm(
            **head, tax_level_id="104", merchandise_code="0",
            taxable_sales_amount_cents=1_000, tax_collected_amount_cents=0,
        ))
        db.session.commit()
        half = register_day(db.session, sid, DAY)
        assert (half.ready, half.problem) == (False, PROBLEM_WAITING)
        db.session.add(Mcm(
            **head, merchandise_code="2", description="Grocery",
            sales_amount_cents=1_000, sales_quantity=1, transaction_count=1,
        ))
        db.session.add(Msm(
            **head, summary_code="totalizer", summary_sub_code="sales",
            summary_sub_code_modifier="sales", summary_amount_cents=1_000,
        ))
        db.session.commit()
        figures = register_day(db.session, sid, DAY)
        assert figures.period_count == 2
        assert figures.values["non_taxable_sales"] == 4_000 + 1_000


def test_a_shift_close_is_never_added_to_the_day():
    """A Shift Close is a part of the day (same primary period, the
    secondary period counts the shifts). A store may have both ticked on
    Passport: its files are kept, and read into no day."""
    from api.Modules.PosImport.Models import (
        PosMerchandiseCodeMovement, PosMiscSummaryMovement, PosTaxLevelMovement,
    )
    with db_session():
        sid = _store("rd-shift")
        _setup_departments(sid)
        _seed_reports(sid, families=("TLM", "MCM", "MSM"))
        before = register_day(db.session, sid, DAY)
        for model in (PosTaxLevelMovement, PosMerchandiseCodeMovement, PosMiscSummaryMovement):
            for row in db.session.query(model).filter_by(store_id=sid).all():
                copy = {
                    c.name: getattr(row, c.name) for c in model.__table__.columns
                    if c.name != "id"
                }
                db.session.add(model(**{**copy, "secondary_report_period": 1}))
        db.session.commit()
        after = register_day(db.session, sid, DAY)
        assert after.values == before.values
        assert after.period_count == before.period_count == 1


def test_other_days_and_other_stores_stay_out():
    with db_session():
        sid = _store("rd-scope")
        other = _store("rd-scope-other")
        _setup_departments(sid)
        _seed_reports(sid)
        assert not register_day(db.session, sid, date(2026, 9, 15)).has_data
        assert not register_day(db.session, other, DAY).has_data


# ── Onto the sheet ──────────────────────────────────────────


def test_pull_fills_empty_boxes_and_records_the_register_figure():
    with db_session():
        sid = _store("rd-pull")
        _setup_departments(sid)
        _seed_reports(sid)
        entry = get_or_create_entry(db.session, sid, DAY)
        assert is_pending(entry, register_day(db.session, sid, DAY))
        pull_register_day(db.session, entry)
        assert get_cents(entry, _line(sid, "lottery_sell")) == 30_000
        assert originals_for(entry) == expected(sid)
        assert not is_pending(entry, register_day(db.session, sid, DAY))


def test_pull_never_replaces_a_number_somebody_typed():
    """Typed before the register's figure ever arrived, and typed
    after: both stay, with the register's figure on record."""
    with db_session():
        sid = _store("rd-typed")
        _setup_departments(sid)
        _seed_reports(sid)
        lottery, lotto = _line(sid, "lottery_sell"), _line(sid, "lotto_sell")
        entry = get_or_create_entry(db.session, sid, DAY)
        update_entry(db.session, entry, {
            lottery: 31_000, "fuel_amount": 61_000,
        })
        pull_register_day(db.session, entry)
        assert get_cents(entry, lottery) == 31_000
        assert originals_for(entry)[lottery] == 30_000
        assert entry.fuel_amount_cents == 61_000
        # A box nobody touched took the register's number.
        assert get_cents(entry, lotto) == 8_000

        update_entry(db.session, entry, {lotto: 9_000})
        pull_register_day(db.session, entry)
        assert get_cents(entry, lotto) == 9_000


def test_a_report_sent_again_updates_untouched_boxes_only():
    with db_session():
        sid = _store("rd-resent")
        _setup_departments(sid)
        _seed_reports(sid)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        update_entry(db.session, entry, {"cards": 56_000})

        # The register sends the day again with different card totals.
        for row in db.session.query(PosMiscSummaryMovement).filter_by(
            store_id=sid, summary_sub_code="MOP",
        ):
            if row.summary_code == "sales" and row.summary_sub_code_modifier == "3":
                row.summary_amount_cents = 32_000
        for row in db.session.query(PosTaxLevelMovement).filter_by(
            store_id=sid, tax_level_id="101",
        ):
            row.tax_collected_amount_cents = 4_200
        db.session.commit()

        assert is_pending(entry, register_day(db.session, sid, DAY))
        pull_register_day(db.session, entry)
        assert entry.sales_tax_cents == 4_200          # untouched: follows
        assert entry.cards_cents == 56_000             # typed: stays
        assert originals_for(entry)["cards"] == 57_000


def test_pull_refuses_a_locked_day():
    with db_session():
        sid = _store("rd-locked")
        _setup_departments(sid)
        _seed_reports(sid)
        entry = get_or_create_entry(db.session, sid, DAY)
        set_lock(db.session, entry, locked=True, user_id=None)
        with pytest.raises(DayLockedError):
            pull_register_day(db.session, entry)
        assert originals_for(entry) == {}


def test_pull_refuses_a_day_that_is_not_ready():
    with db_session():
        sid = _store("rd-notready")
        _setup_departments(sid, skip=("3",))
        _seed_reports(sid)
        entry = get_or_create_entry(db.session, sid, DAY)
        with pytest.raises(RegisterDayNotReady):
            pull_register_day(db.session, entry)
        assert entry.taxable_sales_cents == 0


# ── The switch ──────────────────────────────────────────────


def test_the_feed_is_off_until_a_store_is_switched_on():
    with db_session():
        sid = _store("rd-flag")
        assert register_day_enabled(db.session, sid) is False
        _flag_on(sid)
        assert register_day_enabled(db.session, sid) is True


# ── HTTP ────────────────────────────────────────────────────


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _ready_store(store_id):
    with db_session():
        _setup_departments(store_id)
        _seed_reports(store_id)


def test_a_store_without_the_feed_sees_no_register_block(client, test_store_id):
    _ready_store(test_store_id)
    tok = login_admin(client, test_store_id)
    body = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=_h(tok)).get_json()
    assert body["register_day"] is None
    assert body["originals"] == {}
    r = client.post(f"/api/v2/storebook/{DAY_ISO}/register", headers=_h(tok))
    assert r.status_code == 404
    after = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=_h(tok)).get_json()
    with db_session():
        lottery = _line(test_store_id, "lottery_sell")
    assert after["values"][lottery] == 0


def test_opening_a_day_reports_the_register_and_changes_nothing(
    client, test_store_id,
):
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    body = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=_h(tok)).get_json()
    reg = body["register_day"]
    assert reg["has_data"] and reg["ready"] and reg["pending"]
    assert reg["problem"] == ""
    assert reg["unplaced"] == [
        {"kind": "payment_type", "code": "6", "name": "", "amount_cents": 500},
    ]
    assert reg["period_start"] and reg["period_end"]
    # A GET never writes (CSRF: the cookie is SameSite=Lax).
    assert body["originals"] == {}
    with db_session():
        lottery = _line(test_store_id, "lottery_sell")
    assert body["values"][lottery] == 0


def test_the_register_route_fills_the_day(client, test_store_id):
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    r = client.post(f"/api/v2/storebook/{DAY_ISO}/register", headers=_h(tok))
    assert r.status_code == 200, r.text
    body = r.get_json()
    with db_session():
        # Every store starts with a number on EBT (8, not used here).
        assert body["originals"] == {**expected(test_store_id), "ebt": 0}
        fee = _line(test_store_id, "money_order_fee")
    assert body["values"][fee] == 300
    assert body["register_day"]["pending"] is False
    assert body["totals"]["sales_cents"] == 222_000


def test_the_register_route_refuses_a_locked_day(client, test_store_id):
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    assert client.post(
        f"/api/v2/storebook/{DAY_ISO}/lock", json={"locked": True},
        headers=_h(tok),
    ).status_code == 200
    r = client.post(f"/api/v2/storebook/{DAY_ISO}/register", headers=_h(tok))
    assert r.status_code == 409
    body = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=_h(tok)).get_json()
    assert body["originals"] == {}
    # Still reported, so the page can say why nothing was taken.
    assert body["register_day"]["pending"] is True


def test_the_register_route_refuses_departments_not_set_up(
    client, test_store_id,
):
    with db_session():
        _setup_departments(test_store_id, skip=("3",))
        _seed_reports(test_store_id)
        _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    body = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=_h(tok)).get_json()
    assert body["register_day"]["problem"] == "departments"
    assert body["register_day"]["pending"] is False
    assert body["register_day"]["unmapped"] == [{
        "kind": "department", "code": "3", "name": "Lottery Paid In",
        "amount_cents": 30_000,
    }]
    r = client.post(f"/api/v2/storebook/{DAY_ISO}/register", headers=_h(tok))
    assert r.status_code == 409


def test_the_register_route_needs_edit_rights(client, test_store_id):
    from api.Core.Permissions import clear_user_permissions, set_user_permissions
    from api.Modules.Tenancy.Models import User
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
        u = User(store_id=test_store_id, username="rd-viewer@x.com",
                 email="rd-viewer@x.com", role="employee",
                 full_name="Viewer", is_active=True)
        u.set_password("viewerpw1!")
        db.session.add(u)
        db.session.commit()
        uid = u.id
        set_user_permissions(test_store_id, uid, {"day_close": {"read": True}})
    try:
        tok = client.post("/api/v2/auth/login", json={
            "username": "rd-viewer@x.com", "password": "viewerpw1!",
            "store_id": test_store_id,
        }).get_json()["access_token"]
        assert client.get(
            f"/api/v2/storebook/{DAY_ISO}", headers=_h(tok),
        ).status_code == 200
        assert client.post(
            f"/api/v2/storebook/{DAY_ISO}/register", headers=_h(tok),
        ).status_code == 403
    finally:
        clear_user_permissions(test_store_id, uid)


def test_the_register_route_writes_an_audit_row(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    client.post(f"/api/v2/storebook/{DAY_ISO}/register", headers=_h(tok))
    with db_session():
        row = (
            db.session.query(OperatorAuditLog)
            .filter_by(store_id=test_store_id, target_type="store_daily_entry")
            .order_by(OperatorAuditLog.id.desc())
            .first()
        )
        assert row is not None
        assert "register's day close" in row.summary


# ── Which lines the register fills (the day page's 0.00) ────


def test_register_lines_are_what_the_register_fills(test_store_id):
    """The day page shows the register's figure, 0.00 when nothing
    came, under exactly these lines (owner, 2026-12-11); a line the
    register never fills shows nothing."""
    from api.Modules.StoreBook.Services.lines import add_line, update_line
    with db_session():
        _setup_departments(test_store_id)
        own = add_line(
            db.session, test_store_id, name="Car wash", column="sales",
            user_id=None,
        )
        update_line(
            db.session, test_store_id, "safe_loan", hidden=False, user_id=None,
        )
        update_line(
            db.session, test_store_id, "gas_pos_cards", hidden=True,
            user_id=None,
        )
        db.session.commit()
        lines = set(register_lines(db.session, test_store_id))
        types = {_line(test_store_id, kind) for kind in TYPE_EXPECTED}
        own_key = f"line:{own.id}"
    # The register's totals, its fuel line and a line per type in use.
    assert {
        "taxable_sales", "non_taxable_sales", "sales_tax", "fuel_amount",
        "cards", "paid_out_purchases", "safe_loan",
    } <= lines
    assert types <= lines
    # Never: what a person counts, a line of the store's own with no
    # department on it, a line switched off (or off by default).
    for key in (
        "opening_balance", "closing_cash", own_key, "gas_pos_cards",
        "refunds", "house_account",
    ):
        assert key not in lines, key


def test_the_day_page_lists_the_register_lines(client, test_store_id):
    _ready_store(test_store_id)
    with db_session():
        _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    body = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=_h(tok)).get_json()
    lines = body["register_day"]["lines"]
    assert "taxable_sales" in lines and "cards" in lines
    assert "opening_balance" not in lines and "closing_cash" not in lines
