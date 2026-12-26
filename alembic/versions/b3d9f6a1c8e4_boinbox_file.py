"""the files of Passport's BOInBox folder

What a back office writes for Passport (item changes, fuel prices,
report requests), sent by DineroBook Processor and kept only to be
looked at in Developer → Files. A table of its own: the register's
files (retail_pos_journal_file) make the books, these never do.

Additive and idempotent.

Revision ID: b3d9f6a1c8e4
Revises: e2c7a4f9b6d1
Create Date: 2026-12-25 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b3d9f6a1c8e4'
down_revision: Union[str, None] = 'e2c7a4f9b6d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "retail_pos_boinbox_file"


def upgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE):
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
            nullable=False,
        ),
        sa.Column("filename", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("document", sa.String(80), nullable=False, server_default=""),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("content_gz", sa.LargeBinary(), nullable=False),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "store_id", "filename", "content_sha256",
            name="uq_retail_pos_boinbox_file_store_name_content",
        ),
    )
    op.create_index(
        "ix_retail_pos_boinbox_file_store_received", _TABLE,
        ["store_id", "received_at"],
    )


def downgrade() -> None:
    if inspect(op.get_bind()).has_table(_TABLE):
        op.drop_table(_TABLE)
