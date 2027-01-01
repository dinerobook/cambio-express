"""Dashboard: the cards a person turned on or off

``tenancy_user.dashboard_cards`` keeps only what differs from the
standard Dashboard ("bank,-profit"). NULL = the standard one, exactly as
for everybody before. Additive.

Idempotent. A migration never imports application code.

Revision ID: c4e7a2d9f1b6
Revises: a6d4f1c8e3b7
Create Date: 2027-01-01 22:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c4e7a2d9f1b6'
down_revision: Union[str, None] = 'a6d4f1c8e3b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "tenancy_user"
_COLUMN = "dashboard_cards"


def _has_column() -> bool:
    insp = inspect(op.get_bind())
    return insp.has_table(_TABLE) and _COLUMN in {
        c["name"] for c in insp.get_columns(_TABLE)}


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE) and not _has_column():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.String(400), nullable=True))


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
