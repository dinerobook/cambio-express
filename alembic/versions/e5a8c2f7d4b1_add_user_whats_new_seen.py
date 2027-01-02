"""What's new: the newest entry a person has read

``tenancy_user.whats_new_seen`` is the number of the newest "What's new"
entry the person opened the list on. NULL = never opened it. Additive.

Idempotent. A migration never imports application code.

Revision ID: e5a8c2f7d4b1
Revises: b9d3f6a1c8e2
Create Date: 2027-01-02 04:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e5a8c2f7d4b1'
down_revision: Union[str, None] = 'b9d3f6a1c8e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "tenancy_user"
_COLUMN = "whats_new_seen"


def _has_column() -> bool:
    insp = inspect(op.get_bind())
    return insp.has_table(_TABLE) and _COLUMN in {
        c["name"] for c in insp.get_columns(_TABLE)}


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE) and not _has_column():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.Integer(), nullable=True))


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
