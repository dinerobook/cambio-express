"""whose number is in Cash purchases, and what a changed line came to

Two things the Retail P&L cannot work out afterwards:

* ``retail_pl_figure.auto_then_cents``: what a line vendor invoices are on
  came to by itself when a person gave it a figure of their own. An
  invoice that goes to another line later is not counted in both. No
  figure there is has one: nothing comes off it by itself.
* The Daily book's Cash purchases follow the vendors' cash invoices from
  now on, but for a number a person typed. The sheet notes such a number
  in ``typed_zeros``; the days there are get the note here. On those a
  number is the register's when it is the figure the register sent, or
  the invoices' when it is what they come to; every other one was typed.
  No figure changes.

Additive: one nullable column. The server that is live now reads neither.

Idempotent: the notes are written with the column, once. A migration
never imports application code.

Revision ID: d5a9c3e7b1f4
Revises: b8e4d2f7a9c3
Create Date: 2026-12-29 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd5a9c3e7b1f4'
down_revision: Union[str, None] = 'b8e4d2f7a9c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "retail_pl_figure"
_COLUMN = "auto_then_cents"
_BOX = "paid_out_purchases"

entry = sa.table(
    "retail_store_daily_entry",
    sa.column("id", sa.Integer), sa.column("store_id", sa.Integer),
    sa.column("entry_date", sa.Date),
    sa.column("paid_out_purchases_cents", sa.BigInteger),
    sa.column("typed_zeros", sa.Text),
)
original = sa.table(
    "retail_store_daily_entry_original",
    sa.column("entry_id", sa.Integer), sa.column("field_key", sa.String),
    sa.column("amount_cents", sa.BigInteger),
)
invoice = sa.table(
    "retail_purchase_invoice",
    sa.column("store_id", sa.Integer), sa.column("invoice_date", sa.Date),
    sa.column("paid_on", sa.Date), sa.column("paid_from_register", sa.Boolean),
    sa.column("subtotal_cents", sa.BigInteger),
    sa.column("tax_cents", sa.BigInteger),
    sa.column("other_cents", sa.BigInteger),
)


def _has_column() -> bool:
    insp = inspect(op.get_bind())
    return insp.has_table(_TABLE) and _COLUMN in {
        c["name"] for c in insp.get_columns(_TABLE)
    }


def _note_what_was_typed() -> None:
    box = entry.c.paid_out_purchases_cents
    noted = sa.func.coalesce(entry.c.typed_zeros, "")
    from_register = sa.exists().where(
        original.c.entry_id == entry.c.id, original.c.field_key == _BOX,
        original.c.amount_cents == box,
    )
    invoices = (
        sa.select(sa.func.coalesce(sa.func.sum(
            invoice.c.subtotal_cents + invoice.c.tax_cents
            + invoice.c.other_cents), 0))
        .where(
            invoice.c.store_id == entry.c.store_id,
            invoice.c.paid_from_register.is_(True),
            sa.func.coalesce(invoice.c.paid_on, invoice.c.invoice_date)
            == entry.c.entry_date,
        ).scalar_subquery()
    )
    op.execute(
        sa.update(entry).where(
            box != 0, ~from_register, box != invoices,
            ~(sa.literal(",") + noted + ",").contains(f",{_BOX},"),
        ).values(typed_zeros=sa.case(
            (noted == "", _BOX), else_=noted + f",{_BOX}",
        ))
    )


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table(_TABLE) or _has_column():
        return
    op.add_column(_TABLE, sa.Column(_COLUMN, sa.BigInteger(), nullable=True))
    if insp.has_table(entry.name) and insp.has_table(invoice.name):
        _note_what_was_typed()


def downgrade() -> None:
    if _has_column():
        with op.batch_alter_table(_TABLE) as batch:
            batch.drop_column(_COLUMN)
