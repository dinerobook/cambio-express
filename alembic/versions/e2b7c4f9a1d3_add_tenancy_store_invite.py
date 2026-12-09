"""add tenancy_store_invite: a store invites someone by email + role

The owner (2026-12-04): "Bhai subka email honga AUR invite email se hi
honga"; "agar already existing user ha toh bell AUR link dono jaye".
A store invites an email with a role. A person who already has a login
accepts after signing in (bell + email link); any other email gets a
sign-up link that lands in the store with that role.

One new table, nothing else touched: additive, starts empty. The link's
token is stored only as its sha256. Idempotent both ways. Columns
spelled out (a migration never imports application code).

Revision ID: e2b7c4f9a1d3
Revises: c5d1a7e3b9f2
Create Date: 2026-12-08 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e2b7c4f9a1d3'
down_revision: Union[str, None] = 'c5d1a7e3b9f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_INVITE = "tenancy_store_invite"


def upgrade() -> None:
    if _INVITE in inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        _INVITE,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False,
                  server_default="employee"),
        sa.Column("store_role_id", sa.Integer(), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("invited_by", sa.Integer(), nullable=True),
        sa.Column("invited_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(), nullable=True),
        sa.Column("accepted_by", sa.Integer(), nullable=True),
        sa.Column("declined_at", sa.DateTime(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["store_id"], ["tenancy_store.id"]),
        sa.ForeignKeyConstraint(["store_role_id"], ["tenancy_store_role.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "token_hash", name="uq_tenancy_store_invite_token_hash",
        ),
    )
    for col in ("store_id", "email"):
        op.create_index(
            f"ix_{_INVITE}_{col}", _INVITE, [col], unique=False,
        )


def downgrade() -> None:
    if _INVITE not in inspect(op.get_bind()).get_table_names():
        return
    for col in ("store_id", "email"):
        op.drop_index(f"ix_{_INVITE}_{col}", table_name=_INVITE)
    op.drop_table(_INVITE)
