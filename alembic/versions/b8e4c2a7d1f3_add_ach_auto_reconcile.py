"""ACH auto-reconcile: company ACH calendars and matched pulls

Owner, 2026-12-14: each money transfer company's ACH calendar (which
bank day takes each sales day), set up once per store, so DineroBook
finds the pull in the bank feed and reconciles it with the daily book's
figures. Opt-in per store (``ach_auto_reconcile``).

Two NEW tables, nothing else: ``msb_ach_schedule`` and
``msb_ach_pull``. No existing table or column changes, so every
running store reads exactly as before. A migration never imports
application code.

Revision ID: b8e4c2a7d1f3
Revises: a3d8f1c6e9b2
Create Date: 2026-12-14 06:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b8e4c2a7d1f3'
down_revision: Union[str, None] = 'a3d8f1c6e9b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    tables = set(inspect(op.get_bind()).get_table_names())
    if "msb_ach_schedule" not in tables:
        op.create_table(
            "msb_ach_schedule",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(),
                      sa.ForeignKey("tenancy_store.id"), nullable=False),
            sa.Column("company", sa.String(40), nullable=False),
            sa.Column("stream", sa.String(20), nullable=False),
            sa.Column("pull_days", sa.String(7), nullable=False),
            sa.Column("bank_words", sa.String(60), nullable=False),
            sa.Column("parts", sa.String(200), nullable=False),
            sa.Column("tolerance_cents", sa.BigInteger(), nullable=False),
            sa.Column("starts_on", sa.Date(), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("store_id", "company", "stream",
                                name="uq_msb_ach_schedule_company_stream"),
        )
        op.create_index("ix_msb_ach_schedule_store_id",
                        "msb_ach_schedule", ["store_id"])
    if "msb_ach_pull" not in tables:
        op.create_table(
            "msb_ach_pull",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(),
                      sa.ForeignKey("tenancy_store.id"), nullable=False),
            sa.Column("company", sa.String(40), nullable=False),
            sa.Column("stream", sa.String(20), nullable=False),
            sa.Column("scheduled_on", sa.Date(), nullable=False),
            sa.Column("covered_days", sa.String(120), nullable=False),
            sa.Column("expected_cents", sa.BigInteger(), nullable=False),
            sa.Column("batch_id", sa.Integer(), nullable=True),
            sa.Column("bank_transaction_id", sa.Integer(), nullable=True),
            sa.Column("bank_tag_set", sa.Boolean(), nullable=False),
            sa.Column("state", sa.String(20), nullable=False),
            sa.Column("method", sa.String(20), nullable=False),
            sa.Column("note", sa.String(255), nullable=False),
            sa.Column("rejected_bank_ids", sa.String(255), nullable=False),
            sa.Column("matched_at", sa.DateTime(), nullable=True),
            sa.Column("matched_by", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("store_id", "company", "stream", "scheduled_on",
                                name="uq_msb_ach_pull_scheduled"),
        )
        op.create_index("ix_msb_ach_pull_store_id", "msb_ach_pull", ["store_id"])
        op.create_index("ix_msb_ach_pull_batch_id", "msb_ach_pull", ["batch_id"])
        op.create_index("ix_msb_ach_pull_bank_transaction_id",
                        "msb_ach_pull", ["bank_transaction_id"])


def downgrade() -> None:
    tables = set(inspect(op.get_bind()).get_table_names())
    if "msb_ach_pull" in tables:
        op.drop_table("msb_ach_pull")
    if "msb_ach_schedule" in tables:
        op.drop_table("msb_ach_schedule")
