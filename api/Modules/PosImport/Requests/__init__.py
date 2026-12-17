"""PosImport — Request/response schemas.

Money crosses the API as dollars floats (the app-wide contract).
Uploads are base64 in the JSON body (the ReportImport precedent):
one PJR XML file or a ZIP of many.
"""
from pydantic import BaseModel, ConfigDict, Field

from api.Core.Uploads import b64_len as _b64_len
from api.Modules.PosImport.Services.agent import MAX_AGENT_FILE_BYTES
from api.Modules.PosImport.Services.ingest import MAX_PAYLOAD_BYTES


class NaxmlUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_base64: str = Field(
        ..., min_length=1, max_length=_b64_len(MAX_PAYLOAD_BYTES),
    )


class NaxmlCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_base64: str = Field(
        ..., min_length=1, max_length=_b64_len(MAX_PAYLOAD_BYTES),
    )
    day: str = Field(..., min_length=10, max_length=10)  # YYYY-MM-DD


class FuelGradeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grade_id: str
    description: str
    gallons: float
    amount: float


class ImportDepartmentRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchandise_code: str
    amount: float
    department_id: int | None   # mapped target, if any
    department_name: str


class ImportRegisterRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    business_date: str
    register_label: str
    net_sales: float
    sales_tax: float
    refunds: float
    cash_total: float
    card_total: float
    other_total: float
    sale_count: int
    refund_count: int
    opening_cash: float | None
    departments: list[ImportDepartmentRow]
    fuel: list[FuelGradeRow]


class NaxmlPreviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_count: int
    event_count: int
    parse_errors: list[str]
    business_dates: list[str]
    registers: list[ImportRegisterRow]
    unmapped_codes: list[str]


class MappingRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchandise_code: str
    department_id: int
    department_name: str


class MappingListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mappings: list[MappingRow]


class MappingWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mappings: list["MappingWriteRow"] = Field(..., max_length=500)


class MappingWriteRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchandise_code: str = Field(..., min_length=1, max_length=20)
    department_id: int = Field(..., ge=1)


class NaxmlCommitResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: str
    closes_written: int
    registers: list[str]


# ── Site agent (Phase B) ───────────────────────────────────


class AgentUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename:       str = Field(..., min_length=1, max_length=120)
    content_base64: str = Field(
        ..., min_length=1, max_length=_b64_len(MAX_AGENT_FILE_BYTES),
    )


class AgentUploadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    staged: bool
    duplicate: bool
    business_date: str | None
    parse_error: str


class AgentPairingResponse(BaseModel):
    """A new connect code for DineroBook Manager: shown once, good for
    ``minutes`` and one use."""

    model_config = ConfigDict(extra="forbid")

    code: str
    expires_at: str
    minutes: int


