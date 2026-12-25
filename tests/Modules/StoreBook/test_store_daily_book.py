"""Store Daily Book (D-2) — the sheet's arithmetic and write rules.

The page is three columns that must balance; over/short is the
difference between two of them. If that number is wrong the sheet
is worse than useless, so it is pinned from several directions.
"""
from datetime import date

import pytest

from api.Modules.StoreBook.Models import (
    ALWAYS_ON_FIELDS, COUNT_FIELDS, DEFAULT_OFF_FIELDS, FIELD_COLUMN,
    FIELD_GROUPS, MONEY_FIELDS, NOT_IN_TOTAL_FIELDS, RETIRED_COUNT_FIELDS,
    RETIRED_FIELDS, StoreDailyEntry,
)
from api.Modules.StoreBook.Services import (
    DayLockedError, StoreBookError, apply_import, column_totals,
    get_or_create_entry, month_summary, originals_for,
    over_short_cents, restore_original, set_lock, update_entry,
)
from tests._app import db, db_session

DAY = date(2026, 8, 2)


def _store(slug):
    from api.Modules.Tenancy.Models import Store
    s = Store(name=slug, slug=slug, email=f"{slug}@x.com", plan="basic")
    db.session.add(s); db.session.commit()
    return s.id


# ── Field model ─────────────────────────────────────────────


def test_every_declared_field_has_a_column():
    """FIELD_GROUPS drives the page, the API and the totals. A key
    without a column would render an input that silently discards
    what the operator types."""
    for key in MONEY_FIELDS:
        assert hasattr(StoreDailyEntry, f"{key}_cents"), key
    for key in COUNT_FIELDS:
        assert hasattr(StoreDailyEntry, key), key


def test_field_keys_are_unique_across_the_sheet():
    """A duplicated key would make one input overwrite another."""
    assert len(MONEY_FIELDS) == len(set(MONEY_FIELDS))
    assert len(COUNT_FIELDS) == len(set(COUNT_FIELDS))
    assert not set(MONEY_FIELDS) & set(COUNT_FIELDS)


def test_the_sheet_keeps_only_the_registers_own_lines():
    """Owner, 2026-12-10: only what the register's day close fills,
    plus Opening balance and Closing cash; the register's other day
    close figures start off."""
    assert set(MONEY_FIELDS) == {
        "opening_balance", "taxable_sales", "non_taxable_sales",
        "sales_tax", "fuel_amount", "pay_ins", "safe_loan", "refunds",
        "discounts", "store_coupons", "closing_cash", "cards",
        "gas_pos_cards", "house_account", "paid_out_purchases",
        "safe_drop",
        # Payment places of their own (owner, 2026-12-16, P9 / P7).
        "ebt", "loyalty_rewards",
    }
    assert COUNT_FIELDS == ("fuel_gallons",)
    assert ALWAYS_ON_FIELDS == {"opening_balance", "closing_cash"}
    assert DEFAULT_OFF_FIELDS == {
        "pay_ins", "safe_loan", "refunds", "discounts", "store_coupons",
        "house_account", "safe_drop", "ebt", "loyalty_rewards",
    }
    assert NOT_IN_TOTAL_FIELDS == {"refunds", "discounts", "store_coupons"}
    assert not set(RETIRED_FIELDS) & set(MONEY_FIELDS)
    assert not set(RETIRED_COUNT_FIELDS) & set(COUNT_FIELDS)
    # The retired columns are no longer mapped.
    for key in RETIRED_FIELDS:
        assert not hasattr(StoreDailyEntry, f"{key}_cents"), key


def test_every_field_belongs_to_exactly_one_column():
    for key in MONEY_FIELDS:
        assert FIELD_COLUMN[key] in ("sales", "tenders", "deposit")
    assert {c["column"] for c in FIELD_GROUPS} == {
        "sales", "tenders", "deposit",
    }


def test_the_columns_are_called_in_and_out():
    """Owner, 2026-12-15: named like Modisoft; the keys stay."""
    labels = {c["column"]: c["label"] for c in FIELD_GROUPS}
    assert labels["sales"] == "In"
    assert labels["tenders"] == "Out"


# ── The balance ─────────────────────────────────────────────


def test_over_short_is_tenders_minus_sales():
    """Reproduces the real figures from a live competitor sheet:
    sales 20,647.71 vs tenders 20,672.34 → 24.63 over."""
    with db_session():
        sid = _store("sdb-balance")
        e = get_or_create_entry(db.session, sid, DAY)
        update_entry(db.session, e, {
            "taxable_sales": 2_064_771,   # the whole sales column
            "cards": 1_208_534,
            "closing_cash": 780_900,
            "safe_drop": 54_800,
            "paid_out_purchases": 23_000,
        })
        totals = column_totals(e)
        assert totals["sales"] == 2_064_771
        assert totals["tenders"] == 2_067_234
        assert over_short_cents(e) == 2_463   # $24.63 over


