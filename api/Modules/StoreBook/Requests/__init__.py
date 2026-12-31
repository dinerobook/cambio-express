"""StoreBook — Requests.

Money crosses the wire in CENTS, like every other ledger endpoint.
The field list itself is not enumerated in the schema: it lives in
``FIELD_GROUPS`` on the model and is validated in the Service, so
adding a line to the sheet doesn't mean editing a Pydantic model
too (and can't half-land in one place but not the other).
"""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


# No store's day is near these; past them the database cannot hold it.
Cents = Annotated[int, Field(ge=-10**12, le=10**12)]


class StoreBookFieldSpec(BaseModel):
    """One input on the sheet."""
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    # Never switched off (Opening balance, Closing cash).
    always_on: bool = False
    # Off until the store switches it on.
    default_off: bool = False
    # False: shown, never added into the column total.
    in_total: bool = True
    # Worked out from other lines (a formula, a carried figure): shown,
    # never typed.
    worked: bool = False


class StoreBookSectionSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    fields: list[StoreBookFieldSpec]


class StoreBookColumnSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    column: str
    label: str
    sections: list[StoreBookSectionSpec]


class StoreBookTotals(BaseModel):
    """The three running column totals plus the variance between
    two of them — the number the sheet exists to produce."""
    model_config = ConfigDict(extra="forbid")

    sales_cents: int
    tenders_cents: int
    deposit_cents: int
    over_short_cents: int


class StoreBookRegisterItem(BaseModel):
    """Something the register reported that sits on no line: a
    department number the store has not set up, a department whose
    type has no line, a payment type the book does not know, or a line
    the store switched off (`code` its key)."""
    model_config = ConfigDict(extra="forbid")

    kind: Literal["department", "payment_type", "line"]
    code: str
    name: str
    amount_cents: int


class StoreBookSalesCheck(BaseModel):
    """One day's sales two ways (owner, 2026-12-16, S4): the pre-tax
    sales of the day's transactions that count toward sales, and the
    register day close's own sales figure for the same date. Sent only
    when both exist."""
    model_config = ConfigDict(extra="forbid")

    entry_date: str
    transactions_cents: int
    register_cents: int


class StoreBookCardBrand(BaseModel):
    """One card brand on one Daily book line: what the day's counted
    transactions took on it. `name` is "" for `unknown` (no brand
    sent); a brand the app does not know is `other`, named as the
    register sent it."""
    model_config = ConfigDict(extra="forbid")

    group: Literal[
        "visa", "mastercard", "discover", "amex", "debit", "fleet", "ebt",
        "gift", "other", "unknown",
    ]
    name: str
    amount_cents: int
    count: int


class StoreBookCardBrandList(BaseModel):
    """A card line (Cards, Gas POS cards) by brand, read-only (P5).
    `register_cents` is the register's figure for the line (null when
    the day close is not ready); `difference_cents` = the brands' total
    less it (null with no register figure)."""
    model_config = ConfigDict(extra="forbid")

    line: Literal["cards", "gas_pos_cards"]
    rows: list[StoreBookCardBrand]
    total_cents: int
    register_cents: int | None
    difference_cents: int | None


class StoreBookRegisterDay(BaseModel):
    """The register's day close for this day, for a store that has
    the register feed switched on.

    `pending` means the register holds figures this sheet has not
    taken yet; the page takes them (POST …/register) when the person
    may edit and the day is open. `received_at` is naive UTC like every
    API timestamp; `period_*` are the register's own clock, as written.
    """
    model_config = ConfigDict(extra="forbid")

    has_data: bool
    ready: bool
    pending: bool
    # "" | "waiting" | "shifts" | "departments" | "tax_split"
    problem: str
    period_start: str | None
    period_end: str | None
    received_at: str | None
    unmapped: list[StoreBookRegisterItem]
    unplaced: list[StoreBookRegisterItem]
    # The lines the register fills for this store: each shows the
    # register's figure under its box, 0.00 when nothing came.
    lines: list[str]
    # Taxable / Non tax as the merchandise departments add up (by their
    # taxable setup), keyed by line; shown on a button, never put on
    # the sheet, which keeps the tax report's split. Empty when the day
    # is not split by the tax report.
    department_split: dict[str, int]
    # How many register closes are filed under this day (the date that
    # holds most of each close's time). More than one means a close was
    # skipped and two landed on one day: added together, flagged.
    period_count: int
    # The day's transactions beside the day close (S4); null unless
    # both exist.
    sales_check: StoreBookSalesCheck | None
    # Cards and Gas POS cards by brand, from the transactions (P5).
    card_brands: list[StoreBookCardBrandList]
    # The Chevron Rewards discount on the day's transactions, as a plus
    # figure: what Chevron owes back (P8). In no total.
    chevron_rewards_cents: int


