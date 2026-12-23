"""bank_daily_balance: each bank account's balance, one row a day

The month-end tally (owner, 2026-12-23) compares the bank on the first
and the last day of a month. ``bank_stripe_account`` keeps only the
latest balance, so the bank sync now also saves one a day here. Nothing
reads it to decide anything a store has today.

Additive only: one new empty table. No application import.

Revision ID: d7a3f9c5e1b8
Revises: e6a9d4f1c8b2
Create Date: 2026-12-23 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd7a3f9c5e1b8'
down_revision: Union[str, None] = 'e6a9d4f1c8b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "bank_daily_balance"


def _has() -> bool:
    return _TABLE in inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _has():
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(),
                  sa.ForeignKey("tenancy_store.id"), nullable=False),
        sa.Column("stripe_bank_account_id", sa.Integer(),
                  sa.ForeignKey("bank_stripe_account.id"), nullable=False),
        sa.Column("balance_date", sa.Date(), nullable=False),
        sa.Column("balance_cents", sa.BigInteger(), nullable=False),
        sa.Column("as_of", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("stripe_bank_account_id", "balance_date",
                            name="uq_bank_daily_balance_account_day"),
    )
    op.create_index("ix_bank_daily_balance_store_id", _TABLE, ["store_id"])


def downgrade() -> None:
    if _has():
        op.drop_table(_TABLE)