def test_over_short_is_negative_when_short():
    with db_session():
        sid = _store("sdb-short")
        e = get_or_create_entry(db.session, sid, DAY)
        update_entry(db.session, e, {
            "taxable_sales": 100_000, "closing_cash": 99_000,
        })
        assert over_short_cents(e) == -1_000


def test_empty_day_balances_at_zero():
    """A day nobody has touched must not look like a shortage."""
    with db_session():
        sid = _store("sdb-empty")
        e = get_or_create_entry(db.session, sid, DAY)
        assert column_totals(e) == {"sales": 0, "tenders": 0, "deposit": 0}
        assert over_short_cents(e) == 0


def test_column_totals_count_each_field_once():
    """Set every money field to $1 — each column total must equal
    its own field count exactly, catching a field summed twice or
    into the wrong column. Refunds, discounts and coupons are shown
    only: never counted."""
    from collections import Counter
    with db_session():
        sid = _store("sdb-once")
        e = get_or_create_entry(db.session, sid, DAY)
        update_entry(db.session, e, {k: 100 for k in MONEY_FIELDS})
        expected = Counter(
            column for key, column in FIELD_COLUMN.items()
            if key not in NOT_IN_TOTAL_FIELDS
        )
        totals = column_totals(e)
        for column, n in expected.items():
            assert totals[column] == n * 100, column


def test_refunds_discounts_and_coupons_are_never_in_a_total():
    """They are already taken off Taxable / Non tax: adding them to a
    column would count the same money twice."""
    with db_session():
        sid = _store("sdb-info")
        e = get_or_create_entry(db.session, sid, DAY)
        update_entry(db.session, e, {
            "refunds": 399, "discounts": 384, "store_coupons": 100,
        })
        assert column_totals(e) == {"sales": 0, "tenders": 0, "deposit": 0}
        assert over_short_cents(e) == 0


# ── Locking ─────────────────────────────────────────────────


def test_locked_day_rejects_operator_edits():
    with db_session():
        sid = _store("sdb-lock")
        e = get_or_create_entry(db.session, sid, DAY)
        set_lock(db.session, e, locked=True, user_id=None)
        with pytest.raises(DayLockedError):
            update_entry(db.session, e, {"taxable_sales": 500})


def test_unlock_restores_editing():
    with db_session():
        sid = _store("sdb-unlock")
        e = get_or_create_entry(db.session, sid, DAY)
        set_lock(db.session, e, locked=True, user_id=None)
        set_lock(db.session, e, locked=False, user_id=None)
        update_entry(db.session, e, {"taxable_sales": 500})
        assert e.taxable_sales_cents == 500


def test_import_still_lands_on_a_locked_day():
    """The lock protects the operator's numbers from being edited,
    not the record from receiving what the register did. Dropping a
    day's POS data because the sheet was locked early would lose
    money with no trace."""
    with db_session():
        sid = _store("sdb-lockimport")
        e = get_or_create_entry(db.session, sid, DAY)
        set_lock(db.session, e, locked=True, user_id=None)
        apply_import(db.session, e, {"taxable_sales": 9_999}, source="gilbarco")
        assert e.taxable_sales_cents == 9_999


# ── Imported values vs operator edits ───────────────────────


def test_import_records_the_original_and_fills_the_field():
    with db_session():
        sid = _store("sdb-import")
        e = get_or_create_entry(db.session, sid, DAY)
        apply_import(
            db.session, e, {"sales_tax": 24_900}, source="gilbarco",
        )
        assert e.sales_tax_cents == 24_900
        assert originals_for(e) == {"sales_tax": 24_900}


def test_operator_edit_survives_a_re_import():
    """The competitor's sheet shows Lottery Sales 417.00 over an
    'Orig. Val: $249.00' — the operator's correction must not be
    silently reverted the next time the POS pushes the same day."""
    with db_session():
        sid = _store("sdb-override")
        e = get_or_create_entry(db.session, sid, DAY)
        apply_import(
            db.session, e, {"sales_tax": 24_900}, source="gilbarco",
        )
        update_entry(db.session, e, {"sales_tax": 41_700})

        apply_import(
            db.session, e, {"sales_tax": 24_900}, source="gilbarco",
        )
        # Operator's number stands...
        assert e.sales_tax_cents == 41_700
        # ...and the register's is still on record beside it.
        assert originals_for(e)["sales_tax"] == 24_900