class StoreBookPreviousClosing(BaseModel):
    """The closing cash counted on the store's previous sheet."""
    model_config = ConfigDict(extra="forbid")

    entry_date: str
    cents: int


class StoreBookCashInvoices(BaseModel):
    """The vendor invoices paid from the register's cash that day, and
    the box they stand under: Cash purchases, or the deleted field that
    is that line on this day."""
    model_config = ConfigDict(extra="forbid")

    cents: int
    count: int
    line: str


class StoreBookDayResponse(BaseModel):
    """One day's sheet.

    `values` is keyed by field key; `originals` holds
    only the fields an import supplied, so the SPA renders the
    register's figure exactly where there is one. `register_day` is null
    for a store without the register feed.
    """
    model_config = ConfigDict(extra="forbid")

    entry_date: str
    store_id: int
    values: dict[str, int]
    # Only for a page left open from before the gallons box went
    # (2026-12-28): its code reads this and breaks without it. The one
    # key is always 0; goes with ``StoreBookUpdateRequest.counts``.
    counts: dict[str, float] = Field(
        default_factory=lambda: {"fuel_gallons": 0.0},
    )
    originals: dict[str, int]
    # The boxes a person typed 0 in: shown as 0.00, not as empty.
    typed_zeros: list[str]
    totals: StoreBookTotals
    notes: str
    is_locked: bool
    locked_at: str | None
    # The layout, served with the data so the page can't hold a
    # stale copy of the field list.
    layout: list[StoreBookColumnSpec]
    register_day: StoreBookRegisterDay | None
    # Shown under Opening balance for the person to take; never put in
    # the box by itself. Null when the sheet before has no closing cash.
    previous_closing: StoreBookPreviousClosing | None
    # Shown under Cash purchases, as they are today (also on a locked
    # day). Null when there is none.
    cash_invoices: StoreBookCashInvoices | None


class StoreBookUpdateRequest(BaseModel):
    """Partial update — only the fields the operator touched.

    Unknown keys are rejected by the Service rather than dropped
    here, so a typo surfaces as an error instead of a save that
    silently discarded a number.

    ``null`` = the box was left empty: it takes the register's figure
    when there is one (owner, 2026-12-24), Cash purchases the vendors'
    cash invoices too. 0 is a number a person typed.
    """
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    values: dict[str, Cents | None] | None = None
    # A page left open from before the gallons box went (2026-12-28)
    # sends its gallons with the fuel money: taken so that the money
    # saves, and used for nothing. BACKLOG says when this goes.
    counts: dict[Literal["fuel_gallons"], float | None] | None = None
    notes: str | None = Field(None, max_length=2000)


class StoreBookLockRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    locked: bool


class StoreBookRestoreRequest(BaseModel):
    """Take the register's number back for one field."""
    model_config = ConfigDict(extra="forbid")

    field_key: str = Field(..., min_length=1, max_length=40)


class StoreBookMonthRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_date: str
    # What was sold (the lines the Retail P&L counts as sales); the
    # whole In column has opening cash and tax in it too.
    sales_cents: int
    over_short_cents: int
    is_locked: bool


class StoreBookMonthResponse(BaseModel):
    """Calendar month: one row per day that has a sheet, plus the
    month's rolled-up totals for the header cards."""
    model_config = ConfigDict(extra="forbid")

    year: int
    month: int
    rows: list[StoreBookMonthRow]
    # Days whose transactions and register day close both exist, each
    # with both sales figures (S4): the calendar marks them ✓ or ✗.
    sales_checks: list[StoreBookSalesCheck]
    total_sales_cents: int
    total_fuel_cents: int


# ── Chart of accounts ──────────────────────────────────────


class StoreBookAccountDepartment(BaseModel):
    """One register department on the Chart of accounts page.

    `line` is a daily book money line, or `merchandise` (its sales
    stay in the register's tax report split) or `none` (on no line).
    `effect` is 1 to add the department's sales to the line and -1 to
    subtract them. `default_*` is what the department's type says;
    `last_amount_cents` is what it sold on the latest day close, net
    (null when it did not appear on it). `discount_line` /
    `refund_line` are the lines its discounts (with promotions) and its
    refunds go to, null = left in its sales; `last_discount_cents` /
    `last_refund_cents` are those figures on the latest close, as the
    register signs them (minus).
    """
    model_config = ConfigDict(extra="forbid")

    department_id: int
    name: str
    pos_codes: list[str]
    department_type: str
    line: str
    effect: Literal[1, -1]
    default_line: str
    default_effect: Literal[1, -1]
    # On no line because nobody has said In, Out or "Don't show" yet.
    waiting: bool
    discount_line: str | None
    refund_line: str | None
    last_amount_cents: int | None
    last_discount_cents: int | None
    last_refund_cents: int | None


