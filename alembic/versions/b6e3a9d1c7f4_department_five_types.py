"""five department types, the register's own fields, a dated commission

The owner (2026-12-23): a department is one of five types (Merchandise,
Lottery, Service, Fuel, "Misc (Other Income)"), its form has every field
of the register's own Department Maintenance screen, and a commission
changes from a day on.

* the groups of ``retail_department_type_group`` become the five types,
  and every starting type sits under the one it belongs to. One the
  superadmin made stays where it was put;
* the lottery types and ready-made lines take the names the register
  uses: Lottery Sales, Lottery Paid Out, Lotto Sales, Lotto Paid Out;
* "Negative department" is on for every type whose money goes out, and
  may be ticked on Merchandise and Fuel, as on the register;
* ``retail_department``: Discountable, Department key, POS coupon key
  and Till Close report, all off as on the register;
* ``retail_department_past_line.is_negative_sales``: whether a
  department paid money out while it was on that line;
* ``retail_department_commission``: a department's percent from a day on.

No department changes its kind, its line or any figure. Additive and
idempotent. The rows are spelled out: a migration never imports
application code.

Revision ID: b6e3a9d1c7f4
Revises: a7d2e5c8f1b4
Create Date: 2026-12-24 01:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b6e3a9d1c7f4'
down_revision: Union[str, None] = 'a7d2e5c8f1b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DEPT = "retail_department"
_TYPES = "retail_department_type"
_GROUPS = "retail_department_type_group"
_RATES = "retail_department_commission"
_PAST = "retail_department_past_line"
_NEW_COLUMNS = (
    "is_discountable", "is_department_key", "is_coupon_key", "on_till_report",
)

# key, name, example, sort order
_FIVE = (
    ("merchandise", "Merchandise", "Beer, cigarettes, snacks, car wash", 10),
    ("lottery", "Lottery", "Scratch-offs and Lotto, sold or paid out", 20),
    ("services", "Service", "Money orders, money transfers, check cashing and their fees", 30),
    ("fuel", "Fuel", "Gas and diesel", 40),
    ("misc", "Misc (Other Income)", "Coupons, bottle deposits, store supplies, donations", 50),
)
_GONE = ("lottery_paid", "fees")
# starting type -> the one of the five it is
_BELONGS = {
    "merchandise": "merchandise", "fuel": "fuel", "misc": "misc",
    "lottery_sell": "lottery", "lottery_cash": "lottery",
    "lotto_sell": "lottery", "lotto_cash": "lottery",
    "money_order": "services", "money_order_fee": "services",
    "money_transfer": "services", "money_transfer_fee": "services",
    "check_cash_fee": "services", "service": "services",
    "other_money": "services", "commission_sale": "services",
    "money_paid_out": "services",
}
# type, name before, name
_NAMES = (
    ("lottery_sell", "Lottery sales", "Lottery Sales"),
    ("lottery_cash", "Lottery cashed", "Lottery Paid Out"),
    ("lotto_sell", "Lotto sales", "Lotto Sales"),
    ("lotto_cash", "Lotto cashed", "Lotto Paid Out"),
)


def upgrade() -> None:
    bind = op.get_bind()
    have = {c["name"] for c in inspect(bind).get_columns(_DEPT)}
    first_run = _NEW_COLUMNS[0] not in have
    for name in _NEW_COLUMNS:
        if name not in have:
            op.add_column(_DEPT, sa.Column(
                name, sa.Boolean(), nullable=False, server_default=sa.false(),
            ))
    if inspect(bind).has_table(_PAST) and "is_negative_sales" not in {
        c["name"] for c in inspect(bind).get_columns(_PAST)
    }:
        op.add_column(_PAST, sa.Column(
            "is_negative_sales", sa.Boolean(), nullable=True,
        ))
    if not inspect(bind).has_table(_RATES):
        op.create_table(
            _RATES,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "store_id", sa.Integer(), sa.ForeignKey("tenancy_store.id"),
                nullable=False,
            ),
            sa.Column(
                "department_id", sa.Integer(),
                sa.ForeignKey("retail_department.id"), nullable=False,
            ),
            sa.Column("since", sa.Date(), nullable=True),
            sa.Column("rate", sa.Float(), nullable=False),
        )
        for column in ("store_id", "department_id"):
            op.create_index(f"ix_{_RATES}_{column}", _RATES, [column])
    if first_run:
        _five_types(bind)


def _five_types(bind: sa.engine.Connection) -> None:
    groups = sa.table(
        _GROUPS, sa.column("key", sa.String), sa.column("name", sa.String),
        sa.column("example", sa.String), sa.column("sort_order", sa.Integer),
    )
    types = sa.table(
        _TYPES, sa.column("key", sa.String), sa.column("name", sa.String),
        sa.column("group_key", sa.String), sa.column("book_side", sa.String),
        sa.column("allow_negative_sales", sa.Boolean),
    )
    depts = sa.table(
        _DEPT, sa.column("department_type", sa.String),
        sa.column("is_negative_sales", sa.Boolean),
    )
    starters = sa.table(
        "retail_starter_line", sa.column("type_key", sa.String),
        sa.column("name", sa.String),
    )
    held = {str(k) for (k,) in bind.execute(sa.select(groups.c.key))}
    for key, name, example, order in _FIVE:
        values = dict(name=name, example=example, sort_order=order)
        if key in held:
            bind.execute(groups.update().where(groups.c.key == key).values(**values))
        else:
            bind.execute(groups.insert().values(key=key, **values))
    for kind, group in _BELONGS.items():
        bind.execute(
            types.update().where(types.c.key == kind).values(group_key=group)
        )
    for key in _GONE:
        if not bind.execute(
            sa.select(types.c.key).where(types.c.group_key == key).limit(1)
        ).first():
            bind.execute(groups.delete().where(groups.c.key == key))
    for kind, before, name in _NAMES:
        bind.execute(types.update().where(
            types.c.key == kind, types.c.name == before,
        ).values(name=name))
        bind.execute(starters.update().where(
            starters.c.type_key == kind, starters.c.name == before,
        ).values(name=name))
    out = sa.select(types.c.key).where(types.c.book_side == "out")
    bind.execute(types.update().where(sa.or_(
        types.c.key.in_(("merchandise", "fuel")), types.c.book_side == "out",
    )).values(allow_negative_sales=True))
    bind.execute(depts.update().where(
        depts.c.department_type.in_(out),
    ).values(is_negative_sales=True))


def downgrade() -> None:
    # The words stay: the code before this one reads any group.
    bind = op.get_bind()
    if inspect(bind).has_table(_RATES):
        op.drop_table(_RATES)
    if inspect(bind).has_table(_PAST) and "is_negative_sales" in {
        c["name"] for c in inspect(bind).get_columns(_PAST)
    }:
        with op.batch_alter_table(_PAST) as batch:
            batch.drop_column("is_negative_sales")
    have = {c["name"] for c in inspect(bind).get_columns(_DEPT)}
    with op.batch_alter_table(_DEPT) as batch:
        for name in _NEW_COLUMNS:
            if name in have:
                batch.drop_column(name)
