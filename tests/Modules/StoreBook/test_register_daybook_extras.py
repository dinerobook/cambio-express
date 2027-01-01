"""The Daily book's register extras (owner, 2026-12-16).

Pinned:
* S4 — the month calendar's ✓ / ✗: the pre-tax sales of the day's
  counted transactions (by reporting date) beside the day close's own
  sales figure (MSM totalizer), only when both exist, only with the
  register Daily book on and from the day it was switched on;
* P16 part 2 — a day before the register Daily book was switched on
  stays as it was: no register block, no register figures, no pull, no
  Use; the switch-on date is recorded once by the superadmin's switch;
* P5 — Cards and Gas POS Cards by brand from the transactions, one name
  per brand, with the difference from the register's figure;
* P9 / P7 — EBT and Loyalty Rewards are payment places with lines of
  their own, on while a number is there;
* P8 — Chevron Rewards owed back = the day's loyaltyDiscount line
  promotions, as a plus figure, in no total.
"""
from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from pathlib import Path

import pytest

from api.Modules.PosImport.Models import (
    PosTransaction, PosTransactionLine, PosTransactionTender,
)
from api.Modules.StoreBook.Models import StoreRegisterBookStart
from api.Modules.StoreBook.Services import get_or_create_entry, originals_for
from api.Modules.StoreBook.Services.day_transactions import (
    brand_of, card_brands, chevron_rewards_cents, sales_checks,
)
from api.Modules.StoreBook.Services.lines import off_lines
from api.Modules.StoreBook.Services.payment_types import save_payment_types
from api.Modules.StoreBook.Services.register_day import (
    REGISTER_DAY_FLAG, RegisterDayBeforeStart, before_register_start,
    pull_register_day, record_register_start, register_day,
    register_day_open, register_from_date, register_lines,
)
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import (
    DAY, DAY_ISO, _flag_on, _seed_reports, _setup_departments, _store,
)

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "alembic" / "versions" / "f2b8d4a6c9e1_daily_book_register_extras.py"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


_SEQ = [0]


def _txn(store_id, *, day=DAY, kind="sale", net=0, tax=0, superseded=False,
         tenders=(), lines=()):
    """One transaction on ``day`` (its reporting date; Passport's
    BusinessDate is the day before, as an 11:59 PM store sends it)."""
    _SEQ[0] += 1
    t = PosTransaction(
        store_id=store_id, business_date=day - timedelta(days=1),
        reporting_date=day, dated_by_period=True,
        source_file=f"PJR{_SEQ[0]}.xml", kind=kind, net_cents=net,
        tax_cents=tax, grand_total_cents=net, superseded=superseded,
    )
    db.session.add(t)
    db.session.flush()
    for code, brand, cents, *status in tenders:
        db.session.add(PosTransactionTender(
            transaction_id=t.id, store_id=store_id,
            business_date=t.business_date, reporting_date=day, code=code,
            card_brand=brand, amount_cents=cents,
            status=status[0] if status else "normal",
        ))
    for reason, cents, *status in lines:
        db.session.add(PosTransactionLine(
            transaction_id=t.id, store_id=store_id,
            business_date=t.business_date, reporting_date=day,
            description="Fuel", promotion_reason=reason,
            promotion_cents=cents, amount_cents=1_000,
            status=status[0] if status else "normal",
        ))
    db.session.commit()
    return t


def _seed_transactions(store_id, *, day=DAY, pre_tax=205_400):
    """A day whose counted transactions sold ``pre_tax`` before tax
    (the day close's totalizer says 205,400), with card tenders and
    Chevron Rewards promotions, plus what must never count: a void, a
    superseded prepay deposit, a cancelled tender and line, cash."""
    _txn(
        store_id, day=day, net=pre_tax + 4_100, tax=4_100,
        tenders=[
            ("creditCards", "VISA", 10_000),
            ("creditCards", "MASTERCARD", 5_000),
            ("creditCards", "MC", 1_000),
            ("debitCards", None, 2_000),
            ("outsideCredit", "WEX FLEET", 30_000),
            ("outsideCredit", "VISA", 24_000),
            ("cash", None, 40_000),
            ("creditCards", "AMEX", 9_999, "cancel"),
        ],
        lines=[
            ("loyaltyDiscount", -148),
            ("loyaltyDiscount", -52),
            ("managerPromotion", -300),
            ("loyaltyDiscount", -1_000, "cancel"),
        ],
    )
    _txn(store_id, day=day, kind="void", net=99_999, tax=0,
         tenders=[("creditCards", "VISA", 99_999)],
         lines=[("loyaltyDiscount", -777)])
    _txn(store_id, day=day, net=6_000, tax=0, superseded=True,
         tenders=[("creditCards", "VISA", 6_000)])


