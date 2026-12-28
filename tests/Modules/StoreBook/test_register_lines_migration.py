"""Revision e7a2c9d4b6f1 (owner, 2026-12-10, retail only): the Daily
book keeps only the register's own lines. Run against a real database
built by the revisions before it: the retired lines are emptied (not
dropped, the previous release still reads them while this one starts),
their register figures, switches and department placements go, and
each store gets one line per department type it uses."""
import importlib.util
from pathlib import Path

from api.Modules.DayClose.Models import OUT_MONEY_TYPE, OUT_SIDE_TYPES
from api.Modules.StoreBook.Models import (
    MONEY_FIELDS, RETIRED_COUNT_FIELDS, RETIRED_FIELDS,
)

ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "alembic" / "versions" / "e7a2c9d4b6f1_daily_book_register_lines.py"


def _load():
    spec = importlib.util.spec_from_file_location(PATH.stem, PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_revision_lists_match_the_model():
    m = _load()
    assert tuple(m._RETIRED) == RETIRED_FIELDS
    assert set(m._RETIRED_COUNTS) <= set(RETIRED_COUNT_FIELDS)
    assert set(m._MONEY_FIELDS) <= set(MONEY_FIELDS)
    # "Money paid out" came later, with its side (e4b9c7a1d3f6).
    assert set(m._OUT_TYPES) == OUT_SIDE_TYPES - {OUT_MONEY_TYPE}


def test_upgrade_empties_the_retired_lines_and_makes_a_line_per_type(
    tmp_path, monkeypatch,
):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect, text

    m = _load()
    url = f"sqlite:///{tmp_path / 'lines.db'}"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    engine = create_engine(url)

    command.upgrade(cfg, m.down_revision)
    with engine.begin() as conn:
        # Store 1: lottery sold and cashed, money orders, merchandise,
        # fuel, a deleted check cashing department, and a line of its
        # own named like a type. Store 2: nothing but merchandise.
        # A negative Misc department (a payout) gets the Misc payout
        # line; a negative cashed one keeps its type's own line.
        for i, (store, name, kind, active, negative) in enumerate((
            (1, "Lottery", "lottery_sell", True, False),
            (1, "Lottery PO", "lottery_cash", True, True),
            (1, "Scratch PO", "lottery_cash", True, False),
            (1, "Money Order", "money_order", True, False),
            (1, "Beer", "merchandise", True, False),
            (1, "Regular", "fuel", True, False),
            (1, "Check Cash", "check_cash_fee", False, False),
            (1, "Bottle refund", "misc", True, True),
            (2, "Grocery", "merchandise", True, False),
        ), 1):
            conn.execute(text(
                "INSERT INTO retail_department "
                "(id, store_id, name, department_type, is_active, sort_order, "
                "is_negative_sales) "
                "VALUES (:i, :s, :n, :k, :a, 0, :g)"
            ), {"i": i, "s": store, "n": name, "k": kind, "a": active, "g": negative})
        conn.execute(text(
            "INSERT INTO retail_store_book_line "
            "(id, store_id, builtin_key, name, \"column\", hidden, sort_order) "
            "VALUES (1, 1, NULL, 'money order', 'sales', 0, 1), "
            "(2, 1, 'atm_loads', NULL, NULL, 1, 0), "
            "(3, 1, 'cards', NULL, NULL, 1, 0)"
        ))
        conn.execute(text(
            "INSERT INTO retail_store_daily_entry "
            "(id, store_id, entry_date, lottery_sales_cents, "
            "money_order_count, cards_cents) "
            "VALUES (1, 1, '2026-12-01', 30000, 2, 5500)"
        ))
        conn.execute(text(
            "INSERT INTO retail_store_daily_entry_original "
            "(entry_id, store_id, field_key, amount_cents, source) VALUES "
            "(1, 1, 'lottery_sales', 30000, 'gilbarco'), "
            "(1, 1, 'cards', 5500, 'gilbarco')"
        ))
        conn.execute(text(
            "INSERT INTO retail_store_book_account "
            "(store_id, department_id, line, effect) VALUES "
            "(1, 1, 'lotto_sales', 1), (1, 5, 'taxable_sales', 1)"
        ))

    for _ in range(2):  # idempotent
        command.upgrade(cfg, m.revision)

    with engine.connect() as conn:
        cols = {c["name"] for c in inspect(conn).get_columns("retail_store_daily_entry")}
        assert {f"{k}_cents" for k in m._MONEY_FIELDS} <= cols
        # Emptied, not dropped.
        assert "lottery_sales_cents" in cols
        entry = conn.execute(text(
            "SELECT lottery_sales_cents, money_order_count, cards_cents, "
            "safe_drop_cents FROM retail_store_daily_entry"
        )).one()
        assert tuple(entry) == (0, 0, 5500, 0)
        assert conn.execute(text(
            "SELECT field_key FROM retail_store_daily_entry_original"
        )).scalars().all() == ["cards"]
        assert conn.execute(text(
            "SELECT line FROM retail_store_book_account"
        )).scalars().all() == ["taxable_sales"]

        sides = dict(conn.execute(text(
            "SELECT key, book_side FROM retail_department_type"
        )).all())
        assert {k for k, side in sides.items() if side == "out"} == (
            OUT_SIDE_TYPES - {OUT_MONEY_TYPE})
        assert sides["lottery_sell"] == "in"

        lines = conn.execute(text(
            "SELECT store_id, builtin_key, name, \"column\", type_key, hidden "
            "FROM retail_store_book_line ORDER BY id"
        )).all()
    rows = [tuple(r) for r in lines]
    # The retired line's switch went; a switch on a kept line stays.
    assert (1, "atm_loads", None, None, None, 1) not in rows
    assert (1, "cards", None, None, None, 1) in rows
    # The store's own "money order" line was linked, not doubled.
    assert (1, None, "money order", "sales", "money_order", 0) in rows
    made = sorted(
        (r[2], r[3], r[4]) for r in rows
        if r[1] is None and r[4] != "money_order"
    )
    assert made == [
        ("Lottery cashed", "tenders", "lottery_cash"),
        ("Lottery sales", "sales", "lottery_sell"),
        ("Misc payout", "tenders", "misc:out"),
    ]
    # No line for merchandise, fuel, a deleted department or store 2.
    assert all(r[0] == 1 for r in rows)
