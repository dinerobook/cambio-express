"""the item page: Gilbarco's item fields, categories, price groups, price history

One page to add or change an item (owner, 2026-12-25). An item takes its
tax, EBT, minimum age, discount and product code from its department
until it is given its own, as Passport's "exception item" does: those
columns are NULL while it follows. Items read from the register before
had only stand-in values there, so they follow from now on.

A shared product a superadmin deletes stays as a deleted row, so the next
store that scans it does not bring it back.

Scan codes have no length rule any more: the columns are wide enough for
every barcode there is.

Every item starts its price history with the price it has today.

Additive and idempotent.

Revision ID: b7e4a2d9c6f3
Revises: a6d1f8c3e5b9
Create Date: 2026-12-25 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b7e4a2d9c6f3'
down_revision: Union[str, None] = 'a6d1f8c3e5b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ITEM = "retail_price_book_item"
PRODUCT = "retail_product"
CATEGORY = "retail_item_category"
GROUP = "retail_price_group"
CHANGE = "retail_price_book_item_change"
CODE_LENGTH = 100
# Tables whose scan code column gets wider: table, column, length before.
CODE_COLUMNS = (
    (ITEM, "pos_code", 30),
    (PRODUCT, "gtin", 14),
    ("retail_pos_transaction_line", "pos_code", 30),
    ("retail_pos_item_day_sale", "pos_code", 30),
)
FOLLOWS = ("is_taxable", "is_ebt")


def _columns(table: str) -> set[str]:
    insp = inspect(op.get_bind())
    if not insp.has_table(table):
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def _new_item_columns() -> list[sa.Column]:
    def link(name: str, target: str) -> sa.Column:
        return sa.Column(
            name, sa.Integer(),
            sa.ForeignKey(f"{target}.id", name=f"fk_{ITEM}_{name}"),
            nullable=True,
        )

    return [
        sa.Column("receipt_name", sa.String(160), nullable=False, server_default=""),
        link("category_id", CATEGORY),
        link("price_group_id", GROUP),
        link("linked_item_id", ITEM),
        sa.Column("unit_of_measure", sa.String(20), nullable=False, server_default="each"),
        sa.Column("price_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("return_price_cents", sa.BigInteger(), nullable=True),
        sa.Column("price_at", sa.DateTime(), nullable=True),
        sa.Column("case_rebate_cents", sa.BigInteger(), nullable=True),
        sa.Column("margin_goal", sa.Float(), nullable=True),
        sa.Column("min_age", sa.Integer(), nullable=True),
        sa.Column("is_discountable", sa.Boolean(), nullable=True),
        sa.Column("nacs_code", sa.String(10), nullable=True),
        sa.Column("quantity_allowed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("quantity_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_for_sale", sa.Boolean(), nullable=False, server_default=sa.true()),
    ]


INDEXED = ("category_id", "price_group_id", "linked_item_id")


def _make_tables() -> None:
    insp = inspect(op.get_bind())
    for table in (CATEGORY, GROUP):
        if insp.has_table(table):
            continue
        op.create_table(
            table,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False),
            sa.Column("name", sa.String(60), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("store_id", "name", name=f"uq_{table}_store_name"),
        )
        op.create_index(f"ix_{table}_store_id", table, ["store_id"])


def _make_history() -> None:
    if inspect(op.get_bind()).has_table(CHANGE):
        return
    op.create_table(
        CHANGE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey(f"{ITEM}.id"), nullable=False),
        sa.Column("changed_at", sa.DateTime(), nullable=False),
        sa.Column("price_cents", sa.BigInteger(), nullable=False),
        sa.Column("cost_cents", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("user_name", sa.String(120), nullable=False, server_default=""),
    )
    op.create_index(f"ix_{CHANGE}_store_id", CHANGE, ["store_id"])
    op.create_index(f"ix_{CHANGE}_item_id", CHANGE, ["item_id"])
    op.execute(
        f"INSERT INTO {CHANGE} "
        "(store_id, item_id, changed_at, price_cents, cost_cents, source) "
        "SELECT store_id, id, COALESCE(updated_at, created_at, CURRENT_TIMESTAMP), "
        f"price_cents, cost_cents, 'start' FROM {ITEM}"
    )


def upgrade() -> None:
    have = _columns(ITEM)
    if not have:
        return
    _make_tables()
    new = [c for c in _new_item_columns() if c.name not in have]
    if new:
        with op.batch_alter_table(ITEM) as batch:
            for column in new:
                batch.add_column(column)
            for name in FOLLOWS:
                batch.alter_column(name, existing_type=sa.Boolean(), nullable=True)
        for name in INDEXED:
            op.create_index(f"ix_{ITEM}_{name}", ITEM, [name])
        op.execute(
            f"UPDATE {ITEM} SET is_taxable = NULL, is_ebt = NULL "
            "WHERE source = 'gilbarco'"
        )
        op.execute(f"UPDATE {ITEM} SET price_at = COALESCE(updated_at, created_at)")
    if "is_active" not in _columns(PRODUCT):
        op.add_column(PRODUCT, sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.true(),
        ))
    # SQLite keeps no length on a text column.
    if op.get_bind().dialect.name != "sqlite":
        for table, name, before in CODE_COLUMNS:
            if name in _columns(table):
                op.alter_column(
                    table, name, existing_type=sa.String(before),
                    type_=sa.String(CODE_LENGTH), existing_nullable=False,
                )
    _make_history()


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if insp.has_table(CHANGE):
        op.drop_table(CHANGE)
    # The codes stay wide: a longer one may be saved already.
    if "is_active" in _columns(PRODUCT):
        with op.batch_alter_table(PRODUCT) as batch:
            batch.drop_column("is_active")
    have = _columns(ITEM)
    names = [c.name for c in _new_item_columns() if c.name in have]
    if names:
        op.execute(f"UPDATE {ITEM} SET is_taxable = TRUE WHERE is_taxable IS NULL")
        op.execute(f"UPDATE {ITEM} SET is_ebt = FALSE WHERE is_ebt IS NULL")
        for name in INDEXED:
            op.drop_index(f"ix_{ITEM}_{name}", table_name=ITEM)
        with op.batch_alter_table(ITEM) as batch:
            for name in INDEXED:
                batch.drop_constraint(f"fk_{ITEM}_{name}", type_="foreignkey")
            for name in reversed(names):
                batch.drop_column(name)
            for name in FOLLOWS:
                batch.alter_column(name, existing_type=sa.Boolean(), nullable=False)
    for table in (GROUP, CATEGORY):
        if inspect(op.get_bind()).has_table(table):
            op.drop_table(table)
