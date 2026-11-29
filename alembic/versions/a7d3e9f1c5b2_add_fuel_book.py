"""add the fuel book: grades, blend parts, days and day lines

The Fuel page (flag `fuel_book`, off by default) keeps a gas
station's fuel by grade and day: what the pumps sold (the register's
fuel report), what the company delivered and the closing stick
reading (typed), and from those the book inventory and the day's
over / short in gallons (owner, 2026-11-28).

Four new tables, nothing else touched: additive. Idempotent both
ways. Columns spelled out (a migration never imports application
code).

Revision ID: a7d3e9f1c5b2
Revises: e1b4c7a9d3f2
Create Date: 2026-11-29 06:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a7d3e9f1c5b2'
down_revision: Union[str, None] = 'e1b4c7a9d3f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_GRADE = "retail_fuel_grade"
_BLEND = "retail_fuel_blend_part"
_DAY = "retail_fuel_day"
_LINE = "retail_fuel_day_line"


def _index(table: str, column: str) -> None:
    op.create_index(f"ix_{table}_{column}", table, [column], unique=False)


def upgrade() -> None:
    tables = set(inspect(op.get_bind()).get_table_names())
    if _GRADE not in tables:
        op.create_table(
            _GRADE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("code", sa.String(length=10), nullable=False),
            sa.Column("name", sa.String(length=40), nullable=False),
            sa.Column("kind", sa.String(length=10), nullable=False,
                      server_default="tank"),
            sa.Column("sort_order", sa.Integer(), nullable=False,
                      server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.Column("updated_by", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["store_id"], ["tenancy_store.id"]),
            sa.ForeignKeyConstraint(["updated_by"], ["tenancy_user.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "store_id", "code", name="uq_retail_fuel_grade_code",
            ),
        )
        _index(_GRADE, "store_id")
    if _BLEND not in tables:
        op.create_table(
            _BLEND,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("grade_id", sa.Integer(), nullable=False),
            sa.Column("source_grade_id", sa.Integer(), nullable=False),
            sa.Column("percent", sa.Float(), nullable=False),
            sa.ForeignKeyConstraint(["store_id"], ["tenancy_store.id"]),
            sa.ForeignKeyConstraint(
                ["grade_id"], [f"{_GRADE}.id"], ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(["source_grade_id"], [f"{_GRADE}.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "grade_id", "source_grade_id",
                name="uq_retail_fuel_blend_part",
            ),
        )
        for column in ("store_id", "grade_id", "source_grade_id"):
            _index(_BLEND, column)
    if _DAY not in tables:
        op.create_table(
            _DAY,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("notes", sa.String(length=1000), nullable=False,
                      server_default=""),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.Column("updated_by", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["store_id"], ["tenancy_store.id"]),
            sa.ForeignKeyConstraint(["updated_by"], ["tenancy_user.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("store_id", "day", name="uq_retail_fuel_day"),
        )
        _index(_DAY, "store_id")
    if _LINE not in tables:
        op.create_table(
            _LINE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("fuel_day_id", sa.Integer(), nullable=False),
            sa.Column("grade_id", sa.Integer(), nullable=False),
            sa.Column("gallons_sold", sa.Float(), nullable=True),
            sa.Column("amount_sold_cents", sa.BigInteger(), nullable=True),
            sa.Column("delivered_gallons", sa.Float(), nullable=True),
            sa.Column("closing_inches", sa.Float(), nullable=True),
            sa.Column("closing_gallons", sa.Float(), nullable=True),
            sa.ForeignKeyConstraint(["store_id"], ["tenancy_store.id"]),
            sa.ForeignKeyConstraint(
                ["fuel_day_id"], [f"{_DAY}.id"], ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(["grade_id"], [f"{_GRADE}.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "fuel_day_id", "grade_id", name="uq_retail_fuel_day_line",
            ),
        )
        for column in ("store_id", "fuel_day_id", "grade_id"):
            _index(_LINE, column)


def downgrade() -> None:
    tables = set(inspect(op.get_bind()).get_table_names())
    for table, columns in (
        (_LINE, ("grade_id", "fuel_day_id", "store_id")),
        (_DAY, ("store_id",)),
        (_BLEND, ("source_grade_id", "grade_id", "store_id")),
        (_GRADE, ("store_id",)),
    ):
        if table not in tables:
            continue
        for column in columns:
            op.drop_index(f"ix_{table}_{column}", table_name=table)
        op.drop_table(table)
