"""ready-made Daily book lines (retail_starter_line)

Chart of accounts → Lines (owner, 2026-12-22): the superadmin keeps one
list of ready-made lines in three levels (basic, more, advanced); a
store ticks the ones it needs and gets them as its own. Nothing is
added to any store by this revision.

* ``column``: sales (In) | tenders (Out) | deposit | hidden.
* ``type_key``: the department type whose sales land on the line, or
  NULL for a line a person types.

Additive only: one new table, filled with the first list below (the
superadmin edits it from System → Starting lines). No application
import.

Revision ID: a9d3f6b1e8c4
Revises: e2a7c4f9b6d1
Create Date: 2026-12-22 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a9d3f6b1e8c4'
down_revision: Union[str, None] = 'e2a7c4f9b6d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "retail_starter_line"

# (level, name, column, category, type_key, note), as of 2026-12-22.
_ROWS = [
    ("basic", "Lottery sales", "sales", "liability", "lottery_sell",
     "Scratch tickets sold. The money belongs to the lottery."),
    ("basic", "Lottery cashed", "tenders", "liability", "lottery_cash",
     "Prizes you paid out on scratch tickets."),
    ("basic", "Lotto sales", "sales", "liability", "lotto_sell",
     "Machine tickets sold (Lotto, Powerball)."),
    ("basic", "Lotto cashed", "tenders", "liability", "lotto_cash",
     "Prizes you paid out on machine tickets."),
    ("basic", "Bank deposit", "tenders", "asset", None,
     "Cash you took out of the store to the bank today."),
    ("basic", "Store expenses paid in cash", "tenders", "expense", None,
     "Bills paid from the drawer that were not rung on the register."),
    ("more", "Money orders", "sales", "liability", "money_order",
     "Money orders sold, without your fee."),
    ("more", "Money order fees", "sales", "revenue", "money_order_fee",
     "Your fee on money orders."),
    ("more", "Money transfers", "sales", "liability", "money_transfer",
     "Money customers sent, without your fee."),
    ("more", "Money transfer fees", "sales", "revenue", "money_transfer_fee",
     "Your fee on money transfers."),
    ("more", "Check cashing fees", "sales", "revenue", "check_cash_fee",
     "Your fee for cashing checks."),
    ("more", "Cash put in the ATM", "tenders", "asset", None,
     "Cash you moved from the store into your ATM."),
    ("advanced", "Gift cards sold", "sales", "liability", None,
     "Gift and prepaid cards. The money is owed to the card company."),
    ("advanced", "Bottle deposits", "sales", "liability", None,
     "Deposits collected on bottles and cans."),
    ("advanced", "Wages paid in cash", "tenders", "expense", None,
     "Pay given to staff from the drawer."),
    ("advanced", "Owner took out", "tenders", "equity", None,
     "Cash the owner took for themselves."),
    ("advanced", "Owner put in", "sales", "equity", None,
     "The owner's own cash added to the store."),
]


def upgrade() -> None:
    if _TABLE in inspect(op.get_bind()).get_table_names():
        return
    table = op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("level", sa.String(10), nullable=False),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("column", sa.String(10), nullable=False),
        sa.Column("category", sa.String(12), nullable=False),
        sa.Column("type_key", sa.String(30), nullable=True),
        sa.Column("note", sa.String(160), nullable=False, server_default=""),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
    )
    op.bulk_insert(table, [
        {"level": level, "name": name, "column": column,
         "category": category, "type_key": type_key, "note": note,
         "position": i}
        for i, (level, name, column, category, type_key, note)
        in enumerate(_ROWS)
    ])


def downgrade() -> None:
    if _TABLE in inspect(op.get_bind()).get_table_names():
        op.drop_table(_TABLE)
