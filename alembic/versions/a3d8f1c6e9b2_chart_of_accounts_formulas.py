"""Retail chart of accounts: code, category, in total, formula, carry

Phase 3 of the owner's retail accounting engine (2026-12-10). A store's
own Daily book line becomes an account:

* ``code``: the name a formula uses for it (``LOTTERY_SALES``), unique
  in the store. Existing lines get one made from their name.
* ``category``: revenue, liability, asset, expense, tender or equity
  (for the Retail P&L). Existing lines get their column's.
* ``in_total``: whether it counts in its column's total (false for a
  subtotal). Every existing line counts, as before.
* ``source``: ``entry`` (typed, or the departments put on it: every
  existing line), ``formula`` or ``carry``, with ``formula`` /
  ``carry_from``.

Built-in lines keep their fixed code (their key in capitals) and
category; nothing is stored for them. ``column`` may now also be
``hidden`` (on no column of the cash count); no existing line is.

Additive and idempotent: no figure on any day changes. A migration
never imports application code.

Revision ID: a3d8f1c6e9b2
Revises: e7a2c9d4b6f1
Create Date: 2026-12-11 18:00:00.000000

"""
import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a3d8f1c6e9b2'
down_revision: Union[str, None] = 'e7a2c9d4b6f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_LINE = "retail_store_book_line"

# The built-in lines' codes (their keys in capitals) and the names a
# formula reserves, so a store's own code never takes one.
_TAKEN = {
    "OPENING_BALANCE", "TAXABLE_SALES", "NON_TAXABLE_SALES", "SALES_TAX",
    "FUEL_AMOUNT", "PAY_INS", "SAFE_LOAN", "REFUNDS", "DISCOUNTS",
    "STORE_COUPONS", "CLOSING_CASH", "CARDS", "GAS_POS_CARDS",
    "HOUSE_ACCOUNT", "PAID_OUT_PURCHASES", "SAFE_DROP",
    "SUM_SECTION", "COMMISSION", "SALES_TAX_RATE", "IN", "OUT",
    "DEPOSIT", "HIDDEN",
}
_COLUMN_CATEGORY = {
    "sales": "revenue", "tenders": "tender", "deposit": "asset",
}
_CODE_MAX = 30


def _code_from(name: str) -> str:
    """``Lotto payout`` → ``LOTTO_PAYOUT``; a leading digit gets
    ``L_``."""
    code = re.sub(r"[^A-Z0-9]+", "_", str(name or "").upper()).strip("_")
    if not code:
        code = "LINE"
    if not code[0].isalpha():
        code = f"L_{code}"
    return code[:_CODE_MAX]


def _columns(bind) -> set[str]:
    insp = inspect(bind)
    if _LINE not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(_LINE)}


def upgrade() -> None:
    bind = op.get_bind()
    cols = _columns(bind)
    if not cols:
        return
    added = {
        "code": sa.Column("code", sa.String(length=30), nullable=True),
        "category": sa.Column("category", sa.String(length=12), nullable=True),
        "in_total": sa.Column(
            "in_total", sa.Boolean(), nullable=False,
            server_default=sa.true(),
        ),
        "source": sa.Column(
            "source", sa.String(length=12), nullable=False,
            server_default="entry",
        ),
        "formula": sa.Column("formula", sa.Text(), nullable=True),
        "carry_from": sa.Column("carry_from", sa.String(length=30), nullable=True),
    }
    for name, column in added.items():
        if name not in cols:
            op.add_column(_LINE, column)

    rows = bind.execute(sa.text(
        f'SELECT id, store_id, name, "column", code, category FROM {_LINE} '
        f"WHERE builtin_key IS NULL ORDER BY store_id, sort_order, id"
    )).fetchall()
    taken: dict[int, set[str]] = {}
    for _id, store_id, _name, _column, code, _category in rows:
        if code:
            taken.setdefault(int(store_id), set()).add(str(code))
    for line_id, store_id, name, column, code, category in rows:
        changes: dict[str, str] = {}
        if not code:
            used = taken.setdefault(int(store_id), set())
            base = _code_from(str(name or ""))
            candidate, n = base, 2
            while candidate in used or candidate in _TAKEN:
                suffix = f"_{n}"
                candidate = base[: _CODE_MAX - len(suffix)] + suffix
                n += 1
            used.add(candidate)
            changes["code"] = candidate
        if not category:
            changes["category"] = _COLUMN_CATEGORY.get(str(column), "revenue")
        if changes:
            sets = ", ".join(f"{k} = :{k}" for k in changes)
            bind.execute(
                sa.text(f"UPDATE {_LINE} SET {sets} WHERE id = :i"),
                {**changes, "i": line_id},
            )


def downgrade() -> None:
    # Additive; nothing reads a downgrade.
    pass
