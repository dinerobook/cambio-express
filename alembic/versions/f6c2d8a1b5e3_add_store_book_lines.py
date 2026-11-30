"""add retail_store_book_line + retail_store_daily_line_value: a store's own daily book lines

The owner (2026-11-28) wants each store to have its own daily book
lines, the way their current back office lets a store add fields:
two of their stores have different sets. A store can add a line
(name + column) and hide a built-in line it does not use.

Two new tables, nothing else touched: additive. Both start empty, so
every store keeps the sheet it has. Idempotent both ways. Columns
spelled out (a migration never imports application code).

Revision ID: f6c2d8a1b5e3
Revises: e1b4c7a9d3f2
Create Date: 2026-11-28 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'f6c2d8a1b5e3'
down_revision: Union[str, None] = 'e1b4c7a9d3f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_LINES = "retail_store_book_line"
_VALUES = "retail_store_daily_line_value"


def upgrade() -> None:
    tables = inspect(op.get_bind()).get_table_names()
    if _LINES not in tables:
        op.create_table(
            _LINES,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("builtin_key", sa.String(length=40), nullable=True),
            sa.Column("name", sa.String(length=40), nullable=True),
            sa.Column("column", sa.String(length=10), nullable=True),
            sa.Column("hidden", sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.Column("sort_order", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.Column("updated_by", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["store_id"], ["tenancy_store.id"]),
            sa.ForeignKeyConstraint(["updated_by"], ["tenancy_user.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            f"ix_{_LINES}_store_id", _LINES, ["store_id"], unique=False,
        )
    if _VALUES not in tables:
        op.create_table(
            _VALUES,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("entry_id", sa.Integer(), nullable=False),
            sa.Column("line_id", sa.Integer(), nullable=False),
            sa.Column("amount_cents", sa.BigInteger(), nullable=False,
                      server_default="0"),
            sa.ForeignKeyConstraint(
                ["entry_id"], ["retail_store_daily_entry.id"],
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(["line_id"], [f"{_LINES}.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "entry_id", "line_id", name="uq_retail_store_daily_line_value",
            ),
        )
        for col in ("store_id", "entry_id", "line_id"):
            op.create_index(
                f"ix_{_VALUES}_{col}", _VALUES, [col], unique=False,
            )


def downgrade() -> None:
    tables = inspect(op.get_bind()).get_table_names()
    if _VALUES in tables:
        for col in ("line_id", "entry_id", "store_id"):
            op.drop_index(f"ix_{_VALUES}_{col}", table_name=_VALUES)
        op.drop_table(_VALUES)
    if _LINES in tables:
        op.drop_index(f"ix_{_LINES}_store_id", table_name=_LINES)
        op.drop_table(_LINES)
