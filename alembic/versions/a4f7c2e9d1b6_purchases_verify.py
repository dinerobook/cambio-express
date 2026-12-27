"""purchases: an invoice counts once it is verified, and how it was paid

Owner, 2026-12-26: goods, costs and the Retail P&L take a vendor's
invoice only after a person compared it with the paper. An invoice also
says how it was paid (cash, check with its number, bank), whether its
total was typed from the paper, and who entered and verified it. A line
may hold a scanned code the store has no item for yet.

Every invoice there is counted from the day it was saved, so it is
verified as of then: no figure of a past month moves. "Other charges"
becomes a line without an item; the invoice's total stays the same. A
line says whose shelf its goods are on, the item's own too.

An item keeps the case as it was typed (how many it holds, its price,
its discount, and when), for when the invoice that said something else
is taken back. What an item says now counts as typed now. A cost says
whether it is only kept from when a carton and its single shared one
(since when, and whose lines said it), and a linked carton's which
single it goes by.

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
ITEM = "retail_price_book_item"
COST = "retail_item_cost"
USER = "tenancy_user"


def _columns(table: str) -> set[str]:
    insp = inspect(op.get_bind())
    if not insp.has_table(table):
        return set()
    return {c["name"] for c in insp.get_columns(table)}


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
        ITEM: [
            sa.Column("typed_case_size", sa.Integer(), nullable=True),
            sa.Column("typed_case_cost_cents", sa.BigInteger(), nullable=True),
            sa.Column("typed_case_discount_cents", sa.BigInteger(), nullable=True),
            sa.Column("typed_case_at", sa.DateTime(), nullable=True),
        ],
        COST: [
            sa.Column("kept_from", sa.Date(), nullable=True),
            sa.Column("kept_items", sa.JSON(), nullable=True),
            sa.Column("follows", sa.Integer(), nullable=True),
            sa.Column("typed_item", sa.Integer(), nullable=True),
            sa.Column("typed_cents", sa.BigInteger(), nullable=True),
            sa.Column("typed_units", sa.Integer(), nullable=True),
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
        f"UPDATE {LINE} SET shelf_item_id = item_id, shelf_units = 1 "
        "WHERE item_id IS NOT NULL AND shelf_item_id IS NULL"
    )
    if _columns(USER):
        op.execute(
            f"UPDATE {INVOICE} SET created_by_name = COALESCE((SELECT "
            "COALESCE(NULLIF(person.full_name, ''), person.username) "
            f"FROM {USER} AS person WHERE person.id = {INVOICE}.created_by), '')"
        )


def upgrade() -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    added = False
    for table, columns in _new_columns().items():
        have = _columns(table)
        new = [c for c in columns if c.name not in have]
        if not have or not new:
            continue
        added = added or (table == INVOICE and len(new) == len(columns))
        with op.batch_alter_table(table) as batch:
            for column in new:
                batch.add_column(column)
        if table == ITEM:
            op.get_bind().execute(sa.text(
                f"UPDATE {ITEM} SET typed_case_size = case_size, "
                "typed_case_cost_cents = case_cost_cents, "
                "typed_case_discount_cents = case_discount_cents, "
                "typed_case_at = :now"
            ), {"now": now})
    if added and _columns(LINE):
        _fill(now)


def downgrade() -> None:
    for table, columns in _new_columns().items():
        have = _columns(table)
        names = [c.name for c in columns if c.name in have]
        if not names:
            continue
        with op.batch_alter_table(table) as batch:
            for name in reversed(names):
                batch.drop_column(name)
