"""a payment type may have a daily book line of its own

The owner (2026-12-24): a store adds its payment types itself, also
before the first day close. A gift card, a coupon, a delivery app or a
drive off is not cash, a card, EBT or a house account, and left off the
sheet it makes the day look short; the person now says "a line of its
own in Out" and ``retail_store_payment_type.line`` holds that line's
key (``line:<id>``). NULL = the place says it all, which is every row
so far.

Additive and idempotent.

Revision ID: d8a5e1c7b3f2
Revises: c4f8b2e6a9d3
Create Date: 2026-12-24 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd8a5e1c7b3f2'
down_revision: Union[str, None] = 'c4f8b2e6a9d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "retail_store_payment_type"
_COLUMN = "line"


def _has_column() -> bool:
    insp = inspect(op.get_bind())
    return insp.has_table(_TABLE) and _COLUMN in {
        c["name"] for c in insp.get_columns(_TABLE)
    }


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE) and not _has_column():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.String(40), nullable=True))


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
