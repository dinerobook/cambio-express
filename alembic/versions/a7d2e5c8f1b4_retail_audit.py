"""what the retail audit needs kept (2026-12-23)

* ``retail_store_daily_entry.worked_kept``: a locked Daily book day keeps
  the figures its formula lines had when it was locked;
* ``retail_lottery_day_sheet.register_codes``: a past lottery day keeps
  the departments it was compared with;
* ``retail_department_past_line``: where a department's sales went before it
  moved, changed its register number or was deleted, for the commission
  of those days;

Additive and idempotent; no figure changes.

Revision ID: a7d2e5c8f1b4
Revises: e4b9c7a1d3f6
Create Date: 2026-12-23 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a7d2e5c8f1b4'
down_revision: Union[str, None] = 'e4b9c7a1d3f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PAST = "retail_department_past_line"
# table -> the nullable columns it gets
_COLUMNS = {
    "retail_store_daily_entry": (("worked_kept", sa.Boolean()),),
    "retail_lottery_day_sheet": (("register_codes", sa.Text()),),
}


def upgrade() -> None:
    bind = op.get_bind()
    for table, columns in _COLUMNS.items():
        have = {c["name"] for c in inspect(bind).get_columns(table)}
        for name, kind in columns:
            if name not in have:
                op.add_column(table, sa.Column(name, kind, nullable=True))
    if not inspect(bind).has_table(_PAST):
        op.create_table(
            _PAST,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
                nullable=False,
            ),
            sa.Column("department_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("line", sa.String(length=40), nullable=False),
            sa.Column("since", sa.Date(), nullable=True),
            sa.Column("until", sa.Date(), nullable=False),
            sa.Column("pos_codes", sa.Text(), nullable=False),
            sa.Column("department_type", sa.String(length=30), nullable=False),
            sa.Column("commission_rate", sa.Float(), nullable=True),
            sa.Column("effect", sa.Integer(), nullable=False),
            sa.Column("discount_line", sa.String(length=40), nullable=True),
            sa.Column("refund_line", sa.String(length=40), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
        op.create_index(f"ix_{_PAST}_store_id", _PAST, ["store_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if inspect(bind).has_table(_PAST):
        op.drop_table(_PAST)
    for table, columns in _COLUMNS.items():
        have = {c["name"] for c in inspect(bind).get_columns(table)}
        with op.batch_alter_table(table) as batch:
            for name, _kind in columns:
                if name in have:
                    batch.drop_column(name)
