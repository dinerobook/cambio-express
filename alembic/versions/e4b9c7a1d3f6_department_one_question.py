"""one question on a department: the six answers, its commission

The owner (2026-12-23, "Haan, bana do"): a department asks one thing,
"What is this department?", with six plain answers, and a lottery
department asks what commission the store keeps.

* ``retail_department.commission_rate`` (the store's own percent, NULL =
  none) and ``kind_answered`` (a person answered the question);
* ``retail_department_type_group.example``: the words under an answer;
* the five starting groups become the six answers. A group the
  superadmin renamed keeps its name, a type the superadmin moved stays
  where it was put, and Misc goes only when nothing is left in it;
* three types: "Bills and other money", "Commission sales" and "Money
  paid out for others";
* the percent a NEW lottery department starts with, 5, where none was
  set.

* ``retail_pl_figure.for_days``: the days a changed lottery estimate
  was said for;
* where a store's own line already uses ``COMMISSION(<type>)`` and the
  superadmin had set that type's percent, the store's departments of the
  type get it as their own: the formula reads only those from now on,
  so the line keeps its figure.

No department changes its type, its line or any figure. Additive;
idempotent. A migration never imports application code: the rows are
spelled out here.

Revision ID: e4b9c7a1d3f6
Revises: f6c1a8e3b5d2
Create Date: 2026-12-23 23:00:00.000000

"""
import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e4b9c7a1d3f6'
down_revision: Union[str, None] = 'f6c1a8e3b5d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_DEPT = "retail_department"
_TYPES = "retail_department_type"
_GROUPS = "retail_department_type_group"
_FIGURE = "retail_pl_figure"
_LINES = "retail_store_book_line"

# key, name before (None = a new group), name, example, sort order
_ANSWERS = (
    ("merchandise", "Merchandise", "Store sales", "Food, drinks, tobacco, car wash", 10),
    ("fuel", "Fuel", "Gas", "Gas and diesel", 20),
    ("lottery", "Lottery", "Lottery or Lotto sold", "Scratch and Lotto tickets", 30),
    ("lottery_paid", None, "Lottery or Lotto prizes paid", "You paid a winner", 40),
    ("services", "Services", "Money for others", "Money orders, money transfers, bills", 50),
    ("fees", None, "Fees we keep", "Money order fee, check fee, ATM", 60),
)
# type, the group it started in, the answer it belongs to
_MOVES = (
    ("lottery_cash", "lottery", "lottery_paid"),
    ("lotto_cash", "lottery", "lottery_paid"),
    ("money_order_fee", "services", "fees"),
    ("money_transfer_fee", "services", "fees"),
    ("check_cash_fee", "services", "fees"),
    ("service", "services", "fees"),
    ("misc", "misc", "merchandise"),
)
# key, name, group, revenue mode, allow tax, money goes out, sort order
_NEW_TYPES = (
    ("other_money", "Bills and other money", "services", "pass_through", False, False, 140),
    ("commission_sale", "Commission sales", "merchandise", "commission_only", True, False, 150),
    ("money_paid_out", "Money paid out for others", "services", "pass_through", False, True, 160),
)
_COMMISSIONS = {"lottery_sell": 0.05, "lotto_sell": 0.05}


