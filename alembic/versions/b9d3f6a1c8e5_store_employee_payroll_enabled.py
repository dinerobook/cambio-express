"""tenancy_store_employee: payroll on / off, and one line per store

The owner (2026-12-28): "banda ek hi bar banega admin bhi ek terha ka
employee hi ha", and on Edit employee "payroll k tab mein enable or
disable payroll ka switch ho".

* ``payroll_enabled``: everyone on the list today stays in payroll
  (server default true).
* One login may have one employee record at EACH store it works at, so
  a person from another store is on this store's list like anybody
  else. The unique index on ``user_id`` alone becomes a plain one, and
  ``(store_id, user_id)`` is unique instead. Every row there is today
  satisfies it: a wider rule never refuses what a narrower one took.

The records themselves (every login gets one) are made at boot by
``Admin/Services/employees.py``, not here.

Idempotent. A migration never imports application code.

Revision ID: b9d3f6a1c8e5
Revises: e2b7d4a9c6f1
Create Date: 2026-12-28 23:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b9d3f6a1c8e5'
down_revision: Union[str, None] = 'e2b7d4a9c6f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "tenancy_store_employee"
_COLUMN = "payroll_enabled"
_BY_USER = "ix_tenancy_store_employee_user_id"
_ONE_PER_STORE = "uq_tenancy_store_employee_store_user"


def _indexes() -> dict[str, bool]:
    """Every index of the table: its name and whether it is unique."""
    return {
        str(i["name"]): bool(i["unique"])
        for i in inspect(op.get_bind()).get_indexes(_TABLE)
    }


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if _TABLE not in insp.get_table_names():
        return
    if _COLUMN not in {c["name"] for c in insp.get_columns(_TABLE)}:
        with op.batch_alter_table(_TABLE) as batch:
            batch.add_column(sa.Column(
                _COLUMN, sa.Boolean(), nullable=False,
                server_default=sa.true(),
            ))
    have = _indexes()
    if _ONE_PER_STORE not in have:
        op.create_index(
            _ONE_PER_STORE, _TABLE, ["store_id", "user_id"], unique=True,
        )
    if have.get(_BY_USER, True):
        if _BY_USER in have:
            op.drop_index(_BY_USER, table_name=_TABLE)
        op.create_index(_BY_USER, _TABLE, ["user_id"], unique=False)


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if _TABLE not in insp.get_table_names():
        return
    # The plain index on user_id stays plain: rows made since (one login
    # at two stores) would refuse the unique one.
    if _ONE_PER_STORE in _indexes():
        op.drop_index(_ONE_PER_STORE, table_name=_TABLE)
    if _COLUMN in {c["name"] for c in insp.get_columns(_TABLE)}:
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
