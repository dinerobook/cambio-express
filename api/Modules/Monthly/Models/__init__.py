"""Monthly — Models.

* ``MonthlyFinancial`` — one row per (store, year, month). Carries
                          the P&L line items: revenue, purchases,
                          expenses, write-offs, and the over/short +
                          cash-carry adjustments that close the month.
* ``MonthlyLineLabel``  — one row per (store, P&L column) the store
                          has renamed. The store's own name for a
                          P&L line; the column itself never moves.
* ``MonthlyOwnFigure``  — one row per (store, month, line) a person
                          saved a figure of their own for. It counts
                          instead of the automatic one.
* ``MonthClose``        — one row per (store, month) somebody closed:
                          the figures the month keeps from then on.
* ``ProfitOwner``       — one row per owner of a store and the share
                          of the profit that is theirs.
"""
from __future__ import annotations

from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, String, Text,
    UniqueConstraint,
)

from api.Core.Database import Base
from api.Core.Money import DollarView, to_dollars
from api.Core.Clock import utc_now


class MonthlyFinancial(Base):
    __tablename__ = "msb_monthly_financial"
    id                    = Column(Integer, primary_key=True)
    store_id              = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False)
    year                  = Column(Integer, nullable=False)
    month                 = Column(Integer, nullable=False)
    taxable_sales_cents   = Column(BigInteger, default=0)
    non_taxable_cents     = Column(BigInteger, default=0)
    bill_payment_charge_cents = Column(BigInteger, default=0)
    phone_recargas_cents  = Column(BigInteger, default=0)
    boost_mobile_cents    = Column(BigInteger, default=0)
    check_cashing_fees_cents = Column(BigInteger, default=0)
    return_check_hold_fees_cents = Column(BigInteger, default=0)
    rebates_commissions_cents = Column(BigInteger, default=0)
    mt_commission_in_bank_cents = Column(BigInteger, default=0)
    other_income_1_cents  = Column(BigInteger, default=0)
    other_income_2_cents  = Column(BigInteger, default=0)
    other_income_3_cents  = Column(BigInteger, default=0)
    cash_purchases_cents  = Column(BigInteger, default=0)
    check_purchases_cents = Column(BigInteger, default=0)
    cash_expenses_cents   = Column(BigInteger, default=0)
    check_expenses_cents  = Column(BigInteger, default=0)
    cash_payroll_cents    = Column(BigInteger, default=0)
    # Payroll paid by CHECK — daily-derived from
    # DailyReport.payroll_check (which the daily book's own totals
    # deliberately ignore; checks don't move drawer cash).
    check_payroll_cents   = Column(BigInteger, default=0)
    bank_charges_210_cents = Column(BigInteger, default=0)
    bank_charges_230_cents = Column(BigInteger, default=0)
    # Single consolidated bank-charges line, fed by the bank-sync
    # registry. The 210/230 split above is preserved for historic
    # rows but no longer rendered separately on the P&L UI.
    bank_charges_total_cents = Column(BigInteger, default=0)
    credit_card_fees_cents = Column(BigInteger, default=0)
    money_order_rent_cents = Column(BigInteger, default=0)
    emaginenet_tech_cents = Column(BigInteger, default=0)
    irs_payroll_tax_cents = Column(BigInteger, default=0)
    texas_workforce_cents = Column(BigInteger, default=0)
    other_taxes_cents     = Column(BigInteger, default=0)
    accounting_charges_cents = Column(BigInteger, default=0)
    return_check_gl_cents = Column(BigInteger, default=0)
    other_expense_1_cents = Column(BigInteger, default=0)
    other_expense_2_cents = Column(BigInteger, default=0)
    other_expense_3_cents = Column(BigInteger, default=0)
    other_expense_4_cents = Column(BigInteger, default=0)
    other_expense_5_cents = Column(BigInteger, default=0)
    over_short_cents      = Column(BigInteger, default=0)
    borrowed_money_return_cents = Column(BigInteger, default=0)
    profit_distributed_cents = Column(BigInteger, default=0)
    cash_carry_forward_cents = Column(BigInteger, default=0)
    notes                 = Column(Text, default="")
    updated_at            = Column(DateTime, default=utc_now)
    __table_args__ = (UniqueConstraint("store_id", "year", "month"),)

    # Money is stored as INTEGER CENTS (P0-3; see api/Core/Money.py
    # and DailyBook/Models for the pattern).
    taxable_sales = DollarView("taxable_sales_cents")
    non_taxable = DollarView("non_taxable_cents")
    bill_payment_charge = DollarView("bill_payment_charge_cents")
    phone_recargas = DollarView("phone_recargas_cents")
    boost_mobile = DollarView("boost_mobile_cents")
    check_cashing_fees = DollarView("check_cashing_fees_cents")
    return_check_hold_fees = DollarView("return_check_hold_fees_cents")
    rebates_commissions = DollarView("rebates_commissions_cents")
    mt_commission_in_bank = DollarView("mt_commission_in_bank_cents")
    other_income_1 = DollarView("other_income_1_cents")
    other_income_2 = DollarView("other_income_2_cents")
    other_income_3 = DollarView("other_income_3_cents")
    cash_purchases = DollarView("cash_purchases_cents")
    check_purchases = DollarView("check_purchases_cents")
    cash_expenses = DollarView("cash_expenses_cents")
    check_expenses = DollarView("check_expenses_cents")
    cash_payroll = DollarView("cash_payroll_cents")
    check_payroll = DollarView("check_payroll_cents")
    bank_charges_210 = DollarView("bank_charges_210_cents")
    bank_charges_230 = DollarView("bank_charges_230_cents")
    bank_charges_total = DollarView("bank_charges_total_cents")
    credit_card_fees = DollarView("credit_card_fees_cents")
    money_order_rent = DollarView("money_order_rent_cents")
    emaginenet_tech = DollarView("emaginenet_tech_cents")
    irs_payroll_tax = DollarView("irs_payroll_tax_cents")
    texas_workforce = DollarView("texas_workforce_cents")
    other_taxes = DollarView("other_taxes_cents")
    accounting_charges = DollarView("accounting_charges_cents")
    return_check_gl = DollarView("return_check_gl_cents")
    other_expense_1 = DollarView("other_expense_1_cents")
    other_expense_2 = DollarView("other_expense_2_cents")
    other_expense_3 = DollarView("other_expense_3_cents")
    other_expense_4 = DollarView("other_expense_4_cents")
    other_expense_5 = DollarView("other_expense_5_cents")
    over_short = DollarView("over_short_cents")
    borrowed_money_return = DollarView("borrowed_money_return_cents")
    profit_distributed = DollarView("profit_distributed_cents")
    cash_carry_forward = DollarView("cash_carry_forward_cents")

    @property
    def total_revenue_cents(self) -> int:
        return int(sum(int(v or 0) for v in [
            self.taxable_sales_cents, self.non_taxable_cents,
            self.bill_payment_charge_cents, self.phone_recargas_cents,
            self.boost_mobile_cents, self.check_cashing_fees_cents,
            self.return_check_hold_fees_cents,
            self.rebates_commissions_cents,
            self.mt_commission_in_bank_cents, self.other_income_1_cents,
            self.other_income_2_cents, self.other_income_3_cents,
        ]))

    @property
    def total_revenue(self) -> float:
        return to_dollars(self.total_revenue_cents)

    @property
    def total_purchases_cents(self) -> int:
        return int(self.cash_purchases_cents or 0) + int(
            self.check_purchases_cents or 0)

    @property
    def total_purchases(self) -> float:
        return to_dollars(self.total_purchases_cents)

    @property
    def total_expenses_cents(self) -> int:
        return int(sum(int(v or 0) for v in [
            self.cash_expenses_cents, self.check_expenses_cents,
            self.cash_payroll_cents, self.check_payroll_cents,
            self.bank_charges_210_cents, self.bank_charges_230_cents,
            self.credit_card_fees_cents, self.money_order_rent_cents,
            self.emaginenet_tech_cents, self.irs_payroll_tax_cents,
            self.texas_workforce_cents, self.other_taxes_cents,
            self.accounting_charges_cents, self.return_check_gl_cents,
            self.other_expense_1_cents, self.other_expense_2_cents,
            self.other_expense_3_cents, self.other_expense_4_cents,
            self.other_expense_5_cents,
        ]))

    @property
    def total_expenses(self) -> float:
        return to_dollars(self.total_expenses_cents)

    @property
    def net_income_cents(self) -> int:
        return int(
            self.total_revenue_cents - self.total_purchases_cents
            - self.total_expenses_cents + int(self.over_short_cents or 0)
        )

    @property
    def net_income(self) -> float:
        return to_dollars(self.net_income_cents)


