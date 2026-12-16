"""retail_pos_*_movement.book_date: the day the books file a report under

Passport's BusinessDate is the date a register period BEGAN, so a store
that closes at 11:59 PM files almost all of 6 Dec under 5 Dec, and a
skipped close can put two different days under one BusinessDate. The
owner (2026-12-15) chose the date that holds most of the period's time
(the date of its midpoint); the Daily book and the Fuel book read the
register's figures by it.

Additive: a nullable column and an index on each movement table, then
every existing row filled from its own begin and end (no re-parse). A
row with no real end (missing, or Passport's open-period 2100-01-01)
keeps its BusinessDate. The rule is repeated here because a migration
never imports application code (``book_date_for`` in
api/Modules/PosImport/Models).

Revision ID: d3a7f1c9b2e4
Revises: c4f8a2d6e1b9
Create Date: 2026-12-15 18:00:00.000000

"""
from datetime import date, datetime, time
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd3a7f1c9b2e4'
down_revision: Union[str, None] = 'c4f8a2d6e1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = (
    "retail_pos_fuel_grade_movement",
    "retail_pos_merchandise_code_movement",
    "retail_pos_item_sales_movement",
    "retail_pos_misc_summary_movement",
    "retail_pos_tax_level_movement",
)
BATCH = 1000


def _as_date(v):
    if v is None or isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def _as_time(v):
    if v is None or isinstance(v, time):
        return v
    return time.fromisoformat(str(v)[:8])


def _book_date(business, begin_d, begin_t, end_d, end_t):
    if end_d is None or end_t is None or end_d.year >= 2100:
        return business
    start = datetime.combine(begin_d, begin_t)
    end = datetime.combine(end_d, end_t)
    if end <= start:
        return business
    return (start + (end - start) / 2).date()


def _backfill(bind, table: str) -> None:
    rows = bind.execute(sa.text(
        f"SELECT id, business_date, begin_date, begin_time, end_date, end_time "
        f"FROM {table} WHERE book_date IS NULL"
    )).fetchall()
    update = sa.text(f"UPDATE {table} SET book_date = :d WHERE id = :id")
    params = []
    for r in rows:
        params.append({"id": r[0], "d": _book_date(
            _as_date(r[1]), _as_date(r[2]), _as_time(r[3]),
            _as_date(r[4]), _as_time(r[5]),
        )})
        if len(params) >= BATCH:
            bind.execute(update, params)
            params = []
    if params:
        bind.execute(update, params)


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    for table in TABLES:
        if not insp.has_table(table):
            continue
        cols = {c["name"] for c in insp.get_columns(table)}
        if "book_date" not in cols:
            op.add_column(table, sa.Column("book_date", sa.Date(), nullable=True))
        indexes = {i["name"] for i in insp.get_indexes(table)}
        name = f"ix_{table}_book_date"
        if name not in indexes:
            op.create_index(name, table, ["store_id", "book_date"])
        _backfill(bind, table)


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    for table in TABLES:
        if not insp.has_table(table):
            continue
        indexes = {i["name"] for i in insp.get_indexes(table)}
        name = f"ix_{table}_book_date"
        if name in indexes:
            op.drop_index(name, table_name=table)
        cols = {c["name"] for c in insp.get_columns(table)}
        if "book_date" in cols:
            with op.batch_alter_table(table) as batch:
                batch.drop_column("book_date")
