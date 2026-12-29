"""drop the columns and tables earlier removals left behind

The owner (2026-12-28): what was taken out of the app is taken out of
its database too. Each of these was left in place when its code went,
because the server of the release before still named it while the new one
started. That release is gone, and no model maps any of them:

* ``tenancy_user``: the four switches of two alerts that were never sent
  (high variance, store offline), out of the model since 2026-12-11.
* ``retail_store_daily_entry``: the 45 money and 6 count columns of the
  lines the Retail Daily book had until 2026-12-10. Revision
  ``e7a2c9d4b6f1`` emptied them; their register figures in
  ``retail_store_daily_entry_original`` went with it. ``fuel_gallons``
  is not one of them and stays.
* ``retail_purchase_invoice_line``: ``shelf_units`` and
  ``came_after_count_at``, read for the last time by ``a4f7c2e9d1b6``.
* The four ``retail_lottery_*`` tables of the Lottery page, removed on
  2026-12-25. Only the clean-up of expired stores still named them: its
  daily job, and the superadmin's "what would be deleted" button on
  Billing. No sign-in, page or register upload ever read them.

* The switch of the owner overview, ``multi_store_owner``, out of the
  registry since 2026-12-04: a switch only the database knows is still
  listed on the superadmin's store page, and this one does nothing. Its
  row goes, with what any store had said about it. So do the boxes of
  the ``owner`` role itself (``casbin_rule``), a role no login has had
  since that day.

The downgrade makes every column and table again, empty; those rows
stay gone.

Idempotent. A migration never imports application code.

Revision ID: c3f9e1b7d5a2
Revises: a4f7c2e9d1b6
Create Date: 2026-12-28 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c3f9e1b7d5a2'
down_revision: Union[str, None] = 'a4f7c2e9d1b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_USER = "tenancy_user"
_ENTRY = "retail_store_daily_entry"
_INVOICE_LINE = "retail_purchase_invoice_line"

_ALERT_SWITCHES = (
    "notify_high_variance", "notify_high_variance_push",
    "notify_store_offline", "notify_store_offline_push",
)
_MONEY = (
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
_COUNTS = (
    "money_order_count", "money_transfer_count", "bill_pay_count",
    "coupon_count", "atm_withdrawal_count", "atm_rejected_count",
)
# table -> (column, value) of the rows that go.
_ROWS = (
    ("billing_store_feature_override", "flag_key", "multi_store_owner"),
    ("billing_feature_flag", "key", "multi_store_owner"),
    ("casbin_rule", "v0", "owner"),
)
# Children first.
_TABLES = (
    "retail_lottery_day_sheet", "retail_lottery_day_count",
    "retail_lottery_pack", "retail_lottery_game",
)


def _retired() -> dict[str, list[sa.Column]]:
    """The columns that go, as they were made."""
    return {
        _USER: [
            sa.Column(name, sa.Boolean(), nullable=True)
            for name in _ALERT_SWITCHES
        ],
        _ENTRY: [
            sa.Column(
                f"{key}_cents", sa.BigInteger(), nullable=False,
                server_default="0",
            )
            for key in _MONEY
        ] + [
            sa.Column(key, sa.Integer(), nullable=False, server_default="0")
            for key in _COUNTS
        ],
        _INVOICE_LINE: [
            sa.Column("came_after_count_at", sa.DateTime(), nullable=True),
            sa.Column("shelf_units", sa.Integer(), nullable=True),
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
    insp = inspect(op.get_bind())
    for table in _TABLES:
        if insp.has_table(table):
            op.drop_table(table)
    for table, column, value in _ROWS:
        if insp.has_table(table):
            rows = sa.table(table, sa.column(column))
            op.execute(sa.delete(rows).where(rows.c[column] == value))


def downgrade() -> None:
    for table, columns in _retired().items():
        have = _columns(table)
        if have:
            for column in columns:
                if column.name not in have:
                    op.add_column(table, column)
    if not inspect(op.get_bind()).has_table("retail_lottery_game"):
        _lottery_tables()


def _lottery_tables() -> None:
    def cents(name: str) -> sa.Column:
        return sa.Column(
            name, sa.BigInteger(), nullable=False, server_default="0",
        )

    def link(name: str, target: str, nullable: bool = False) -> sa.Column:
        return sa.Column(
            name, sa.Integer(), sa.ForeignKey(f"{target}.id"), nullable=nullable,
        )

    op.create_table(
        "retail_lottery_game",
        sa.Column("id", sa.Integer(), primary_key=True),
        link("store_id", "tenancy_store"),
        sa.Column("game_number", sa.String(20), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        cents("ticket_price_cents"),
        sa.Column("tickets_per_pack", sa.Integer(), nullable=False,
                  server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False,
                  server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("store_id", "game_number"),
    )
    op.create_table(
        "retail_lottery_pack",
        sa.Column("id", sa.Integer(), primary_key=True),
        link("store_id", "tenancy_store"),
        link("game_id", "retail_lottery_game"),
        sa.Column("pack_number", sa.String(40), nullable=False),
        sa.Column("status", sa.String(16), nullable=False,
                  server_default="received"),
        sa.Column("bin_number", sa.String(10), server_default=""),
        sa.Column("received_on", sa.Date(), nullable=True),
        sa.Column("activated_on", sa.Date(), nullable=True),
        sa.Column("settled_on", sa.Date(), nullable=True),
        sa.Column("opening_ticket", sa.Integer(), nullable=False,
                  server_default="0"),
        link("created_by", "tenancy_user", nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("store_id", "game_id", "pack_number"),
    )
    op.create_table(
        "retail_lottery_day_count",
        sa.Column("id", sa.Integer(), primary_key=True),
        link("store_id", "tenancy_store"),
        sa.Column("report_date", sa.Date(), nullable=False),
        link("pack_id", "retail_lottery_pack"),
        sa.Column("closing_ticket", sa.Integer(), nullable=False),
        link("created_by", "tenancy_user", nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("store_id", "report_date", "pack_id"),
    )
    op.create_table(
        "retail_lottery_day_sheet",
        sa.Column("id", sa.Integer(), primary_key=True),
        link("store_id", "tenancy_store"),
        sa.Column("day", sa.Date(), nullable=False),
        cents("online_sales_cents"),
        cents("net_cashes_cents"),
        cents("inst_cashes_cents"),
        cents("settlements_cents"),
        sa.Column("settlements_register_cents", sa.BigInteger(), nullable=True),
        cents("adjustments_cents"),
        cents("commissions_cents"),
        link("updated_by", "tenancy_user", nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("register_codes", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "store_id", "day", name="uq_retail_lottery_day_sheet_day",
        ),
    )
    for table, column in (
        ("retail_lottery_game", "store_id"),
        ("retail_lottery_pack", "store_id"),
        ("retail_lottery_pack", "game_id"),
        ("retail_lottery_day_count", "store_id"),
        ("retail_lottery_day_count", "pack_id"),
        ("retail_lottery_day_sheet", "store_id"),
    ):
        op.create_index(f"ix_{table}_{column}", table, [column])
