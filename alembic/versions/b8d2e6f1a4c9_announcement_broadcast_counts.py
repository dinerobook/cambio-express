"""Announcement email: how many went out, of how many

``broadcast_sent_count`` (emails the mail server took) and
``broadcast_recipient_count`` (the people it was for) are written when
a broadcast finishes, so the Announcements page can say "sent to N of
M" instead of "sent" for a run where every email failed. Both nullable:
NULL = not finished yet, or a broadcast from before this column (the
page then shows the old "sent" stamp).

Idempotent adds.

Revision ID: b8d2e6f1a4c9
Revises: a3c7e9b1d5f2
Create Date: 2026-12-17 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b8d2e6f1a4c9'
down_revision: Union[str, None] = 'a3c7e9b1d5f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "platform_announcement"
COLUMNS = ("broadcast_sent_count", "broadcast_recipient_count")


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table(TABLE):
        return
    have = {c["name"] for c in insp.get_columns(TABLE)}
    for name in COLUMNS:
        if name not in have:
            op.add_column(TABLE, sa.Column(name, sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        for name in reversed(COLUMNS):
            batch.drop_column(name)
