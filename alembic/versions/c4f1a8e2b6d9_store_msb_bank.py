"""add tenancy_store.msb_bank, msb_bank_account_id, return_check_fee_default

Store settings → Money services:
- ``msb_bank``: the bank the store's money services run through, a
  key of ``BankSync.Services.msb_banks.MSB_BANKS``. It says how many
  accounts to connect and which built-in bank rules apply. NULL = no
  bank picked: the built-in rules and bank charge tags every store had
  until now, unchanged.
- ``msb_bank_account_id``: which connected account is the MSB account
  (a ``bank_stripe_account`` id, checked against the store on save; no
  foreign key, so disconnecting an account never fails on it). NULL =
  none picked.
- ``return_check_fee_default``: the fee a new returned check starts
  with. NULL = none (the form starts at $0, as before).

Additive only: three nullable columns, no default, nothing backfilled.
Idempotent add (survives a replay where a column already exists).

Revision ID: c4f1a8e2b6d9
Revises: b7e2c4a9d1f3
Create Date: 2026-12-14 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c4f1a8e2b6d9'
down_revision: Union[str, None] = 'b7e2c4a9d1f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "tenancy_store"
_COLUMNS = (
    ("msb_bank", sa.String(length=40)),
    ("msb_bank_account_id", sa.Integer()),
    ("return_check_fee_default", sa.Float()),
)


def _existing() -> set[str]:
    bind = op.get_bind()
    return {c["name"] for c in inspect(bind).get_columns(_TABLE)}


def upgrade() -> None:
    have = _existing()
    for name, type_ in _COLUMNS:
        if name not in have:
            op.add_column(_TABLE, sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    have = _existing()
    with op.batch_alter_table(_TABLE) as batch:
        for name, _type in reversed(_COLUMNS):
            if name in have:
                batch.drop_column(name)
