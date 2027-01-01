"""Retail: which vendor invoice a bank row paid

Money → Reconcile joins a check the bank took to the purchase invoice it
paid, in place of "Ignore" (owner, 2026-12-31). One new table of Retail's
own; no column is added to the bank's rows or to the invoices. Additive:
no store has a row in it until a bank row is joined. Idempotent.

Revision ID: f4a8c2e6b1d7
Revises: b8f2d6a4c1e9
Create Date: 2027-01-01 08:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'f4a8c2e6b1d7'
down_revision: Union[str, None] = 'b8f2d6a4c1e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "retail_invoice_bank_link"


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE):
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False),
        sa.Column(
            "bank_transaction_id", sa.Integer(),
            sa.ForeignKey("bank_transaction.id"), nullable=False,
        ),
        sa.Column(
            "invoice_id", sa.Integer(),
            sa.ForeignKey("retail_purchase_invoice.id"), nullable=False,
        ),
        sa.Column("state", sa.String(8), nullable=False),
        sa.Column("gave_paid", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("gave_how", sa.String(8), nullable=False, server_default=""),
        sa.Column("gave_on", sa.Date(), nullable=True),
        sa.Column("gave_number", sa.String(40), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint(
            "bank_transaction_id", "invoice_id",
            name="uq_retail_invoice_bank_link_pair",
        ),
    )
    op.create_index(f"ix_{_TABLE}_store_id", _TABLE, ["store_id"])
    op.create_index(f"ix_{_TABLE}_invoice_id", _TABLE, ["invoice_id"])
    # One invoice, one bank row that holds it.
    op.create_index(
        f"uq_{_TABLE}_invoice", _TABLE, ["invoice_id"], unique=True,
        sqlite_where=sa.text("state IN ('auto', 'yes')"),
        postgresql_where=sa.text("state IN ('auto', 'yes')"),
    )


def downgrade() -> None:
    if not inspect(op.get_bind()).has_table(_TABLE):
        return
    op.drop_index(f"uq_{_TABLE}_invoice", table_name=_TABLE)
    op.drop_index(f"ix_{_TABLE}_invoice_id", table_name=_TABLE)
    op.drop_index(f"ix_{_TABLE}_store_id", table_name=_TABLE)
    op.drop_table(_TABLE)
