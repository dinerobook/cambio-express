"""a closed month keeps its P&L figures

Owner, 2026-12-23: a month that tallies is locked; only an Admin
reopens it. One new, empty table: no month is closed until somebody
closes it, so nothing changes for anyone.

Revision ID: e4b9c2d7f1a6
Revises: d7a3f9c5e1b8
Create Date: 2026-12-23 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e4b9c2d7f1a6'
down_revision: Union[str, None] = 'd7a3f9c5e1b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "msb_month_close",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("figures", sa.JSON(), nullable=False),
        sa.Column("tallied", sa.Boolean(), nullable=False),
        sa.Column("closed_at", sa.DateTime(), nullable=False),
        sa.Column("closed_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"), nullable=True),
        sa.UniqueConstraint("store_id", "year", "month", name="uq_month_close"),
    )
    op.create_index("ix_msb_month_close_store_id", "msb_month_close", ["store_id"])


def downgrade() -> None:
    op.drop_index("ix_msb_month_close_store_id", table_name="msb_month_close")
    op.drop_table("msb_month_close")
