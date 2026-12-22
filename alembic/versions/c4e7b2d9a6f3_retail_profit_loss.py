"""Retail P&L (entries, changed figures, bank choices, invoice tick)

The Retail P&L (owner, 2026-12-22) works every figure out from the
books. What it needs a person to say:

* ``retail_pl_entry``: money typed on the statement (rent, payroll, a
  fuel bill), for a store with no bank, or beside one.
* ``retail_purchase_invoice.paid_from_register``: the invoice was paid
  from the register's cash, so the register's payouts already hold it
  and it is not counted again. False on every invoice there is.
* ``retail_pl_bank_line``: a store's choice that a bank category counts
  or not, when it would repeat money counted elsewhere.
* ``retail_pl_figure``: a line's figure for a month as a person changed
  it; it counts instead of the one that filled itself.

Additive only. No application import.

Revision ID: c4e7b2d9a6f3
Revises: a9d3f6b1e8c4
Create Date: 2026-12-22 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c4e7b2d9a6f3'
down_revision: Union[str, None] = 'a9d3f6b1e8c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "retail_pl_bank_line"
_ENTRY = "retail_pl_entry"
_FIGURE = "retail_pl_figure"
_INVOICE = "retail_purchase_invoice"
_COLUMN = "paid_from_register"


def _columns(table: str) -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    tables = inspect(op.get_bind()).get_table_names()
    if _INVOICE in tables and _COLUMN not in _columns(_INVOICE):
        op.add_column(_INVOICE, sa.Column(
            _COLUMN, sa.Boolean(), nullable=False, server_default=sa.false(),
        ))
    if _ENTRY not in tables:
        op.create_table(
            _ENTRY,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
                nullable=False,
            ),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("slug", sa.String(60), nullable=False),
            sa.Column("amount_cents", sa.BigInteger(), nullable=False),
            sa.Column(
                "note", sa.String(200), nullable=False, server_default="",
            ),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column(
                "created_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"),
                nullable=True,
            ),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index(f"ix_{_ENTRY}_store_id", _ENTRY, ["store_id"])
        op.create_index(f"ix_{_ENTRY}_day", _ENTRY, ["day"])
    if _TABLE not in tables:
        op.create_table(
            _TABLE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
                nullable=False,
            ),
            sa.Column("slug", sa.String(60), nullable=False),
            sa.Column("counted", sa.Boolean(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.Column(
                "updated_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"),
                nullable=True,
            ),
            sa.UniqueConstraint("store_id", "slug", name="uq_retail_pl_bank_line"),
        )
        op.create_index(f"ix_{_TABLE}_store_id", _TABLE, ["store_id"])
    if _FIGURE not in tables:
        op.create_table(
            _FIGURE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
                nullable=False,
            ),
            sa.Column("month", sa.Date(), nullable=False),
            sa.Column("key", sa.String(60), nullable=False),
            sa.Column("amount_cents", sa.BigInteger(), nullable=False),
            sa.Column(
                "moved_cents", sa.BigInteger(), nullable=False,
                server_default="0",
            ),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.Column(
                "updated_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"),
                nullable=True,
            ),
            sa.UniqueConstraint(
                "store_id", "month", "key", name="uq_retail_pl_figure",
            ),
        )
        op.create_index(f"ix_{_FIGURE}_store_id", _FIGURE, ["store_id"])


def downgrade() -> None:
    tables = inspect(op.get_bind()).get_table_names()
    if _FIGURE in tables:
        op.drop_index(f"ix_{_FIGURE}_store_id", table_name=_FIGURE)
        op.drop_table(_FIGURE)
    if _ENTRY in tables:
        op.drop_index(f"ix_{_ENTRY}_day", table_name=_ENTRY)
        op.drop_index(f"ix_{_ENTRY}_store_id", table_name=_ENTRY)
        op.drop_table(_ENTRY)
    if _TABLE in tables:
        op.drop_index(f"ix_{_TABLE}_store_id", table_name=_TABLE)
        op.drop_table(_TABLE)
    if _INVOICE in tables and _COLUMN in _columns(_INVOICE):
        op.drop_column(_INVOICE, _COLUMN)
