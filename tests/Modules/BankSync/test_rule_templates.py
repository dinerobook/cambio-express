"""Bank rule templates were removed (BankSync INVARIANTS.md "Rule
templates — removed", owner 2026-12-04): a store's rules are made by
signing in as the store, every store's are different.

Pinned here: the superadmin page's routes and the store's template
list are gone, a row left in ``bank_rule_template`` is never listed
(nor suggested — tests/Modules/Monthly/test_pl_suggestions.py), and
the table the model still describes is the one the migration made.
"""
import importlib.util
from pathlib import Path

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("method, path", [
    ("get", "/api/v2/superadmin/bank-rule-templates"),
    ("get", "/api/v2/superadmin/bank-rule-templates/categories"),
    ("post", "/api/v2/superadmin/bank-rule-templates"),
    ("put", "/api/v2/superadmin/bank-rule-templates/1"),
    ("delete", "/api/v2/superadmin/bank-rule-templates/1"),
])
def test_the_superadmin_template_routes_are_gone(client, method, path):
    kwargs = {"json": {}} if method in ("post", "put") else {}
    resp = getattr(client, method)(path, headers=_h(login_superadmin(client)), **kwargs)
    assert resp.status_code in (404, 405), (path, resp.status_code)


def test_a_store_lists_no_templates_even_with_a_row_left(client, test_store_id):
    from api.Modules.BankSync.Models import BankRuleTemplate
    with db_session():
        db.session.add(BankRuleTemplate(
            name="Left over", enabled=True, desc_match_type="contains",
            desc_match_value="INTERMEX COMM", sign_filter="credit",
            target_kind="pl_mt_commission_in_bank",
        ))
        db.session.commit()
    resp = client.get(
        "/api/v2/bank/rule-templates", headers=_h(login_admin(client, test_store_id)),
    )
    assert resp.status_code in (404, 405)


_MIGRATION = (
    Path(__file__).resolve().parents[3]
    / "alembic" / "versions" / "f2a7c4e9b1d6_bank_rule_template.py"
)


def test_migration_creates_exactly_the_model_columns():
    import sqlalchemy as sa_
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from api.Modules.BankSync.Models import BankRuleTemplate

    spec = importlib.util.spec_from_file_location("brt_migration", _MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    engine = sa_.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE tenancy_user (id INTEGER PRIMARY KEY)")
        ctx = MigrationContext.configure(conn)
        module.op = Operations(ctx)
        module.upgrade()
        module.upgrade()  # idempotent
        cols = {c["name"] for c in sa_.inspect(conn).get_columns("bank_rule_template")}
        assert cols == {c.name for c in BankRuleTemplate.__table__.columns}
        module.downgrade()
        assert "bank_rule_template" not in sa_.inspect(conn).get_table_names()


def test_migration_does_not_import_application_code():
    for line in _MIGRATION.read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")):
            assert not stripped.startswith(("import api", "from api")), stripped