# ── P5: one name per brand ──────────────────────────────────


@pytest.mark.parametrize("provider,code,expected", [
    ("VISA", "creditCards", ("visa", "Visa")),
    ("MASTERCARD", "creditCards", ("mastercard", "Mastercard")),
    ("mc", "creditCards", ("mastercard", "Mastercard")),
    ("AMEX", "outsideCredit", ("amex", "AMEX")),
    ("DISCOVER", "creditCards", ("discover", "Discover")),
    ("Debit", "debitCards", ("debit", "Debit")),
    (None, "debitCards", ("debit", "Debit")),
    (None, "creditCards", ("unknown", "")),
    ("WEX FLEET", "outsideCredit", ("fleet", "WEX")),
    ("VOYAGER", "outsideCredit", ("fleet", "Voyager")),
    ("FUELMAN", "outsideCredit", ("fleet", "Fuelman")),
    ("MCFLEET", "outsideCredit", ("fleet", "Mastercard Fleet")),
    ("VISAEFLT2", "outsideCredit", ("fleet", "Visa Fleet")),
    ("GIFT CARD", "creditCards", ("gift", "Gift card")),
    ("EBT", "debitCards", ("ebt", "EBT")),
    ("  CHEVRON/GE ", "creditCards", ("other", "CHEVRON/GE")),
    ("P97", "outsideMobileCredit", ("other", "P97")),
])
def test_a_brand_has_one_name(provider, code, expected):
    assert brand_of(provider, code) == expected


def test_cards_by_brand_on_their_own_line():
    """Inside cards under Cards, pay-at-the-pump under Gas POS Cards;
    only counted transactions, normal tenders, card tender codes."""
    with db_session():
        sid = _store("dbx-brands")
        _seed_transactions(sid)
        lists = {b.line: b for b in card_brands(db.session, sid, DAY)}
        inside = [(r.group, r.name, r.amount_cents, r.count)
                  for r in lists["cards"].rows]
        assert inside == [
            ("visa", "Visa", 10_000, 1),
            ("mastercard", "Mastercard", 6_000, 2),
            ("debit", "Debit", 2_000, 1),
        ]
        assert lists["cards"].total_cents == 18_000
        pump = [(r.group, r.name, r.amount_cents) for r in lists["gas_pos_cards"].rows]
        assert pump == [("visa", "Visa", 24_000), ("fleet", "WEX", 30_000)]
        # Another day has none.
        assert card_brands(db.session, sid, DAY + timedelta(days=1)) == []


def test_chevron_rewards_are_owed_back_as_a_plus_figure():
    with db_session():
        sid = _store("dbx-chevron")
        _seed_transactions(sid)
        assert chevron_rewards_cents(db.session, sid, DAY) == 200
        assert chevron_rewards_cents(db.session, sid, DAY + timedelta(days=1)) == 0


# ── S4: does the day add up? ────────────────────────────────


def test_sales_check_needs_both_sides():
    with db_session():
        sid = _store("dbx-check")
        _seed_reports(sid)
        _seed_transactions(sid)
        # The next day: transactions, no day close → no check.
        _seed_transactions(sid, day=DAY + timedelta(days=1))
        checks = sales_checks(db.session, sid, DAY - timedelta(days=3),
                              DAY + timedelta(days=3))
        assert checks == {DAY: (205_400, 205_400)}

        other = _store("dbx-check-off")
        _seed_reports(other)
        _seed_transactions(other, pre_tax=204_400)
        assert sales_checks(db.session, other, DAY, DAY) == {
            DAY: (204_400, 205_400),
        }
        # A day close with no transactions → no check.
        lone = _store("dbx-check-lone")
        _seed_reports(lone)
        assert sales_checks(db.session, lone, DAY, DAY) == {}