def _columns(bind: sa.engine.Connection, table: str) -> set[str]:
    return {c["name"] for c in inspect(bind).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    have = _columns(bind, _DEPT)
    if "commission_rate" not in have:
        op.add_column(_DEPT, sa.Column("commission_rate", sa.Float(), nullable=True))
    if "kind_answered" not in have:
        op.add_column(_DEPT, sa.Column(
            "kind_answered", sa.Boolean(), nullable=False, server_default=sa.false(),
        ))
    first_run = "example" not in _columns(bind, _GROUPS)
    if first_run:
        op.add_column(_GROUPS, sa.Column(
            "example", sa.String(length=120), nullable=False, server_default="",
        ))

    if "for_days" not in _columns(bind, _FIGURE):
        op.add_column(_FIGURE, sa.Column(
            "for_days", sa.String(length=100), nullable=True,
        ))

    groups = sa.table(
        _GROUPS, sa.column("key", sa.String), sa.column("name", sa.String),
        sa.column("example", sa.String), sa.column("sort_order", sa.Integer),
    )
    types = sa.table(
        _TYPES, sa.column("key", sa.String), sa.column("name", sa.String),
        sa.column("group_key", sa.String), sa.column("revenue_mode", sa.String),
        sa.column("commission_rate", sa.Float),
        sa.column("allow_tax", sa.Boolean),
        sa.column("default_track_inventory", sa.Boolean),
        sa.column("allow_negative_sales", sa.Boolean),
        sa.column("enable_margin", sa.Boolean),
        sa.column("book_side", sa.String), sa.column("sort_order", sa.Integer),
    )
    if not first_run:
        return

    held = dict(bind.execute(sa.select(groups.c.key, groups.c.name)).all())
    for key, before, name, example, order in _ANSWERS:
        if key in held:
            if before is not None and held[key] == before:
                bind.execute(
                    groups.update().where(groups.c.key == key)
                    .values(name=name, example=example, sort_order=order)
                )
        else:
            bind.execute(groups.insert().values(
                key=key, name=name, example=example, sort_order=order,
            ))
    for kind, before, after in _MOVES:
        bind.execute(
            types.update()
            .where(types.c.key == kind, types.c.group_key == before)
            .values(group_key=after)
        )
    if not bind.execute(
        sa.select(types.c.key).where(types.c.group_key == "misc").limit(1)
    ).first():
        bind.execute(groups.delete().where(
            groups.c.key == "misc", groups.c.name == "Misc",
        ))
    known = {k for (k,) in bind.execute(sa.select(types.c.key))}
    for key, name, group, mode, tax, out, order in _NEW_TYPES:
        if key not in known:
            bind.execute(types.insert().values(
                key=key, name=name, group_key=group, revenue_mode=mode,
                commission_rate=None, allow_tax=tax,
                default_track_inventory=False, allow_negative_sales=out,
                enable_margin=False, book_side="out" if out else "in",
                sort_order=order,
            ))
    _keep_formula_rates(bind, types)
    for key, rate in _COMMISSIONS.items():
        bind.execute(
            types.update().where(
                types.c.key == key, types.c.commission_rate.is_(None),
                types.c.revenue_mode == "commission_only",
            ).values(commission_rate=rate)
        )


def _keep_formula_rates(bind: sa.engine.Connection, types: sa.TableClause) -> None:
    lines = sa.table(
        _LINES, sa.column("store_id", sa.Integer), sa.column("formula", sa.Text),
    )
    depts = sa.table(
        _DEPT, sa.column("store_id", sa.Integer),
        sa.column("department_type", sa.String),
        sa.column("commission_rate", sa.Float),
    )
    rates = {
        str(key): rate for key, rate in bind.execute(
            sa.select(types.c.key, types.c.commission_rate)
            .where(types.c.commission_rate.isnot(None))
        )
    }
    for store_id, formula in bind.execute(
        sa.select(lines.c.store_id, lines.c.formula)
        .where(lines.c.formula.isnot(None))
    ).all():
        for kind in re.findall(r"COMMISSION\s*\(\s*(\w+)\s*\)", formula, re.I):
            if kind.lower() in rates:
                bind.execute(depts.update().where(
                    depts.c.store_id == store_id,
                    depts.c.department_type == kind.lower(),
                    depts.c.commission_rate.is_(None),
                ).values(commission_rate=rates[kind.lower()]))


def downgrade() -> None:
    # The words and the groups stay: the code before this one reads
    # any group. Only the new columns go.
    bind = op.get_bind()
    for table, names in (
        (_DEPT, ("commission_rate", "kind_answered")), (_GROUPS, ("example",)),
        (_FIGURE, ("for_days",)),
    ):
        have = _columns(bind, table)
        with op.batch_alter_table(table) as batch:
            for name in names:
                if name in have:
                    batch.drop_column(name)
