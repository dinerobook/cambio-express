"""a transaction is named by its number and its start, on any register

Owner, 2026-12-26: a transaction is known by its number, date and time
to the second; the register makes no difference. The stored keys were
``register|number|start`` and become ``number|start``, as the code now
writes them (``naxml.transaction_key``), so a file that comes again is
still matched with the copy staged before this revision.

Only the text of three columns changes, no row goes. Running it twice
changes nothing: a new key has one bar, an old one two. No way back
is needed: the register stands on the transaction itself.

Revision ID: d7e1b4c8f2a5
Revises: c5d8f1a3b7e2
Create Date: 2026-12-26 10:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect, text


# revision identifiers, used by Alembic.
revision: str = 'd7e1b4c8f2a5'
down_revision: Union[str, None] = 'c5d8f1a3b7e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

KEYS = (
    ("retail_pos_journal_event", "identity_key"),
    ("retail_pos_journal_event", "prepay_key"),
    ("retail_pos_journal_file", "prepay_key"),
)


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    bar = (
        "strpos({c}, '|')" if bind.dialect.name == "postgresql"
        else "instr({c}, '|')"
    )
    for table, column in KEYS:
        if insp.has_table(table):
            bind.execute(text(
                f"UPDATE {table} SET {column} = "
                f"substr({column}, {bar.format(c=column)} + 1) "
                f"WHERE {column} LIKE '%|%|%'"
            ))


def downgrade() -> None:
    pass
