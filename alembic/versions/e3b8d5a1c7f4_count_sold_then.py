"""stock, costs and scans: three things that were forgotten too early

A count remembers what sold since it under a scan code an item no longer
has, or before it was linked as a carton (``sold_before``, in singles).
In singles alone it cannot follow a correction of how many the carton
holds: what the carton sold before it was linked was multiplied anew.
``sold_then`` says which item sold how many, and how many singles one
was. A count made before keeps its ``sold_before``.

A cost kept from when a carton and its single shared one says which
invoice it was (``kept_bill``: its id, not a link, so it is there once
that one is deleted). Of two invoices of one day the newer one counts,
and with the other's id gone nobody could say which that was.

A line of an invoice says whether it is by the case because its box was
scanned (``boxed``): saved and opened again, a loose piece scanned next
is a piece still, not one more case.

Additive and idempotent.

Revision ID: e3b8d5a1c7f4
Revises: a4f7c2e9d1b6
Create Date: 2026-12-27 16:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e3b8d5a1c7f4'
down_revision: Union[str, None] = 'a4f7c2e9d1b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = {
    "retail_item_count": ("sold_then", sa.JSON),
    "retail_item_cost": ("kept_bill", sa.Integer),
    "retail_purchase_invoice_line": ("boxed", sa.Boolean),
}


def _has(table: str, name: str) -> bool:
    return name in {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table, (name, kind) in COLUMNS.items():
        if not _has(table, name):
            op.add_column(table, sa.Column(name, kind(), nullable=True))


def downgrade() -> None:
    for table, (name, _) in COLUMNS.items():
        if _has(table, name):
            op.drop_column(table, name)
