"""add platform staff roles: staff roles, their grants, and who made what

Platform staff (owner, 2026-11-30): the superadmin makes staff roles,
picks what each may do, and gives them to staff logins
(``tenancy_user.role = "staff"``, no store).

- ``platform_staff_role`` and ``platform_staff_role_grant`` are new.
- ``tenancy_user`` gets ``staff_role_id``, ``created_by_id`` (who made
  the login: staff reach only downward) and ``deleted_at`` (a staff
  login is never removed, so the audit log keeps its name).
- ``billing_feature_flag.created_by`` and
  ``tenancy_store_owner_link.created_by``: who made them, so a staff
  user's Delete reaches only their own.

Every column is nullable and nothing is backfilled: NULL "made by"
counts as the superadmin's. Additive, idempotent both ways, no
application imports.

Revision ID: c8e2f4a6b1d3
Revises: a7d3e9f1c5b2
Create Date: 2026-12-01 02:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c8e2f4a6b1d3'
down_revision: Union[str, None] = 'a7d3e9f1c5b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_ROLE = "platform_staff_role"
_GRANT = "platform_staff_role_grant"
_USER = "tenancy_user"
_FLAG = "billing_feature_flag"
_LINK = "tenancy_store_owner_link"

# (table, column, type, indexed)
_COLUMNS: tuple[tuple[str, str, sa.types.TypeEngine, bool], ...] = (
    (_USER, "staff_role_id", sa.Integer(), True),
    (_USER, "created_by_id", sa.Integer(), True),
    (_USER, "deleted_at", sa.DateTime(), False),
    (_FLAG, "created_by", sa.Integer(), False),
    (_LINK, "created_by", sa.Integer(), False),
)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    tables = set(inspect(op.get_bind()).get_table_names())
    if _ROLE not in tables:
        op.create_table(
            _ROLE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=60), nullable=False),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("name", name="uq_platform_staff_role_name"),
        )
    if _GRANT not in tables:
        op.create_table(
            _GRANT,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("role_id", sa.Integer(), nullable=False),
            sa.Column("area", sa.String(length=40), nullable=False),
            sa.Column("action", sa.String(length=10), nullable=False),
            sa.ForeignKeyConstraint(
                ["role_id"], [f"{_ROLE}.id"], ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "role_id", "area", "action",
                name="uq_platform_staff_role_grant",
            ),
        )
        op.create_index(
            f"ix_{_GRANT}_role_id", _GRANT, ["role_id"], unique=False,
        )
    for table, column, type_, indexed in _COLUMNS:
        if column not in _columns(table):
            op.add_column(table, sa.Column(column, type_, nullable=True))
            if indexed:
                op.create_index(
                    f"ix_{table}_{column}", table, [column], unique=False,
                )


def downgrade() -> None:
    for table, column, _type, indexed in reversed(_COLUMNS):
        if column in _columns(table):
            if indexed:
                op.drop_index(f"ix_{table}_{column}", table_name=table)
            with op.batch_alter_table(table) as batch:
                batch.drop_column(column)
    tables = set(inspect(op.get_bind()).get_table_names())
    if _GRANT in tables:
        op.drop_index(f"ix_{_GRANT}_role_id", table_name=_GRANT)
        op.drop_table(_GRANT)
    if _ROLE in tables:
        op.drop_table(_ROLE)
