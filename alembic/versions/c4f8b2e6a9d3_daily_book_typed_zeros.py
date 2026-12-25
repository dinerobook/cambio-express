"""the Daily book remembers a 0 a person typed

The owner (2026-12-24): an empty box takes the register's figure, a
number typed by hand is kept, also when it differs. A box stores 0 both
when it is empty and when a person typed 0, so the day keeps the keys of
the boxes with a typed 0 (``retail_store_daily_entry.typed_zeros``,
comma separated). NULL = none, which is every day so far.

Additive and idempotent.

Revision ID: c4f8b2e6a9d3
Revises: b6e3a9d1c7f4
Create Date: 2026-12-24 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c4f8b2e6a9d3'
down_revision: Union[str, None] = 'b6e3a9d1c7f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "retail_store_daily_entry"
_COLUMN = "typed_zeros"


def _has_column() -> bool:
    insp = inspect(op.get_bind())
    return insp.has_table(_TABLE) and _COLUMN in {
        c["name"] for c in insp.get_columns(_TABLE)
    }


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE) and not _has_column():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.Text(), nullable=True))


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
