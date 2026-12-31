"""The day of the deploy: Retail's expense names are copied out of the
money services' list and no month's figure moves
(``d9f3b7c1e5a8``, after ``c7e1a5d9b3f6`` made the table).

Each test is a row of ``api/Modules/RetailPL/SCENARIOS.md``."""
from __future__ import annotations

import importlib.util
from datetime import date, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from api.Modules.RetailPL.Models import (
    RetailExpenseCategory, RetailPLBankLine, RetailPLEntry, RetailPLFigure,
)
from api.Modules.RetailPL.Services import expense_categories as names
from tests._app import db, db_session
from tests._expenses import new_shop
from tests._modules import set_store_modules, turn_on_retail
from tests.Modules.RetailPL.test_retail_pl import _bank, _day, _pl, _said

VERSIONS = Path(__file__).resolve().parents[3] / "alembic" / "versions"
NOV = date(2026, 11, 1)
D = date(2026, 11, 10)


def _module(revision):
    path = next(VERSIONS.glob(f"{revision}_*.py"))
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _move():
    """The deploy, on what the test's database holds."""
    with db_session():
        with Operations.context(
            MigrationContext.configure(db.session.connection()),
        ):
            _module("d9f3b7c1e5a8").upgrade()
        db.session.commit()


# ── A store from before it ───────────────────────────────────


def _old(sid, name, section="expense", archived=False):
    """A P&L category of its own, as Setup → Categories made one."""
    from api.Modules.Monthly.Models import MonthlyPLCategory
    with db_session():
        row = MonthlyPLCategory(
            store_id=sid, name=name, section=section,
            archived_at=datetime(2026, 10, 1) if archived else None,
        )
        db.session.add(row)
        db.session.commit()
        return f"plc_{row.id}"


def _called(sid, field, label="", hidden=False):
    from api.Modules.Monthly.Models import MonthlyLineLabel
    with db_session():
        db.session.add(MonthlyLineLabel(
            store_id=sid, field=field, label=label,
            hidden_at=datetime(2026, 10, 1) if hidden else None,
        ))
        db.session.commit()


def _put(*rows):
    with db_session():
        db.session.add_all(rows)
        db.session.commit()


def _entry(sid, slug, cents, day=D):
    _put(RetailPLEntry(store_id=sid, day=day, slug=slug, amount_cents=cents))


def _figure(sid, key, cents):
    _put(RetailPLFigure(store_id=sid, month=NOV, key=key, amount_cents=cents))


def _on_bank(sid, slug, cents, day=D):
    with db_session():
        return _bank(sid, slug, cents, day).id


def _list(sid):
    """name → (section, still offered)."""
    with db_session():
        return {
            r.name: (r.section, r.deleted_at is None)
            for r in db.session.query(RetailExpenseCategory)
            .filter_by(store_id=sid)
        }


def _slugs(sid):
    with db_session():
        return {
            r.name: f"rec_{r.id}"
            for r in db.session.query(RetailExpenseCategory)
            .filter_by(store_id=sid)
        }


def _statement(sid):
    """Part, source, name → cents; what was not counted; the profits."""
    with db_session():
        pl = _pl(sid)
        return {
            (part, x.source, _said(x)): x.amount_cents
            for part in ("cost", "expenses", "other_income")
            for x in getattr(pl, part)
        }, {(_said(x), x.reason): x.amount_cents for x in pl.left_out}, (
            pl.net_profit_cents, pl.fuel_profit_cents)


# ── What moves ───────────────────────────────────────────────


