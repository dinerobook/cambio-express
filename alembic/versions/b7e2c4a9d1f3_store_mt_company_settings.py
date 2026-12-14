"""add tenancy_store.mt_company_settings

Settings → Money services: which services (money transfer, bill
payments, top-ups, recharges) each company handles, as JSON keyed by
the lower-cased company name: ``{"maxi": {"services_off": ["top_up"]}}``.
Additive only: a nullable column with no default, and NULL means
"every company handles every service", which is what every store has
seen until now. Nothing is backfilled.

Idempotent add (survives a replay where the column already exists).

Revision ID: b7e2c4a9d1f3
Revises: b8e4c2a7d1f3
Create Date: 2026-12-14 06:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b7e2c4a9d1f3'
down_revision: Union[str, None] = 'b8e4c2a7d1f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "tenancy_store"
_COLUMN = "mt_company_settings"


def _has_column() -> bool:
    bind = op.get_bind()
    return _COLUMN in {c["name"] for c in inspect(bind).get_columns(_TABLE)}


def upgrade() -> None:
    if _has_column():
        return
    op.add_column(_TABLE, sa.Column(_COLUMN, sa.Text(), nullable=True))


def downgrade() -> None:
    if not _has_column():
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_column(_COLUMN)
