"""Every store gets the starting categories (c8f2a6d4b9e1; owner,
2026-12-23): the superadmin's lists take the approved names, a store
keeps every category it has (put away, renamed or under an old shipped
name), sub-categories find their parent, and a second run adds nothing."""
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import String, create_engine, inspect, text

ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "alembic" / "versions" / "c8f2a6d4b9e1_starting_categories_for_every_store.py"


def _load():
    spec = importlib.util.spec_from_file_location(PATH.stem, PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_imports_no_application_code():
    for line in PATH.read_text().splitlines():
        assert not line.strip().startswith(("import api", "from api"))


@pytest.fixture
def engine(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    url = f"sqlite:///{tmp_path / 'cats.db'}"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, _load().down_revision)
    eng = create_engine(url)
    eng.upgrade = lambda: command.upgrade(cfg, "c8f2a6d4b9e1")
    eng.again = lambda: (command.downgrade(cfg, _load().down_revision), eng.upgrade())
    return eng


def _store(conn, sid, kind):
    given = {"id": sid, "name": f"s{sid}", "slug": f"s{sid}", "business_type": kind}
    # Any other column the table insists on, whatever it is that day.
    for c in inspect(conn).get_columns("tenancy_store"):
        if not c["nullable"] and c["default"] is None and c["name"] not in given:
            given[c["name"]] = "" if isinstance(c["type"], String) else 0
    conn.execute(text(
        f"INSERT INTO tenancy_store ({', '.join(given)}) "
        f"VALUES ({', '.join(':' + k for k in given)})"), given)


def _cat(conn, cid, sid, name, parent=None, archived=None):
    conn.execute(text(
        "INSERT INTO msb_monthly_pl_category (id, store_id, name, section, parent, archived_at) "
        "VALUES (:c, :s, :n, 'expense', :p, :a)"),
        {"c": cid, "s": sid, "n": name, "p": parent, "a": archived})


def _cats(engine, sid):
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT id, name, section, parent FROM msb_monthly_pl_category "
            "WHERE store_id = :s"), {"s": sid}).all()
    slug = {f"plc_{r.id}": r.name for r in rows}
    return {r.name: (r.section, slug.get(r.parent, r.parent)) for r in rows}, len(rows)


def test_every_store_gets_the_clean_list_once(engine):
    with engine.begin() as conn:
        _store(conn, 1, "msb_hybrid")
        _store(conn, 2, "gas_station")
        _store(conn, 3, "msb_hybrid")
        # Store 3 took the old list, renamed nothing, put Insurance away.
        _cat(conn, 1, 3, "Rent")
        _cat(conn, 2, 3, "Utilities")
        _cat(conn, 3, 3, "Water", "plc_2")
        _cat(conn, 4, 3, "insurance ", archived="2026-12-20 10:00:00")
        _cat(conn, 5, 3, "Repairs and maintenance")
    engine.upgrade()

    one, n = _cats(engine, 1)
    assert n == len(one)
    assert one["Rent and utilities"] == ("expense", None)
    for sub in ("Rent", "Electricity", "Water and trash", "Internet and phone"):
        assert one[sub] == ("expense", "Rent and utilities")
    assert one["Legal"] == one["Accounting"] == ("expense", "accounting_charges")
    assert one["Other income"] == ("income", None)
    assert {"Insurance", "Repairs and supplies", "Miscellaneous"} <= set(one)
    assert not {"Licenses and permits", "Office supplies", "Utilities"} & set(one)

    two, _ = _cats(engine, 2)
    assert two["Fuel purchases"] == ("expense", None)
    assert two["Tobacco rebates"] == ("income", "rebates_commissions")

    three, n3 = _cats(engine, 3)
    assert n3 == len(three)
    assert not {"Rent and utilities", "Water and trash", "Insurance",
                "Repairs and supplies"} & set(three)
    assert three["Rent"] == ("expense", None)
    assert three["Electricity"] == ("expense", "Utilities")
    assert three["Miscellaneous"] == ("expense", None)

    engine.again()
    assert _cats(engine, 1)[1] == n
    assert _cats(engine, 3)[1] == n3


def test_a_list_the_superadmin_changed_is_left_alone(engine):
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE msb_category_template SET name = 'Bills' "
            "WHERE business_type = 'msb' AND name = 'Utilities'"))
        conn.execute(text(
            "UPDATE msb_category_template SET parent = 'Bills' "
            "WHERE business_type = 'msb' AND parent = 'Utilities'"))
    engine.upgrade()
    with engine.connect() as conn:
        rows = {r.name: r.parent for r in conn.execute(text(
            "SELECT name, parent FROM msb_category_template WHERE business_type = 'msb'"))}
    assert rows["Bills"] == "" and rows["Electricity"] == "Bills"
    assert rows["Rent"] == "" and "Rent and utilities" not in rows
