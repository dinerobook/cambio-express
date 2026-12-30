"""the vendor's discount on an invoice line

A vendor prints what a case costs and what is taken off it. Until now
only what was left was typed; the line gets a box for each (owner,
2026-12-29).

Additive: one column on ``retail_purchase_invoice_line``, 0 on every
line there is: their cost is what was typed, nothing is taken off it.

Idempotent. A migration never imports application code.

Revision ID: b8d2f6a4c1e9
Revises: b8e4d2f7a9c3
Create Date: 2026-12-29 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b8d2f6a4c1e9'
down_revision: Union[str, None] = 'b8e4d2f7a9c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "retail_purchase_invoice_line"


def _has_column() -> bool:
    insp = inspect(op.get_bind())
    return insp.has_table(_TABLE) and "discount_cents" in {
        c["name"] for c in insp.get_columns(_TABLE)
    }


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE) and not _has_column():
        op.add_column(_TABLE, sa.Column(
            "discount_cents", sa.BigInteger(), nullable=False,
            server_default="0",
        ))


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column("discount_cents")
