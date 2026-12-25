"""a daily book line knows it was made for a payment type

A payment type "on a line of its own" makes that line when it is saved
(d8a5e1c7b3f2). When the payment type leaves it, an empty line made that
way goes too; one a person added by hand under the same name stays. The
line now says which it is. False for every line so far.

Additive and idempotent.

Revision ID: e2c7a4f9b6d1
Revises: d8a5e1c7b3f2
Create Date: 2026-12-25 02:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e2c7a4f9b6d1'
down_revision: Union[str, None] = 'd8a5e1c7b3f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "retail_store_book_line"
_COLUMN = "made_for_payment"


def _has_column() -> bool:
    insp = inspect(op.get_bind())
    return insp.has_table(_TABLE) and _COLUMN in {
        c["name"] for c in insp.get_columns(_TABLE)
    }


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE) and not _has_column():
        op.add_column(_TABLE, sa.Column(
            _COLUMN, sa.Boolean(), nullable=False, server_default=sa.false(),
        ))


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
