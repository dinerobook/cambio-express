"""Pydantic schemas for the bank-transactions list endpoint."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MatchedEntry(BaseModel):
    """A daily book entry a bank row is matched to (or could be)."""

    model_config = ConfigDict(extra="forbid")

    id: int
    report_date: date
    kind: str
    kind_label: str
    amount: float
    note: str = ""


class RowAchPull(BaseModel):
    """The money transfer company ACH pull a bank row was found for."""

    model_config = ConfigDict(extra="forbid")

    # The pull's schedule (None when it was since deleted), so the
    # Reconcile page can open the pull.
    schedule_id: int | None = None
    company: str
    stream: str
    scheduled_on: date
    state: str
    expected_cents: int
    # The daily book days the pull is made of (Reconcile opens them
    # when the daily book is missing something).
    days: list[date] = []
    # In review: the days in a row that add up to this bank row, when
    # the pull's own do not (Batches `ach_days`). Empty = none found.
    suggested_days: list[date] = []


class VendorInvoiceRef(BaseModel):
    """A purchase invoice, as the bank side names it."""

    model_config = ConfigDict(extra="forbid")

    id: int
    invoice_number: str
    invoice_date: date
    total: float
    # open | paid; paid: when, how (check, bank, or "" = nobody said).
    status: str
    paid_on: date | None = None
    paid_how: str = ""
    check_number: str = ""


class VendorPaymentRow(BaseModel):
    """What one bank row pays a vendor: one invoice, or several on one
    check, what went back taken off."""

    model_config = ConfigDict(extra="forbid")

    vendor_id: int
    vendor_name: str
    total: float
    # The bank row carries the check number typed on the invoice.
    same_check: bool
    invoices: list[VendorInvoiceRef]


class BankTransactionRow(BaseModel):
    """One row in the /bank/transactions list. Wire shape mirrors
    what the legacy template renders — id, date, label, amount in
    dollars, category, etc."""

    model_config = ConfigDict(extra="forbid")

    id: int
    posted_at: str = ""  # ISO datetime, "" if pending
    description: str = ""
    amount_cents: int
    amount: float  # amount_cents / 100, signed
    currency: str = "usd"
    status: str = "posted"
    category_slug: str = ""
    account_id: int
    account_label: str = ""  # nickname or ••last4
    # Set when the category booked a DailyLineItem: the line's id and
    # the day it landed on (ISO date) so the SPA can link to that
    # day's book. Empty / None when the tag is metadata-only.
    daily_line_item_id: int | None = None
    booked_on: str = ""
    # The day the operator (or a rule's offset) chose for this row,
    # ISO date, "" when it books on the bank's own date. Distinct
    # from `booked_on`: a row can carry a chosen day while its
    # booking is skipped because the day is locked.
    report_date_override: str = ""
    # `posted_at`'s date — what the row books on with no override.
    # The SPA shows it as the "use the bank's date" choice.
    bank_date: str = ""
    # Where this money stands against the daily book (only when the
    # store has matching on; "" otherwise and for P&L / other tags):
    # added | matched | suggested | not_on_books | dismissed.
    books_status: str = ""
    matched_entries: list[MatchedEntry] = Field(default_factory=list)
    suggestion_count: int = 0
    dismissed_at: str = ""
    # The row's one answer from the reconcile engine (INVARIANTS "One
    # engine"): on_books | ach | pl_line | tag | dismissed | void |
    # transfer | returned_check | vendor_invoice | to_review; and for
    # to_review, why: ach_amount_off | entries_fit | not_on_books |
    # transfer_alone | returned_check | vendor_invoice | no_rule.
    answer: str = ""
    review_reason: str = ""
    ach_pull: RowAchPull | None = None
    # What the store tagged a row with these words before, for a row
    # that waits on a person ("Last time: Rent"). "" = never.
    suggested_slug: str = ""
    # answer "transfer": the account on the other side of the pair.
    transfer_account: str = ""
    # The vendor's invoices it is joined to, or (to_review) the likeliest
    # ones that fit, and how many such payments fit. Only for who may see
    # Purchases.
    vendor_payment: VendorPaymentRow | None = None
    vendor_choices: int = 0


class BankTransactionListResponse(BaseModel):
    """Paginated response envelope. Mirrors the partial-render JSON
    shape the legacy /bank/transactions page already returns."""

    model_config = ConfigDict(extra="forbid")

    rows: list[BankTransactionRow] = Field(default_factory=list)
    total: int
    page: int
    per_page: int
    total_pages: int
    page_total_cents: int
    uncategorized_count: int
    # How many rows each tab of the Bank page holds inside the same
    # filters (the tab itself cleared): still needs a person / the rest.
    to_reconcile_count: int = 0
    reconciled_count: int = 0
    # The store's matching switch, and its store-wide counts (all
    # zero when the switch is off).
    matching_enabled: bool = False
    books_counts: "BooksCounts | None" = None
    # Reconcile in one place (permanent, so always True): the page has
    # an Expected tab holding `expected_count` items (BankSync
    # INVARIANTS "One engine").
    one_place: bool = False
    expected_count: int = 0


class BooksCounts(BaseModel):
    """Store-wide: how many bank rows are on the books, matched,
    still need a person, or were dismissed."""

    model_config = ConfigDict(extra="forbid")

    added: int = 0
    matched: int = 0
    to_review: int = 0
    dismissed: int = 0


class CategorizeRequest(BaseModel):
    """POST body for /bank/transactions/{txn_id}/categorize.

    `target_kind` is any slug `GET /bank/categories` lists for the
    store (a daily-book kind such as "check_deposit", a `pl_*`
    monthly line, or a non-posting tag such as "bank_charge_230").
    Unknown slugs are a 422.

    `post_to_daily=False` keeps the assignment metadata-only and
    skips creating the matching DailyLineItem (used when the
    operator wants the tag without a daily-book mirror).

    `report_date` (ISO date) is the day the line lands on, instead
    of the bank's posting date — a remote deposit the bank posts
    the next morning, or a Saturday deposit the bank posts on
    Monday, both belong on the earlier day's close-out. It is
    tri-state on the wire, read off `model_fields_set`:

      * omitted — keep whatever day the row already carries;
      * a date  — book on that day and remember it;
      * `null`  — clear the choice, back to the bank's date.

    Booking onto a locked day is a 409.

    `force` answers the double-count guard: with the Monthly P&L's
    `pl_transactions` on, putting a row on a P&L line while a daily
    book entry of the same amount may be the same money is a 409
    `maybe_in_daily_book` naming the entries; send again with
    `force: true` when it is different money."""

    model_config = ConfigDict(extra="forbid")

    target_kind: str = Field(..., min_length=1, max_length=60)
    post_to_daily: bool = True
    report_date: date | None = None
    force: bool = False


class CategorizeResponse(BaseModel):
    """Returned from categorize / uncategorize. Echoes the row's
    new category state so the SPA can update without re-fetching."""

    model_config = ConfigDict(extra="forbid")

    transaction: BankTransactionRow


class BankCategoryOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    label: str


class BankCategoryGroup(BaseModel):
    """One `<optgroup>` of the category picker. `posts_to_daily`
    tells the SPA which group books a line on the daily book so it
    can show the booking controls only where they apply."""

    model_config = ConfigDict(extra="forbid")

    label: str
    posts_to_daily: bool
    options: list[BankCategoryOption]


class BankCategoriesResponse(BaseModel):
    """GET /bank/categories — the store's category picker, grouped
    the way the operator should read it (daily book, monthly P&L,
    Retail P&L, other; only the businesses the store does). The server
    is the only source of this list: the SPA must not hard-code slugs.
    ``past``: what rows and rules are still on and nobody can pick any
    more, for its name only."""

    model_config = ConfigDict(extra="forbid")

    groups: list[BankCategoryGroup]
    past: list[BankCategoryOption]


class MatchCandidateRow(BaseModel):
    """One answer to "which entry is this bank row": one entry, or
    several same-day entries of one kind that add up to it."""

    model_config = ConfigDict(extra="forbid")

    line_ids: list[int]
    report_date: date
    kind: str
    kind_label: str
    entries: list[MatchedEntry] = Field(default_factory=list)
    by_check_number: bool = False
    # Bank date minus the entry's day: 2 = the bank posted it two
    # days after the day it was typed on.
    days_from_bank: int = 0


class MatchCandidatesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidates: list[MatchCandidateRow] = Field(default_factory=list)


class MatchLinesRequest(BaseModel):
    """POST body for match ("Yes, same money"): the entries in
    question."""

    model_config = ConfigDict(extra="forbid")

    line_ids: list[int] = Field(..., min_length=1, max_length=4)


class RejectLinesRequest(BaseModel):
    """POST body for reject ("No, different"; "None of these" sends
    every entry the popup listed)."""

    model_config = ConfigDict(extra="forbid")

    line_ids: list[int] = Field(..., min_length=1, max_length=500)


class DismissRequest(BaseModel):
    """Dismiss bank rows as already handled: the ticked `ids`, or
    every row still needing review posted on or before `before`.
    Exactly one of the two."""

    model_config = ConfigDict(extra="forbid")

    ids: list[int] = Field(default_factory=list, max_length=500)
    before: date | None = None


class DismissResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dismissed: int = 0
    # Rows already on the books (added or matched) are never
    # dismissed — there is nothing left to handle.
    skipped: int = 0


class UseEntryRequest(BaseModel):
    """Keep the typed entry: remove the one the bank added and
    match the bank row to the typed one."""

    model_config = ConfigDict(extra="forbid")

    line_id: int = Field(..., ge=1)


class PossibleDoubleRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction: BankTransactionRow
    # The entry the bank added; null when the bank row is on a Monthly
    # P&L line instead.
    bank_entry: MatchedEntry | None = None
    typed_entry: MatchedEntry


class ReturnCheckRef(BaseModel):
    """A returned check, as the bank side names it."""

    model_config = ConfigDict(extra="forbid")

    id: int
    customer_name: str
    company_name: str = ""
    check_number: str = ""
    returned_on: date
    amount: float
    status: str


class ReturnCheckCandidateRow(BaseModel):
    """What a bank row could be: one check, or a whole batch the bank
    took out as one amount."""

    model_config = ConfigDict(extra="forbid")

    checks: list[ReturnCheckRef]
    returned_on: date
    amount: float


class ReturnCheckCandidatesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    linked: list[ReturnCheckRef] = Field(default_factory=list)
    candidates: list[ReturnCheckCandidateRow] = Field(default_factory=list)


class LinkReturnChecksRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_ids: list[int] = Field(..., min_length=1, max_length=50)


class ReturnCheckBankResponse(BaseModel):
    """A returned check's bank row, or the rows it could be."""

    model_config = ConfigDict(extra="forbid")

    linked: BankTransactionRow | None = None
    candidates: list[BankTransactionRow] = Field(default_factory=list)


