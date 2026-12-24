"""each store's owners and their shares of the profit

Owner, 2026-12-23: every store sets up its own owners and percentages.
One new, empty table: a store with no owners sees no split.

Revision ID: f6c1a8e3b5d2
Revises: e4b9c2d7f1a6
Create Date: 2026-12-23 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f6c1a8e3b5d2'
down_revision: Union[str, None] = 'e4b9c2d7f1a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "msb_profit_owner",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("share_bp", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_index("ix_msb_profit_owner_store_id", "msb_profit_owner", ["store_id"])


def downgrade() -> None:
    op.drop_index("ix_msb_profit_owner_store_id", table_name="msb_profit_owner")
    op.drop_table("msb_profit_owner")
