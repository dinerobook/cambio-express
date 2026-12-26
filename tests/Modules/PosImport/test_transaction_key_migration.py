"""The keys stored before 2026-12-26 lose their register (d7e1b4c8f2a5),
so a copy that comes again is still matched with them."""
import importlib.util
from datetime import datetime
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text

from api.Modules.PosImport.Services.naxml import transaction_key

PATH = (
    Path(__file__).resolve().parents[3] / "alembic" / "versions"
    / "d7e1b4c8f2a5_transaction_key.py"
)


def test_old_keys_become_the_keys_the_code_writes(monkeypatch):
    spec = importlib.util.spec_from_file_location(PATH.stem, PATH)
    assert spec is not None and spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    new = transaction_key("1475", datetime(2025, 3, 4, 12, 48, 2))
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        for table in sorted({t for t, _ in m.KEYS}):
            columns = [c for t, c in m.KEYS if t == table]
            conn.execute(text(
                f"CREATE TABLE {table} (id INTEGER, "
                + ", ".join(f"{c} VARCHAR(80)" for c in columns) + ")"
            ))
            for i, value in enumerate((f"1|{new}", f"10009|{new}", "", new)):
                conn.execute(
                    text(f"INSERT INTO {table} VALUES (:i"
                         + ", :v" * len(columns) + ")"),
                    {"i": i, "v": value},
                )
        monkeypatch.setattr(
            m, "op", Operations(MigrationContext.configure(conn)),
        )
        for _ in range(2):       # a second run changes nothing
            m.upgrade()
        for table, column in m.KEYS:
            got = conn.execute(text(
                f"SELECT {column} FROM {table} ORDER BY id")).scalars().all()
            assert got == [new, new, "", new]
