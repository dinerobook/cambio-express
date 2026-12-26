"""the Lottery module's switch and boxes go

The Lottery page was taken out (owner, 2026-12-25): its switch
(``module_lottery``), what a store said about it, and the ``lottery``
boxes of every role are read by nothing now, and the store page would
still list the switch. The four ``retail_lottery_*`` tables stay as they
are; a later revision drops them (BACKLOG.md).

Nothing else is touched. No way back: the rows were settings of a page
that is gone.

Revision ID: a6d1f8c3e5b9
Revises: e2c7a4f9b6d1
Create Date: 2026-12-25 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a6d1f8c3e5b9'
down_revision: Union[str, None] = 'e2c7a4f9b6d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# table -> (column, value) of the rows that go.
_ROWS = (
    ("billing_store_feature_override", "flag_key", "module_lottery"),
    ("billing_feature_flag", "key", "module_lottery"),
    ("casbin_rule", "v2", "lottery"),
    ("tenancy_store_role_permission", "resource", "lottery"),
    ("platform_setting", "key", "casbin_seeded:lottery"),
)


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    for table, column, value in _ROWS:
        if insp.has_table(table):
            rows = sa.table(table, sa.column(column))
            bind.execute(sa.delete(rows).where(rows.c[column] == value))


def downgrade() -> None:
    pass
