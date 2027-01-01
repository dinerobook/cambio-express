"""drop the counted drawer and the note of a register's close

The second half of the Retail clean-up (owner, 2026-12-30;
``alembic/CLAUDE.md`` "What a removal takes out of the app"): the release
that stopped mapping the two columns is live, so no server names them.

``retail_register_close.cash_counted_cents`` is the cash somebody counted
in one drawer; ``notes`` holds the sentence the import wrote about itself
("Imported from Gilbarco journal"), or what a person typed there. Both
could be typed on the day's "Registers" section until the owner had it
taken off (2026-11-23), and through its route, with no page, until
2026-12-25. No page has shown either since the section went; the Daily
book's closing cash, which a day's over / short is worked out from, is in
another table. What was typed in these two goes with them and does not
come back.

The closes and their department sales stay: the Dashboard and the journal
export read them.

The downgrade makes both columns again, empty.

Idempotent. A migration never imports application code.

Revision ID: e6b3d9a2f7c4
Revises: a6d4f1c8e3b7
Create Date: 2026-12-31 19:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e6b3d9a2f7c4'
down_revision: Union[str, None] = 'a6d4f1c8e3b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _retired() -> dict[str, list[sa.Column]]:
    """The columns that go, as they were made."""
    return {
        "retail_register_close": [
            sa.Column("cash_counted_cents", sa.BigInteger(), nullable=True),
            sa.Column(
                "notes", sa.String(500), nullable=False, server_default="",
            ),
        ],
    }


def _columns(table: str) -> set[str]:
    insp = inspect(op.get_bind())
    if not insp.has_table(table):
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    for table, columns in _retired().items():
        have = _columns(table)
        gone = [c.name for c in columns if c.name in have]
        if gone:
            with op.batch_alter_table(table) as batch:
                for name in gone:
                    batch.drop_column(name)


def downgrade() -> None:
    for table, columns in _retired().items():
        have = _columns(table)
        if have:
            for column in columns:
                if column.name not in have:
                    op.add_column(table, column)