def test_the_month_marks_days_only_with_the_register_daily_book(
    client, test_store_id,
):
    with db_session():
        _seed_reports(test_store_id)
        _seed_transactions(test_store_id, pre_tax=204_400)
    h = _h(login_admin(client, test_store_id))
    url = f"/api/v2/storebook/month?year={DAY.year}&month={DAY.month}"
    # Flag off: no marks.
    assert client.get(url, headers=h).json()["sales_checks"] == []
    with db_session():
        _flag_on(test_store_id)
    body = client.get(url, headers=h).json()
    assert body["sales_checks"] == [{
        "entry_date": DAY_ISO, "transactions_cents": 204_400,
        "register_cents": 205_400,
    }]
    # Switched on after the day: the day stays as it was (no mark).
    with db_session():
        record_register_start(db.session, test_store_id,
                              DAY + timedelta(days=1), user_id=None)
        db.session.commit()
    assert client.get(url, headers=h).json()["sales_checks"] == []


# ── P16 part 2: days before the switch ──────────────────────


def test_the_first_switch_on_date_is_kept():
    with db_session():
        sid = _store("dbx-start")
        assert register_from_date(db.session, sid) is None
        assert record_register_start(db.session, sid, DAY, user_id=None)
        assert not record_register_start(
            db.session, sid, DAY + timedelta(days=9), user_id=None)
        db.session.commit()
        assert register_from_date(db.session, sid) == DAY
        assert before_register_start(db.session, sid, DAY - timedelta(days=1))
        assert not before_register_start(db.session, sid, DAY)


