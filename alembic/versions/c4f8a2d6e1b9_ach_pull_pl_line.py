"""ACH pull: the P&L line of an accepted difference

Owner, 2026-12-15: a pull accepted with a difference (a $300 bonus the
company kept off the ACH) must reach the Monthly P&L. Two NULLABLE
columns on ``msb_ach_pull``: the line (``pl_slug``) and the amount
(``pl_cents``). NULL reads as before (not P&L money). A migration
never imports application code.

Revision ID: c4f8a2d6e1b9
Revises: e5c2a9f7d3b1
Create Date: 2026-12-15 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = 'c4f8a2d6e1b9'
down_revision: Union[str, None] = 'e5c2a9f7d3b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("msb_ach_pull")}
    if "pl_slug" not in cols:
        op.add_column("msb_ach_pull", sa.Column("pl_slug", sa.String(40), nullable=True))
    if "pl_cents" not in cols:
        op.add_column("msb_ach_pull", sa.Column("pl_cents", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("msb_ach_pull")}
    with op.batch_alter_table("msb_ach_pull") as batch:
        if "pl_cents" in cols:
            batch.drop_column("pl_cents")
        if "pl_slug" in cols:
            batch.drop_column("pl_slug")
