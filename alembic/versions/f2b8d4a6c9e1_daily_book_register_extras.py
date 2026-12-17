"""retail Daily book: EBT and Loyalty rewards lines, register from-date

The owner (2026-12-16):

* P9 — EBT gets its own Daily book line (``ebt_cents``), in Out like
  Cards: a register payment type number the store marks as EBT goes
  there.
* P7 — Cartzie's ``loyaltyOffer`` is the store's own reward paid as a
  tender: its number goes to its own line, Loyalty rewards
  (``loyalty_rewards_cents``), counted in Out.
* P16 part 2 — days before the register Daily book (flag
  ``register_day_book``) was switched on for a store stay as they were.
  ``retail_store_register_book_start`` holds the store day it was
  first switched on. A store already on gets the date its stored
  switch was last changed (that change switched it on), read in the
  store's own time zone, else today.

Additive: two money columns, 0 on every earlier day, and a new table.
The two new lines' codes (``EBT``, ``LOYALTY_REWARDS``) become built-in
codes: a store's own line already coded so gets the next free
``<code>_<n>``, and the formulas and carried figures of that store
that named it follow. Idempotent. A migration never imports application code.

Revision ID: f2b8d4a6c9e1
Revises: e7a3c9d5b1f2
Create Date: 2026-12-17 06:00:00.000000

"""
import re
from datetime import datetime, timezone
from typing import Sequence, Union
from zoneinfo import ZoneInfo

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'f2b8d4a6c9e1'
down_revision: Union[str, None] = 'e7a3c9d5b1f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_ENTRY = "retail_store_daily_entry"
_START = "retail_store_register_book_start"
_OVERRIDE = "billing_store_feature_override"
_STORE = "tenancy_store"
_FLAG = "register_day_book"

_LINE = "retail_store_book_line"

# New money lines (cents).
_MONEY_FIELDS = ("ebt", "loyalty_rewards")
# Their codes in a formula (a built-in line's key in capitals).
_NEW_CODES = ("EBT", "LOYALTY_REWARDS")
_CODE_MAX = 30


def _free_own_codes(bind) -> None:
    """A store's own line coded like a new built-in line takes the
    next free ``<code>_<n>``; its store's formulas follow."""
    rows = bind.execute(sa.text(
        f"SELECT id, store_id, code, formula, carry_from FROM {_LINE} "
        "WHERE builtin_key IS NULL"
    )).fetchall()
    used: dict[int, set[str]] = {}
    for _id, store_id, code, _f, _c in rows:
        if code:
            used.setdefault(int(store_id), set()).add(str(code))
    for line_id, store_id, code, _f, _c in rows:
        if str(code or "") not in _NEW_CODES:
            continue
        taken = used.setdefault(int(store_id), set())
        n = 2
        while True:
            suffix = f"_{n}"
            fresh = str(code)[: _CODE_MAX - len(suffix)] + suffix
            if fresh not in taken and fresh not in _NEW_CODES:
                break
            n += 1
        taken.add(fresh)
        bind.execute(
            sa.text(f"UPDATE {_LINE} SET code = :c WHERE id = :i"),
            {"c": fresh, "i": line_id},
        )
        name = re.compile(
            rf"(?<![A-Za-z0-9_]){re.escape(str(code))}(?![A-Za-z0-9_])",
            re.IGNORECASE,
        )
        for other_id, other_store, _code, formula, carry in rows:
            if int(other_store) != int(store_id):
                continue
            changes: dict[str, str] = {}
            if formula and name.search(str(formula)):
                changes["formula"] = name.sub(fresh, str(formula))
            if carry and str(carry).upper() == str(code):
                changes["carry_from"] = fresh
            if changes:
                sets = ", ".join(f"{k} = :{k}" for k in changes)
                bind.execute(
                    sa.text(f"UPDATE {_LINE} SET {sets} WHERE id = :i"),
                    {**changes, "i": other_id},
                )


def _local_day(stamp, zone):
    """The store's date of a naive-UTC timestamp (UTC when the store has
    no zone or an unknown one)."""
    if isinstance(stamp, str):
        stamp = datetime.fromisoformat(stamp)
    if stamp is None:
        stamp = datetime.now(timezone.utc).replace(tzinfo=None)
    aware = stamp.replace(tzinfo=timezone.utc)
    try:
        return aware.astimezone(ZoneInfo(zone)).date() if zone else aware.date()
    except Exception:
        return aware.date()


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    tables = set(insp.get_table_names())

    if _ENTRY in tables:
        have = {c["name"] for c in insp.get_columns(_ENTRY)}
        for key in _MONEY_FIELDS:
            if f"{key}_cents" not in have:
                op.add_column(_ENTRY, sa.Column(
                    f"{key}_cents", sa.BigInteger(), nullable=False,
                    server_default="0",
                ))

    if _LINE in tables and "code" in {
        c["name"] for c in insp.get_columns(_LINE)
    }:
        _free_own_codes(bind)

    if _START not in tables:
        op.create_table(
            _START,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
                nullable=False,
            ),
            sa.Column("from_date", sa.Date(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("created_by", sa.Integer(), nullable=True),
        )
        op.create_index(
            f"ix_{_START}_store_id", _START, ["store_id"], unique=True,
        )

    if _OVERRIDE not in tables:
        return
    store_cols = (
        {c["name"] for c in insp.get_columns(_STORE)} if _STORE in tables
        else set()
    )
    zone_sql = "s.timezone" if "timezone" in store_cols else "NULL"
    rows = bind.execute(sa.text(
        f"SELECT o.store_id, o.updated_at, {zone_sql} "
        f"FROM {_OVERRIDE} o JOIN {_STORE} s ON s.id = o.store_id "
        "WHERE o.flag_key = :flag AND o.enabled = :on"
    ), {"flag": _FLAG, "on": True}).fetchall()
    done = {
        int(r[0]) for r in bind.execute(sa.text(f"SELECT store_id FROM {_START}"))
    }
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for store_id, updated_at, zone in rows:
        if int(store_id) in done:
            continue
        bind.execute(sa.text(
            f"INSERT INTO {_START} (store_id, from_date, created_at) "
            "VALUES (:store, :day, :now)"
        ), {
            "store": int(store_id),
            "day": _local_day(updated_at, zone or ""),
            "now": now,
        })


def downgrade() -> None:
    insp = inspect(op.get_bind())
    tables = set(insp.get_table_names())
    if _START in tables:
        op.drop_table(_START)
    if _ENTRY in tables:
        have = {c["name"] for c in insp.get_columns(_ENTRY)}
        present = [f"{k}_cents" for k in _MONEY_FIELDS if f"{k}_cents" in have]
        if present:
            with op.batch_alter_table(_ENTRY) as batch:
                for name in present:
                    batch.drop_column(name)
