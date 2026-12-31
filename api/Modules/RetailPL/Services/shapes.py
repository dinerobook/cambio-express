"""RetailPL — the statement's shapes. No reads here."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


class RetailPLError(ValueError):
    """A request the page refuses (422)."""


class ChangedMeanwhile(ValueError):
    """Somebody saved it since the person opened it (409)."""


@dataclass
class Line:
    # A Daily book line, a category's slug, or a source's own word
    # ("goods", "invoices", "store_use", "lottery_commission",
    # "fuel_card_fees").
    key: str
    name: str               # the store's word; "" for a source's own
    amount_cents: int
    # book | invoices | bank | typed (the Expenses tab) | lottery | fuel
    # | estimate
    source: str
    count: int = 0
    # The automatic figure, when a person changed it (figures.py).
    auto_cents: int | None = None


@dataclass
class LeftOut:
    """Money the statement does not count, and why."""
    key: str
    name: str
    amount_cents: int
    # derived | commission | subtotal | carried: Daily book lines.
    # paid_from_register | to_verify: vendor invoices.
    # fuel_invoices | lottery_line | typed | choice:
    # bank rows and typed money the books already hold.
    # real_commission: an estimate the real figure replaced.
    # changed: a figure a person changed whose automatic line is gone.
    # money_services: a bank row still on a name of the money services,
    # at a store that has them switched off.
    # monthly_pl: bank charges typed at a store that has them on.
    # no_name: typed on a name that is not one of the store's.
    reason: str
    # A bank category the store itself took off: it may count it again.
    bank: bool = False


@dataclass
class FuelGradeTotal:
    name: str
    gallons: float = 0.0
    sales_cents: int = 0
    cost_cents: int = 0
    # The part sold with no cost known.
    no_cost_gallons: float = 0.0


@dataclass
class FuelPart:
    gallons: float = 0.0
    sales_cents: int = 0
    # Sales of fuel whose cost nobody knows: shown, taken off.
    no_cost_sales_cents: int = 0
    no_cost_gallons: float = 0.0
    # The gallons sold at what they cost.
    cost_cents: int = 0
    # A month without fuel invoices: what was paid for fuel instead,
    # typed here or on the bank.
    bought_cents: int = 0
    # A month shown here takes its cost from the fuel invoices, so it
    # takes no typed fuel bill.
    has_invoices: bool = False
    # The automatic cost of the fuel, when a person changed it.
    auto_cost_cents: int | None = None
    over_short_gallons: float = 0.0
    over_short_cents: int = 0
    grades: list[FuelGradeTotal] = field(default_factory=list)

    @property
    def profit_cents(self) -> int:
        return (
            self.sales_cents - self.no_cost_sales_cents - self.cost_cents
            - self.bought_cents + self.over_short_cents
        )


@dataclass
class DayAmount:
    day: date
    name: str
    gallons: float = 0.0
    amount_cents: int = 0


@dataclass
class NamedLine:
    key: str
    name: str


@dataclass
class Checks:
    """What may change the figure, said calmly. Nothing here is a
    task a store must do: reconciling is optional."""
    # The register reported these days; no Daily book sheet holds them.
    register_days_not_in_book: list[date] = field(default_factory=list)
    # Days with sales and no closing cash, at a store that does count:
    # their over / short is not a loss, so it is not counted.
    days_not_closed: list[date] = field(default_factory=list)
    # Daily book fuel sales that are not the Fuel book's (amount = the
    # Daily book's minus the Fuel book's).
    fuel_days_differ: list[DayAmount] = field(default_factory=list)
    fuel_below_empty: list[str] = field(default_factory=list)
    fuel_big_sticks: list[DayAmount] = field(default_factory=list)
    # Days nobody knows the gallons sold of, between two sticks: that
    # tank's over / short is not counted.
    fuel_sold_missing: list[DayAmount] = field(default_factory=list)
    # Days whose Cash purchases come to something else than the Daily
    # book's box holds (amount = what is counted here minus the box): a
    # locked day, or one with cash invoices from before the box followed
    # them.
    cash_days_differ: list[DayAmount] = field(default_factory=list)
    # Grades sold with no tank to come out of: not set up, or a blend
    # with no mix. No tank has an over / short while they are.
    fuel_not_set_up: list[str] = field(default_factory=list)
    # Lines counted as sales that hold money the store only passes on
    # (lottery, money orders).
    pass_through_in_sales: list[NamedLine] = field(default_factory=list)
    # Store sales and no cost of goods from anywhere: the profit shown
    # is the whole sale.
    no_goods_cost: bool = False
    # Bank rows with no category yet: not counted.
    bank_rows_without_category: int = 0


@dataclass
class RetailPL:
    d_from: date
    d_to: date
    days: int = 0
    days_in_book: int = 0
    sales: list[Line] = field(default_factory=list)
    cost: list[Line] = field(default_factory=list)
    fuel: FuelPart | None = None
    other_income: list[Line] = field(default_factory=list)
    expenses: list[Line] = field(default_factory=list)
    # The cash was counted on at least one day.
    cash_counted: bool = False
    cash_over_short_cents: int = 0
    left_out: list[LeftOut] = field(default_factory=list)
    checks: Checks = field(default_factory=Checks)
    # Never shown: day → (the lottery's estimate, how much of it the
    # real commission replaced), for a figure a person changed.
    lottery_days: dict[date, tuple[int, int]] = field(default_factory=dict)

    @property
    def sales_cents(self) -> int:
        return _total(self.sales)

    @property
    def cost_cents(self) -> int:
        return _total(self.cost)

    @property
    def store_profit_cents(self) -> int:
        return self.sales_cents - self.cost_cents

    @property
    def fuel_profit_cents(self) -> int:
        return self.fuel.profit_cents if self.fuel is not None else 0

    @property
    def other_income_cents(self) -> int:
        return _total(self.other_income)

    @property
    def gross_profit_cents(self) -> int:
        return (
            self.store_profit_cents + self.fuel_profit_cents
            + self.other_income_cents
        )

    @property
    def expenses_cents(self) -> int:
        return _total(self.expenses)

    @property
    def net_profit_cents(self) -> int:
        return (
            self.gross_profit_cents - self.expenses_cents
            + self.cash_over_short_cents
        )


def _total(lines: list[Line]) -> int:
    return sum(line.amount_cents for line in lines)


__all__ = [
    "ChangedMeanwhile", "Checks", "DayAmount", "FuelGradeTotal", "FuelPart", "LeftOut", "Line",
    "NamedLine", "RetailPL", "RetailPLError",
]
