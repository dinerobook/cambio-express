"""purchases: case or each, cost by date, prices to check, stock, packs

A purchase invoice line says whether it was bought by the case or by the
piece, and whether the goods went back to the vendor. An item keeps
every cost with the day it began (``retail_item_cost``), so a past sale
is costed at what the item cost then; every item with a cost starts with
the one it has. It also remembers the cost its price was decided at, the
register's own last price, the item it is a carton of, and when it is
low. A line of a carton says whose shelf its goods went on. ``retail_item_count`` holds what a person counted on the shelf.

Additive and idempotent.

Revision ID: c5d8f1a3b7e2
Revises: b7e4a2d9c6f3
Create Date: 2026-12-25 21:00:00.000000

"""
from datetime import datetime, timedelta, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c5d8f1a3b7e2'
down_revision: Union[str, None] = 'b7e4a2d9c6f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ITEM = "retail_price_book_item"
INVOICE = "retail_purchase_invoice"
LINE = "retail_purchase_invoice_line"
COST = "retail_item_cost"
COUNT = "retail_item_count"


def _columns(table: str) -> set[str]:
    insp = inspect(op.get_bind())
    if not insp.has_table(table):
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def _new_columns() -> dict[str, list[sa.Column]]:
    return {
        ITEM: [
            sa.Column("price_cost_cents", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("register_price_cents", sa.BigInteger(), nullable=True),
            sa.Column("register_price_at", sa.DateTime(), nullable=True),
            sa.Column("stock_min", sa.Integer(), nullable=True),
            sa.Column(
                "pack_of_item_id", sa.Integer(),
                sa.ForeignKey(f"{ITEM}.id", name=f"fk_{ITEM}_pack_of_item_id"),
                nullable=True,
            ),
            sa.Column("pack_units", sa.Integer(), nullable=True),
        ],
        LINE: [
            sa.Column("buy_unit", sa.String(8), nullable=False, server_default="each"),
            sa.Column("units_per_case", sa.Integer(), nullable=True),
            sa.Column("is_return", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("came_after_count_at", sa.DateTime(), nullable=True),
            sa.Column(
                "shelf_item_id", sa.Integer(),
                sa.ForeignKey(f"{ITEM}.id", name=f"fk_{LINE}_shelf_item_id"),
                nullable=True,
            ),
            sa.Column("shelf_units", sa.Integer(), nullable=True),
        ],
    }


def _make_costs() -> None:
    if inspect(op.get_bind()).has_table(COST):
        return
    op.create_table(
        COST,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey(f"{ITEM}.id"), nullable=False),
        sa.Column("from_date", sa.Date(), nullable=False),
        sa.Column("cost_cents", sa.BigInteger(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey(f"{INVOICE}.id"), nullable=True),
        sa.Column("set_at", sa.DateTime(), nullable=False),
    )
    op.create_index(f"ix_{COST}_store_id", COST, ["store_id"])
    op.create_index(f"ix_{COST}_invoice_id", COST, ["invoice_id"])
    op.create_index(f"ix_{COST}_item_id_from_date", COST, ["item_id", "from_date"])
    op.execute(
        f"INSERT INTO {COST} (store_id, item_id, from_date, cost_cents, set_at) "
        "SELECT store_id, id, DATE(COALESCE(created_at, CURRENT_TIMESTAMP)), "
        f"cost_cents, COALESCE(created_at, CURRENT_TIMESTAMP) FROM {ITEM} "
        "WHERE cost_cents > 0"
    )
    # An item bought on an invoice: today's cost was set after those
    # invoices, so none of them saved again brings its own back. (A US
    # store's day: UTC is already tomorrow in the evening.)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    op.get_bind().execute(
        sa.text(
            f"INSERT INTO {COST} (store_id, item_id, from_date, cost_cents, set_at) "
            f"SELECT store_id, id, :day, cost_cents, :now FROM {ITEM} "
            f"WHERE cost_cents > 0 AND id IN (SELECT item_id FROM {LINE})"
        ).bindparams(
            sa.bindparam("day", (now - timedelta(hours=6)).date(), sa.Date()),
            sa.bindparam("now", now, sa.DateTime()),
        )
    )


def _make_counts() -> None:
    if inspect(op.get_bind()).has_table(COUNT):
        return
    op.create_table(
        COUNT,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey(f"{ITEM}.id"), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("counted_at", sa.DateTime(), nullable=False),
        sa.Column("counted_on", sa.Date(), nullable=False),
        sa.Column("sold_before", sa.Float(), nullable=False, server_default="0"),
        sa.Column("user_name", sa.String(120), nullable=False, server_default=""),
    )
    op.create_index(f"ix_{COUNT}_store_id", COUNT, ["store_id"])
    op.create_index(f"ix_{COUNT}_item_id", COUNT, ["item_id"])


def upgrade() -> None:
    for table, columns in _new_columns().items():
        have = _columns(table)
        new = [c for c in columns if c.name not in have]
        if not have or not new:
            continue
        with op.batch_alter_table(table) as batch:
            for column in new:
                batch.add_column(column)
        if table == ITEM:
            op.create_index(f"ix_{ITEM}_pack_of_item_id", ITEM, ["pack_of_item_id"])
            # Today's price was decided at today's cost.
            op.execute(f"UPDATE {ITEM} SET price_cost_cents = cost_cents")
    if _columns(ITEM):
        _make_costs()
        _make_counts()


def downgrade() -> None:
    insp = inspect(op.get_bind())
    for table in (COUNT, COST):
        if insp.has_table(table):
            op.drop_table(table)
    for table, columns in _new_columns().items():
        have = _columns(table)
        names = [c.name for c in columns if c.name in have]
        if not names:
            continue
        if table == ITEM:
            op.drop_index(f"ix_{ITEM}_pack_of_item_id", table_name=ITEM)
        with op.batch_alter_table(table) as batch:
            link = "pack_of_item_id" if table == ITEM else "shelf_item_id"
            batch.drop_constraint(f"fk_{table}_{link}", type_="foreignkey")
            for name in reversed(names):
                batch.drop_column(name)
