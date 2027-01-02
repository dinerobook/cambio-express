"""add the OFAC name check to check cashing

Our copy of the Treasury's sanctions list (one for the platform), the
managers' answers about names on it, the store's switch (off) and, on
each cashed check, how fresh the list was when the names were compared.

Additive only: three new tables, one column with a server default and
one nullable column. Columns are spelled out here (a migration never
imports application code);
``tests/Modules/CheckCashing/test_check_cashing_migration.py`` asserts
they match the models. Idempotent both ways.

Revision ID: b9d3f6a1c8e2
Revises: c4e7a2d9f1b6
Create Date: 2027-01-02 02:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b9d3f6a1c8e2'
down_revision: Union[str, None] = 'c4e7a2d9f1b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


ADDED_COLUMNS: dict[str, tuple[str, ...]] = {
    "msb_check_settings": ("ofac_enabled",),
    "msb_cashed_check": ("ofac_list_at",),
}

TABLES: dict[str, tuple[str, ...]] = {
    "msb_ofac_list": (
        "id", "digest", "entry_count", "loaded_at", "checked_at",
        "started_at", "last_error",
    ),
    "msb_ofac_entry": ("uid", "kind", "name", "aliases", "programs", "remarks"),
    "msb_ofac_decision": (
        "id", "store_id", "customer_id", "company_id", "entry_uid",
        "entry_name", "entry_hash", "party_name", "party_dob", "decision",
        "note", "decided_by", "decided_at",
    ),
}

INDEXES: dict[str, tuple[str, list[str]]] = {
    "ix_msb_ofac_decision_store_id": ("msb_ofac_decision", ["store_id"]),
    "ix_msb_ofac_decision_customer_id": ("msb_ofac_decision", ["customer_id"]),
    "ix_msb_ofac_decision_company_id": ("msb_ofac_decision", ["company_id"]),
}


def _added(table: str) -> sa.Column:  # type: ignore[type-arg]
    if table == "msb_check_settings":
        return sa.Column("ofac_enabled", sa.Boolean(), nullable=False,
                         server_default=sa.false())
    return sa.Column("ofac_list_at", sa.DateTime(), nullable=True)


def _inspector() -> sa.engine.reflection.Inspector:
    return sa.inspect(op.get_bind())


def upgrade() -> None:
    insp = _inspector()
    for table, (column,) in ADDED_COLUMNS.items():
        if column not in {c["name"] for c in insp.get_columns(table)}:
            op.add_column(table, _added(table))
    have = set(insp.get_table_names())
    if "msb_ofac_list" not in have:
        op.create_table(
            "msb_ofac_list",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("digest", sa.String(length=64), nullable=False,
                      server_default=""),
            sa.Column("entry_count", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("loaded_at", sa.DateTime(), nullable=True),
            sa.Column("checked_at", sa.DateTime(), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("last_error", sa.String(length=255), nullable=False,
                      server_default=""),
        )
    if "msb_ofac_entry" not in have:
        op.create_table(
            "msb_ofac_entry",
            sa.Column("uid", sa.Integer(), primary_key=True, autoincrement=False),
            sa.Column("kind", sa.String(length=12), nullable=False),
            sa.Column("name", sa.String(length=400), nullable=False),
            sa.Column("aliases", sa.Text(), nullable=False, server_default=""),
            sa.Column("programs", sa.String(length=255), nullable=False,
                      server_default=""),
            sa.Column("remarks", sa.Text(), nullable=False, server_default=""),
        )
    if "msb_ofac_decision" not in have:
        op.create_table(
            "msb_ofac_decision",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
                      nullable=False),
            sa.Column("customer_id", sa.Integer(),
                      sa.ForeignKey("msb_check_customer.id"), nullable=True),
            sa.Column("company_id", sa.Integer(),
                      sa.ForeignKey("msb_check_company.id"), nullable=True),
            sa.Column("entry_uid", sa.Integer(), nullable=False),
            sa.Column("entry_name", sa.String(length=400), nullable=False),
            sa.Column("entry_hash", sa.String(length=64), nullable=False),
            sa.Column("party_name", sa.String(length=160), nullable=False),
            sa.Column("party_dob", sa.Date(), nullable=True),
            sa.Column("decision", sa.String(length=10), nullable=False),
            sa.Column("note", sa.String(length=255), nullable=False,
                      server_default=""),
            sa.Column("decided_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"),
                      nullable=True),
            sa.Column("decided_at", sa.DateTime(), nullable=False),
        )
        for name, (table, cols) in INDEXES.items():
            op.create_index(name, table, cols)


def downgrade() -> None:
    insp = _inspector()
    have = set(insp.get_table_names())
    if "msb_ofac_decision" in have:
        for name, (table, _cols) in INDEXES.items():
            op.drop_index(name, table_name=table)
    for table in reversed(TABLES):
        if table in have:
            op.drop_table(table)
    for table, (column,) in ADDED_COLUMNS.items():
        if column in {c["name"] for c in insp.get_columns(table)}:
            with op.batch_alter_table(table) as batch:
                batch.drop_column(column)