class AgentPairRequest(BaseModel):
    """DineroBook Manager sends the connect code (scanned or typed;
    spaces and dashes are ignored) and the label its key gets."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., min_length=1, max_length=40)
    label: str = Field("", max_length=80)


class AgentPairResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    label: str
    # The raw key — returned exactly once, never retrievable again.
    key: str
    store_id: int
    store_name: str
    # Who made the connect code (as the audit log names them).
    connected_by: str


class AgentKeyRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    label: str
    created_at: str
    last_used_at: str | None
    revoked: bool


class AgentKeyListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keys: list[AgentKeyRow]


class StagedDayRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    business_date: str
    file_count: int
    error_count: int
    committed: bool
    # Movement reports (G-7) staged for the day — not in file_count,
    # which counts register events only.
    report_count: int


class StagedDaysResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: list[StagedDayRow]


class StagedCommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: str = Field(..., min_length=10, max_length=10)


class PriceBookHarvestRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pos_code: str
    pos_code_format: str
    description: str
    merchandise_code: str
    department_id: int | None
    department_name: str
    price: float
    last_seen: str
    seen_count: int
    already_in_price_book: bool


class PriceBookHarvestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[PriceBookHarvestRow]
    new_count: int
    existing_count: int


class PriceBookSeedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created: int
    skipped_existing: int


class ItemMovementRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pos_code: str
    description: str
    merchandise_code: str
    quantity: float
    amount: float
    avg_price: float
    in_price_book: bool


class ItemMovementResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[ItemMovementRow]
    total: int
    page: int
    total_pages: int
    start: str
    end: str
    total_quantity: float
    total_amount: float


# ── Transactions (G-6) ──────────────────────────────────────
#
# The register's own ticket detail, so an operator can answer "what
# sold on this transaction?" and "which tickets had a voided item?".
# Cancelled lines are RETURNED, flagged by `status`, because a
# voided item is exactly what a manager is looking for — the money
# fields on the parent event already exclude them.


class PosTransactionRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    business_date: str
    # The day the books show it on: its register day's majority
    # date. business_date is Passport's (the day it began).
    reporting_date: str
    kind: str
    register_id: str
    cashier_id: str
    # The name the store gave this cashier number ("" until named).
    cashier_name: str
    transaction_no: str
    receipt_at: str | None
    # The event's own start and end (EventStart/EventEnd). The list
    # shows and sorts by the end, else the start.
    started_at: str | None
    ended_at: str | None
    # A non-sale event's type as Passport names it ("NoSale", "open",
    # "close"); "" on sales, refunds and voids.
    detail_type: str
    item_count: int
    gross: float
    tax: float
    grand_total: float
    has_voided_line: bool
    training_mode: bool
    offline: bool
    suspended: bool
    # A fuel prepay deposit whose completion restates it: listed,
    # never added to a total.
    superseded: bool


class PosTransactionLineRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_seq: int
    status: str
    pos_code: str
    description: str
    entry_method: str
    merchandise_code: str
    # The store's department mapped to that number ("" when unmapped).
    department_name: str
    quantity: float
    amount: float
    actual_price: float
    regular_price: float
    is_fuel: bool
    fuel_grade_id: str
    fuel_position: str
    gallons: float


class PosTransactionTenderRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    sub_code: str
    amount: float
    is_change: bool
    status: str


class PosTransactionDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    business_date: str
    # The day the books show it on: its register day's majority
    # date. business_date is Passport's (the day it began).
    reporting_date: str
    source_file: str
    kind: str
    register_id: str
    cashier_id: str
    cashier_name: str
    detail_type: str
    till_id: str
    transaction_no: str
    event_sequence_id: str
    started_at: str | None
    ended_at: str | None
    receipt_at: str | None
    outside: bool
    training_mode: bool
    offline: bool
    suspended: bool
    gross: float
    net: float
    tax: float
    grand_total: float
    has_voided_line: bool
    # Fuel prepay. A superseded deposit points at its completion; a
    # completion ("fuelPrepay") at the deposit it restates. The ids
    # are null when the other half is not imported.
    superseded: bool
    superseded_by_id: int | None
    linked_reason: str
    linked_transaction_no: str
    linked_id: int | None
    lines: list[PosTransactionLineRow]
    tenders: list[PosTransactionTenderRow]


class PosTransactionListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[PosTransactionRow]
    total: int
    page: int
    total_pages: int
    # Totals for the WHOLE filtered set, not just this page — a
    # per-page sum would silently disagree with the row count above
    # it and read as a bug.
    total_grand: float
    voided_count: int
    # How many tickets each tab holds over the same range and search:
    # all, sale, refund, void, voided_items, no_sale.
    kind_counts: dict[str, int]


class PosTransactionDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction: PosTransactionDetail


# ── Items view: every line sold ────────────────────────────


class PosLineRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    transaction_id: int
    transaction_no: str
    business_date: str
    # The day the books show it on: its register day's majority
    # date. business_date is Passport's (the day it began).
    reporting_date: str
    # When the ticket rang: its own end time, else its start (UTC).
    at: str | None
    kind: str
    register_id: str
    cashier_id: str
    cashier_name: str
    status: str
    pos_code: str
    description: str
    merchandise_code: str
    department_name: str
    quantity: float
    amount: float
    # The unit it sold at: amount / quantity (Passport's
    # ActualSalesPrice is the whole line's amount). A voided line's is
    # its regular price.
    unit_price: float
    # One unit's shelf price at the register.
    regular_price: float
    below_regular: bool
    is_fuel: bool
    gallons: float
    # Cost × quantity from the store's price book, and the margin on
    # the line — null when the price book has no cost for the code.
    cost: float | None
    margin_pct: float | None


class PosLineDepartment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    name: str


class PosLineListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[PosLineRow]
    total: int
    page: int
    total_pages: int
    # Over the WHOLE filtered set, not this page. Units of items, and
    # fuel's gallons apart.
    total_quantity: float
    total_gallons: float
    total_amount: float
    # Cost of the lines whose cost the price book knows, and what
    # those same lines sold for — the margin is over these only.
    total_cost: float
    costed_amount: float
    # The department filter's choices: every mapped department number.
    departments: list[PosLineDepartment]


# ── Cashier names ──────────────────────────────────────────


class PosCashierRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cashier_id: str
    name: str
    ticket_count: int
    last_seen: str | None


class PosCashierListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[PosCashierRow]


class PosCashierName(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cashier_id: str = Field(..., min_length=1, max_length=20)
    # Blank forgets the name.
    name: str = Field("", max_length=80)


class PosCashierWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cashiers: list[PosCashierName] = Field(..., max_length=200)


# ── Movement reports (G-7, read-only) ──────────────────────


class MovementFileRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    family: str            # FGM / ISM / MCM / MSM / TLM / TPM, "" if unknown
    filename: str
    received_at: str | None
    parse_error: str


class MovementFuelRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grade_id: str
    gallons: float
    amount: float
    # Lifetime pump meters at the end of the day, one reading per
    # position (never added across price tiers).
    meter_gallons: float
    meter_amount: float
    positions: int


class MovementDepartmentRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchandise_code: str
    description: str
    quantity: float
    amount: float
    refunds: float
    transactions: int


class MovementTaxRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tax_level_id: str
    taxable_sales: float
    tax_collected: float
    tax_exempt_sales: float
    tax_forgiven_sales: float


class MovementMiscRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    sub_code: str
    modifier: str | None
    tender_code: str
    tender_sub_code: str
    # The register's own figure: dollars for most codes, but some
    # (statistics, percentages) are plain numbers.
    amount: float
    count: float
    # "subtotal" adds up the "part" rows of its code below it; never
    # add both. "" = a row on its own.
    role: str


class MovementDayResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: str
    files: list[MovementFileRow]
    fuel: list[MovementFuelRow]
    departments: list[MovementDepartmentRow]
    tax_levels: list[MovementTaxRow]
    misc: list[MovementMiscRow]
    item_rows: int
    item_quantity: float
    item_amount: float
