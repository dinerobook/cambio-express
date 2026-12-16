"""Fuel payments: card fees, payments and what each settled

The owner (2026-12-15): what the store owes the jobber is its unpaid
fuel invoices less the card money the jobber holds (every card the
store takes, inside and at the pump). A card row may carry a fee (an
empty box is 0) and a fee may stand on its own. A payment settles
invoices (+), card rows (−) and fees.

New tables only, no rows to start; idempotent.

Revision ID: b4e8c1f6d2a7
Revises: a9d3e7b2c5f8
Create Date: 2026-12-16 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b4e8c1f6d2a7'
down_revision: Union[str, None] = 'a9d3e7b2c5f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FEE = "retail_fuel_card_fee"
PAYMENT = "retail_fuel_payment"
ITEM = "retail_fuel_payment_item"


def _store() -> sa.Column:
    return sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False)


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table(FEE):
        op.create_table(
            FEE,
            sa.Column("id", sa.Integer(), primary_key=True),
            _store(),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("code", sa.String(10), nullable=True),
            sa.Column("fee_cents", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("note", sa.String(80), nullable=False, server_default=""),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index(f"ix_{FEE}_store_id", FEE, ["store_id"])
    if not insp.has_table(PAYMENT):
        op.create_table(
            PAYMENT,
            sa.Column("id", sa.Integer(), primary_key=True),
            _store(),
            sa.Column("pay_date", sa.Date(), nullable=False),
            sa.Column("payee", sa.String(80), nullable=False, server_default=""),
            sa.Column("ref_no", sa.String(40), nullable=False, server_default=""),
            sa.Column("bank", sa.String(80), nullable=False, server_default=""),
            sa.Column("amount_cents", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"), nullable=True),
        )
        op.create_index(f"ix_{PAYMENT}_store_id", PAYMENT, ["store_id"])
    if not insp.has_table(ITEM):
        op.create_table(
            ITEM,
            sa.Column("id", sa.Integer(), primary_key=True),
            _store(),
            sa.Column(
                "payment_id", sa.Integer(),
                sa.ForeignKey(f"{PAYMENT}.id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("kind", sa.String(10), nullable=False),
            sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("retail_fuel_invoice.id"), nullable=True),
            sa.Column("day", sa.Date(), nullable=True),
            sa.Column("code", sa.String(10), nullable=True),
            sa.Column("fee_id", sa.Integer(), sa.ForeignKey(f"{FEE}.id"), nullable=True),
            sa.Column("amount_cents", sa.BigInteger(), nullable=False, server_default="0"),
        )
        for col in ("store_id", "payment_id", "invoice_id"):
            op.create_index(f"ix_{ITEM}_{col}", ITEM, [col])


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if insp.has_table(ITEM):
        for col in ("store_id", "payment_id", "invoice_id"):
            op.drop_index(f"ix_{ITEM}_{col}", table_name=ITEM)
        op.drop_table(ITEM)
    if insp.has_table(PAYMENT):
        op.drop_index(f"ix_{PAYMENT}_store_id", table_name=PAYMENT)
        op.drop_table(PAYMENT)
    if insp.has_table(FEE):
        op.drop_index(f"ix_{FEE}_store_id", table_name=FEE)
        op.drop_table(FEE)
