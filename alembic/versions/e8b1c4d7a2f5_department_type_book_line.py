"""retail_department_type.book_line: where the Daily book puts a type

The owner (2026-12-15): the superadmin changes everything about a
department type. Until now two places were fixed in code: merchandise
went to the tax report's Taxable / Non tax split and fuel to the
built-in fuel line. Now that is the type's own setting: NULL is the
store's own line for the type (as before for every other type),
"merchandise" the tax report's split, else a built-in line's key.

Additive: a nullable column, then the two starting types get the place
the code gave them, so no figure moves. Idempotent.

Revision ID: e8b1c4d7a2f5
Revises: d3a7f1c9b2e4
Create Date: 2026-12-15 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e8b1c4d7a2f5'
down_revision: Union[str, None] = 'd3a7f1c9b2e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "retail_department_type"
STARTING = {"merchandise": "merchandise", "fuel": "fuel_amount"}


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    if not insp.has_table(TABLE):
        return
    if "book_line" not in {c["name"] for c in insp.get_columns(TABLE)}:
        op.add_column(TABLE, sa.Column("book_line", sa.String(30), nullable=True))
    for key, line in STARTING.items():
        bind.execute(
            sa.text(
                f"UPDATE {TABLE} SET book_line = :line "
                "WHERE key = :key AND book_line IS NULL"
            ),
            {"key": key, "line": line},
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    if not insp.has_table(TABLE):
        return
    if "book_line" in {c["name"] for c in insp.get_columns(TABLE)}:
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_column("book_line")
