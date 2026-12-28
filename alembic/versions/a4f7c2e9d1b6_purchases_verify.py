"""purchases: an invoice counts once it is verified, and how it was paid

Owner, 2026-12-26: goods, costs and the Retail P&L take a vendor's
invoice only after a person compared it with the paper. An invoice also
says how it was paid (cash, check with its number, bank), whether its
total was typed from the paper, and who entered and verified it. A line
may hold a scanned code the store has no item for yet.

Every invoice there is counted from the day it was saved, so it is
verified as of then: no figure of a past month moves. "Other charges"
becomes a line without an item; the invoice's total stays the same.

Goods go in the stock once, when their invoice is verified: what came
since an item was counted is written on that count (``received``), where
it was worked out of the invoices on every read. A line in the stock says
whose (``shelf_item_id``). ``shelf_units`` and ``came_after_count_at`` of
a line are read here for the last time; the columns stay, unused. Goods
of an invoice dated ahead waited for that day until now; they are here,
so they go in too.

An invoice said its items' cost twice, from its own date and from the day
it was saved. The second becomes the store's own, as if typed: else an
invoice of a day between the two would be taken for the older one.

The list of invoices, newest first, reads an index of its own: a page of
it is as quick in a store with two hundred thousand of them.

Additive and idempotent.

Revision ID: a4f7c2e9d1b6
Revises: d7e1b4c8f2a5
Create Date: 2026-12-26 14:00:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a4f7c2e9d1b6'
down_revision: Union[str, None] = 'd7e1b4c8f2a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INVOICE = "retail_purchase_invoice"
LINE = "retail_purchase_invoice_line"
COST = "retail_item_cost"
COUNT = "retail_item_count"
BY_DATE = "ix_retail_purchase_invoice_store_id_invoice_date"
USER = "tenancy_user"


def _columns(table: str) -> set[str]:
    insp = inspect(op.get_bind())
    if not insp.has_table(table):
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def _has_index() -> bool:
    return BY_DATE in {i["name"] for i in inspect(op.get_bind()).get_indexes(INVOICE)}


def _text(name: str, length: int) -> sa.Column:
    return sa.Column(name, sa.String(length), nullable=False, server_default="")


def _new_columns() -> dict[str, list[sa.Column]]:
    return {
        INVOICE: [
            sa.Column("total_typed", sa.Boolean(), nullable=False, server_default=sa.false()),
            _text("paid_how", 8),
            _text("check_number", 40),
            _text("created_by_name", 120),
            sa.Column("verified_at", sa.DateTime(), nullable=True),
            _text("verified_by_name", 120),
            sa.Column("first_verified_at", sa.DateTime(), nullable=True),
        ],
        LINE: [
            _text("new_code", 100),
            sa.Column("new_department_id", sa.Integer(), nullable=True),
            sa.Column("new_price_cents", sa.BigInteger(), nullable=True),
        ],
        COUNT: [
            sa.Column("received", sa.Float(), nullable=False, server_default="0"),
        ],
    }


def _fill(now: datetime) -> None:
    """The invoices there were before this. ``now`` is sent as a value:
    ``CURRENT_TIMESTAMP`` beside ``created_at`` would have Postgres read
    that one in the server's own time zone."""
    op.execute(
        f"INSERT INTO {LINE} (store_id, invoice_id, description, quantity, "
        "buy_unit, is_return, unit_cost_cents, line_total_cents) "
        "SELECT store_id, id, 'Other charges', 1, 'each', other_cents < 0, "
        f"ABS(other_cents), ABS(other_cents) FROM {INVOICE} WHERE other_cents <> 0"
    )
    op.execute(
        f"UPDATE {INVOICE} SET subtotal_cents = subtotal_cents + other_cents, "
        "other_cents = 0 WHERE other_cents <> 0"
    )
    op.get_bind().execute(sa.text(
        f"UPDATE {INVOICE} SET total_typed = (subtotal_cents <> COALESCE((SELECT "
        "SUM(CASE WHEN line.is_return THEN -line.line_total_cents "
        f"ELSE line.line_total_cents END) FROM {LINE} AS line "
        f"WHERE line.invoice_id = {INVOICE}.id), 0)), "
        "paid_how = CASE WHEN paid_from_register THEN 'cash' ELSE '' END, "
        "verified_at = COALESCE(created_at, :now), "
        "first_verified_at = created_at"
    ), {"now": now})
    op.execute(
        f"UPDATE {LINE} SET shelf_item_id = item_id "
        "WHERE item_id IS NOT NULL AND shelf_item_id IS NULL"
    )
    if _columns(USER):
        op.execute(
            f"UPDATE {INVOICE} SET created_by_name = COALESCE((SELECT "
            "COALESCE(NULLIF(person.full_name, ''), person.username) "
            f"FROM {USER} AS person WHERE person.id = {INVOICE}.created_by), '')"
        )


def _fill_costs() -> None:
    op.execute(
        f"UPDATE {COST} SET invoice_id = NULL WHERE from_date > (SELECT "
        f"bill.invoice_date FROM {INVOICE} AS bill WHERE bill.id = {COST}.invoice_id)"
    )


def _fill_received() -> None:
    """What the invoices brought since the newest count of each item."""
    op.execute(
        f"UPDATE {COUNT} SET received = COALESCE((SELECT SUM(line.quantity "
        "* CASE WHEN line.buy_unit = 'case' THEN COALESCE(line.units_per_case, 1) "
        "ELSE 1 END * COALESCE(line.shelf_units, 1) "
        "* CASE WHEN line.is_return THEN -1 ELSE 1 END) "
        f"FROM {LINE} AS line JOIN {INVOICE} AS bill ON bill.id = line.invoice_id "
        f"WHERE line.store_id = {COUNT}.store_id "
        f"AND line.shelf_item_id = {COUNT}.item_id AND bill.verified_at IS NOT NULL "
        f"AND (bill.invoice_date > {COUNT}.counted_on "
        f"OR (bill.invoice_date = {COUNT}.counted_on "
        f"AND line.came_after_count_at >= {COUNT}.counted_at))), 0) "
        f"WHERE id IN (SELECT MAX(id) FROM {COUNT} GROUP BY store_id, item_id)"
    )


def upgrade() -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    added = counted = False
    for table, columns in _new_columns().items():
        have = _columns(table)
        new = [c for c in columns if c.name not in have]
        if not have or not new:
            continue
        added = added or (table == INVOICE and len(new) == len(columns))
        counted = counted or table == COUNT
        with op.batch_alter_table(table) as batch:
            for column in new:
                batch.add_column(column)
    if added and _columns(LINE):
        _fill(now)
    if added and _columns(COST):
        _fill_costs()
    if counted and _columns(LINE):
        _fill_received()
    if _columns(INVOICE) and not _has_index():
        op.create_index(BY_DATE, INVOICE, ["store_id", "invoice_date", "id"])


def downgrade() -> None:
    if _columns(INVOICE) and _has_index():
        op.drop_index(BY_DATE, table_name=INVOICE)
    for table, columns in _new_columns().items():
        have = _columns(table)
        names = [c.name for c in columns if c.name in have]
        if not names:
            continue
        with op.batch_alter_table(table) as batch:
            for name in reversed(names):
                batch.drop_column(name)
