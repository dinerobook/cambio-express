"""The register's other day close figures (owner, 2026-12-10): pay-ins,
safe loan, safe drop, refunds, discounts, store coupons and house
account. Each has a line that starts off; the register fills it only
while the store has it on, as a plus figure whatever sign the register
gives it. A built-in line a store switched off is never filled.
Figures are invented, in the MSM shapes the real store sent."""
from api.Modules.PosImport.Models import PosMiscSummaryMovement
from api.Modules.StoreBook.Services import (
    column_totals, get_or_create_entry, originals_for,
)
from api.Modules.StoreBook.Services.lines import update_line
from api.Modules.StoreBook.Services.register_day import (
    REGISTER_EXTRAS, pull_register_day, register_day,
)
from tests._app import db, db_session
from tests.Modules.StoreBook.test_register_day import (
    BUILTIN_EXPECTED, DAY, _header, _seed_reports, _setup_departments, _store,
)

# MSM row → amount as the register signs it.
EXTRA_ROWS = {
    ("payins", "total", None): 1_500,
    ("safeLoan", "loan", None): 20_000,
    ("safeDrop", "total", None): -30_000,
    ("refunds", "total", None): -399,
    ("statistics", "discounts", None): -384,
    ("discount", "storeCoupons", None): -100,
    ("methodOfPaymentTotals", "houseAccount", None): 2_500,
}
# What each line holds: always a plus figure.
EXTRA_EXPECTED = {
    "pay_ins": 1_500, "safe_loan": 20_000, "safe_drop": 30_000,
    "refunds": 399, "discounts": 384, "store_coupons": 100,
    "house_account": 2_500,
}


def _seed_extras(store_id):
    for seq, ((code, sub, modifier), cents) in enumerate(EXTRA_ROWS.items(), 100):
        db.session.add(PosMiscSummaryMovement(
            **_header(store_id, seq), summary_code=code,
            summary_sub_code=sub, summary_sub_code_modifier=modifier,
            summary_amount_cents=cents,
        ))
    # The register repeats some rows: the first is read.
    db.session.add(PosMiscSummaryMovement(
        **_header(store_id, 200), summary_code="payins",
        summary_sub_code="total", summary_sub_code_modifier=None,
        summary_amount_cents=1_500,
    ))
    db.session.commit()


def _ready(slug):
    sid = _store(slug)
    _setup_departments(sid)
    _seed_reports(sid)
    _seed_extras(sid)
    return sid


def _switch(store_id, key, on):
    update_line(db.session, store_id, key, hidden=not on, user_id=None)
    db.session.commit()


def test_every_extra_has_its_msm_row():
    assert set(REGISTER_EXTRAS) == set(EXTRA_EXPECTED)
    assert set(REGISTER_EXTRAS.values()) == set(EXTRA_ROWS)


def test_an_extra_line_is_not_filled_while_it_is_off():
    with db_session():
        sid = _ready("rx-off")
        values = register_day(db.session, sid, DAY).values
        assert not set(EXTRA_EXPECTED) & set(values)


def test_an_extra_line_switched_on_takes_the_registers_figure_as_a_plus():
    with db_session():
        sid = _ready("rx-on")
        for key in EXTRA_EXPECTED:
            _switch(sid, key, True)
        values = register_day(db.session, sid, DAY).values
        assert {k: values[k] for k in EXTRA_EXPECTED} == EXTRA_EXPECTED
        # The register's own lines did not move.
        for key, cents in BUILTIN_EXPECTED.items():
            assert values[key] == cents, key


def test_only_the_lines_switched_on_are_filled():
    with db_session():
        sid = _ready("rx-some")
        _switch(sid, "safe_drop", True)
        values = register_day(db.session, sid, DAY).values
        assert values["safe_drop"] == 30_000
        assert not ({"pay_ins", "safe_loan", "refunds"} & set(values))


def test_a_safe_loan_moves_the_over_short_by_exactly_itself():
    """Cash put into the drawer from the safe is money In, so a store
    that counts the drawer alone switches the line on and one that
    counts drawer and safe together leaves it off. The shape of one
    real day: 200.00 apart, nothing else moved."""
    with db_session():
        sid = _ready("rx-loan")
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        off = column_totals(entry)
        _switch(sid, "safe_loan", True)
        pull_register_day(db.session, entry)
        db.session.commit()
        on = column_totals(entry)
        assert on["sales"] - off["sales"] == 20_000
        assert on["tenders"] == off["tenders"]


def test_refunds_discounts_and_coupons_are_shown_not_counted():
    """They are already taken off Taxable / Non tax."""
    with db_session():
        sid = _ready("rx-info")
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        before = column_totals(entry)
        for key in ("refunds", "discounts", "store_coupons"):
            _switch(sid, key, True)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert entry.refunds_cents == 399
        assert entry.discounts_cents == 384
        assert entry.store_coupons_cents == 100
        assert column_totals(entry) == before


def test_a_built_in_line_switched_off_is_never_filled():
    with db_session():
        sid = _ready("rx-cards-off")
        _switch(sid, "cards", False)
        _switch(sid, "fuel_amount", False)
        figures = register_day(db.session, sid, DAY)
        assert figures.ready
        assert "cards" not in figures.values
        assert "fuel_amount" not in figures.values
        assert "fuel_gallons" not in figures.counts
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert entry.cards_cents == 0 and entry.fuel_gallons == 0
        assert "cards" not in originals_for(entry)


def test_switching_a_line_off_takes_back_what_the_register_put_there():
    """Like a department moved to another line: the box the register
    filled is emptied on the next pull, a typed number would stay."""
    with db_session():
        sid = _ready("rx-retake")
        _switch(sid, "safe_drop", True)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert entry.safe_drop_cents == 30_000
        _switch(sid, "safe_drop", False)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert entry.safe_drop_cents == 0
        assert "safe_drop" not in originals_for(entry)
