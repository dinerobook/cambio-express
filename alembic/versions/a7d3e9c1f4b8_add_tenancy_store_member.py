"""add tenancy_store_member: the further stores a person works in

The owner (2026-12-04): one person, one login, any number of stores,
with a role at each ("store A mein jo user kaam karta hai woh store B
mein bhi kar sakta hai"). A person's own store stays on
``tenancy_user.store_id``; each further store is one row here with the
role they have there.

One new table, nothing else touched: additive, starts empty, so every
login works exactly as before. Idempotent both ways. Columns spelled
out (a migration never imports application code).

Revision ID: a7d3e9c1f4b8
Revises: d4f1a7c9e2b6
Create Date: 2026-12-04 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a7d3e9c1f4b8'
down_revision: Union[str, None] = 'd4f1a7c9e2b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_MEMBER = "tenancy_store_member"


def upgrade() -> None:
    if _MEMBER in inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        _MEMBER,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False,
                  server_default="employee"),
        sa.Column("store_role_id", sa.Integer(), nullable=True),
        sa.Column("added_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["tenancy_user.id"]),
        sa.ForeignKeyConstraint(["store_id"], ["tenancy_store.id"]),
        sa.ForeignKeyConstraint(["store_role_id"], ["tenancy_store_role.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "store_id", name="uq_tenancy_store_member_user_store",
        ),
    )
    for col in ("user_id", "store_id"):
        op.create_index(
            f"ix_{_MEMBER}_{col}", _MEMBER, [col], unique=False,
        )


def downgrade() -> None:
    if _MEMBER not in inspect(op.get_bind()).get_table_names():
        return
    for col in ("user_id", "store_id"):
        op.drop_index(f"ix_{_MEMBER}_{col}", table_name=_MEMBER)
    op.drop_table(_MEMBER)
