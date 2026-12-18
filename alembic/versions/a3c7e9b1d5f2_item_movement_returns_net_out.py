"""Item movement: a returned item nets out — re-book every register day

A Passport minus line (a refund, or a return rung inside a sale) keeps
a PLUS quantity; only its amount is minus. Item movement summed the
raw quantity, so a returned item counted as one more unit sold
(``retail_pos_item_day_sale.quantity``). The rebuild now gives the
quantity its amount's sign (``ingest.signed_quantity``).

Days booked so far keep the old quantities. Marking every transaction
"not dated by its period" makes the site agent re-book those days one
per upload (``redate_one_old_day``), which rebuilds their item
movement — the same route ``d4f8b2a6c1e3`` took for the hourly chart.
Data only, no schema change; a replay does it again, harmlessly.

Revision ID: a3c7e9b1d5f2
Revises: f2b8d4a6c9e1
Create Date: 2026-12-17 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a3c7e9b1d5f2'
down_revision: Union[str, None] = 'f2b8d4a6c9e1'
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