def test_the_statement_is_the_same_after_the_move():
    """A shop with one of everything it could have before."""
    sid = new_shop()
    ice, atm = _old(sid, "Ice"), _old(sid, "ATM", "income")
    _called(sid, "other_expense_1", "Payroll")
    with db_session():
        _day(sid, D, taxable_sales=1_000_000, fuel_amount=300_000)
    _entry(sid, "pl_other_taxes", 10_000)
    _entry(sid, "pl_other_expense_1", 50_000)
    _entry(sid, ice, 2_000)
    _entry(sid, atm, 8_000)
    _entry(sid, "goods", 400_000)
    _entry(sid, "fuel", 250_000)
    # The bank: one is a typed amount's own row, one is changed, one is
    # left out, one is the bank's charge.
    _on_bank(sid, "pl_other_taxes", -10_000, date(2026, 11, 14))
    _on_bank(sid, "pl_credit_card_fees", -3_000)
    _on_bank(sid, ice, -700)
    _on_bank(sid, "bank_charge_230", -1_500)
    _figure(sid, "pl_credit_card_fees", 3_500)
    _put(RetailPLBankLine(store_id=sid, slug=ice, counted=False))
    _move()

    lines, left, (net, fuel) = _statement(sid)
    assert lines == {
        ("cost", "typed", "goods"): 400_000,
        ("expenses", "typed", "Taxes and licenses"): 10_000,
        ("expenses", "typed", "Payroll"): 50_000,
        ("expenses", "typed", "Ice"): 2_000,
        ("expenses", "bank", "Credit card fees"): 3_500,
        ("expenses", "bank", "bank_charges"): 1_500,
        ("other_income", "typed", "ATM"): 8_000,
    }
    assert left == {
        ("Taxes and licenses", "typed"): 10_000, ("Ice", "choice"): 700,
    }
    assert fuel == 50_000
    assert net == (
        1_000_000 - 400_000 + 50_000 + 8_000
        - 10_000 - 50_000 - 2_000 - 3_500 - 1_500
    )
    # Nothing is left on a money services name.
    with db_session():
        for model, column in (
            (RetailPLEntry, "slug"), (RetailPLFigure, "key"),
            (RetailPLBankLine, "slug"),
        ):
            for (slug,) in db.session.query(getattr(model, column)):
                assert not slug.startswith(("pl_", "plc_")), slug


def test_unused_names_are_copied():
    """The store's own names wait in the new list; ready-made money
    services ones do not come, nor what is built in now."""
    from api.Modules.Monthly.Models import CategoryTemplate
    with db_session():
        db.session.query(CategoryTemplate).delete()
        for kind, name in (
            ("msb", "Wire fees"), ("msb", "Rent"), ("cstore", "Rent"),
            ("cstore", "Ice"),
        ):
            db.session.add(CategoryTemplate(
                business_type=kind, section="expense", name=name, parent="",
                position=0))
        db.session.commit()
    sid = new_shop()
    for name in ("Wire fees", "Rent", "Ice", "Beer license", "Bank charges",
                 "Fuel purchases"):
        _old(sid, name)
    _old(sid, "Lottery commission", "income")
    _old(sid, "Old one", archived=True)
    _called(sid, "other_expense_2", "Security")
    _called(sid, "other_expense_3", "Hidden", hidden=True)
    _move()
    assert _list(sid) == {
        "Rent": ("expense", True), "Ice": ("expense", True),
        "Beer license": ("expense", True), "Security": ("expense", True),
    }


def test_a_clash_gets_a_number():
    """Two names that are one word were two lines: they stay two."""
    sid = new_shop()
    _entry(sid, _old(sid, "Rent"), 1_000)
    _entry(sid, _old(sid, " rent "), 2_000)
    # One word in both halves is two lines too.
    _entry(sid, _old(sid, "Rent", "income"), 4_000)
    _move()
    lines, _left, _net = _statement(sid)
    assert lines == {
        ("expenses", "typed", "Rent"): 1_000,
        ("expenses", "typed", "rent 2"): 2_000,
        ("other_income", "typed", "Rent 3"): 4_000,
    }
    # A name as long as a name may be is cut, never refused.
    long = new_shop()
    for tail in ("x", "X"):
        _entry(long, _old(long, "y" * 59 + tail), 100)
    _move()
    made = _list(long)
    assert len(made) == 2 and all(len(n) <= names.MAX_NAME for n in made)


