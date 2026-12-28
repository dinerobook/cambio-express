"""e3b8d5a1c7f4: three columns, the models' own, twice over and back."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = (
    Path(__file__).resolve().parents[3] / "alembic" / "versions"
    / "e3b8d5a1c7f4_count_sold_then.py"
)


def _module():
    spec = importlib.util.spec_from_file_location(PATH.stem, PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_what_there_was_stays_as_it_is(monkeypatch):
    from api.Modules.Catalog.Models import (
        ItemCost, ItemCount, PurchaseInvoiceLine,
    )
    m = _module()
    models = {t.__tablename__: t.__table__ for t in (
        ItemCount, ItemCost, PurchaseInvoiceLine)}
    assert set(m.COLUMNS) == set(models)
    with sa.create_engine("sqlite://").begin() as conn:
        for table in models:
            conn.execute(sa.text(
                f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, said FLOAT)"))
            conn.execute(sa.text(f"INSERT INTO {table} VALUES (1, 12.5)"))
        monkeypatch.setattr(m, "op", Operations(MigrationContext.configure(conn)))
        m.upgrade()
        m.upgrade()
        for table, (name, kind) in m.COLUMNS.items():
            assert conn.execute(sa.text(
                f"SELECT said, {name} FROM {table}")).one() == (12.5, None)
            ours = models[table].columns[name]
            assert ours.nullable and isinstance(ours.type, kind)
        m.downgrade()
        for table, (name, _) in m.COLUMNS.items():
            assert name not in {
                c["name"] for c in sa.inspect(conn).get_columns(table)}


def test_it_imports_no_application_code():
    assert "from api" not in PATH.read_text(encoding="utf-8")