def test_a_day_before_the_switch_is_never_pulled():
    with db_session():
        sid = _store("dbx-before")
        _setup_departments(sid)
        _seed_reports(sid)
        _flag_on(sid)
        record_register_start(db.session, sid, DAY + timedelta(days=1), user_id=None)
        db.session.commit()
        assert not register_day_open(db.session, sid, DAY)
        entry = get_or_create_entry(db.session, sid, DAY)
        with pytest.raises(RegisterDayBeforeStart):
            pull_register_day(db.session, entry)
        assert originals_for(entry) == {}
        # On the switch-on day itself it is pulled as before.
        db.session.query(StoreRegisterBookStart).filter_by(store_id=sid).one().from_date = DAY
        db.session.commit()
        assert register_day_open(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert originals_for(entry)["cards"] == 55_000


def test_the_day_page_before_and_after_the_switch(client, test_store_id):
    with db_session():
        _setup_departments(test_store_id)
        _seed_reports(test_store_id)
        _seed_transactions(test_store_id)
        _flag_on(test_store_id)
        # A pull from before the from-date existed left figures behind.
        entry = get_or_create_entry(db.session, test_store_id, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
    h = _h(login_admin(client, test_store_id))
    after = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=h).json()
    reg = after["register_day"]
    assert reg["sales_check"] == {
        "entry_date": DAY_ISO, "transactions_cents": 205_400,
        "register_cents": 205_400,
    }
    assert reg["chevron_rewards_cents"] == 200
    cards = {b["line"]: b for b in reg["card_brands"]}
    assert cards["cards"]["total_cents"] == 18_000
    assert cards["cards"]["register_cents"] == 55_000
    assert cards["cards"]["difference_cents"] == -37_000
    assert cards["gas_pos_cards"]["difference_cents"] == 0
    assert after["originals"]["cards"] == 55_000

    with db_session():
        record_register_start(db.session, test_store_id,
                              DAY + timedelta(days=1), user_id=None)
        db.session.commit()
    before = client.get(f"/api/v2/storebook/{DAY_ISO}", headers=h).json()
    # As it was: no register block, no figure under a box, no Use.
    assert before["register_day"] is None
    assert before["originals"] == {}
    assert before["values"]["cards"] == after["values"]["cards"]
    assert client.post(
        f"/api/v2/storebook/{DAY_ISO}/register", headers=h,
    ).status_code == 409
    assert client.post(
        f"/api/v2/storebook/{DAY_ISO}/restore", headers=h,
        json={"field_key": "cards"},
    ).status_code == 409


def test_the_superadmin_switch_records_the_day(client, test_store_id):
    from api.Modules.Audit.Models import SuperadminAuditLog
    from api.Modules.Billing.Models import FeatureFlag
    from tests.conftest import login_superadmin
    with db_session():
        if db.session.query(FeatureFlag).filter_by(key=REGISTER_DAY_FLAG).first() is None:
            db.session.add(FeatureFlag(
                key=REGISTER_DAY_FLAG, label="x", enabled_by_default=False,
            ))
            db.session.commit()
    h = _h(login_superadmin(client))
    url = f"/api/v2/feature-flags/{REGISTER_DAY_FLAG}/stores/{test_store_id}"
    assert client.put(url, headers=h, json={"enabled": False}).status_code == 200
    with db_session():
        assert register_from_date(db.session, test_store_id) is None
    assert client.put(url, headers=h, json={"enabled": True}).status_code == 200
    with db_session():
        first = register_from_date(db.session, test_store_id)
        assert first is not None
        row = db.session.query(StoreRegisterBookStart).filter_by(
            store_id=test_store_id).one()
        row.from_date = date(2026, 1, 1)
        db.session.commit()
        details = [a.details for a in db.session.query(SuperadminAuditLog)
                   .filter_by(action="set_feature_override")]
        assert any("register daily book from" in (d or "") for d in details)
    # Off and on again keeps the first date.
    client.put(url, headers=h, json={"enabled": False})
    client.put(url, headers=h, json={"enabled": True})
    with db_session():
        assert register_from_date(db.session, test_store_id) == date(2026, 1, 1)


# ── P9 / P7: EBT and Loyalty Rewards ────────────────────────


def test_ebt_and_loyalty_numbers_go_on_lines_of_their_own():
    with db_session():
        sid = _store("dbx-ebt")
        _setup_departments(sid)
        _seed_reports(sid)
        # No guess: number 6 is still not placed, both lines off.
        figures = register_day(db.session, sid, DAY)
        assert "ebt" not in figures.values
        assert "loyalty_rewards" not in figures.values
        assert {"ebt", "loyalty_rewards"} <= off_lines(db.session, sid)
        assert "ebt" not in register_lines(db.session, sid)

        changed = save_payment_types(db.session, sid, [
            {"code": "6", "place": "ebt", "name": "EBT"},
        ], user_id=None)
        db.session.commit()
        assert "daily book line ebt: on" in changed
        assert "ebt" not in off_lines(db.session, sid)
        assert "loyalty_rewards" in off_lines(db.session, sid)
        figures = register_day(db.session, sid, DAY)
        assert figures.values["ebt"] == 500
        assert figures.values["cards"] == 55_000
        assert "ebt" in register_lines(db.session, sid)
        assert [i.code for i in figures.unplaced if i.kind == "payment_type"] == []

        save_payment_types(db.session, sid, [
            {"code": "6", "place": "loyalty", "name": "Cartzie"},
        ], user_id=None)
        db.session.commit()
        figures = register_day(db.session, sid, DAY)
        assert figures.values["loyalty_rewards"] == 500
        # Its only number left it: no box, and no figure.
        assert "ebt" not in figures.values
        assert "ebt" in off_lines(db.session, sid)
        assert "loyalty_rewards" in register_lines(db.session, sid)


def test_a_switched_off_ebt_line_is_not_switched_on_again_by_a_rename():
    """Only a number newly put on the line switches it on; renaming a
    number already there leaves the store's own switch alone."""
    from api.Modules.StoreBook.Services.lines import update_line
    with db_session():
        sid = _store("dbx-ebt-off")
        save_payment_types(db.session, sid, [
            {"code": "6", "place": "ebt", "name": ""},
        ], user_id=None)
        update_line(db.session, sid, "ebt", hidden=True, user_id=None)
        changed = save_payment_types(db.session, sid, [
            {"code": "6", "place": "ebt", "name": "Food Stamps"},
        ], user_id=None)
        db.session.commit()
        assert "ebt" in off_lines(db.session, sid)
        assert not any("line ebt" in c for c in changed)


def test_the_chart_lists_the_ebt_numbers(client, test_store_id):
    with db_session():
        _setup_departments(test_store_id)
        _seed_reports(test_store_id)
        _flag_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    r = client.put("/api/v2/storebook/accounts", headers=h, json={
        "payment_types": [{"code": "6", "place": "ebt", "name": "EBT"}],
    })
    assert r.status_code == 200, r.text
    ebt = next(f for f in r.json()["fixed"] if f["line"] == "ebt")
    # 8 is on it in every store.
    assert (ebt["source"], ebt["detail"]) == ("payment_types", "6, 8")
    day = client.post(f"/api/v2/storebook/{DAY_ISO}/register", headers=h).json()
    assert day["values"]["ebt"] == 500
    # Out like Cards.
    assert any(
        f["key"] == "ebt"
        for col in day["layout"] if col["column"] == "tenders"
        for s in col["sections"] for f in s["fields"]
    )


# ── The migration ───────────────────────────────────────────


def _load_migration():
    spec = importlib.util.spec_from_file_location(MIGRATION.stem, MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_imports_no_application_code():
    assert "from api" not in MIGRATION.read_text(encoding="utf-8")


def test_upgrade_dates_stores_already_on_and_frees_the_new_codes(
    tmp_path, monkeypatch,
):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    m = _load_migration()
    url = f"sqlite:///{tmp_path / 'extras.db'}"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    engine = create_engine(url)

    command.upgrade(cfg, m.down_revision)
    with engine.begin() as conn:
        # Every other column a store row must have, as 0 / "".
        required = [
            (c[1], c[2]) for c in conn.execute(text("PRAGMA table_info(tenancy_store)"))
            if c[3] and c[4] is None and c[1] not in
            ("id", "name", "slug", "email", "plan", "timezone")
        ]
        names = "".join(f", {n}" for n, _ in required)
        values = "".join(
            ", ''" if "CHAR" in str(t).upper() or "TEXT" in str(t).upper() else ", 0"
            for _, t in required
        )
        for sid, slug, zone in ((1, "a", "America/Chicago"), (2, "b", None),
                                (3, "c", None)):
            conn.execute(text(
                f"INSERT INTO tenancy_store (id, name, slug, email, plan, timezone{names}) "
                f"VALUES (:i, :s, :s, :e, 'basic', :z{values})"
            ), {"i": sid, "s": slug, "e": f"{slug}@x.com", "z": zone})
        conn.execute(text(
            "INSERT INTO billing_store_feature_override "
            "(store_id, flag_key, enabled, updated_at) VALUES "
            "(1, 'register_day_book', 1, '2026-12-10 03:00:00'), "
            "(2, 'register_day_book', 0, '2026-12-10 03:00:00'), "
            "(3, 'fuel_book', 1, '2026-12-10 03:00:00')"
        ))
        conn.execute(text(
            "INSERT INTO retail_store_book_line "
            "(id, store_id, builtin_key, name, \"column\", hidden, sort_order, "
            "code, source, formula, carry_from, in_total) VALUES "
            "(1, 1, NULL, 'EBT', 'tenders', 0, 1, 'EBT', 'entry', NULL, NULL, 1), "
            "(2, 1, NULL, 'EBT 2', 'tenders', 0, 2, 'EBT_2', 'entry', NULL, NULL, 1), "
            "(3, 1, NULL, 'Both', 'hidden', 0, 3, 'BOTH', 'formula', "
            "'ebt + EBT_2 + CARDS', NULL, 1), "
            "(4, 2, NULL, 'EBT', 'tenders', 0, 1, 'EBT', 'carry', NULL, 'EBT', 1)"
        ))
    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")  # idempotent
    with engine.begin() as conn:
        starts = conn.execute(text(
            "SELECT store_id, from_date FROM retail_store_register_book_start"
        )).fetchall()
        # 03:00 UTC on the 10th is the 9th in Chicago.
        assert [(int(s), str(d)) for s, d in starts] == [(1, "2026-12-09")]
        lines = dict(conn.execute(text(
            "SELECT id, code FROM retail_store_book_line ORDER BY id"
        )).fetchall())
        assert lines == {1: "EBT_3", 2: "EBT_2", 3: "BOTH", 4: "EBT_2"}
        formula = conn.execute(text(
            "SELECT formula FROM retail_store_book_line WHERE id = 3"
        )).scalar()
        assert formula == "EBT_3 + EBT_2 + CARDS"
        carry = conn.execute(text(
            "SELECT carry_from FROM retail_store_book_line WHERE id = 4"
        )).scalar()
        assert carry == "EBT_2"
        cols = {c[1] for c in conn.execute(text(
            "PRAGMA table_info(retail_store_daily_entry)"
        ))}
        assert {"ebt_cents", "loyalty_rewards_cents"} <= cols