@pytest.mark.parametrize("money_services", ["never", "on", "off by its switch"])
def test_a_shops_bank_rows_move(money_services):
    from api.Modules.BankSync.Models import BankRule, BankTransaction
    sid = new_shop("cstore" if money_services == "never" else "msb_hybrid")
    if money_services != "never":
        turn_on_retail(sid)
    if money_services == "off by its switch":
        set_store_modules(sid, "module_money_services", enabled=False)
    ice = _old(sid, "Ice")
    gone = _old(sid, "Archived", archived=True)
    rows = {
        slug: _on_bank(sid, slug, -1_000)
        for slug in (ice, "pl_other_taxes", "bank_charge_230", "ignore", "", gone)
    }
    _put(
        BankRule(store_id=sid, enabled=True, priority=1, target_kind=ice,
                 desc_match_type="contains", desc_match_value="ICE"),
        BankRule(store_id=sid, enabled=True, priority=2, target_kind="ignore",
                 desc_match_type="contains", desc_match_value="X"),
    )
    _move()
    with db_session():
        now = {
            old: db.session.get(BankTransaction, tid).category_slug or ""
            for old, tid in rows.items()
        }
        rules = [r.target_kind for r in db.session.query(BankRule)
                 .filter_by(store_id=sid).order_by(BankRule.priority)]
    if money_services == "on":
        # There the category says whose P&L a row is on.
        assert now == {slug: slug for slug in rows}
        assert rules == [ice, "ignore"]
        assert _list(sid) == {"Ice": ("expense", True)}
        return
    slug = _slugs(sid)
    assert now == {
        ice: slug["Ice"], "pl_other_taxes": slug["Taxes and licenses"],
        gone: slug["Archived"],
        "bank_charge_230": "bank_charge_230", "ignore": "ignore", "": "",
    }
    assert rules == [slug["Ice"], "ignore"]
    assert _list(sid)["Archived"] == ("expense", False)


def test_old_names_that_mean_a_kind():
    """The statement read these as fuel and the lottery already."""
    from api.Modules.BankSync.Models import BankRule
    sid = new_shop()
    fuel = _old(sid, "Fuel purchases")
    lotto = _old(sid, "Scratch off commissions", "income")
    with db_session():
        _day(sid, D, fuel_amount=300_000)
    _entry(sid, fuel, 100_000)
    _entry(sid, lotto, 5_000)
    _on_bank(sid, fuel, -90_000)
    _figure(sid, fuel, 1)       # counted for nothing: named, as before
    _put(
        RetailPLBankLine(store_id=sid, slug=fuel, counted=False),
        BankRule(store_id=sid, enabled=True, priority=1, target_kind=fuel,
                 desc_match_type="contains", desc_match_value="JOBBER"),
    )
    _move()
    lines, left, (net, fuel_profit) = _statement(sid)
    assert fuel_profit == 300_000 - 190_000
    assert lines == {("other_income", "typed", "lottery"): 5_000}
    assert left == {("Fuel purchases", "changed"): 1} and net == 115_000
    with db_session():
        (rule,) = db.session.query(BankRule).filter_by(store_id=sid)
        assert rule.target_kind == "rec_fuel"
    # No picker has the old word beside the kind.
    assert all(not offered for _half, offered in _list(sid).values())


def test_an_archived_name_comes_as_deleted():
    sid = new_shop()
    _entry(sid, _old(sid, "Beer", archived=True), 3_000)
    _called(sid, "other_taxes", hidden=True)
    _entry(sid, "pl_other_taxes", 4_000)
    _move()
    assert _list(sid) == {
        "Beer": ("expense", False), "Taxes and licenses": ("expense", False),
    }
    lines, _left, _net = _statement(sid)
    assert lines == {
        ("expenses", "typed", "Beer"): 3_000,
        ("expenses", "typed", "Taxes and licenses"): 4_000,
    }
    with db_session():
        assert {o.slug for o in names.expense_options(db.session, sid)} == set(
            names.BUILT_IN)


def test_the_move_runs_once():
    from api.Modules.Billing.Models import FeatureFlag, StoreFeatureOverride
    _move()                                 # nothing there at all
    sid, msb = new_shop(), new_shop("msb_hybrid")
    _entry(sid, _old(sid, "Ice"), 3_000)
    _old(sid, "Unused")
    _old(msb, "Fuel surcharge")
    _put(
        FeatureFlag(key="module_check_cashing", label="x",
                    enabled_by_default=True),
        StoreFeatureOverride(
            store_id=msb, flag_key="module_check_cashing", enabled=False),
        StoreFeatureOverride(
            store_id=msb, flag_key="tv_display", enabled=True),
    )
    _move()
    first = (_list(sid), _statement(sid))
    assert set(first[0]) == {"Ice", "Unused"}
    # Money services alone has no Retail list.
    assert _list(msb) == {}
    with db_session():
        assert [o.flag_key for o in db.session.query(StoreFeatureOverride)
                .filter_by(store_id=msb)] == ["tv_display"]
        assert db.session.query(FeatureFlag).filter_by(
            key="module_check_cashing").first() is None
    _move()
    assert (_list(sid), _statement(sid)) == first


