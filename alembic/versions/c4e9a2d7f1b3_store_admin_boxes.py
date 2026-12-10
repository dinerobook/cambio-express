"""tenancy_store.admin_boxes: the store Admin's boxes the platform changed

The owner (2026-12-10): departments get Add, Edit and Delete; a store's
Admin has Add and Edit, not Delete, until the platform gives it ("bs
delete ki permission nahi dengay agar kabhi deni phari toh woo bhi de
sakte ha"), and the superadmin edits the Admin role ("admin ka bolo ya
owner ka role bolo toh woo super admin edit kar sake").

One nullable JSON column, {"resource.action": true | false}. NULL
means the default for every store, so nothing changes until the
platform saves. Idempotent. A migration never imports application
code.

Revision ID: c4e9a2d7f1b3
Revises: a7d4e1c9b2f6
Create Date: 2026-12-10 16:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c4e9a2d7f1b3'
down_revision: Union[str, None] = 'a7d4e1c9b2f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "tenancy_store"
_COLUMN = "admin_boxes"


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if _TABLE not in insp.get_table_names():
        return
    if _COLUMN in {c["name"] for c in insp.get_columns(_TABLE)}:
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.add_column(sa.Column(_COLUMN, sa.JSON(), nullable=True))


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if _TABLE not in insp.get_table_names():
        return
    if _COLUMN not in {c["name"] for c in insp.get_columns(_TABLE)}:
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_column(_COLUMN)
