"""retail_fuel_invoice + retail_fuel_invoice_line: the jobber's invoices

The owner (2026-12-15): the store types each fuel delivery's invoice
(date, payee, invoice and bill-of-lading numbers; per tank grade the
net gallons and the line's amount, no fee breakdown). The invoices'
gallons are the Fuel book's Delivered for their date unless a person
typed another number.

New tables only, no rows to start; idempotent.

Revision ID: a9d3e7b2c5f8
Revises: f2c6a9d4e1b7
Create Date: 2026-12-15 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a9d3e7b2c5f8'
down_revision: Union[str, None] = 'f2c6a9d4e1b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INVOICE = "retail_fuel_invoice"
LINE = "retail_fuel_invoice_line"


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table(INVOICE):
        op.create_table(
            INVOICE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False),
            sa.Column("invoice_date", sa.Date(), nullable=False),
            sa.Column("payee", sa.String(80), nullable=False, server_default=""),
            sa.Column("invoice_no", sa.String(40), nullable=False, server_default=""),
            sa.Column("bol_no", sa.String(40), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"), nullable=True),
        )
        op.create_index(f"ix_{INVOICE}_store_id", INVOICE, ["store_id"])
    if not insp.has_table(LINE):
        op.create_table(
            LINE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False),
            sa.Column(
                "invoice_id", sa.Integer(),
                sa.ForeignKey(f"{INVOICE}.id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("grade_id", sa.Integer(), sa.ForeignKey("retail_fuel_grade.id"), nullable=False),
            sa.Column("net_gallons", sa.Float(), nullable=False),
            sa.Column("amount_cents", sa.BigInteger(), nullable=False, server_default="0"),
        )
        for col in ("store_id", "invoice_id", "grade_id"):
            op.create_index(f"ix_{LINE}_{col}", LINE, [col])


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if insp.has_table(LINE):
        for col in ("store_id", "invoice_id", "grade_id"):
            op.drop_index(f"ix_{LINE}_{col}", table_name=LINE)
        op.drop_table(LINE)
    if insp.has_table(INVOICE):
        op.drop_index(f"ix_{INVOICE}_store_id", table_name=INVOICE)
        op.drop_table(INVOICE)
