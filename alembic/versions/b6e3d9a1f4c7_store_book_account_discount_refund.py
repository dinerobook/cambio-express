"""retail_store_book_account: a department's discounts and refunds on their own lines

The owner (2026-12-16, P17): each department may send its discounts
(the register's DiscountAmount + PromotionAmount) and its refunds
(RefundAmount) to their own Daily book lines instead of leaving them
inside its sales. ``discount_line`` / ``refund_line`` hold that line's
key; NULL = left in the department's sales, which is what every
department did until now.

Two nullable columns: additive, existing rows keep NULL, so no store's
figures change. Idempotent. A migration never imports application
code.

Revision ID: b6e3d9a1f4c7
Revises: d4f8b2a6c1e3
Create Date: 2026-12-16 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b6e3d9a1f4c7'
down_revision: Union[str, None] = 'd4f8b2a6c1e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_ACCOUNT = "retail_store_book_account"
_COLUMNS = ("discount_line", "refund_line")


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if _ACCOUNT not in insp.get_table_names():
        return
    have = {c["name"] for c in insp.get_columns(_ACCOUNT)}
    missing = [c for c in _COLUMNS if c not in have]
    if missing:
        with op.batch_alter_table(_ACCOUNT) as batch:
            for column in missing:
                batch.add_column(
                    sa.Column(column, sa.String(length=40), nullable=True),
                )


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if _ACCOUNT not in insp.get_table_names():
        return
    have = {c["name"] for c in insp.get_columns(_ACCOUNT)}
    present = [c for c in _COLUMNS if c in have]
    if present:
        with op.batch_alter_table(_ACCOUNT) as batch:
            for column in present:
                batch.drop_column(column)
