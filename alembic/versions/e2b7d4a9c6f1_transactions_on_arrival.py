"""a transaction is listed the moment it comes in

Owner, 2026-12-28: the first real store sent its sales all day and
Retail → Transactions stayed empty, because a transaction was stored
only when its register day was booked. It is stored as it arrives now;
``unbooked`` marks the ones whose day is not booked yet, which no
figure of the books reads.

Every row there is today came from a booked day: the server default
says so for them, and for a server of the release before this one
still running during the deploy.

A release that is taken back: the one before this takes any stored
transaction for a booked day, so an open day with rows on the list would
never book. A revert that keeps this file brings a migration that
deletes the ``unbooked`` rows, as ``downgrade`` does.

The index is for that page: it lists a transaction under its own date
and time (its end, else its start), not the register day's.

Revision ID: e2b7d4a9c6f1
Revises: a4f7c2e9d1b6
Create Date: 2026-12-28 15:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'e2b7d4a9c6f1'
down_revision: Union[str, None] = 'a4f7c2e9d1b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "retail_pos_transaction"
COLUMN = "unbooked"
INDEX = "ix_retail_pos_transaction_own_time"


def upgrade() -> None:
    columns = sa.inspect(op.get_bind()).get_columns(TABLE)
    if COLUMN not in {c["name"] for c in columns}:
        op.add_column(TABLE, sa.Column(
            COLUMN, sa.Boolean(), nullable=False, server_default=sa.false(),
        ))
    op.create_index(INDEX, TABLE, [
        "store_id",
        sa.text("coalesce(ended_at, started_at, reporting_date)"),
    ], if_not_exists=True)


def downgrade() -> None:
    # The release before took any stored transaction for a booked day.
    listed = f"SELECT id FROM {TABLE} WHERE {COLUMN}"
    for child in ("line", "tender"):
        op.execute(sa.text(
            f"DELETE FROM {TABLE}_{child} WHERE transaction_id IN ({listed})",
        ))
    op.execute(sa.text(f"DELETE FROM {TABLE} WHERE {COLUMN}"))
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, COLUMN)
