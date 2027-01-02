"""The check cashing migrations spell out exactly the models' columns
and indexes, import no application code, and run up and down twice
(idempotent both ways).

  * d5e8a1c3f7b9 (PR 1): settings, customers, their IDs, companies;
  * e2a7c4f9b1d3 (PR 2): cashed checks, the activated computer, plus
    the settings' daily limit;
  * a3d9f2c6e8b1 (PR 3): pictures;
  * b7e4d2a9c3f1 (PR 5): bad checks and their paybacks;
  * d4f8b2c6e1a3 (PR 6a): CTR fields on customers and settings, CTRs;
  * f1b7c5d2a9e4: the activated computer's own key;
  * b9d3f6a1c8e2: the OFAC list, the answers about it, the switch.
"""
import importlib.util
from pathlib import Path

import pytest

from api.Modules.CheckCashing.Models import (
    CashedCheck, CheckCashingSettings, CheckCompany, CheckCustomer,
    CheckCustomerId, CheckDevice, CheckPicture, BadCheck, BadCheckPayment,
    CtrReport, OfacDecision, OfacEntry, OfacList,
)

ROOT = Path(__file__).resolve().parents[3]
VERSIONS = ROOT / "alembic" / "versions"
PR1 = VERSIONS / "d5e8a1c3f7b9_add_check_cashing.py"
PR2 = VERSIONS / "e2a7c4f9b1d3_add_cashed_checks.py"
PR3 = VERSIONS / "a3d9f2c6e8b1_add_check_pictures.py"
PR5 = VERSIONS / "b7e4d2a9c3f1_add_bad_checks.py"
PR6 = VERSIONS / "d4f8b2c6e1a3_add_check_ctr.py"
DEVICE_KEY = VERSIONS / "f1b7c5d2a9e4_check_device_key.py"
OFAC = VERSIONS / "b9d3f6a1c8e2_add_check_ofac.py"
MIGRATIONS = (PR1, PR2, PR3, PR5, PR6)
MODELS = (
    CheckCashingSettings, CheckCustomer, CheckCustomerId, CheckCompany,
    CashedCheck, CheckDevice, CheckPicture, BadCheck, BadCheckPayment,
    CtrReport, OfacList, OfacEntry, OfacDecision,
)
BEFORE = "c9d4e7a2f1b6"


def _load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migrations_match_the_models():
    """Every model column is created by exactly one migration: PR 1's
    table list plus the columns later migrations add, then PR 2's
    new tables."""
    pr1, pr2, pr3, pr5, pr6 = (_load(p) for p in MIGRATIONS)
    ofac = _load(OFAC)
    columns: dict[str, list[str]] = {}
    for m in (pr1, pr2, pr3, pr5, pr6, ofac):
        for table, cols in m.TABLES.items():
            assert table not in columns, table
            columns[table] = list(cols)
    for m in (pr2, pr6, _load(DEVICE_KEY), ofac):
        for table, cols in m.ADDED_COLUMNS.items():
            columns[table] += list(cols)
    assert set(columns) == {model.__tablename__ for model in MODELS}
    for model in MODELS:
        assert columns[model.__tablename__] == [
            c.name for c in model.__table__.columns
        ], model.__tablename__
    model_indexes = {
        i.name: (i.table.name, [c.name for c in i.columns])
        for model in MODELS for i in model.__table__.indexes
    }
    migration_indexes = {
        k: (t, list(c)) for m in (pr1, pr2, pr3, pr5, pr6, ofac)
        for k, (t, c) in {**m.INDEXES, **getattr(m, "UNIQUE_INDEXES", {})}.items()
    }
    assert migration_indexes == model_indexes


@pytest.mark.parametrize("path", (*MIGRATIONS, DEVICE_KEY, OFAC), ids=lambda p: p.stem)
def test_migration_does_not_import_application_code(path):
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")):
            assert not stripped.startswith(("import api", "from api")), stripped