class AcceptSuggestionsRequest(BaseModel):
    """`POST /bank/suggestions/accept`: tag these rows with what the
    store tagged the same words with before."""

    model_config = ConfigDict(extra="forbid")

    txn_ids: list[int] = Field(..., min_length=1, max_length=500)


class AcceptSuggestionsResponse(BaseModel):
    """A row left alone still needs a person: its day is locked
    (``locked``), or an entry somebody typed may be the same money
    (``maybe_in_daily_book``, decided one row at a time)."""

    model_config = ConfigDict(extra="forbid")

    accepted: int
    locked: int
    maybe_in_daily_book: int


class PossibleReturnedDoubleRow(BaseModel):
    """A bank row on a P&L line that may be a returned check."""

    model_config = ConfigDict(extra="forbid")

    transaction: BankTransactionRow
    candidate: ReturnCheckCandidateRow


class PossibleDoublesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[PossibleDoubleRow] = Field(default_factory=list)
    # Only for someone who may see Returned checks.
    returned_checks: list[PossibleReturnedDoubleRow] = Field(default_factory=list)


class VendorPaymentsResponse(BaseModel):
    """The invoices a bank row is joined to, or the payments it may be,
    the likeliest first."""

    model_config = ConfigDict(extra="forbid")

    joined: VendorPaymentRow | None = None
    choices: list[VendorPaymentRow] = Field(default_factory=list)


class VendorInvoicesToPickResponse(BaseModel):
    """One vendor's invoices that no bank row has, to tick: the nearest to
    the bank's day, and how many there are."""

    model_config = ConfigDict(extra="forbid")

    invoices: list[VendorInvoiceRef]
    total: int


class JoinVendorInvoicesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_ids: list[int] = Field(..., min_length=1, max_length=100)


class ExpectedRow(BaseModel):
    """One thing the books say should reach the bank and has no bank
    row yet (Reconcile → Expected). ``kind`` ach_pull: a money
    transfer company's pull, ``pull`` its detail; entry: a daily book
    deposit or cash drop; vendor_check: a check written for a vendor's
    invoices, ``vendor_payment``."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["ach_pull", "entry", "vendor_check"]
    day: date
    amount: float
    status: str
    label: str = ""
    entry_id: int | None = None
    entry_kind: str = ""
    pull: "AchPullRow | None" = None
    vendor_payment: VendorPaymentRow | None = None


class ExpectedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    rows: list[ExpectedRow] = Field(default_factory=list)


class ReconcileRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    matched: int = 0


from api.Modules.Batches.Requests.ach import AchPullRow  # noqa: E402

BankTransactionListResponse.model_rebuild()
ExpectedRow.model_rebuild()
