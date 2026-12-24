"""Pydantic schemas for the monthly P&L read-side."""
from datetime import date, datetime

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MonthlyCustomLine(BaseModel):
    """A store's own P&L category with a figure this month (Monthly
    INVARIANTS "Store categories"), counted in its half of the P&L."""

    model_config = ConfigDict(extra="forbid")

    id: int
    slug: str
    name: str
    section: str
    amount: float
    # A sub-category: the built-in line's field or ``plc_<id>`` it
    # shows under (Setup → Categories). Display only: the line counts
    # on its own, so the totals do not change.
    parent: str = ""
    parent_name: str = ""


class MonthlyReturnedChecks(BaseModel):
    """What the Returned checks line is made of. The line is
    ``written_off - fees``; the rest is shown so a change on Returned
    checks is visible even when it is not profit or loss."""

    model_config = ConfigDict(extra="forbid")

    returned: float
    returned_count: int
    paid_back: float
    fees: float
    written_off: float
    owed: float
    owed_count: int


class MonthlyAutoFigure(BaseModel):
    """What a line fills itself with this month. It is the line's
    figure too, unless the line is in ``own_lines``: then a person's
    own figure counts and this one is shown beside it."""

    model_config = ConfigDict(extra="forbid")

    # A line's field, or ``plc_<id>`` for a store category.
    line: str
    amount: float
    source: Literal["bank", "daily", "returns"]


class MonthlyRow(BaseModel):
    """One MonthlyFinancial row — the per-store, per-month P&L
    breakdown. Keep field names matching the model + legacy
    template so the SPA's table can be a generic key→value loop.
    """

    model_config = ConfigDict(extra="forbid")

    # None for a month nobody has saved yet: the figures are still
    # live from the daily books / bank feed (`saved` is False).
    id: int | None = None
    store_id: int
    year: int
    month: int
    # Income side
    taxable_sales:          float = 0.0
    non_taxable:            float = 0.0
    bill_payment_charge:    float = 0.0
    phone_recargas:         float = 0.0
    boost_mobile:           float = 0.0
    check_cashing_fees:     float = 0.0
    return_check_hold_fees: float = 0.0
    rebates_commissions:    float = 0.0
    mt_commission_in_bank:  float = 0.0
    other_income_1:         float = 0.0
    other_income_2:         float = 0.0
    other_income_3:         float = 0.0
    # Daily-book income with no stored column — read-only, always
    # summed live from the daily book (Monthly/Services/daily_feed).
    # Net of the companies' per-order charges below.
    money_order_fees:       float = 0.0
    # ACH pulls a little off the daily book, accepted in Reconcile
    # (bank-fed, signed, read-only). No stored column.
    ach_differences:        float = 0.0
    # Expense side
    cash_purchases:         float = 0.0
    check_purchases:        float = 0.0
    cash_expenses:          float = 0.0
    check_expenses:         float = 0.0
    cash_payroll:           float = 0.0
    check_payroll:          float = 0.0
    bank_charges_total:     float = 0.0
    credit_card_fees:       float = 0.0
    money_order_rent:       float = 0.0
    emaginenet_tech:        float = 0.0
    irs_payroll_tax:        float = 0.0
    texas_workforce:        float = 0.0
    other_taxes:            float = 0.0
    accounting_charges:     float = 0.0
    return_check_gl:        float = 0.0
    other_expense_1:        float = 0.0
    other_expense_2:        float = 0.0
    other_expense_3:        float = 0.0
    other_expense_4:        float = 0.0
    other_expense_5:        float = 0.0
    over_short:             float = 0.0
    borrowed_money_return:  float = 0.0
    profit_distributed:     float = 0.0
    cash_carry_forward:     float = 0.0
    notes:                  str = ""
    # Computed totals — set by the controller adapter
    total_income:           float = 0.0
    total_expenses:         float = 0.0
    net_profit:             float = 0.0
    # Profit distributed and loans paid back: below net profit.
    taken_out:              float = 0.0
    # Lines whose figure is the bank feed's this month (the value above
    # is its live sum). A plain value sent for one is left out on PUT;
    # a person's own figure goes in `figures`. Empty for stores without
    # bank sync or months with no tagged rows.
    bank_locked:            list[str] = []
    # Every line whose figure comes from the daily books this month
    # (and not the bank), treated like `bank_locked`.
    daily_fed:              list[str] = []
    # The Returned checks line, opened. None = nothing happened.
    returned_checks:        MonthlyReturnedChecks | None = None
    # Every line that fills itself this month, with that figure, and
    # the lines where a person's own figure counts instead (Monthly
    # INVARIANTS "The person's own figure"). Both name a store category
    # by its ``plc_<id>``. Empty on a date range.
    auto_figures:           list[MonthlyAutoFigure] = []
    own_lines:              list[str] = []
    # Distinct days entered in either daily book this month.
    days_entered:           int = 0
    # Days left out of `over_short`: nobody counted the cash (DailyBook
    # Services/cash_count.py).
    uncounted_days:         list[date] = []
    # Money orders counted this month and what the companies charge
    # for them — already taken off `money_order_fees`; for display.
    money_order_count:      int = 0
    money_order_charges:    float = 0.0
    # False until someone saves the month: nothing is stored yet,
    # every figure above is live.
    saved:                  bool = True
    # The store's own categories with a figure this month, already
    # inside the totals (`pl_transactions` only).
    custom_lines:           list[MonthlyCustomLine] = []


