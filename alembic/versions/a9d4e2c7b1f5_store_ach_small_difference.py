"""add tenancy_store.ach_small_difference_cents

Reconcile (owner, 2026-12-16): an ACH pull a little off the daily book
is accepted in one click onto the P&L's "ACH differences" line, up to
the store's "small difference" amount (Settings → Money services).
NULL = the default, $5.00.

Additive only: one nullable column, no default, nothing backfilled.
Idempotent add (survives a replay where the column already exists).

Revision ID: a9d4e2c7b1f5
Revises: f2b8d4a6c9e1
Create Date: 2026-12-18 03:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a9d4e2c7b1f5'
down_revision: Union[str, None] = 'f2b8d4a6c9e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "tenancy_store"
_COLUMN = "ach_small_difference_cents"


def _existing() -> set[str]:
    bind = op.get_bind()
    return {c["name"] for c in inspect(bind).get_columns(_TABLE)}


def upgrade() -> None:
    if _COLUMN not in _existing():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.Integer(), nullable=True))


def downgrade() -> None:
    if _COLUMN in _existing():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