class StoreBookAccountFixed(BaseModel):
    """A line the register's own totals fill, whatever the
    departments are put on. `source` says which total; `detail` holds
    the payment type numbers for `payment_types` (empty: none is put
    there yet)."""
    model_config = ConfigDict(extra="forbid")

    line: str
    source: Literal[
        "tax_report_taxed", "tax_report_untaxed", "tax_collected",
        "payment_types", "payouts", "day_close",
    ]
    detail: str


class StoreBookAccountLastClose(BaseModel):
    """What the latest day close puts on the sheet with the saved
    choices. `values` is empty while `ready` is false."""
    model_config = ConfigDict(extra="forbid")

    date: str
    ready: bool
    problem: str
    values: dict[str, int]


LineColumn = Literal["sales", "tenders", "deposit", "hidden"]
AccountCategory = Literal[
    "revenue", "liability", "asset", "expense", "cogs", "tender", "equity",
]
LineSource = Literal["entry", "formula", "carry"]


class StoreBookLineRow(BaseModel):
    """One line of the store's daily book on the setup page.

    `key` is a built-in line's key or `line:<id>` for one the store
    added (`custom`). `section` is the sheet section it sits in
    (`store_lines` for the store's own). `hidden`: a built-in line that
    is off (the register never fills it), or one of the store's own that
    was deleted; a day that holds money or a register figure on it still
    shows it. `in_use`: the store's own line has money, a register
    figure, a department or a payment type on it (always true for a
    built-in one). `always_on`: it cannot be
    switched off. `in_total` false: shown, never added into its
    column. `type_key`: the department type the line was made for;
    `type_payout`: it is that type's payout line (its negative
    departments).

    The chart of accounts: `code` is what a formula names the line by
    (a built-in line's key in capitals), `category` what kind of money
    it holds, `source` where its figure comes from (`entry`: typed or
    its departments; `formula`; `carry`: `carry_from`'s figure on the
    day before). `used_by` names a line whose formula uses this one
    (then it cannot be deleted or lose its code). Column `hidden` is on
    no column of the cash count.
    """
    model_config = ConfigDict(extra="forbid")

    key: str
    name: str
    section: str
    column: LineColumn
    custom: bool
    hidden: bool
    in_use: bool
    always_on: bool
    in_total: bool
    type_key: str | None
    type_payout: bool
    code: str
    category: AccountCategory
    source: LineSource
    formula: str | None
    carry_from: str | None
    used_by: str | None


PaymentPlace = Literal[
    "cash", "card", "pump", "none", "ebt", "loyalty", "house", "own",
]


class StoreBookPaymentType(BaseModel):
    """One register payment type number on the Chart of accounts page:
    the store's own answer, or the ready-made one every store starts
    with. `place` is where it goes (null: not placed, the day lists it and
    the bell asks for it) and `line` the Daily book line that is (null:
    no line); `last_*` is the latest business day it was on and its amount
    that day (null when the register never sent it)."""
    model_config = ConfigDict(extra="forbid")

    code: str
    name: str
    place: PaymentPlace | None
    line: str | None
    last_date: str | None
    last_amount_cents: int | None


class StoreBookAccountsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The sheet's layout with every line, hidden ones too, for names.
    layout: list[StoreBookColumnSpec]
    # Every line of the sheet (which are off, and their column).
    lines: list[StoreBookLineRow]
    # The lines a department may be put on.
    targets: list[str]
    departments: list[StoreBookAccountDepartment]
    fixed: list[StoreBookAccountFixed]
    last_close: StoreBookAccountLastClose | None
    # Every payment type number the register reported, the store set or
    # every store starts with.
    payment_types: list[StoreBookPaymentType]


class StoreBookAccountChange(BaseModel):
    """Put one department on a line. `line` "in" or "out" puts it on a
    line of its own name in that column, made now when there is none
    (`effect` is then the column's); null puts it back on what its type
    says. `discount_line` / `refund_line` send its discounts
    (with promotions) and its refunds to a line of their own; null
    leaves them in its sales, and a field not sent keeps what is
    stored."""
    model_config = ConfigDict(extra="forbid")

    department_id: int = Field(..., ge=1)
    line: str | None = Field(None, min_length=1, max_length=40)
    effect: Literal[1, -1] = 1
    discount_line: str | None = Field(None, min_length=1, max_length=40)
    refund_line: str | None = Field(None, min_length=1, max_length=40)