class MonthlyLineLabel(Base):
    """What one store calls one P&L line.

    The monthly P&L is a fixed set of columns — ``credit_card_fees``,
    ``other_expense_1``, and so on — and those columns are what the
    totals, the bank feed and the tax export are built on. A store
    that wants a category we did not ship ("Bank Fee", "Lottery
    commission") is really asking for a NAME, not a new column: the
    five ``other_expense_*`` and three ``other_income_*`` columns
    exist precisely to be claimed.

    So this table is a display layer and nothing more. ``field`` is
    the immutable ``MonthlyFinancial`` column name — the identifier
    every rule, tag and export already points at — and ``label`` is
    the mutable thing the operator reads. Renaming a line never
    moves money, never invalidates a bank rule, and never touches a
    historical month: last year's numbers stay in the same column,
    they just answer to a different name. (Same slug /
    ``display_name`` split as the TV display catalogs.)

    An absent row, or an empty ``label``, means "use the shipped
    default" — see ``Services/labels.py``, which owns the default
    names and the list of columns a store may rename.
    """

    __tablename__ = "msb_monthly_line_label"
    __table_args__ = (
        UniqueConstraint("store_id", "field", name="uq_monthly_line_label"),
    )
    id         = Column(Integer, primary_key=True)
    store_id   = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    # A MonthlyFinancial column name (dollar-view name, not the
    # `_cents` storage column) — validated against
    # RENAMEABLE_MONTHLY_FIELDS before it is written.
    field      = Column(String(40), nullable=False)
    label      = Column(String(60), nullable=False, default="")
    # The store hid this line from its pickers (Setup → Categories:
    # hide, never delete). A month with money on it still shows it.
    hidden_at  = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)


