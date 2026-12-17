"""Transactions: the reporting date (one date for a register day)

The owner (2026-12-16, "ek din ki ek date"): a register day shows on
ONE date everywhere — its day close's majority date, the date the
Daily book and the Fuel book already use. Every transaction of that
day takes the same date, so Retail → Transactions, the Dashboard and
Item movement agree with the Daily book.

Adds ``reporting_date`` to the transactions, their lines and tenders
(Passport's ``business_date`` stays, as the booking key), and
``dated_by_period`` on the transactions. Existing rows copy their
``business_date`` (what every page shows today), so nothing moves at
deploy; the site agent then re-books old days one at a time and sets
the real dates. Additive and idempotent.

Revision ID: c8e2a6d4f1b9
Revises: b4e8c1f6d2a7
Create Date: 2026-12-16 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c8e2a6d4f1b9'
down_revision: Union[str, None] = 'b4e8c1f6d2a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TXN = "retail_pos_transaction"
LINE = "retail_pos_transaction_line"
TENDER = "retail_pos_transaction_tender"


def _columns(table: str) -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {
        i["name"] for i in inspect(op.get_bind()).get_indexes(table)
        if i.get("name")
    }


def upgrade() -> None:
    insp = inspect(op.get_bind())
    for table in (TXN, LINE, TENDER):
        if not insp.has_table(table):
            continue
        if "reporting_date" not in _columns(table):
            op.add_column(
                table, sa.Column("reporting_date", sa.Date(), nullable=True),
            )
        op.execute(
            f"UPDATE {table} SET reporting_date = business_date "
            "WHERE reporting_date IS NULL"
        )
        name = f"ix_{table}_reporting_date"
        if name not in _indexes(table):
            op.create_index(name, table, ["store_id", "reporting_date"])
    if insp.has_table(TXN):
        if "dated_by_period" not in _columns(TXN):
            op.add_column(
                TXN,
                sa.Column(
                    "dated_by_period", sa.Boolean(), nullable=False,
                    server_default=sa.false(),
                ),
            )
        name = f"ix_{TXN}_dated_by_period"
        if name not in _indexes(TXN):
            op.create_index(name, TXN, ["store_id", "dated_by_period"])


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if insp.has_table(TXN):
        if f"ix_{TXN}_dated_by_period" in _indexes(TXN):
            op.drop_index(f"ix_{TXN}_dated_by_period", table_name=TXN)
        if "dated_by_period" in _columns(TXN):
            with op.batch_alter_table(TXN) as batch:
                batch.drop_column("dated_by_period")
    for table in (TXN, LINE, TENDER):
        if not insp.has_table(table):
            continue
        name = f"ix_{table}_reporting_date"
        if name in _indexes(table):
            op.drop_index(name, table_name=table)
        if "reporting_date" in _columns(table):
            with op.batch_alter_table(table) as batch:
                batch.drop_column("reporting_date")