class StoreBookPaymentTypeChange(BaseModel):
    """Say what one payment type number is, or add one the register has
    not sent yet. `own` puts it on a line of its own in Out, called by
    its name (which it then needs), made now when there is none. `add`:
    this is a new one, so a number the store has already is refused."""
    model_config = ConfigDict(extra="forbid")

    code: Annotated[
        str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9]{1,10}$"),
    ]
    place: PaymentPlace
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = ""
    add: bool = False


class StoreBookAccountsUpdateRequest(BaseModel):
    """The page's changes: departments, payment types, or both (at
    least one of the two lists has something)."""
    model_config = ConfigDict(extra="forbid")

    departments: list[StoreBookAccountChange] = Field(
        default_factory=list, max_length=500,
    )
    payment_types: list[StoreBookPaymentTypeChange] = Field(
        default_factory=list, max_length=200,
    )

    @model_validator(mode="after")
    def _something(self) -> "StoreBookAccountsUpdateRequest":
        if not self.departments and not self.payment_types:
            raise ValueError("Nothing to save.")
        return self


LineName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40),
]


LineCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30),
]
Formula = Annotated[str, StringConstraints(max_length=500)]


class StoreBookLineCreateRequest(BaseModel):
    """Add a line of the store's own to one column of the sheet. A code
    left out is made from the name; a category left out is the
    column's."""
    model_config = ConfigDict(extra="forbid")

    name: LineName
    column: LineColumn
    code: LineCode | None = None
    category: AccountCategory | None = None
    in_total: bool = True
    source: LineSource = "entry"
    formula: Formula | None = None
    carry_from: LineCode | None = None


class StoreBookLineUpdateRequest(BaseModel):
    """Change the store's own line (name and account), or switch a
    built-in one off or on (`hidden`; false on a deleted line of the
    store's own brings it back, true on one is refused). A field left out
    is left alone."""
    model_config = ConfigDict(extra="forbid")

    name: LineName | None = None
    hidden: bool | None = None
    code: LineCode | None = None
    category: AccountCategory | None = None
    in_total: bool | None = None
    column: LineColumn | None = None
    source: LineSource | None = None
    formula: Formula | None = None
    carry_from: LineCode | None = None


# ── Ready-made lines (starter_lines) ───────────────────────

StarterLevel = Literal["basic", "more", "advanced"]


class StarterLineRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    level: StarterLevel
    name: str
    column: LineColumn
    category: AccountCategory
    # A register sells this in a department of its own: offered only to
    # a store that types its day by hand.
    from_register: bool
    note: str


class StarterLineListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[StarterLineRow]


class StoreBookSheetLine(StoreBookLineRow):
    """A line with what the register puts on it: the departments
    (their discounts and refunds too), the payment types and its own
    totals. Named, because a line of the store's own with one of them on
    it is not deleted."""
    departments: list[str]
    payment_types: list[str]
    register_fills: bool


class StoreBookLinesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lines: list[StoreBookSheetLine]
    # The superadmin's ready-made lines this store does not have.
    ready: list[StarterLineRow]


class StarterLineResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row: StarterLineRow


class StarterLineWriteRequest(BaseModel):
    """A category left out is the column's."""
    model_config = ConfigDict(extra="forbid")

    level: StarterLevel
    name: LineName
    column: Literal["sales", "tenders"] = "sales"
    category: AccountCategory | None = None
    note: str = Field("", max_length=160)


__all__ = [
    "StarterLineListResponse", "StarterLineResponse", "StarterLineRow",
    "StarterLineWriteRequest", "StoreBookLinesResponse", "StoreBookSheetLine",
    "StoreBookLineCreateRequest", "StoreBookLineRow",
    "StoreBookLineUpdateRequest",
    "StoreBookAccountChange", "StoreBookAccountDepartment",
    "StoreBookAccountFixed", "StoreBookAccountLastClose",
    "StoreBookAccountsResponse", "StoreBookAccountsUpdateRequest",
    "StoreBookColumnSpec", "StoreBookDayResponse", "StoreBookFieldSpec",
    "StoreBookLockRequest", "StoreBookMonthResponse", "StoreBookMonthRow",
    "StoreBookRegisterDay", "StoreBookRegisterItem",
    "StoreBookRestoreRequest", "StoreBookSectionSpec", "StoreBookTotals",
    "StoreBookUpdateRequest",
]
