"""Monthly P&L: a figure a person saved over an automatic one

A line the bank, the daily books or the returned checks fill stays open
on the Monthly P&L form (owner, 2026-12-22). What the person saves is
kept here, one row per store, month and line, and counts instead of the
automatic figure. No row = the line reads as it always did, so no month
there is changes.

Additive only. No application import.

Revision ID: d5f8c3e0b7a4
Revises: c4e7b2d9a6f3
Create Date: 2026-12-22 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd5f8c3e0b7a4'
down_revision: Union[str, None] = 'c4e7b2d9a6f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "msb_monthly_own_figure"


def upgrade() -> None:
    if _TABLE in inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
            nullable=False,
        ),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("line", sa.String(60), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column(
            "updated_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"),
            nullable=True,
        ),
        sa.UniqueConstraint(
            "store_id", "year", "month", "line", name="uq_monthly_own_figure",
        ),
    )
    op.create_index(f"ix_{_TABLE}_store_id", _TABLE, ["store_id"])


def downgrade() -> None:
    if _TABLE in inspect(op.get_bind()).get_table_names():
        op.drop_index(f"ix_{_TABLE}_store_id", table_name=_TABLE)
        op.drop_table(_TABLE)