class MonthlyPLCategory(Base):
    """A P&L category the store made itself ("Ice", "Lottery
    commission"), beyond the shipped lines — as many as it likes
    (owner, 2026-11-27). Only with the Transactions tab on
    (`pl_transactions`); Monthly INVARIANTS "Store categories".

    A bank row is put on it with the category's own slug,
    ``plc_<id>`` (``slug``), so the store's name can change freely:
    the id is the identity, the name is decoration — the same split
    as ``MonthlyLineLabel``. Archiving hides it from the picker; the
    rows already on it keep counting.
    """

    __tablename__ = "msb_monthly_pl_category"
    id          = Column(Integer, primary_key=True)
    store_id    = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    name        = Column(String(60), nullable=False)
    # "income" | "expense" — which half of the P&L it counts in.
    section     = Column(String(10), nullable=False, default="expense")
    # A sub-category: the built-in line's field ("rent") or the store
    # category's ``plc_<id>`` it sits under (two levels only; same
    # section as its parent). NULL = top level. The P&L shows it under
    # its parent; it still counts as its own line, so the totals are
    # exactly what they were.
    parent      = Column(String(40), nullable=True)
    archived_at = Column(DateTime, nullable=True)
    created_at  = Column(DateTime, default=utc_now)
    updated_at  = Column(DateTime, default=utc_now, onupdate=utc_now)

    @property
    def slug(self) -> str:
        return f"plc_{self.id}"


