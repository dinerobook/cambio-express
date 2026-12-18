"""starting P&L categories by business type (msb_category_template)

Setup → Categories (owner, 2026-12-18, Q21/Q22): the superadmin keeps a
starting list of P&L categories for each business type; a store picks
one or more types (a c-store can also do money services) and gets the
categories of all of them, added as its own. Nothing is added to any
store by this revision.

* ``business_type``: msb | cstore | gas_station | grocery.
* ``section``: income | expense.
* ``parent``: "" = top level; else a built-in P&L line's field
  ("rebates_commissions") or the name of another template of the same
  type (a sub-category).

Additive only: one new table, filled with the first lists below (the
superadmin edits them from System → Starting categories). No
application import.

Revision ID: d8b4f2a6c1e3
Revises: c6a2d8e4f1b9
Create Date: 2026-12-18 06:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd8b4f2a6c1e3'
down_revision: Union[str, None] = 'c6a2d8e4f1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "msb_category_template"

# (section, name, parent) — the first lists, as of 2026-12-18.
_COMMON = [
    ("expense", "Rent", ""),
    ("expense", "Utilities", ""),
    ("expense", "Electricity", "Utilities"),
    ("expense", "Water", "Utilities"),
    ("expense", "Internet and phone", "Utilities"),
    ("expense", "Insurance", ""),
    ("expense", "Licenses and permits", ""),
    ("expense", "Repairs and maintenance", ""),
    ("expense", "Security and alarm", ""),
]
_RETAIL = _COMMON + [
    ("expense", "Gas (utility)", "Utilities"),
    ("expense", "Store supplies", ""),
    ("expense", "Waste removal", ""),
    ("income", "Lottery commission", ""),
    ("income", "ATM commission", ""),
    ("income", "Vending commission", ""),
    ("income", "Tobacco rebates", "rebates_commissions"),
    ("income", "Beverage rebates", "rebates_commissions"),
]
_LISTS = {
    "msb": _COMMON + [("expense", "Office supplies", "")],
    "cstore": _RETAIL,
    "gas_station": _RETAIL + [
        ("expense", "Fuel purchases", ""),
        ("expense", "Car wash supplies", ""),
        ("income", "Car wash", ""),
    ],
    "grocery": _RETAIL,
}


def upgrade() -> None:
    if _TABLE in inspect(op.get_bind()).get_table_names():
        return
    table = op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_type", sa.String(20), nullable=False),
        sa.Column("section", sa.String(10), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("parent", sa.String(60), nullable=False, server_default=""),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index(f"ix_{_TABLE}_business_type", _TABLE, ["business_type"])
    op.bulk_insert(table, [
        {"business_type": kind, "section": section, "name": name,
         "parent": parent, "position": i}
        for kind, rows in _LISTS.items()
        for i, (section, name, parent) in enumerate(rows)
    ])


def downgrade() -> None:
    if _TABLE in inspect(op.get_bind()).get_table_names():
        op.drop_index(f"ix_{_TABLE}_business_type", table_name=_TABLE)
        op.drop_table(_TABLE)
