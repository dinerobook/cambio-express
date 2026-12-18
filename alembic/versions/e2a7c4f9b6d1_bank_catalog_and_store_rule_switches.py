"""banks kept by the superadmin (bank_catalog) + a store's rule switches

Bank & rules (owner, 2026-12-18, Q25-Q28):

* ``bank_catalog``: the banks a store's money services can run
  through, added and edited by the superadmin (System → Banks). The
  two banks in code (Nizari, Another bank) stay the defaults; a row
  with the same key replaces that bank's name, accounts, transfer
  words and rules, a row with a new key adds a bank. Empty table =
  exactly what every store has today.
* ``tenancy_store.msb_bank_rules_off``: JSON list of the bank's
  built-in rules the store turned off (by their words). NULL = all
  on, as today.
* ``tenancy_store.msb_bank_since``: the first bank day the picked
  bank's rules apply to after a bank change. NULL = every day, as
  today. Older rows keep the answers they have.

Additive only: one new empty table and two nullable columns. No
application import.

Revision ID: e2a7c4f9b6d1
Revises: d8b4f2a6c1e3
Create Date: 2026-12-18 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e2a7c4f9b6d1'
down_revision: Union[str, None] = 'd8b4f2a6c1e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "bank_catalog"
_STORE = "tenancy_store"
_ADDS = [
    ("msb_bank_rules_off", sa.Text()),
    ("msb_bank_since", sa.Date()),
]


def _columns(table: str) -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if _TABLE not in inspect(op.get_bind()).get_table_names():
        op.create_table(
            _TABLE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("key", sa.String(length=40), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("accounts", sa.Text(), nullable=True),
            sa.Column("transfer_words", sa.Text(), nullable=True),
            sa.Column("rules", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("key", name="uq_bank_catalog_key"),
        )
    for column, kind in _ADDS:
        if column not in _columns(_STORE):
            op.add_column(_STORE, sa.Column(column, kind, nullable=True))


def downgrade() -> None:
    for column, _kind in _ADDS:
        if column in _columns(_STORE):
            with op.batch_alter_table(_STORE) as batch:
                batch.drop_column(column)
    if _TABLE in inspect(op.get_bind()).get_table_names():
        op.drop_table(_TABLE)
