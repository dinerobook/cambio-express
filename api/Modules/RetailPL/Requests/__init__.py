"""RetailPL — request and response shapes. Money is integer cents."""
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LineSource = Literal["book", "invoices", "bank", "typed", "fuel", "estimate"]
LeftOutReason = Literal[
    "derived", "subtotal", "carried", "fuel_invoices",
    "lottery_line", "typed", "choice", "paid_from_register",
    "to_verify", "changed", "real_commission",
]
EntrySection = Literal["cost", "fuel", "income", "expense"]


class _Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RetailPLLine(_Shape):
    # A Daily book line's key, a category's slug, or a source's own
    # word ("goods", "invoices", "store_use", "lottery_commission",
    # "fuel_card_fees").
    key: str
    # The name the store gave it; empty for a source's own line.
    name: str
    amount_cents: int
    source: LineSource
    count: int
    # The automatic figure, when a person changed this one.
    auto_cents: int | None


class RetailPLLeftOut(_Shape):
    key: str
    name: str
    amount_cents: int
    reason: LeftOutReason
    # A bank category the store took off: it may count it again.
    bank: bool


class RetailPLFuelGrade(_Shape):
    name: str
    gallons: float
    sales_cents: int
    cost_cents: int
    no_cost_gallons: float


class RetailPLFuel(_Shape):
    gallons: float
    sales_cents: int
    # The sales of fuel nobody typed a cost for: taken off.
    no_cost_sales_cents: int
    no_cost_gallons: float
    cost_cents: int
    # Months without fuel invoices: what was paid for fuel.
    bought_cents: int
    # A month shown takes its cost from the fuel invoices: it takes no
    # typed fuel bill.
    has_invoices: bool
    # The automatic cost of the fuel, when a person changed it.
    auto_cost_cents: int | None
    over_short_gallons: float
    over_short_cents: int
    profit_cents: int
    grades: list[RetailPLFuelGrade]


class RetailPLDayAmount(_Shape):
    day: str
    name: str
    gallons: float
    amount_cents: int


class RetailPLNamedLine(_Shape):
    key: str
    name: str


class RetailPLChecks(_Shape):
    register_days_not_in_book: list[str]
    days_not_closed: list[str]
    fuel_days_differ: list[RetailPLDayAmount]
    fuel_below_empty: list[str]
    fuel_big_sticks: list[RetailPLDayAmount]
    fuel_sold_missing: list[RetailPLDayAmount]
    # Days counted with other Cash purchases than the Daily book's box
    # holds (a locked day whose cash invoices came or went since).
    cash_days_differ: list[RetailPLDayAmount]
    fuel_not_set_up: list[str]
    pass_through_in_sales: list[RetailPLNamedLine]
    no_goods_cost: bool
    bank_on_monthly: bool
    bank_rows_without_category: int


class RetailPLResponse(_Shape):
    d_from: str
    d_to: str
    days: int
    days_in_book: int
    sales: list[RetailPLLine]
    cost: list[RetailPLLine]
    fuel: RetailPLFuel | None
    other_income: list[RetailPLLine]
    expenses: list[RetailPLLine]
    sales_cents: int
    cost_cents: int
    store_profit_cents: int
    fuel_profit_cents: int
    other_income_cents: int
    gross_profit_cents: int
    expenses_cents: int
    # The closing cash was typed on at least one day.
    cash_counted: bool
    cash_over_short_cents: int
    net_profit_cents: int
    left_out: list[RetailPLLeftOut]
    checks: RetailPLChecks


class RetailPLOption(_Shape):
    slug: str
    # Empty for the page's own three: goods, fuel, lottery.
    name: str
    section: EntrySection


class RetailPLEntryRow(_Shape):
    id: int
    day: str
    slug: str
    name: str
    amount_cents: int
    note: str


class RetailPLEntriesResponse(_Shape):
    rows: list[RetailPLEntryRow]
    options: list[RetailPLOption]


class RetailPLEntryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: dt.date
    # A kind or category, or "new_expense" / "new_income" with the name
    # of one the store does not have yet.
    slug: str = Field(min_length=1, max_length=60)
    new_name: str | None = Field(default=None, max_length=60)
    amount_cents: int
    note: str = Field(default="", max_length=200)


class RetailPLFigureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Any day of the month.
    month: dt.date
    # The line's key, or "fuel_cost".
    key: str = Field(min_length=1, max_length=60)
    # None goes back to the automatic figure.
    amount_cents: int | None


class RetailPLBankLineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    counted: bool
