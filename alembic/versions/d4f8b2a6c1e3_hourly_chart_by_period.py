"""Hourly chart by period: re-book every register day once more

The owner (2026-12-16): the hourly chart of a register day that
crosses midnight runs in time order, 11 PM (5 Dec) first and
11 PM (6 Dec) last, never added together. ``retail_hourly_sale.hour``
now holds the hour counted from the shown date's midnight (-1, 24…).

Days booked so far have their 11 PM sales merged into one bucket.
Marking every transaction "not dated by its period" makes the site
agent re-book those days one per upload (``redate_one_old_day``),
which rebuilds their charts. Data only, no schema change; a replay
does it again, harmlessly.

Revision ID: d4f8b2a6c1e3
Revises: c8e2a6d4f1b9
Create Date: 2026-12-16 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd4f8b2a6c1e3'
down_revision: Union[str, None] = 'c8e2a6d4f1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TXN = "retail_pos_transaction"


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table(TXN):
        return
    if "dated_by_period" not in {c["name"] for c in insp.get_columns(TXN)}:
        return
    op.execute(
        f"UPDATE {TXN} SET dated_by_period = false "
        "WHERE dated_by_period = true"
    )


def downgrade() -> None:
    # Nothing to undo: re-booking a day is idempotent.
    pass
