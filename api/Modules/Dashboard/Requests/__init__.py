"""Answer of ``GET /dashboard/summary`` — one shape for everybody.

The route returns the dict its builders make, unchanged; this model
documents it (``response_model=None, responses={200: {"model": …}}``)
and the test suite's response contract proves it on every test
answer. A card that is not the person's (its module is off, or they
lack its box) is null.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── Module blocks ────────────────────────────────────────────────


class TopDepartment(_Strict):
    name: str
    amount: float


class TopDepartments(_Strict):
    date: str
    rows: list[TopDepartment]


class DaySales(_Strict):
    date: str
    amount: float


class RegisterActivityBlock(_Strict):
    date: str
    is_today: bool
    receipts: int
    voided_tickets: int
    refunds: int
    total_rung: float
    fuel_gallons: float
    fuel_sales: float


class HourlyBlock(_Strict):
    current_date: str
    previous_date: str | None
    # Each point's hour, counted from current_date's midnight: -1 is
    # 11 PM the night before, 24 midnight the day after (a register
    # day that crosses midnight). ``current`` / ``previous`` line up
    # with it.
    slots: list[int]
    current: list[float]
    previous: list[float] | None
    current_total: float
    previous_total: float | None


class SalesTrendPoint(_Strict):
    date: str
    amount: float


class SalesBlock(_Strict):
    today: float
    yesterday: float
    month_to_date: float
    d7: float
    d15: float
    d30: float
    trend: list[SalesTrendPoint]
    hourly: HourlyBlock | None


class PurchasesBlock(_Strict):
    today: float
    d7: float
    d15: float
    d30: float
    open_count: int
    open_total: float


class TransferDay(_Strict):
    """One day's sends with one company; none sent, no row."""
    date: str
    company: str
    count: int
    total: float


class TransfersRollup(_Strict):
    today: float
    d7: float
    d15: float
    d30: float


class ClockedInRow(_Strict):
    name: str
    clock_in_at: str | None


class ReceiptRow(_Strict):
    id: int
    transaction_no: str
    register_id: str
    cashier_id: str
    cashier_name: str
    kind: str
    ended_at: str | None
    business_date: str
    total: float
    has_voided_line: bool


# ── The cards ────────────────────────────────────────────────────


# Every card a person can turn on or off (``Customize``).
CardKey = Literal[
    "transfers", "companies", "sales", "todo", "profit", "retail_profit",
    "store_sales", "register", "purchases", "clocked_in", "bank",
    "hourly_sales", "departments", "receipts", "recent_transfers",
    "recent_batches", "today_transfers",
]


class DashboardCards(_Strict):
    """What a person changed on the standard Dashboard: the cards they
    added and the ones they took off. Both empty: the standard one."""
    show: list[CardKey] = Field(max_length=40)
    hide: list[CardKey] = Field(max_length=40)


class ProfitMonth(_Strict):
    year: int
    month: int
    # Null: nothing was entered for that month.
    net_profit: float | None


class ProfitMonthsResponse(_Strict):
    months: list[ProfitMonth]


class DashboardKpis(_Strict):
    total_transfers: int | None
    today_transfers: int | None
    pending_ach: int | None
    today_report_entered: bool | None


class DashboardPLMonth(_Strict):
    """The month's profit on one of the two statements: the Monthly
    P&L's, or the Retail P&L's (its income is then the gross profit)."""
    year: int
    month: int
    total_income: float
    total_expenses: float
    net_profit: float
    days_entered: int
    # Bank rows still to reconcile, on the first of the two cards; null
    # when the person cannot tag bank rows or the store has no bank sync.
    to_reconcile: int | None


class CompanyStat(_Strict):
    company: str
    count: int
    total: float
    fees: float


class DashboardTransferRow(_Strict):
    id: int
    send_date: str
    sender_name: str | None
    company: str | None
    send_amount: float
    status: str | None


class DashboardBatchRow(_Strict):
    id: int
    ach_date: str
    company: str | None
    ach_amount: float
    variance: float
    status: str | None


class DashboardBankAccount(_Strict):
    id: int
    display_name: str | None
    institution_name: str | None
    last4: str | None
    last_balance: float
    last_balance_as_of: str | None


class TodayTransferRow(_Strict):
    id: int
    created_at: str | None
    sender_name: str | None
    company: str | None
    service_type: str
    payment_method: str
    send_amount: float
    fee: float
    recipient_name: str | None
    country: str | None
    confirm_number: str | None
    status: str | None


class TodayTransferTotals(_Strict):
    sent: float
    paid_out: float
    fees: float
    count: int


class DashboardSummaryResponse(_Strict):
    # Read only by a page opened before the one Dashboard (2026-12-30)
    # went live, which would say "Unrecognised role." without it.
    # Nothing reads it now: goes in the next release (BACKLOG).
    view: Literal["overview", "day"]
    today: str
    modules: list[str]
    pl_month: DashboardPLMonth | None
    retail_pl_month: DashboardPLMonth | None
    sales: SalesBlock | None
    # The last day with sales, for someone without ``sales``.
    store_sales: DaySales | None
    top_departments: TopDepartments | None
    # ``register`` is a BaseModel method name, so the field takes it
    # as an alias.
    register_: RegisterActivityBlock | None = Field(alias="register")
    recent_receipts: list[ReceiptRow] | None
    purchases: PurchasesBlock | None
    clocked_in: list[ClockedInRow] | None
    stripe_accounts: list[DashboardBankAccount] | None
    transfers_rollup: TransfersRollup | None
    transfer_days: list[TransferDay] | None
    # Bank rows still to reconcile; null when the person cannot tag bank
    # rows or the store has no bank sync.
    to_reconcile: int | None
    kpis: DashboardKpis
    company_stats: list[CompanyStat] | None
    recent_transfers: list[DashboardTransferRow] | None
    recent_batches: list[DashboardBatchRow] | None
    today_transfers: list[TodayTransferRow] | None
    totals: TodayTransferTotals | None
    # The person's own choice of cards.
    cards: DashboardCards
