"""Fuel — Requests. Gallons are decimals (a measure), money is cents."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

GradeKind = Literal["tank", "blend"]


class FuelBlendPartRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_grade_id: int
    source_name: str
    percent: float


class FuelBookGrade(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Below zero: a ready-made grade, in a store that has saved nothing
    # on Fuel yet.
    id: int
    code: str
    name: str
    kind: GradeKind
    blend: list[FuelBlendPartRow]
    # The register sold it, or a figure is typed on it.
    has_figures: bool
    # That, or a blend is mixed from it: it cannot be deleted.
    in_use: bool


class FuelRegisterCode(BaseModel):
    """A grade number the register sold that is not set up yet."""
    model_config = ConfigDict(extra="forbid")

    code: str
    last_day: str


class FuelGradesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grades: list[FuelBookGrade]
    register_codes: list[FuelRegisterCode]


class FuelBlendPartWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    source_grade_id: int
    percent: float = Field(..., gt=0, le=100)


class FuelGradeCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., min_length=1, max_length=10)
    name: str = Field(..., min_length=1, max_length=40)
    kind: GradeKind = "tank"
    # A blend's mix, typed in the same popup (owner, 2026-12-17).
    blend: list[FuelBlendPartWrite] | None = Field(None, max_length=4)


class FuelGradeUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=40)
    code: str | None = Field(None, min_length=1, max_length=10)
    kind: GradeKind | None = None
    blend: list[FuelBlendPartWrite] | None = Field(None, max_length=4)


class FuelDayLineRow(BaseModel):
    """One grade on the day. ``gallons_sold`` / ``amount_sold_cents``
    are what a person typed (null: the register's figure counts);
    ``sold_gallons`` / ``sold_amount_cents`` are what counts."""
    model_config = ConfigDict(extra="forbid")

    grade_id: int
    register_gallons: float | None
    register_amount_cents: int | None
    gallons_sold: float | None
    amount_sold_cents: int | None
    sold_gallons: float
    sold_amount_cents: int
    delivered_gallons: float | None
    # What the day's fuel invoices delivered, and their cost per gallon
    # in cents; null without an invoice. Delivered counts these unless a
    # person typed `delivered_gallons`.
    invoice_gallons: float | None
    invoice_cost_per_gallon_cents: int | None
    blend_out_gallons: float
    opening_inches: float | None
    opening_gallons: float | None
    opening_from: str | None
    opening_estimated: bool
    books_gallons: float | None
    closing_inches: float | None
    closing_gallons: float | None
    over_short_gallons: float | None
    large_over_short: bool
    # A day since the last stick with no gallons sold known: there is no
    # over / short until somebody types them (0 = the store was shut).
    sold_missing_day: str | None
    # A grade sold since the last stick that is not set up, or a blend
    # with no mix (its name or number): no over / short until it is.
    sold_no_tank: str | None
    # The same delivery seems to be counted on this other day too.
    delivery_again_day: str | None


class FuelUnsetGrade(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    gallons: float
    amount_cents: int


class FuelDayTotals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gallons: float
    amount_cents: int


class FuelDayResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: str
    grades: list[FuelBookGrade]
    lines: list[FuelDayLineRow]
    unset: list[FuelUnsetGrade]
    has_register_data: bool
    totals: FuelDayTotals
    notes: str
    updated_at: str | None
    large_over_short_gallons: float


class FuelDayLineWrite(BaseModel):
    """A grade's typed numbers: null clears one, one left out stays as
    it is."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    grade_id: int
    gallons_sold: float | None = Field(None, ge=0, le=1_000_000)
    amount_sold_cents: int | None = Field(None, ge=0, le=10_000_000_000)
    delivered_gallons: float | None = Field(None, ge=0, le=1_000_000)
    closing_inches: float | None = Field(None, ge=0, le=1_000)
    closing_gallons: float | None = Field(None, ge=0, le=1_000_000)


class FuelDayUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lines: list[FuelDayLineWrite] | None = Field(None, max_length=50)
    notes: str | None = Field(None, max_length=1000)


__all__ = [
    "FuelBlendPartRow", "FuelBlendPartWrite", "FuelDayLineRow",
    "FuelDayLineWrite", "FuelDayResponse", "FuelDayTotals",
    "FuelDayUpdateRequest", "FuelGradeCreateRequest", "FuelBookGrade",
    "FuelGradeUpdateRequest", "FuelGradesResponse", "FuelRegisterCode",
    "FuelUnsetGrade",
]


# ── Invoices (owner, 2026-12-15) ─────────────────────────────


class FuelInvoiceLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    grade_id: int
    net_gallons: float = Field(..., gt=0, le=1_000_000)
    amount_cents: int = Field(0, ge=0, le=10_000_000_000)


class FuelInvoiceWriteRequest(BaseModel):
    """A fuel invoice: one line per tank grade. The total is its lines
    (no fee or freight breakdown, owner 2026-12-15)."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    invoice_date: str = Field(..., min_length=10, max_length=10)
    payee: str = Field("", max_length=80)
    invoice_no: str = Field("", max_length=40)
    bol_no: str = Field("", max_length=40)
    lines: list[FuelInvoiceLineIn] = Field(..., min_length=1, max_length=20)


class FuelInvoiceLineRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grade_id: int
    grade_name: str
    net_gallons: float
    amount_cents: int
    # amount / net gallons, in cents; null without gallons.
    cost_per_gallon_cents: int | None


class FuelInvoiceRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    invoice_date: str
    payee: str
    invoice_no: str
    bol_no: str
    total_cents: int
    gallons: float
    lines: list[FuelInvoiceLineRow]
    # A payment settled it: it can no longer be changed or deleted.
    paid: bool = False


class FuelInvoiceListResponse(BaseModel):
    """The list-endpoint envelope (api.Core.Pagination)."""
    model_config = ConfigDict(extra="forbid")

    rows: list[FuelInvoiceRow]
    total: int
    page: int
    total_pages: int


class FuelInvoiceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice: FuelInvoiceRow


# ── Payments (owner, 2026-12-15) ─────────────────────────────


class FuelCardRow(BaseModel):
    """One book day's card money the jobber holds, for one payment
    number (named as on Chart of accounts → Payment types)."""
    model_config = ConfigDict(extra="forbid")

    day: str
    code: str
    name: str
    gross_cents: int
    fee_cents: int
    net_cents: int
    # What changed after the day was paid: its fee cannot be set.
    fee_locked: bool


class FuelOwnFeeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    day: str
    fee_cents: int
    note: str


class FuelOpenResponse(BaseModel):
    """What no payment has settled: due = invoices − cards + fees."""
    model_config = ConfigDict(extra="forbid")

    invoices: list[FuelInvoiceRow]
    cards: list[FuelCardRow]
    fees: list[FuelOwnFeeRow]
    invoices_cents: int
    cards_cents: int
    fees_cents: int
    due_cents: int


class FuelCardFeeRequest(BaseModel):
    """The fee on one day's card row; 0 takes it off."""
    model_config = ConfigDict(extra="forbid")

    day: str = Field(..., min_length=10, max_length=10)
    code: str = Field(..., min_length=1, max_length=10)
    fee_cents: int = Field(..., ge=0, le=100_000_000)


class FuelOwnFeeRequest(BaseModel):
    """A fee of its own (no card row): a monthly fee, say."""
    model_config = ConfigDict(extra="forbid")

    day: str = Field(..., min_length=10, max_length=10)
    fee_cents: int = Field(..., gt=0, le=100_000_000)
    note: str = Field("", max_length=80)


class FuelPaymentCardRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: str = Field(..., min_length=10, max_length=10)
    code: str = Field(..., min_length=1, max_length=10)


class FuelPaymentWriteRequest(BaseModel):
    """A payment and what it settles: invoices (+), card rows (−),
    fees of their own (+)."""
    model_config = ConfigDict(extra="forbid")

    pay_date: str = Field(..., min_length=10, max_length=10)
    payee: str = Field("", max_length=80)
    ref_no: str = Field("", max_length=40)
    bank: str = Field("", max_length=80)
    invoice_ids: list[int] = Field(default_factory=list, max_length=1000)
    cards: list[FuelPaymentCardRef] = Field(default_factory=list, max_length=5000)
    fee_ids: list[int] = Field(default_factory=list, max_length=1000)
    # The amount the person saw: refused (409) when the items no longer
    # come to it.
    amount_cents: int | None = None


class FuelPaymentRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    pay_date: str
    payee: str
    ref_no: str
    bank: str
    amount_cents: int
    invoice_count: int
    card_count: int
    fee_count: int


class FuelPaymentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[FuelPaymentRow]
    total: int
    page: int
    total_pages: int


class FuelPaymentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payment: FuelPaymentRow
