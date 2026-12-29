"""e2b7d4a9c6f1: the rows of before count as booked, a second run changes
nothing, and going back takes off the ones no booking wrote."""
import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

PATH = (
    Path(__file__).resolve().parents[3] / "alembic" / "versions"
    / "e2b7d4a9c6f1_transactions_on_arrival.py"
)


def test_up_twice_and_down(monkeypatch):
    spec = importlib.util.spec_from_file_location(PATH.stem, PATH)
    assert spec is not None and spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    engine = create_engine("sqlite://")

    def ids(conn, table):
        return conn.execute(text(f"SELECT id FROM {table} ORDER BY id")).scalars().all()

    with engine.begin() as conn:
        conn.execute(text(
            f"CREATE TABLE {m.TABLE} (id INTEGER, store_id INTEGER, "
            "ended_at DATETIME, started_at DATETIME, reporting_date DATE)"
        ))
        for child in ("line", "tender"):
            conn.execute(text(
                f"CREATE TABLE {m.TABLE}_{child} (id INTEGER, transaction_id INTEGER)"
            ))
        conn.execute(text(
            f"INSERT INTO {m.TABLE} (id, store_id, reporting_date) "
            "VALUES (1, 1, '2025-03-04')"
        ))
        monkeypatch.setattr(m, "op", Operations(MigrationContext.configure(conn)))
        for _ in range(2):
            m.upgrade()
        rows = conn.execute(text(f"SELECT id, {m.COLUMN} FROM {m.TABLE}")).all()
        assert [tuple(r) for r in rows] == [(1, 0)]
        assert conn.execute(text(
            f"SELECT count(*) FROM sqlite_master WHERE name = '{m.INDEX}'",
        )).scalar() == 1

        conn.execute(text(
            f"INSERT INTO {m.TABLE} (id, store_id, {m.COLUMN}) VALUES (2, 1, 1)"
        ))
        for child in ("line", "tender"):
            conn.execute(text(
                f"INSERT INTO {m.TABLE}_{child} VALUES (1, 1), (2, 2), (3, 2)"
            ))
        m.downgrade()
        assert ids(conn, m.TABLE) == [1]
        assert ids(conn, f"{m.TABLE}_line") == ids(conn, f"{m.TABLE}_tender") == [1]
        assert m.COLUMN not in {c["name"] for c in inspect(conn).get_columns(m.TABLE)}
        m.upgrade()
        assert ids(conn, m.TABLE) == [1]
