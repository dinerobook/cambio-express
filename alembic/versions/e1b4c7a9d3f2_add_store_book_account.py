"""add retail_store_book_account: a store's own department -> daily book line

The Chart of accounts page (flag `register_day_book`) lets a store say
which daily book line a register department's sales go to, and whether
they are added or subtracted (owner, 2026-11-28). A row exists only
for a department the store moved off what its type says, so the table
is empty until someone saves a change and every store keeps the
figures it had.

A new table, nothing else touched: additive. Idempotent both ways.
Columns spelled out (a migration never imports application code).

Revision ID: e1b4c7a9d3f2
Revises: d8a3f6c1e2b9
Create Date: 2026-11-28 05:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e1b4c7a9d3f2'
down_revision: Union[str, None] = 'd8a3f6c1e2b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "retail_store_book_account"


def upgrade() -> None:
    bind = op.get_bind()
    if _TABLE in inspect(bind).get_table_names():
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("department_id", sa.Integer(), nullable=False),
        sa.Column("line", sa.String(length=40), nullable=False),
        sa.Column("effect", sa.SmallInteger(), nullable=False,
                  server_default="1"),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["store_id"], ["tenancy_store.id"]),
        sa.ForeignKeyConstraint(["department_id"], ["retail_department.id"]),
        sa.ForeignKeyConstraint(["updated_by"], ["tenancy_user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "store_id", "department_id",
            name="uq_retail_store_book_account_department",
        ),
    )
    op.create_index(
        f"ix_{_TABLE}_store_id", _TABLE, ["store_id"], unique=False,
    )
    op.create_index(
        f"ix_{_TABLE}_department_id", _TABLE, ["department_id"], unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    if _TABLE not in inspect(bind).get_table_names():
        return
    op.drop_index(f"ix_{_TABLE}_department_id", table_name=_TABLE)
    op.drop_index(f"ix_{_TABLE}_store_id", table_name=_TABLE)
    op.drop_table(_TABLE)
