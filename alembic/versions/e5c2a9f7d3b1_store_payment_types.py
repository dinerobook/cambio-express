"""retail_store_payment_type: what each register payment number is

The owner (2026-12-14): Passport's day close gives a way of paying as a
number only (``sales / MOP / <n>``), and the number is each store's own
Passport setup, so the store says what each number is (cash, card, pay
at the pump, or none) on the Chart of accounts page.

No rows to start: a number with no row keeps the guess the code used
until now, so no store's figures change. New table only; idempotent.
A migration never imports application code.

Revision ID: e5c2a9f7d3b1
Revises: b7e3d9a1c4f6
Create Date: 2026-12-14 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e5c2a9f7d3b1'
down_revision: Union[str, None] = 'b7e3d9a1c4f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "retail_store_payment_type"


def upgrade() -> None:
    if _TABLE in inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
                  nullable=False),
        sa.Column("code", sa.String(length=10), nullable=False),
        sa.Column("place", sa.String(length=10), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"),
                  nullable=True),
        sa.UniqueConstraint("store_id", "code",
                            name="uq_retail_store_payment_type_code"),
    )
    op.create_index(
        "ix_retail_store_payment_type_store_id", _TABLE, ["store_id"],
    )


def downgrade() -> None:
    if _TABLE in inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_retail_store_payment_type_store_id", table_name=_TABLE)
        op.drop_table(_TABLE)
