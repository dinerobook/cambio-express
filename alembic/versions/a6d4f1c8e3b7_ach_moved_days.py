"""ACH schedule: the sales days a person moved to another pull

A company that pulls late around a holiday takes two pulls' days in one
bank debit. The store says which days the pull really took;
``msb_ach_schedule.moved_days`` keeps only those that differ from the
calendar. NULL = none, exactly as before. Additive.

Idempotent. A migration never imports application code.

Revision ID: a6d4f1c8e3b7
Revises: d9f3b7c1e5a8
Create Date: 2026-12-30 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a6d4f1c8e3b7'
down_revision: Union[str, None] = 'd9f3b7c1e5a8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "msb_ach_schedule"
_COLUMN = "moved_days"


def _has_column() -> bool:
    insp = inspect(op.get_bind())
    return insp.has_table(_TABLE) and _COLUMN in {
        c["name"] for c in insp.get_columns(_TABLE)}


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE) and not _has_column():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.Text(), nullable=True))


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