def test_migrations_run_up_and_down_twice(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    url = f"sqlite:///{tmp_path / 'cc.db'}"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    pr1, pr2, pr3, pr5, pr6 = (_load(p) for p in MIGRATIONS)

    def tables():
        return set(inspect(create_engine(url)).get_table_names())

    def settings_columns():
        return {
            c["name"]
            for c in inspect(create_engine(url)).get_columns("msb_check_settings")
        }

    command.upgrade(cfg, BEFORE)
    command.upgrade(cfg, pr1.revision)
    assert set(pr1.TABLES) <= tables()
    assert "daily_limit_cents" not in settings_columns()
    command.upgrade(cfg, pr2.revision)
    assert set(pr2.TABLES) <= tables()
    assert "daily_limit_cents" in settings_columns()
    command.upgrade(cfg, pr3.revision)
    assert set(pr3.TABLES) <= tables()
    command.upgrade(cfg, pr5.revision)
    assert set(pr5.TABLES) <= tables()
    command.upgrade(cfg, pr6.revision)
    assert set(pr6.TABLES) <= tables()
    assert {"ein", "gto_enabled"} <= settings_columns()

    # PR 6a down leaves PR 5 intact, columns gone.
    command.downgrade(cfg, pr5.revision)
    assert not set(pr6.TABLES) & tables()
    assert set(pr5.TABLES) <= tables()
    assert "ein" not in settings_columns()

    # PR 5 down leaves PR 3 intact.
    command.downgrade(cfg, pr3.revision)
    assert not set(pr5.TABLES) & tables()
    assert set(pr3.TABLES) <= tables()

    # PR 3 down leaves PR 2 intact.
    command.downgrade(cfg, pr2.revision)
    assert not set(pr3.TABLES) & tables()
    assert set(pr2.TABLES) <= tables()

    # PR 2 down leaves PR 1 intact.
    command.downgrade(cfg, pr1.revision)
    assert not set(pr2.TABLES) & tables()
    assert set(pr1.TABLES) <= tables()
    assert "daily_limit_cents" not in settings_columns()
    command.downgrade(cfg, BEFORE)
    assert not set(pr1.TABLES) & tables()
    command.downgrade(cfg, BEFORE)

    command.upgrade(cfg, pr6.revision)
    command.upgrade(cfg, pr6.revision)
    assert (
        set(pr1.TABLES) | set(pr2.TABLES) | set(pr3.TABLES) | set(pr5.TABLES)
        | set(pr6.TABLES)
    ) <= tables()


def test_the_device_key_columns_go_up_and_down_twice(tmp_path, monkeypatch):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect, text

    migration = _load(DEVICE_KEY)
    engine = create_engine(f"sqlite:///{tmp_path / 'device.db'}")
    added = set(migration.ADDED_COLUMNS["msb_check_device"])

    def columns():
        return {c["name"] for c in inspect(engine).get_columns("msb_check_device")}

    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE msb_check_device (id INTEGER PRIMARY KEY, name TEXT)"))
        conn.execute(text("INSERT INTO msb_check_device (name) VALUES ('Front')"))
    for step in (migration.upgrade, migration.upgrade, migration.downgrade, migration.downgrade):
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            step()
        assert (added <= columns()) == (step == migration.upgrade)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT name FROM msb_check_device")).scalar() == "Front"


def test_the_ofac_tables_and_columns_go_up_and_down_twice(tmp_path):
    """Existing settings and checks keep their rows, the switch off."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect, text

    migration = _load(OFAC)
    engine = create_engine(f"sqlite:///{tmp_path / 'ofac.db'}")
    with engine.begin() as conn:
        for table in migration.ADDED_COLUMNS:
            conn.execute(text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, name TEXT)"))
            conn.execute(text(f"INSERT INTO {table} (name) VALUES ('kept')"))
    for step in (migration.upgrade, migration.upgrade, migration.downgrade,
                 migration.downgrade, migration.upgrade):
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            step()
        up = step == migration.upgrade
        insp = inspect(engine)
        assert (set(migration.TABLES) <= set(insp.get_table_names())) == up
        for table, cols in migration.ADDED_COLUMNS.items():
            have = {c["name"] for c in insp.get_columns(table)}
            assert (set(cols) <= have) == up
    with engine.begin() as conn:
        assert conn.execute(text("SELECT name FROM msb_cashed_check")).scalar() == "kept"
        assert not conn.execute(text("SELECT ofac_enabled FROM msb_check_settings")).scalar()