def test_the_shops_lists_get_what_they_lacked():
    """A new shop's list starts empty, so what it used to pick out of
    the money services' lines has to be there to tick."""
    from api.Modules.Monthly.Models import CategoryTemplate

    def of(kind):
        with db_session():
            return [t.name for t in db.session.query(CategoryTemplate)
                    .filter_by(business_type=kind)
                    .order_by(CategoryTemplate.position, CategoryTemplate.id)]

    with db_session():
        db.session.query(CategoryTemplate).delete()
        db.session.commit()
    _put(*[
        CategoryTemplate(
            business_type=kind, section="expense", name=name, parent="",
            position=n)
        for kind, listed in {
            "cstore": ("Rent", "Insurance"), "gas_station": ("Rent", "payroll "),
            "msb": ("Rent", "Insurance"),
        }.items() for n, name in enumerate(listed)
    ])
    for _again in range(2):
        _move()
        assert of("cstore") == [
            "Rent", "Payroll", "Payroll taxes", "Credit card fees",
            "Taxes and licenses", "Insurance",
        ]
        # He has one of them already, in his own letters.
        assert of("gas_station") == [
            "Rent", "Payroll taxes", "Credit card fees", "Taxes and licenses",
            "payroll ",
        ]
        assert of("msb") == ["Rent", "Insurance"]
        assert of("grocery") == []          # emptied: it stays so


# ── The lists it spells out, and the table ───────────────────


def test_the_moves_lists_are_the_apps_own():
    """A migration imports no application code, so what it spells out is
    held to it here."""
    from api.Modules.BankSync.Services import BANK_PL_CATEGORIES
    from api.Modules.Billing.Services.feature_flags import (
        _BUSINESS_TYPE_MODULE_DEFAULTS as bundles,
    )
    from api.Modules.Monthly.Services.labels import (
        MONTHLY_LINE_DEFAULTS, MONTHLY_LINE_SECTIONS,
    )
    from api.Modules.RetailPL.Services.commission import is_lottery_commission
    move = _module("d9f3b7c1e5a8")
    assert move.MODULES == {
        kind: (on["module_money_services"], on["module_day_close"])
        for kind, on in bundles.items()
    }
    assert set(move.SHOPS) == {k for k, (ms, _dc) in move.MODULES.items() if not ms}
    assert move.LINES == {
        slug: (field, MONTHLY_LINE_DEFAULTS[field],
               MONTHLY_LINE_SECTIONS[field] == "Income")
        for slug, field in BANK_PL_CATEGORIES.items()
    }
    assert {move._key(w) for w in move.BUILT_IN} == set(names._BUILT_IN_NAMES)
    from api.Modules.Monthly.Services.starter_categories import _SHOPS_ONLY
    assert {move._key(w) for w in move.SHOP_NAMES} == _SHOPS_ONLY
    for name in ("Lottery commission", "Scratch commissions", "Comisión lotería",
                 "Lottery", "Commission", "ATM commission", "raspaditos comisión"):
        assert (move._kind(name, True) == "lottery") is bool(
            is_lottery_commission(name.casefold())), name


def test_the_table_is_the_models():
    """``c7e1a5d9b3f6``: the table and the one new column, additive."""
    engine = sa.create_engine("sqlite://")
    module = _module("c7e1a5d9b3f6")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE retail_pl_entry (id INTEGER)"))
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
            module.upgrade()                # running it again is harmless
            seen = sa.inspect(conn)
            assert {
                c["name"]: c["nullable"]
                for c in seen.get_columns("retail_expense_category")
            } == {
                c.name: c.nullable for c in RetailExpenseCategory.__table__.columns
            }
            (paid,) = [c for c in seen.get_columns("retail_pl_entry")
                       if c["name"] == "paid_by"]
            assert paid["nullable"]
            module.downgrade()
        assert sa.inspect(conn).get_table_names() == ["retail_pl_entry"]
