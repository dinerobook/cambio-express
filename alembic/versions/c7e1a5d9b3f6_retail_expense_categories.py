"""Retail's own expense categories, and how an expense was paid

The expenses a person types move from the Retail P&L to the Daily book
(owner, 2026-12-30), and their names leave the money services' list:
two modules, two lists.

Additive: the table ``retail_expense_category`` and the nullable column
``retail_pl_entry.paid_by`` (nobody was asked before today). The names
are copied by the next revision.

Idempotent. A migration never imports application code.

Revision ID: c7e1a5d9b3f6
Revises: b8d2f6a4c1e9
Create Date: 2026-12-30 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c7e1a5d9b3f6'
down_revision: Union[str, None] = 'b8d2f6a4c1e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "retail_expense_category"
_ENTRY = "retail_pl_entry"


def _has_paid_by() -> bool:
    insp = inspect(op.get_bind())
    return insp.has_table(_ENTRY) and "paid_by" in {
        c["name"] for c in insp.get_columns(_ENTRY)
    }


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table(_TABLE):
        op.create_table(
            _TABLE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
                nullable=False,
            ),
            sa.Column("name", sa.String(60), nullable=False),
            sa.Column("section", sa.String(10), nullable=False),
            sa.Column("deleted_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column(
                "created_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"),
                nullable=True,
            ),
        )
        op.create_index(f"ix_{_TABLE}_store_id", _TABLE, ["store_id"])
    if insp.has_table(_ENTRY) and not _has_paid_by():
        op.add_column(
            _ENTRY, sa.Column("paid_by", sa.String(10), nullable=True),
        )


def downgrade() -> None:
    if _has_paid_by():
        with op.batch_alter_table(_ENTRY) as batch:
            batch.drop_column("paid_by")
    if inspect(op.get_bind()).has_table(_TABLE):
        op.drop_index(f"ix_{_TABLE}_store_id", table_name=_TABLE)
        op.drop_table(_TABLE)