class MonthCloseChange(BaseModel):
    """A line that would read differently if the month were open."""

    model_config = ConfigDict(extra="forbid")

    # A line's field, or ``plc_<id>`` with the category's name.
    line: str
    name: str = ""
    was: float
    now: float


class MonthCloseInfo(BaseModel):
    """A closed month (Monthly INVARIANTS "Closing a month")."""

    model_config = ConfigDict(extra="forbid")

    closed_at: datetime
    closed_by: str = ""
    # False = closed with no tally to go by.
    tallied: bool
    changes: list[MonthCloseChange] = []


class MonthCloseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Close a month that cannot be tallied (no bank feed, no count).
    without_tally: bool = False


class MonthReopenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reopened: bool


class ProfitOwnerShare(BaseModel):
    """One owner of the store and their share of the profit."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str = Field(max_length=200)
    percent: float


class ProfitOwnersUpdateRequest(BaseModel):
    """Every owner at once; an empty list takes the split away."""

    model_config = ConfigDict(extra="forbid")

    owners: list[ProfitOwnerShare] = Field(max_length=50)


class ProfitOwnersResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owners: list[ProfitOwnerShare]


class MonthlyResponse(BaseModel):
    """Wrapped single-month payload. `report` is None when no
    row exists for the (year, month) — clients distinguish via
    a 404 at the controller layer."""

    model_config = ConfigDict(extra="forbid")

    report: MonthlyRow
    # The store's own name for each renameable P&L line, keyed by
    # column name. Rides along on the month so the form never has
    # to render "Other expense 1" for a beat before a second
    # request tells it the line is called "Bank Fee".
    labels: dict[str, str] = {}
    # The store has the Transactions tab (`pl_transactions` with
    # `bank_matching`, Services/ledger.py): the page shows the tab and
    # each statement line opens its rows.
    transactions_enabled: bool = False
    # Set while the month is closed: `report` is what it was closed with.
    close: MonthCloseInfo | None = None
    # The month is over and may be closed now.
    can_close: bool = False
    # Who shares the month's profit; None without `profit_split.read`.
    owners: list[ProfitOwnerShare] | None = None


class MonthlyLeftOut(BaseModel):
    """A typed figure of a month the range cuts: it has no day, so the
    range leaves it out (Monthly INVARIANTS "Any date range")."""

    model_config = ConfigDict(extra="forbid")

    line: str
    amount: float
    year: int
    month: int


class MonthlyRangeResponse(BaseModel):
    """`GET /monthly/range`: the P&L for any days. `report` has the
    month page's shape (read-only: `id` null, `saved` false, `year` /
    `month` the range's last day); `whole_months` counts the months
    taken whole."""

    model_config = ConfigDict(extra="forbid")

    report: MonthlyRow
    labels: dict[str, str] = {}
    date_from: date
    date_to: date
    whole_months: int
    left_out: list[MonthlyLeftOut] = []


class MonthlyLineLabelRow(BaseModel):
    """One renameable P&L line, as the categories settings page
    reads it."""

    model_config = ConfigDict(extra="forbid")

    # The MonthlyFinancial column — the identifier, never shown.
    field: str
    # What the operator sees today: their name, or the default.
    label: str
    # The name we ship, so the page can show what resetting gives
    # back and grey out a slot the store has not claimed.
    default_label: str
    # True when the store has renamed this line.
    is_custom: bool
    # "Income" | "Expenses".
    section: str
    # True for the blank-by-design slots (other_income_*,
    # other_expense_*), which stay out of the bank-category picker
    # until they are named.
    is_slot: bool
    # True when a bank rule or transaction can be tagged into this
    # line. False for the sales lines, which the register feeds.
    bank_taggable: bool
    # The store hid it from its pickers (Setup → Categories).
    hidden: bool = False


class MonthlyLabelsResponse(BaseModel):
    """Every renameable P&L line, in the order the form shows
    them."""

    model_config = ConfigDict(extra="forbid")

    lines: list[MonthlyLineLabelRow]


class MonthlyLabelsUpdateRequest(BaseModel):
    """PUT body for /monthly/labels.

    A partial map of column name → the store's name for it. Only
    the lines present are touched; an empty string resets that line
    to its shipped default. An unknown column is a 422 rather than
    a silent no-op, so a stale client cannot fail to save without
    saying so.
    """

    model_config = ConfigDict(extra="forbid")

    labels: dict[str, str] = Field(default_factory=dict)
    # Lines to hide from (True) or show again in (False) the store's
    # pickers. Hide, never delete: months already on a line keep it.
    hidden: dict[str, bool] = Field(default_factory=dict)


class MonthLogged(BaseModel):
    """One (year, month) entry the store has logged."""

    model_config = ConfigDict(extra="forbid")

    year: int
    month: int


class MonthsLoggedResponse(BaseModel):
    """Wrapped list of all (year, month) pairs with rows.
    Sorted newest-first so the SPA can default to the most
    recent."""

    model_config = ConfigDict(extra="forbid")

    months: list[MonthLogged]


class MonthlyUpdateRequest(BaseModel):
    """PUT body for /monthly/{year}/{month}.

    ``figures`` is what the page sends: the lines the person
    changed, any line of the P&L or one of the store's own categories
    (``plc_<id>``). The figure counts whatever fills the line by
    itself; null goes back to the automatic one.

    The plain fields are the older way: a value sent for a line the
    bank or the daily books speak for is left out. The daily books'
    own lines (cash_purchases, cash_expenses, return_check_gl, etc.)
    are not among them.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    figures:                 dict[str, float | None] = Field(
        default_factory=dict, max_length=1000,
    )

    taxable_sales:           float | None = None
    non_taxable:             float | None = None
    bill_payment_charge:     float | None = None
    phone_recargas:          float | None = None
    boost_mobile:            float | None = None
    return_check_hold_fees:  float | None = None
    rebates_commissions:     float | None = None
    mt_commission_in_bank:   float | None = None
    other_income_1:          float | None = None
    other_income_2:          float | None = None
    other_income_3:          float | None = None
    bank_charges_total:      float | None = None
    credit_card_fees:        float | None = None
    money_order_rent:        float | None = None
    emaginenet_tech:         float | None = None
    irs_payroll_tax:         float | None = None
    texas_workforce:         float | None = None
    other_taxes:             float | None = None
    accounting_charges:      float | None = None
    other_expense_1:         float | None = None
    other_expense_2:         float | None = None
    other_expense_3:         float | None = None
    other_expense_4:         float | None = None
    other_expense_5:         float | None = None
    over_short:              float | None = None
    borrowed_money_return:   float | None = None
    profit_distributed:      float | None = None
    cash_carry_forward:      float | None = None
    notes:                   str = ""
