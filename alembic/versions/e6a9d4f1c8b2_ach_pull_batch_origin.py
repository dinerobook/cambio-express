"""ACH pulls: whose batch it is

A company with an ACH calendar takes a typed batch again (owner,
2026-12-22). When the bank row of a pull arrives it is put on the batch
the person typed, and an automatic batch a person changed is theirs:
DineroBook never rewrites or deletes either. NULL = DineroBook made the
batch, which is what every pull there is says.

Additive only. No application import.

Revision ID: e6a9d4f1c8b2
Revises: d5f8c3e0b7a4
Create Date: 2026-12-22 23:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e6a9d4f1c8b2'
down_revision: Union[str, None] = 'd5f8c3e0b7a4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has() -> bool:
    return "batch_origin" in {
        c["name"] for c in inspect(op.get_bind()).get_columns("msb_ach_pull")
    }


def upgrade() -> None:
    if not _has():
        op.add_column(
            "msb_ach_pull", sa.Column("batch_origin", sa.String(20), nullable=True),
        )


def downgrade() -> None:
    if _has():
        with op.batch_alter_table("msb_ach_pull") as batch:
            batch.drop_column("batch_origin")
