"""retail_lottery_day_sheet: the lottery terminal's receipt per day

The owner (2026-12-15): every day the store types the lottery
terminal's report (Modisoft's "Lotto Ticket Sales" screen: online
sales, net cashes, instant cashes, settlements, adjustments,
commissions) and the screen shows the lottery over / short against the
register's lottery departments, which joins the Daily book's.

New table only, no rows to start; idempotent.

Revision ID: f2c6a9d4e1b7
Revises: e8b1c4d7a2f5
Create Date: 2026-12-15 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'f2c6a9d4e1b7'
down_revision: Union[str, None] = 'e8b1c4d7a2f5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "retail_lottery_day_sheet"


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(TABLE):
        return

    def cents(name: str) -> sa.Column:
        return sa.Column(name, sa.BigInteger(), nullable=False, server_default="0")

    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        cents("online_sales_cents"),
        cents("net_cashes_cents"),
        cents("inst_cashes_cents"),
        cents("settlements_cents"),
        sa.Column("settlements_register_cents", sa.BigInteger(), nullable=True),
        cents("adjustments_cents"),
        cents("commissions_cents"),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("tenancy_user.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("store_id", "day", name="uq_retail_lottery_day_sheet_day"),
    )
    op.create_index(f"ix_{TABLE}_store_id", TABLE, ["store_id"])


def downgrade() -> None:
    if not inspect(op.get_bind()).has_table(TABLE):
        return
    op.drop_index(f"ix_{TABLE}_store_id", table_name=TABLE)
    op.drop_table(TABLE)
