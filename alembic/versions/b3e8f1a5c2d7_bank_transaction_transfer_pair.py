"""add bank_transaction.transfer_pair_id

Reconcile (owner, 2026-12-16): a transfer between two of the store's
own accounts ("PC CU TRANSFER" at Nizari) pairs the bank row out of
one account with the row into the other; both count nothing. The
column holds the other row's id. NULL = never paired; 0 = a person
said "not a pair", so the sync leaves it alone. No foreign key.

Additive only: one nullable column, no default, nothing backfilled.
Idempotent add (survives a replay where the column already exists).

Revision ID: b3e8f1a5c2d7
Revises: a1f0c3e5b7d9
Create Date: 2026-12-18 04:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b3e8f1a5c2d7'
down_revision: Union[str, None] = 'a1f0c3e5b7d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "bank_transaction"
_COLUMN = "transfer_pair_id"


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
