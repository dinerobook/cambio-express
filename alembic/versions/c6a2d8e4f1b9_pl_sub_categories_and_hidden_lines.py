"""P&L sub-categories and hidden built-in lines

Setup → Categories (owner, 2026-12-16/18): a store adds sub-categories
under any built-in P&L line or its own category (two levels), and hides
a built-in line it never uses (hide, never delete).

* ``msb_monthly_pl_category.parent``: what a sub-category sits under,
  a built-in line's field ("rent") or ``plc_<id>``. NULL = top level.
* ``msb_monthly_line_label.hidden_at``: when the store hid the line
  from its pickers. NULL = shown.

Additive only: two nullable columns, no default, nothing backfilled.
Idempotent adds (survive a replay where a column already exists).

Revision ID: c6a2d8e4f1b9
Revises: b3e8f1a5c2d7
Create Date: 2026-12-18 05:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c6a2d8e4f1b9'
down_revision: Union[str, None] = 'b3e8f1a5c2d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_ADDS = (
    ("msb_monthly_pl_category", "parent", sa.String(40)),
    ("msb_monthly_line_label", "hidden_at", sa.DateTime()),
)


def _existing(table: str) -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table, column, kind in _ADDS:
        if column not in _existing(table):
            op.add_column(table, sa.Column(column, kind, nullable=True))


def downgrade() -> None:
    for table, column, _kind in _ADDS:
        if column in _existing(table):
            with op.batch_alter_table(table) as batch:
                batch.drop_column(column)
