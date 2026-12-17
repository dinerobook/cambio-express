"""Revision a3d8f1c6e9b2 (phase 3 of the owner's retail engine): every
store's own Daily book line gets a code made from its name (unique in
the store, never a built-in line's or a formula word), its column's
category, and counts in its total as before. Run against a real
database built by the revisions before it, twice."""
import importlib.util
from pathlib import Path

from api.Modules.StoreBook.Models import BUILTIN_CODES, COLUMN_CATEGORY
from api.Modules.StoreBook.Services.formulas import RESERVED, code_from

ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "alembic" / "versions" / "a3d8f1c6e9b2_chart_of_accounts_formulas.py"


def _load():
    spec = importlib.util.spec_from_file_location(PATH.stem, PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Later revisions that add built-in lines, and so built-in codes.
LATER = (
    ROOT / "alembic" / "versions" / "f2b8d4a6c9e1_daily_book_register_extras.py",
)


def _load_later(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_revision_lists_match_the_model():
    m = _load()
    later = {code for path in LATER for code in _load_later(path)._NEW_CODES}
    assert m._TAKEN | later == set(BUILTIN_CODES.values()) | RESERVED
    for column, category in m._COLUMN_CATEGORY.items():
        assert COLUMN_CATEGORY[column] == category
    for name in ("Lotto payout", "7-Eleven fee", "  ", "Money order"):
        assert m._code_from(name) == code_from(name)


def test_the_revision_imports_no_application_code():
    assert "from api" not in PATH.read_text(encoding="utf-8")


def test_upgrade_gives_every_own_line_a_code(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    m = _load()
    url = f"sqlite:///{tmp_path / 'coa.db'}"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    engine = create_engine(url)

    command.upgrade(cfg, m.down_revision)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO retail_store_book_line "
            "(id, store_id, builtin_key, name, \"column\", hidden, sort_order) "
            "VALUES (1, 1, NULL, 'Lotto payout', 'tenders', 0, 1), "
            "(2, 1, NULL, 'Lotto-payout', 'sales', 0, 2), "
            "(3, 1, NULL, 'Cards', 'deposit', 0, 3), "
            "(4, 2, NULL, 'Lotto payout', 'sales', 0, 1), "
            "(5, 1, 'refunds', NULL, NULL, 0, 0)"
        ))
    command.upgrade(cfg, m.revision)
    # Again: idempotent.
    command.upgrade(cfg, m.revision)

    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT id, code, category, in_total, source, formula, carry_from "
            "FROM retail_store_book_line ORDER BY id"
        )).fetchall()
    by_id = {r[0]: r[1:] for r in rows}
    assert by_id[1] == ("LOTTO_PAYOUT", "tender", 1, "entry", None, None)
    # Same code in the same store: the second gets a number.
    assert by_id[2] == ("LOTTO_PAYOUT_2", "revenue", 1, "entry", None, None)
    # A built-in line's code is never taken.
    assert by_id[3] == ("CARDS_2", "asset", 1, "entry", None, None)
    # Another store may have the same code.
    assert by_id[4][0] == "LOTTO_PAYOUT"
    # A built-in line's row gets nothing.
    assert by_id[5][:2] == (None, None)
