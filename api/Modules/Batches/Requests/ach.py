"""Schemas for the ACH auto-reconcile (Batches CLAUDE.md)."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AchStream = Literal["transfers", "money_orders"]
AchStatus = Literal["waiting", "not_seen", "review", "reconciled", "accepted", "changed", "by_hand"]


class AchSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    company: str
    stream: AchStream
    # Seven characters, Monday first: the weekday (0 Monday … 6
    # Sunday) of the bank day that takes that sales day, or "-".
    pull_days: str
    bank_words: str
    parts: list[str]
    tolerance: float
    starts_on: str
    active: bool


class AchPart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    stream: AchStream
    # +1 the company pulls it, -1 it comes off the pull.
    sign: int


class AchSetupResponse(BaseModel):
    """Everything the one-time setup needs. ``enabled`` false = the
    store does not have the switch on; nothing else is filled."""
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    companies: list[str]
    schedules: list[AchSchedule]
    parts: list[AchPart]
    default_parts: dict[str, list[str]]
    # Up to this much off, Reconcile accepts a pull in one click onto
    # the P&L's "ACH differences" line (Settings → Money services).
    small_difference: float = 5.0


class AchScheduleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    company: str = Field(..., min_length=1, max_length=40)
    stream: AchStream = "transfers"
    pull_days: str = Field(..., min_length=7, max_length=7)
    bank_words: str = Field("", max_length=60)
    parts: list[str] = Field(..., min_length=1, max_length=12)
    tolerance: float = Field(0.0, ge=0, le=1000)
    starts_on: str = Field(..., min_length=10, max_length=10)
    active: bool = True


class AchScheduleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schedule: AchSchedule


class AchDay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: str
    # False when nobody saved that day's daily book.
    has_book: bool
    # Each figure the company's pull is made of, in dollars, signed
    # (a figure that comes off the pull is negative).
    parts: dict[str, float]
    total: float


class AchPullRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schedule_id: int
    company: str
    stream: AchStream
    scheduled_on: str
    bank_day: str
    days: list[str]
    expected: float
    status: AchStatus
    batch_id: int | None = None
    bank_transaction_id: int | None = None
    bank_amount: float | None = None
    bank_date: str | None = None
    bank_description: str = ""
    difference: float | None = None
    # The expected pull when it was reconciled (status "changed": a
    # covered day was edited since).
    reconciled_expected: float | None = None
    note: str = ""
    method: str = ""
    # An accepted difference's P&L line ("" = not on the P&L) and size.
    pl_slug: str = ""
    pl_amount: float | None = None


class AchPullsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    pulls: list[AchPullRow]
    to_review: int


class AchBankRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    date: str
    amount: float
    description: str


class AchPlLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    label: str


class AchDayChoice(BaseModel):
    """A sales day a person may put in the pull ("Change days")."""
    model_config = ConfigDict(extra="forbid")

    day: str
    has_book: bool
    total: float
    in_pull: bool
    # The bank day of the pull it is in now; None = never taken.
    pull_day: str | None
    # That pull is reconciled: the day is spoken for.
    taken: bool


class AchDaysSuggestion(BaseModel):
    """The days in a row that add up to what the bank took, in this
    pull or (for one the bank does not show) in one near it."""
    model_config = ConfigDict(extra="forbid")

    scheduled_on: str
    days: list[str]
    expected: float
    bank_amount: float
    bank_date: str


class AchPullDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pull: AchPullRow
    days: list[AchDay]
    # Empty when the pull is reconciled: its days stay.
    day_choices: list[AchDayChoice]
    suggestion: AchDaysSuggestion | None
    candidates: list[AchBankRow]
    # Why it is not reconciled ("" when it is): not_due, no_book,
    # no_words, amount_off, two_rows, changed, by_hand.
    reason: Literal["", "not_due", "no_book", "no_words", "amount_off",
                    "two_rows", "changed", "by_hand"]
    # The words a debit must carry, and the days the bank may take it.
    words: list[str]
    window_first: str
    window_last: str
    # Where an off amount may go on the P&L, in the store's words: an
    # income line when the bank took less, an expense line when more.
    income_lines: list[AchPlLine]
    expense_lines: list[AchPlLine]
    suggested_income: str


class AchPullKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schedule_id: int = Field(..., ge=1)
    scheduled_on: str = Field(..., min_length=10, max_length=10)


class AchPullDaysRequest(AchPullKey):
    # The sales days the pull took. None at all = it did not run: its
    # days go to the company's next pull.
    days: list[str] = Field(..., max_length=31)


class AchAcceptRequest(AchPullKey):
    bank_transaction_id: int = Field(..., ge=1)
    note: str = Field("", max_length=255)
    # The P&L line an off amount goes on (a `pl_*` slug of the right
    # bucket); "" = not P&L money.
    pl_slug: str = Field("", max_length=40)


class AchPullResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pull: AchPullRow
    # The bank's word for the company that Accept added to the
    # schedule's bank words ("" when none was learned).
    learned_word: str


class AchRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reconciled: int
    review: int


class AchOwedRow(BaseModel):
    """What the store owes one company on the day, one stream."""
    model_config = ConfigDict(extra="forbid")

    company: str
    stream: AchStream
    # Sales days no pull has taken yet. None = not known, never $0.
    owed: float | None
    # The part of it whose pull should have reached the bank by now.
    late: float
    # On pulls already taken: the daily book less the bank less what
    # was put on the P&L. + = the bank took less than the book says.
    difference: float | None
    oldest_day: str | None
    known_from: str | None
    reason: Literal["", "no_calendar", "before_calendar"]


class AchOwedResponse(BaseModel):
    """`GET /api/v2/batches/ach/owed?day=`"""
    model_config = ConfigDict(extra="forbid")

    day: str
    companies: list[AchOwedRow]
    total: float
    # False = at least one company's amount is not known.
    complete: bool


class AchDayState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: str
    stream: AchStream
    schedule_id: int
    scheduled_on: str
    bank_day: str
    status: AchStatus
    bank_date: str | None = None
    difference: float | None = None


class AchDayStatesResponse(BaseModel):
    """The daily book's pill, one per company and stream that take
    the day. Reading only."""
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    states: list[AchDayState]
