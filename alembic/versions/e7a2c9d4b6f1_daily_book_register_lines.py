"""Retail Daily book: only the register's own lines; a line per type

The owner (2026-12-10, retail only): the Daily book keeps only what the
register's day close fills (Taxable, Non tax, Sales tax, Fuel, Cards,
Gas POS cards, Purchases) plus Opening balance and Closing cash, and
gains the register's other day close figures, each off until a store
switches it on (pay-ins, safe loan, refunds, discounts, store coupons,
house account, safe drop). Every other line goes with its money ("sub
hata do live per abhi tak koi store retail module use hi nhi kar raha
ha"); a store builds what it needs from its departments and its own
lines.

* New money columns, 0 on every earlier day.
* The retired lines are EMPTIED, not dropped: the server still running
  the previous release reads them while this one starts. A later
  revision drops them. Their register figures, hidden switches and
  department placements are deleted.
* ``retail_department_type.book_side`` (in / out): which column a
  store's line for that type sits in. The two cashed lottery types are
  ``out``.
* ``retail_store_book_line.type_key``: the type a line was made for.
  Every store gets one line per type its active departments use (not
  merchandise, not fuel, which have built-in lines); a line of the
  store's own with the type's name is linked instead of a second one.
  A negative department (``is_negative_sales``) of a type whose line is
  in Sales gets the type's payout line in Tenders instead ("<type>
  payout", key ``<type>:out``).

Idempotent. A migration never imports application code.

Revision ID: e7a2c9d4b6f1
Revises: d5f1b8c3a7e9
Create Date: 2026-12-11 02:00:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e7a2c9d4b6f1'
down_revision: Union[str, None] = 'd5f1b8c3a7e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_ENTRY = "retail_store_daily_entry"
_ORIGINAL = "retail_store_daily_entry_original"
_LINE = "retail_store_book_line"
_ACCOUNT = "retail_store_book_account"
_TYPE = "retail_department_type"
_DEPT = "retail_department"

# New money lines (cents).
_MONEY_FIELDS = (
    "pay_ins", "safe_loan", "refunds", "discounts", "store_coupons",
    "house_account", "safe_drop",
)

# Lines that leave the sheet (money) and their "#" boxes.
_RETIRED = (
    "cash_in", "money_from_banks", "gross_sales", "lottery_sales",
    "lotto_sales", "lotto_adjustment", "lottery_credits", "check_income",
    "check_rebate", "equity", "loan", "money_order", "money_order_fee",
    "phone_card", "check_fees", "money_transfer", "money_transfer_fee",
    "ac_received", "bill_pay", "checks", "cash_out", "lotto_paid_out",
    "customer_credit", "store_credit", "coupon_amount", "loyalty",
    "paid_out_expenses", "paid_out_advance", "pre_cash_deposit",
    "pre_check_deposit", "atm_loads", "atm_withdrawal", "atm_fees",
    "atm_rejected", "atm_balance", "check_paid_expenses",
    "check_paid_purchases", "check_paid_payroll", "cash_deposit",
    "check_deposit", "eft_deposit", "merchant_deposit",
    "income_rebate_equity", "atm_deposit", "closing_balance",
)
_RETIRED_COUNTS = (
    "money_order_count", "money_transfer_count", "bill_pay_count",
    "coupon_count", "atm_withdrawal_count", "atm_rejected_count",
)

_OUT_TYPES = ("lottery_cash", "lotto_cash")
# Types with a built-in line of their own (or the tax report split).
_BUILTIN_TYPES = ("merchandise", "fuel")


def _columns(bind, table: str) -> set[str]:
    insp = inspect(bind)
    if table not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def _in_list(name: str, values: Sequence[str]) -> tuple[str, dict[str, str]]:
    marks = ", ".join(f":{name}{i}" for i in range(len(values)))
    return f"({marks})", {f"{name}{i}": v for i, v in enumerate(values)}


def upgrade() -> None:
    bind = op.get_bind()

    entry_cols = _columns(bind, _ENTRY)
    if entry_cols:
        for key in _MONEY_FIELDS:
            if f"{key}_cents" not in entry_cols:
                op.add_column(_ENTRY, sa.Column(
                    f"{key}_cents", sa.BigInteger(), nullable=False,
                    server_default="0",
                ))
        emptied = [
            f"{key}_cents = 0" for key in _RETIRED
            if f"{key}_cents" in entry_cols
        ] + [f"{key} = 0" for key in _RETIRED_COUNTS if key in entry_cols]
        if emptied:
            bind.execute(sa.text(f"UPDATE {_ENTRY} SET {', '.join(emptied)}"))

    gone, params = _in_list("k", _RETIRED)
    if _columns(bind, _ORIGINAL):
        bind.execute(sa.text(
            f"DELETE FROM {_ORIGINAL} WHERE field_key IN {gone}",
        ), params)
    if _columns(bind, _ACCOUNT):
        bind.execute(sa.text(
            f"DELETE FROM {_ACCOUNT} WHERE line IN {gone}",
        ), params)

    line_cols = _columns(bind, _LINE)
    if line_cols:
        bind.execute(sa.text(
            f"DELETE FROM {_LINE} WHERE builtin_key IN {gone}",
        ), params)
        if "type_key" not in line_cols:
            op.add_column(_LINE, sa.Column(
                "type_key", sa.String(length=30), nullable=True,
            ))

    type_cols = _columns(bind, _TYPE)
    if type_cols and "book_side" not in type_cols:
        op.add_column(_TYPE, sa.Column(
            "book_side", sa.String(length=10), nullable=False,
            server_default="in",
        ))
        outs, out_params = _in_list("t", _OUT_TYPES)
        bind.execute(sa.text(
            f"UPDATE {_TYPE} SET book_side = 'out' WHERE key IN {outs}",
        ), out_params)

    if line_cols and type_cols and _columns(bind, _DEPT):
        _lines_for_types(bind)


def _lines_for_types(bind) -> None:
    """One line per store per department type in use, linked to it
    (the type's payout line for its negative departments)."""
    builtin, params = _in_list("b", _BUILTIN_TYPES)
    rows = bind.execute(sa.text(
        f"SELECT DISTINCT d.store_id, d.department_type, t.name, t.book_side, "
        f"d.is_negative_sales "
        f"FROM {_DEPT} d JOIN {_TYPE} t ON t.key = d.department_type "
        f"WHERE d.is_active = :active AND d.department_type NOT IN {builtin} "
        f"ORDER BY d.store_id, t.name"
    ), {**params, "active": True}).fetchall()
    used = []
    for store_id, kind, type_name, side, negative in rows:
        payout = bool(negative) and side != "out"
        used.append((
            store_id, f"{kind}:out" if payout else kind,
            f"{type_name} payout" if payout else type_name,
            "out" if payout else side,
        ))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for store_id, type_key, type_name, side in sorted(set(used)):
        linked = bind.execute(sa.text(
            f"SELECT id FROM {_LINE} WHERE store_id = :s AND type_key = :k"
        ), {"s": store_id, "k": type_key}).first()
        if linked is not None:
            continue
        mine = bind.execute(sa.text(
            f"SELECT id FROM {_LINE} WHERE store_id = :s "
            f"AND builtin_key IS NULL AND type_key IS NULL "
            f"AND lower(name) = lower(:n)"
        ), {"s": store_id, "n": type_name}).first()
        if mine is not None:
            bind.execute(sa.text(
                f"UPDATE {_LINE} SET type_key = :k WHERE id = :i"
            ), {"k": type_key, "i": mine[0]})
            continue
        name = _free_name(bind, store_id, str(type_name))
        last = bind.execute(sa.text(
            f"SELECT max(sort_order) FROM {_LINE} WHERE store_id = :s"
        ), {"s": store_id}).scalar()
        bind.execute(sa.text(
            f"INSERT INTO {_LINE} (store_id, builtin_key, name, {_quoted('column')}, "
            f"hidden, type_key, sort_order, created_at, updated_at) "
            f"VALUES (:s, NULL, :n, :c, :h, :k, :o, :t, :t)"
        ), {
            "s": store_id, "n": name,
            "c": "tenders" if side == "out" else "sales",
            "h": False, "k": type_key, "o": int(last or 0) + 1, "t": now,
        })


def _quoted(name: str) -> str:
    # ``column`` is a reserved word in Postgres and SQLite.
    return f'"{name}"'


def _free_name(bind, store_id: int, name: str) -> str:
    """``name``, or ``name 2``, ``name 3``... when the store has a line
    by that name already (made for another type). At most 40 long."""
    taken = {
        str(n).lower() for (n,) in bind.execute(sa.text(
            f"SELECT name FROM {_LINE} WHERE store_id = :s "
            f"AND builtin_key IS NULL"
        ), {"s": store_id}).fetchall() if n
    }
    candidate = name[:40]
    n = 2
    while candidate.lower() in taken:
        suffix = f" {n}"
        candidate = name[: 40 - len(suffix)] + suffix
        n += 1
    return candidate


def downgrade() -> None:
    # The retired lines' money is gone either way; only the new
    # columns would go, and nothing reads a downgrade.
    pass
