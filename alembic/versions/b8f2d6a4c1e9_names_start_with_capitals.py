"""Retail names: every word starts with a capital

The owner, 2026-12-31: "daily book ho ya department us k ander har word
ka phela character capital rakho". A new name is written so when it is
saved (``api/Core/Names.py``); this writes the ones from before the same
way: departments ("LOTTO PAID IN" is "Lotto Paid In"), the Daily book's
own fields, the ready-made fields, the ways of paying and the names of
expenses.

Names only: no figure, no link and no row is touched (money hangs on ids
and keys, never on a name). A name another row of the store has already
is left as it was, and so is the "(deleted 7)" after a name a deleted
department gave up. Idempotent. A migration never imports application
code: the rule is spelled out here, and ``test_capital_names.py``
holds the two together.

Revision ID: b8f2d6a4c1e9
Revises: a6d4f1c8e3b7
Create Date: 2026-12-31 21:30:00.000000

"""
import re
import unicodedata
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b8f2d6a4c1e9'
down_revision: Union[str, None] = 'a6d4f1c8e3b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# table → the columns a name is told apart by (None: platform-wide).
_TABLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("retail_department", ("store_id",)),
    ("retail_store_book_line", ("store_id", "column")),
    ("retail_starter_line", ("column",)),
    ("retail_store_payment_type", ("store_id", "code")),
    ("retail_expense_category", ("store_id", "section")),
)
_SHORT_FORMS = frozenset((
    "AA", "AAA", "ABC", "ACH", "ATM", "EBT", "EFS", "EFT", "HBA", "ID",
    "LED", "MO", "MSB", "NACS", "OTC", "OTP", "POS", "SNAP", "UPC", "UPS",
    "USA", "USB", "USPS", "UV", "VIP", "WIC", "WU",
))
_WORDS_TOO = frozenset(("MO", "SNAP", "UPS"))
_WORDS = frozenset((
    "CT", "DR", "FT", "JR", "LB", "LBS", "MR", "MRS", "PK", "PKG", "SR", "ST",
))
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
_GIVEN_UP = re.compile(r" \(deleted \d+\)$")


def _by_letter(word: str) -> bool:
    plain = unicodedata.normalize("NFD", word)
    vowel = any(c in "AEIOU" for c in plain) or "Y" in plain[1:]
    return word in _SHORT_FORMS or (
        len(word) <= 3 and word not in _WORDS and not vowel
    )


def _raised(word: str) -> str:
    first = word[0].upper()
    return (first if len(first) == 1 else word[0]) + word[1:]


def _lowered(word: str) -> str:
    if any(c.isdigit() for c in word) or _by_letter(word):
        return word
    if len(word.lower()) != len(word):
        return word
    return re.sub(
        r"^([DLO]['’])(\w)", lambda m: m.group(1) + m.group(2).upper(),
        _raised(word.lower()),
    )


def _written(word: str) -> str:
    if word != word.lower():
        return word
    if word.upper() in _SHORT_FORMS - _WORDS_TOO:
        return word.upper()
    return _raised(word)


def capital_words(name: str) -> str:
    name = unicodedata.normalize("NFC", name)
    tail = _GIVEN_UP.search(name)
    text, rest = (name[:tail.start()], tail.group()) if tail else (name, "")
    change = (
        _lowered if text.upper() == text and text.lower() != text else _written
    )
    return _WORD.sub(lambda m: change(m.group()), text) + rest


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    for table, apart in _TABLES:
        if not insp.has_table(table):
            continue
        t = sa.table(table, sa.column("id"), sa.column("name"),
                     *(sa.column(c) for c in apart))
        rows = bind.execute(
            sa.select(t.c.id, t.c.name, *(t.c[c] for c in apart))
            .order_by(t.c.id),
        ).all()
        taken = {(tuple(r[2:]), r[1]) for r in rows}
        change = []
        for row in rows:
            name = str(row[1] or "")
            new = capital_words(name)
            if new == name or (tuple(row[2:]), new) in taken:
                continue
            taken.add((tuple(row[2:]), new))
            change.append({"row_id": row[0], "new_name": new})
        if change:
            bind.execute(
                sa.update(t).where(t.c.id == sa.bindparam("row_id"))
                .values(name=sa.bindparam("new_name")),
                change,
            )


def downgrade() -> None:
    """The old spelling is not kept: the names stay as they read now."""
