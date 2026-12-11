"""retail_department_type + a department's own settings

The owner (2026-12-10, retail only): department types are no longer a
list in code but a table the superadmin edits, each type with its rules
(how its sales count as revenue, a commission %, whether it may be
taxed, track inventory by default, take negative sales, show a margin).
A department gains its own settings: track inventory, negative sales,
EBT, retail margin, the register's smallest / largest ring, an age limit
only at certain hours, import to deli and a POS icon.

The table starts with the thirteen types every store already uses, under
the keys its departments hold, so no department changes. Every new
column is additive with a default. Idempotent. A migration never imports
application code: the rows are spelled out here.

Revision ID: d5f1b8c3a7e9
Revises: c4e9a2d7f1b3
Create Date: 2026-12-10 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd5f1b8c3a7e9'
down_revision: Union[str, None] = 'c4e9a2d7f1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TYPES = "retail_department_type"
_DEPTS = "retail_department"

# key, name, group, revenue mode, allow tax, track inventory,
# negative sales, margin, sort order
_SEED = (
    ("merchandise", "Merchandise", "merchandise", "full_sale", True, True, False, True, 10),
    ("fuel", "Fuel", "fuel", "full_sale", True, True, False, False, 20),
    ("lottery_sell", "Lottery sales", "lottery", "commission_only", False, False, False, False, 30),
    ("lottery_cash", "Lottery cashed", "lottery", "commission_only", False, False, True, False, 40),
    ("lotto_sell", "Lotto sales", "lottery", "commission_only", False, False, False, False, 50),
    ("lotto_cash", "Lotto cashed", "lottery", "commission_only", False, False, True, False, 60),
    ("money_order", "Money order", "services", "pass_through", False, False, False, False, 70),
    ("money_order_fee", "Money order fee", "services", "full_sale", False, False, False, False, 80),
    ("money_transfer", "Money transfer", "services", "pass_through", False, False, False, False, 90),
    ("money_transfer_fee", "Money transfer fee", "services", "full_sale", False, False, False, False, 100),
    ("check_cash_fee", "Check cashing fee", "services", "full_sale", False, False, False, False, 110),
    ("service", "Other service", "services", "full_sale", True, False, False, False, 120),
    ("misc", "Misc", "misc", "full_sale", True, False, True, False, 130),
)

_BOOL_COLUMNS = (
    "track_inventory", "is_negative_sales", "is_ebt",
    "age_time_restricted", "import_to_deli",
)


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    if _TYPES not in insp.get_table_names():
        op.create_table(
            _TYPES,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("key", sa.String(length=30), nullable=False, unique=True),
            sa.Column("name", sa.String(length=60), nullable=False),
            sa.Column("group_key", sa.String(length=20), nullable=False),
            sa.Column("revenue_mode", sa.String(length=20), nullable=False),
            sa.Column("commission_rate", sa.Float(), nullable=True),
            sa.Column("allow_tax", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("default_track_inventory", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("allow_negative_sales", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("enable_margin", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
    table = sa.table(
        _TYPES,
        sa.column("key", sa.String), sa.column("name", sa.String),
        sa.column("group_key", sa.String), sa.column("revenue_mode", sa.String),
        sa.column("allow_tax", sa.Boolean),
        sa.column("default_track_inventory", sa.Boolean),
        sa.column("allow_negative_sales", sa.Boolean),
        sa.column("enable_margin", sa.Boolean),
        sa.column("sort_order", sa.Integer),
    )
    have = {
        str(r[0]) for r in bind.execute(sa.text(f"SELECT key FROM {_TYPES}"))
    }
    rows = [
        dict(key=k, name=n, group_key=g, revenue_mode=m, allow_tax=t,
             default_track_inventory=inv, allow_negative_sales=neg,
             enable_margin=mar, sort_order=o)
        for k, n, g, m, t, inv, neg, mar, o in _SEED if k not in have
    ]
    if rows:
        op.bulk_insert(table, rows)

    if _DEPTS not in insp.get_table_names():
        return
    cols = {c["name"] for c in insp.get_columns(_DEPTS)}
    with op.batch_alter_table(_DEPTS) as batch:
        for name in _BOOL_COLUMNS:
            if name not in cols:
                batch.add_column(sa.Column(
                    name, sa.Boolean(), nullable=False, server_default=sa.false(),
                ))
        if "retail_margin" not in cols:
            batch.add_column(sa.Column("retail_margin", sa.Float(), nullable=True))
        for name in ("min_ring_cents", "max_ring_cents"):
            if name not in cols:
                batch.add_column(sa.Column(name, sa.BigInteger(), nullable=True))
        if "pos_icon" not in cols:
            batch.add_column(sa.Column(
                "pos_icon", sa.String(length=40), nullable=False, server_default="",
            ))


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if _DEPTS in insp.get_table_names():
        cols = {c["name"] for c in insp.get_columns(_DEPTS)}
        with op.batch_alter_table(_DEPTS) as batch:
            for name in (*_BOOL_COLUMNS, "retail_margin", "min_ring_cents",
                         "max_ring_cents", "pos_icon"):
                if name in cols:
                    batch.drop_column(name)
    if _TYPES in insp.get_table_names():
        op.drop_table(_TYPES)
