"""Check cashing: the computer's own key

The Check Desk Windows app keeps a key in the computer's security chip
that cannot be copied; the store's activated computer is known by its
public half. NULL = activated in a plain browser before the app, which
keeps working. ``move_allowed_at``: the platform let the store move to
another computer once more within 30 days (owner, 2026-12-23).

Additive only. No application import.

Revision ID: f1b7c5d2a9e4
Revises: b5d8e1a3f7c2
Create Date: 2026-12-23 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'f1b7c5d2a9e4'
down_revision: Union[str, None] = 'b5d8e1a3f7c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ADDED_COLUMNS = {"msb_check_device": ("public_key", "move_allowed_at")}


def _columns() -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns("msb_check_device")}


def upgrade() -> None:
    have = _columns()
    if "public_key" not in have:
        op.add_column(
            "msb_check_device", sa.Column("public_key", sa.String(255), nullable=True),
        )
    if "move_allowed_at" not in have:
        op.add_column(
            "msb_check_device", sa.Column("move_allowed_at", sa.DateTime(), nullable=True),
        )


def downgrade() -> None:
    have = _columns()
    with op.batch_alter_table("msb_check_device") as batch:
        for name in ADDED_COLUMNS["msb_check_device"]:
            if name in have:
                batch.drop_column(name)