def test_untouched_field_follows_a_re_import():
    """A value the operator never edited should track the register,
    otherwise a corrected POS figure would never reach the sheet."""
    with db_session():
        sid = _store("sdb-follow")
        e = get_or_create_entry(db.session, sid, DAY)
        apply_import(db.session, e, {"taxable_sales": 1_000}, source="gilbarco")
        apply_import(db.session, e, {"taxable_sales": 2_000}, source="gilbarco")
        assert e.taxable_sales_cents == 2_000


def test_restore_original_takes_the_register_number_back():
    with db_session():
        sid = _store("sdb-restore")
        e = get_or_create_entry(db.session, sid, DAY)
        apply_import(
            db.session, e, {"sales_tax": 24_900}, source="gilbarco",
        )
        update_entry(db.session, e, {"sales_tax": 41_700})
        restore_original(db.session, e, "sales_tax")
        assert e.sales_tax_cents == 24_900


def test_restore_needs_an_imported_value():
    with db_session():
        sid = _store("sdb-norestore")
        e = get_or_create_entry(db.session, sid, DAY)
        with pytest.raises(StoreBookError):
            restore_original(db.session, e, "taxable_sales")


# ── Unknown fields ──────────────────────────────────────────


def test_unknown_field_is_rejected_not_ignored():
    """A typo'd key must not look like a successful save that
    quietly dropped the number."""
    with db_session():
        sid = _store("sdb-unknown")
        e = get_or_create_entry(db.session, sid, DAY)
        with pytest.raises(StoreBookError):
            update_entry(db.session, e, {"grosss_sales": 100})
        with pytest.raises(StoreBookError):
            apply_import(db.session, e, {"nope": 1}, source="gilbarco")


# ── Day + month plumbing ────────────────────────────────────


def test_entry_is_created_on_first_touch_and_reused_after():
    with db_session():
        sid = _store("sdb-getorcreate")
        a = get_or_create_entry(db.session, sid, DAY)
        db.session.commit()
        b = get_or_create_entry(db.session, sid, DAY)
        assert a.id == b.id


def test_month_summary_lists_days_with_totals_and_lock_state():
    with db_session():
        sid = _store("sdb-month")
        e1 = get_or_create_entry(db.session, sid, date(2026, 8, 2))
        update_entry(db.session, e1, {"taxable_sales": 196_300})
        set_lock(db.session, e1, locked=True, user_id=None)
        e2 = get_or_create_entry(db.session, sid, date(2026, 8, 5))
        update_entry(db.session, e2, {"taxable_sales": 50_000})
        # A day in another month must not appear.
        get_or_create_entry(db.session, sid, date(2026, 9, 1))
        db.session.commit()

        rows = month_summary(db.session, sid, 2026, 8)
        assert [r["entry_date"] for r in rows] == ["2026-08-02", "2026-08-05"]
        assert rows[0]["sales_cents"] == 196_300
        assert rows[0]["is_locked"] is True
        assert rows[1]["is_locked"] is False
        # Over / short is Out minus In on every day, also with no closing
        # cash typed (owner, 2026-12-24).
        assert [r["over_short_cents"] for r in rows] == [-196_300, -50_000]
        update_entry(db.session, e2, {"closing_cash": 50_000})
        db.session.commit()
        rows = month_summary(db.session, sid, 2026, 8)
        assert [r["over_short_cents"] for r in rows] == [-196_300, 0]


def test_month_summary_isolates_stores():
    with db_session():
        mine = _store("sdb-mine")
        theirs = _store("sdb-theirs")
        update_entry(
            db.session, get_or_create_entry(db.session, theirs, DAY),
            {"taxable_sales": 999_999},
        )
        db.session.commit()
        assert month_summary(db.session, mine, 2026, 8) == []


# ── Lock read for other writers (register closes) ───────────


def test_assert_day_writable_reads_without_creating_the_day():
    from api.Modules.StoreBook.Services import (
        assert_day_writable, is_day_locked,
    )
    with db_session():
        sid = _store("lockread")
        assert is_day_locked(db.session, sid, DAY) is False
        assert_day_writable(db.session, sid, DAY)
        assert db.session.query(StoreDailyEntry).filter_by(
            store_id=sid,
        ).count() == 0
        entry = get_or_create_entry(db.session, sid, DAY)
        set_lock(db.session, entry, locked=True, user_id=None)
        assert is_day_locked(db.session, sid, DAY) is True
        with pytest.raises(DayLockedError):
            assert_day_writable(db.session, sid, DAY)
        set_lock(db.session, entry, locked=False, user_id=None)
        assert_day_writable(db.session, sid, DAY)
