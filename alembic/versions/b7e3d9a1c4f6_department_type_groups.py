"""retail_department_type_group: the superadmin's department type groups

The owner (2026-12-14): "superadmin khud group bana aur badal sake". The
five groups a department type sits under (Merchandise, Fuel, Lottery,
Services, Misc) were a list in code; they become a table the superadmin
edits, like the types themselves (``d5f1b8c3a7e9``).

The table starts with those five, under the keys every type already
names in ``retail_department_type.group_key``, so no type changes. New
table only; idempotent. A migration never imports application code: the
rows are spelled out here.

Revision ID: b7e3d9a1c4f6
Revises: c4f1a8e2b6d9
Create Date: 2026-12-14 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b7e3d9a1c4f6'
down_revision: Union[str, None] = 'c4f1a8e2b6d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_GROUPS = "retail_department_type_group"

# key, name, sort order
_SEED = (
    ("merchandise", "Merchandise", 10),
    ("fuel", "Fuel", 20),
    ("lottery", "Lottery", 30),
    ("services", "Services", 40),
    ("misc", "Misc", 50),
)


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    if _GROUPS not in insp.get_table_names():
        op.create_table(
            _GROUPS,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("key", sa.String(length=20), nullable=False, unique=True),
            sa.Column("name", sa.String(length=60), nullable=False),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
    table = sa.table(
        _GROUPS,
        sa.column("key", sa.String), sa.column("name", sa.String),
        sa.column("sort_order", sa.Integer),
    )
    have = {
        str(r[0]) for r in bind.execute(sa.text(f"SELECT key FROM {_GROUPS}"))
    }
    rows = [
        dict(key=k, name=n, sort_order=o) for k, n, o in _SEED if k not in have
    ]
    if rows:
        op.bulk_insert(table, rows)


def downgrade() -> None:
    if _GROUPS in inspect(op.get_bind()).get_table_names():
        op.drop_table(_GROUPS)
