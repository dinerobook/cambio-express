"""returned check ↔ bank row link

Reconcile's "Returned check" answer (owner, 2026-12-23: the bank row
and the check a person typed are the same money, counted once).

* ``msb_return_check.bank_transaction_id``: the bank row that took the
  check back. Several checks may point at one row (one bank amount for
  a whole batch). NULL = not linked, as every check is today. No
  foreign key: deleting either side never fails on the other.
* ``bank_transaction.not_returned_check``: a person said this row is
  not a returned check, so it is not asked again. NULL = never asked.
* ``msb_return_check_payment.on_daily_book``: only a cash payback moves
  the cash drawer. False = paid another way (Zelle, wire, a check), so
  no daily book line. NULL = recorded before this, on the daily book.

Additive only: three nullable columns, no backfill.

Revision ID: b5d8e1a3f7c2
Revises: e6a9d4f1c8b2
Create Date: 2026-12-23 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b5d8e1a3f7c2'
down_revision: Union[str, None] = 'e6a9d4f1c8b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = (
    ("msb_return_check", "bank_transaction_id", sa.Integer()),
    ("bank_transaction", "not_returned_check", sa.Boolean()),
    ("msb_return_check_payment", "on_daily_book", sa.Boolean()),
)
_INDEX = "ix_msb_return_check_bank_transaction_id"


def _has(table: str, column: str) -> bool:
    cols = inspect(op.get_bind()).get_columns(table)
    return any(c["name"] == column for c in cols)


def upgrade() -> None:
    for table, column, kind in _COLUMNS:
        if not _has(table, column):
            op.add_column(table, sa.Column(column, kind, nullable=True))
    names = {i["name"] for i in inspect(op.get_bind()).get_indexes("msb_return_check")}
    if _INDEX not in names:
        op.create_index(_INDEX, "msb_return_check", ["bank_transaction_id"])


def downgrade() -> None:
    names = {i["name"] for i in inspect(op.get_bind()).get_indexes("msb_return_check")}
    if _INDEX in names:
        op.drop_index(_INDEX, table_name="msb_return_check")
    for table, column, _kind in _COLUMNS:
        if _has(table, column):
            with op.batch_alter_table(table) as batch:
                batch.drop_column(column)