class MonthlyOwnFigure(Base):
    """The figure a person saved for one line of one month. It counts
    instead of whatever the bank, the daily books or the returned
    checks fill that line with, also when more arrives later (owner,
    2026-12-22: "auto fill ho jaye; garbar ho toh change kar ke save").
    No row = the line reads as it always did. ``Services/own_figures``
    is the only writer; Monthly INVARIANTS "The person's own figure".
    """

    __tablename__ = "msb_monthly_own_figure"
    __table_args__ = (
        UniqueConstraint(
            "store_id", "year", "month", "line", name="uq_monthly_own_figure",
        ),
    )
    id           = Column(Integer, primary_key=True)
    store_id     = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    year         = Column(Integer, nullable=False)
    month        = Column(Integer, nullable=False)
    # A P&L line's field ("other_taxes", "cash_expenses") or one of the
    # store's own categories (``plc_<id>``).
    line         = Column(String(60), nullable=False)
    amount_cents = Column(BigInteger, nullable=False)
    updated_at   = Column(DateTime, default=utc_now, onupdate=utc_now)
    updated_by   = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)


class MonthClose(Base):
    """A closed month: its P&L as it stood, kept whatever changes under
    it later (owner, 2026-12-23). Reopening deletes the row; the audit
    log keeps who closed and reopened it. ``Services/closing.py`` is the
    only writer; Monthly INVARIANTS "Closing a month".
    """

    __tablename__ = "msb_month_close"
    __table_args__ = (
        UniqueConstraint("store_id", "year", "month", name="uq_month_close"),
    )
    id        = Column(Integer, primary_key=True)
    store_id  = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    year      = Column(Integer, nullable=False)
    month     = Column(Integer, nullable=False)
    # {"lines": {field: cents}, "custom": [{id, slug, name, section,
    # parent, parent_name, cents}], "owners": [[name, share_bp]]}: every
    # line with a figure, and the owners' shares that day.
    figures   = Column(JSON, nullable=False)
    # It tallied to the cent; False = closed with no tally to go by
    # (no bank feed).
    tallied   = Column(Boolean, nullable=False)
    closed_at = Column(DateTime, nullable=False, default=utc_now)
    closed_by = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)


class ProfitOwner(Base):
    """One owner of the store and their share of the profit (owner,
    2026-12-23: each store sets up its own). A store's shares add up to
    100%; ``Services/profit_split.py`` saves them together.
    """

    __tablename__ = "msb_profit_owner"
    id       = Column(Integer, primary_key=True)
    store_id = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    name     = Column(String(60), nullable=False)
    # Hundredths of a percent: 33.33% is 3333, the whole is 10000.
    share_bp = Column(Integer, nullable=False)
    position = Column(Integer, nullable=False, default=0)


class CategoryTemplate(Base):
    """One starting P&L category for a kind of business, kept by the
    superadmin (System → Starting categories; owner, 2026-12-18). A
    store picks one or more business types on Setup → Categories and
    gets each type's categories as its own (``MonthlyPLCategory``
    rows), once: changing the list later changes no store.

    ``parent`` is "" at the top level, else a built-in P&L line's field
    ("rebates_commissions") or another template's ``name`` of the same
    type: then it is a sub-category, in its parent's half.
    """

    __tablename__ = "msb_category_template"
    id            = Column(Integer, primary_key=True)
    # msb | cstore | gas_station | grocery (starter_categories.TYPES).
    business_type = Column(String(20), nullable=False, index=True)
    section       = Column(String(10), nullable=False)
    name          = Column(String(60), nullable=False)
    parent        = Column(String(60), nullable=False, default="", server_default="")
    position      = Column(Integer, nullable=False, default=0, server_default="0")
    created_at    = Column(DateTime, default=utc_now)
    updated_at    = Column(DateTime, default=utc_now, onupdate=utc_now)


__all__ = [
    "CategoryTemplate", "MonthClose", "MonthlyFinancial", "MonthlyLineLabel",
    "MonthlyOwnFigure", "MonthlyPLCategory", "ProfitOwner",
]
