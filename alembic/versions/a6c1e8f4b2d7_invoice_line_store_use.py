"""an invoice line may be for the store's own use

A thing the store uses up itself (bags, cleaning, receipt paper) stands
on a vendor's bill between the goods. The person who types the bill
marks that line "For store use" (owner, 2026-12-29); the Retail P&L
counts it under Expenses instead of cost of goods.

Additive: one column on ``retail_purchase_invoice_line``, false on every
line there is. No older line is marked: only a person can say it.

Idempotent. A migration never imports application code.

Revision ID: a6c1e8f4b2d7
Revises: c3f9e1b7d5a2
Create Date: 2026-12-29 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a6c1e8f4b2d7'
down_revision: Union[str, None] = 'c3f9e1b7d5a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "retail_purchase_invoice_line"


def _has_column() -> bool:
    insp = inspect(op.get_bind())
    return insp.has_table(_TABLE) and "store_use" in {
        c["name"] for c in insp.get_columns(_TABLE)
    }


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE) and not _has_column():
        op.add_column(_TABLE, sa.Column(
            "store_use", sa.Boolean(), nullable=False,
            server_default=sa.false(),
        ))


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column("store_use")
