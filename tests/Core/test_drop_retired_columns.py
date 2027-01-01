"""Revisions c3f9e1b7d5a2 (owner, 2026-12-28), b8e4d2f7a9c3 and
e6b3d9a2f7c4: the columns and tables earlier removals left behind are
dropped, and nothing beside them moves. Run on a real database built by
the revisions before them."""
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "alembic" / "versions" / "c3f9e1b7d5a2_drop_retired_columns.py"
LET_GO = PATH.with_name("b8e4d2f7a9c3_drop_let_go_columns.py")
CLOSE = PATH.with_name("e6b3d9a2f7c4_drop_register_close_count_note.py")


def _load(path=PATH):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def database(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    url = f"sqlite:///{(tmp_path / 'drop.db').as_posix()}"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    engine = create_engine(url)
    yield engine, lambda step, revision: getattr(command, step)(cfg, revision)
    engine.dispose()


def _shape(engine, path=PATH, tables=()):
    """Everything about the tables but the columns that go."""
    insp, gone = inspect(engine), _load(path)._retired()
    shape = {}
    for table in {**gone, **dict.fromkeys(tables)}:
        names = {c.name for c in gone.get(table, [])}
        shape[table] = (
            {c["name"]: (str(c["type"]), c["nullable"], str(c["default"]))
             for c in insp.get_columns(table) if c["name"] not in names},
            sorted(tuple(u["column_names"]) for u in insp.get_unique_constraints(table)),
            sorted((i["name"], tuple(i["column_names"])) for i in insp.get_indexes(table)),
            sorted((tuple(f["constrained_columns"]), f["referred_table"])
                   for f in insp.get_foreign_keys(table)),
        )
    return shape


ROWS = (
    "SELECT id, store_id, username, email, notify_daily_summary FROM tenancy_user",
    "SELECT id, store_id, entry_date, cards_cents, fuel_gallons, notes, "
    "typed_zeros FROM retail_store_daily_entry",
    "SELECT id, entry_id, field_key, amount_cents "
    "FROM retail_store_daily_entry_original",
    "SELECT id, invoice_id, item_id, quantity, line_total_cents, shelf_item_id "
    "FROM retail_purchase_invoice_line",
)


def _rows(engine):
    with engine.connect() as c:
        return [c.execute(text(q)).all() for q in ROWS]


def test_only_what_was_retired_goes_and_it_can_come_back_empty(database):
    m = _load()
    engine, run = database
    run("upgrade", m.down_revision)
    with engine.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO tenancy_user (id, store_id, username, password_hash, "
            "email, notify_daily_summary, notify_high_variance) "
            "VALUES (1, 1, 'ann', 'x', 'ann@example.com', 0, 1)")
        c.exec_driver_sql(
            "INSERT INTO retail_store_daily_entry (id, store_id, entry_date, "
            "cards_cents, fuel_gallons, notes, typed_zeros) "
            "VALUES (1, 1, '2026-12-01', 5500, 812.5, 'rain', 'ebt')")
        c.exec_driver_sql(
            "INSERT INTO retail_store_daily_entry_original "
            "(id, entry_id, store_id, field_key, amount_cents, source) "
            "VALUES (1, 1, 1, 'cards', 5600, 'gilbarco')")
        c.exec_driver_sql(
            "INSERT INTO retail_purchase_invoice_line (id, store_id, invoice_id, "
            "item_id, quantity, line_total_cents, shelf_item_id, shelf_units) "
            "VALUES (1, 1, 1, 7, 2, 900, 7, 24)")
        c.exec_driver_sql(
            "INSERT INTO retail_lottery_game (store_id, game_number, name) "
            "VALUES (1, '2417', 'Lucky')")
        for key in ("multi_store_owner", "bank_sync"):
            c.exec_driver_sql(
                "INSERT INTO billing_feature_flag (key, label, "
                f"enabled_by_default) VALUES ('{key}', 'A switch', 1)")
            c.exec_driver_sql(
                "INSERT INTO billing_store_feature_override (store_id, "
                f"flag_key, enabled) VALUES (1, '{key}', 0)")
        # Casbin's own library makes this table, not a migration.
        c.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS casbin_rule (id INTEGER PRIMARY KEY, "
            "ptype TEXT, v0 TEXT, v1 TEXT, v2 TEXT, v3 TEXT)")
        for role in ("owner", "admin"):
            c.exec_driver_sql(
                "INSERT INTO casbin_rule (ptype, v0, v1, v2, v3) "
                f"VALUES ('p', '{role}', 'global', 'users', 'read')")
    before = _rows(engine)
    shape = _shape(engine)

    run("upgrade", m.revision)
    run("stamp", m.down_revision)
    run("upgrade", m.revision)  # a second run changes nothing
    insp = inspect(engine)
    assert not {t for t in insp.get_table_names() if "lottery" in t}
    for table, columns in m._retired().items():
        assert not {c.name for c in columns} & {
            c["name"] for c in insp.get_columns(table)}
    assert _shape(engine) == shape
    assert _rows(engine) == before
    # The owner overview's switch and boxes go, all others stay.
    with engine.connect() as c:
        assert [
            list(c.execute(text(f"SELECT {column} FROM {table}")).scalars())
            for table, column, _ in m._ROWS
        ] == [["bank_sync"], ["bank_sync"], ["admin"]]

    run("downgrade", m.down_revision)
    insp = inspect(engine)
    assert set(m._TABLES) <= set(insp.get_table_names())
    assert _shape(engine) == shape
    assert _rows(engine) == before
    with engine.connect() as c:
        # The columns are back, with nothing in them.
        assert tuple(c.execute(text(
            "SELECT lottery_sales_cents, atm_rejected_count "
            "FROM retail_store_daily_entry")).one()) == (0, 0)
        assert c.execute(text(
            "SELECT notify_high_variance FROM tenancy_user")).scalar() is None
        assert c.execute(text("SELECT count(*) FROM retail_lottery_game")).scalar() == 0
    run("upgrade", m.revision)


def test_the_money_columns_that_go_are_the_ones_emptied_before():
    """``e7a2c9d4b6f1`` emptied them when they left the sheet: nothing a
    person typed is lost here, and no line of today's sheet is named."""
    from api.Modules.StoreBook.Models import StoreDailyEntry
    path = PATH.with_name("e7a2c9d4b6f1_daily_book_register_lines.py")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    emptied = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(emptied)
    m = _load()
    assert m._MONEY == emptied._RETIRED
    assert m._COUNTS == emptied._RETIRED_COUNTS
    gone = {c.name for c in m._retired()["retail_store_daily_entry"]}
    assert not gone & {c.name for c in StoreDailyEntry.__table__.columns}


def _made(sql_type, name):
    return {"BOOLEAN": 1, "FLOAT": 1.5}.get(str(sql_type)) or (
        1 if "INT" in str(sql_type) else f"x{name}"[:9])


# A row for each table that loses a column, and for one that hangs on it.
LET_GO_ROWS = {
    "retail_department": {"store_id": 1, "name": "Beer"},
    "retail_department_type": {
        "key": "ice", "name": "Ice", "group_key": "misc", "revenue_mode": "item"},
    "retail_fuel_grade": {"store_id": 1, "code": "001", "name": "Regular"},
    "retail_product": {"gtin": "00012345678905", "name": "Cola"},
    "tenancy_user": {"username": "ann", "password_hash": "x"},
}
CLOSE_ROWS = {
    "retail_register_close": {
        "id": 7, "store_id": 1, "report_date": "2026-11-20",
        "register_label": "Register 1", "gross_sales_cents": 120000,
        "sales_tax_cents": 9900, "cash_total_cents": 50000,
        "card_total_cents": 79900, "source": "manual"},
    "retail_department_sale": {
        "id": 3, "store_id": 1, "register_close_id": 7, "department_id": 1,
        "amount_cents": 45000},
}


@pytest.mark.parametrize(
    "path, needs", [(LET_GO, LET_GO_ROWS), (CLOSE, CLOSE_ROWS)],
    ids=["let_go", "register_close"],
)
def test_the_columns_the_models_let_go_of_go_and_come_back_empty(
    database, path, needs,
):
    m = _load(path)
    engine, run = database
    run("upgrade", m.down_revision)
    # A figure in every box that goes.
    assert set(m._retired()) <= set(needs)
    with engine.begin() as c:
        for table, row in needs.items():
            row = {**row, **{
                x.name: _made(x.type, x.name) for x in m._retired().get(table, [])}}
            c.execute(text(
                f"INSERT INTO {table} ({', '.join(row)}) "
                f"VALUES ({', '.join(':' + k for k in row)})"), row)

    def kept():
        gone = {t: {x.name for x in cs} for t, cs in m._retired().items()}
        with engine.connect() as c:
            return {
                t: [
                    {k: v for k, v in r._mapping.items()
                     if k not in gone.get(t, ())}
                    for r in c.execute(text(f"SELECT * FROM {t} ORDER BY id"))
                ] for t in needs
            }

    before, shape = kept(), _shape(engine, path, needs)
    if path == LET_GO:
        # The parent department's own link goes with its column.
        links = shape["retail_department"][3]
        links[:] = [x for x in links if x[0] != ("parent_id",)]
    run("upgrade", m.revision)
    run("stamp", m.down_revision)
    run("upgrade", m.revision)  # a second run changes nothing
    insp = inspect(engine)
    for table, columns in m._retired().items():
        assert not {c.name for c in columns} & {
            c["name"] for c in insp.get_columns(table)}
    assert _shape(engine, path, needs) == shape
    assert kept() == before
    # Real figures of older days: not without the owner's word.
    assert "fuel_gallons" in {
        c["name"] for c in insp.get_columns("retail_store_daily_entry")}

    run("downgrade", m.down_revision)
    assert _shape(engine, path, needs) == shape and kept() == before
    with engine.connect() as c:
        for table, columns in m._retired().items():
            for column in columns:
                assert not any(c.execute(text(
                    f"SELECT {column.name} FROM {table}")).scalars()), column.name
    run("upgrade", m.revision)


@pytest.mark.parametrize("path", [PATH, LET_GO, CLOSE], ids=lambda p: p.stem)
def test_the_migration_imports_no_application_code(path):
    for line in path.read_text(encoding="utf-8").splitlines():
        assert not line.strip().startswith(("import api", "from api"))
