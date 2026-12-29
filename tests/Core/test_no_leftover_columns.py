"""What a removal takes out of the app it takes out of the database too
(owner, 2026-12-28).

A column or a table goes in two releases: first the model stops mapping
it (the server of the release before still names every mapped column
while the new one starts), and the next release drops it. The second
half is the one that gets forgotten, so this builds a database the way
production's was built, with every migration, and compares it with the
models both ways. What is between the two halves is in ``WAITING``, and
has its line in BACKLOG.md.
"""
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from api.Core.Database import Base
from api.Core.Schema import LIBRARY_TABLES, load_all_models

ROOT = Path(__file__).resolve().parents[2]

# table -> columns no model maps any more, dropped by the next release.
WAITING: dict[str, set[str]] = {
    "retail_department": {
        "parent_id", "sort_order", "track_inventory", "retail_margin",
        "min_ring_cents", "max_ring_cents", "age_time_restricted",
        "import_to_deli", "pos_icon",
    },
    "retail_department_type": {"default_track_inventory", "enable_margin"},
    "retail_fuel_grade": {"sort_order"},
    "retail_product": {"brand", "nacs_code"},
    # Real figures of older days: dropped only at the owner's word.
    "retail_store_daily_entry": {"fuel_gallons"},
    "tenancy_user": {"module_access"},
}


@pytest.fixture(scope="module")
def migrated(tmp_path_factory):
    """An empty database brought up by every migration."""
    from alembic import command
    from alembic.config import Config

    load_all_models()
    url = f"sqlite:///{(tmp_path_factory.mktemp('schema') / 'm.db').as_posix()}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("DATABASE_URL", raising=False)
        command.upgrade(cfg, "head")
    engine = create_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def columns(migrated):
    insp = inspect(migrated)
    return {
        table: {c["name"]: c for c in insp.get_columns(table)}
        for table in insp.get_table_names() if table not in LIBRARY_TABLES
    }


def _mapped() -> dict[str, set[str]]:
    return {
        name: {c.name for c in table.columns}
        for name, table in Base.metadata.tables.items()
        if name not in LIBRARY_TABLES
    }


def test_no_table_is_left_without_a_model(columns):
    assert set(columns) == set(_mapped())


def test_no_column_is_left_without_a_model(columns):
    mapped = _mapped()
    left = {
        table: sorted(set(have) - mapped[table] - WAITING.get(table, set()))
        for table, have in columns.items()
    }
    assert not {t: c for t, c in left.items() if c}, (
        "columns no model maps: drop them in a migration, or, when the "
        "release before this one still maps them, list them in WAITING"
    )


def test_every_model_column_is_in_the_database(columns):
    missing = {
        table: sorted(names - set(columns[table]))
        for table, names in _mapped().items()
    }
    assert not {t: c for t, c in missing.items() if c}


def test_a_waiting_column_is_still_there_and_fills_itself(columns):
    """Dropped: its entry goes. NOT NULL without a default would refuse
    every new row, now that no model names it. And the next release drops
    what is listed here, so nothing a model maps may be."""
    mapped = _mapped()
    for table, names in WAITING.items():
        assert not names & mapped[table], table
        for name in names:
            column = columns[table].get(name)
            assert column is not None, f"{table}.{name} is dropped: out of WAITING"
            assert column["nullable"] or column["default"] is not None, (table, name)


def test_a_department_is_saved_without_the_columns_that_wait(migrated):
    from api.Modules.DayClose.Models import Department, DepartmentType

    with Session(migrated) as db:
        db.add(Department(store_id=1, name="Beer"))
        db.add(DepartmentType(key="ice", name="Ice", group_key="misc"))
        db.commit()
        assert db.query(Department).filter_by(name="Beer").one().is_active
        assert db.query(DepartmentType).filter_by(key="ice").one().allow_tax
