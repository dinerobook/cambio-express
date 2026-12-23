"""Pydantic schemas for the daily-book read-side."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DailyReportRow(BaseModel):
    """One day's roll-up. Pre-computes receipts / disbursements /
    net so the React table doesn't have to.

    Carries the full DailyReport field set — the editor hydrates
    every input from this payload, line-item-derived fields display
    as read-only "Auto" tiles, and the real-time totals strip sums
    them client-side as the cashier types."""

    model_config = ConfigDict(extra="forbid")

    id: int
    store_id: int
    report_date: str  # YYYY-MM-DD
    # Sales
    taxable_sales: float = 0.0
    non_taxable: float = 0.0
    sales_tax: float = 0.0
    # Receipts (operator-editable)
    bill_payment_charge: float = 0.0
    phone_recargas: float = 0.0
    boost_mobile: float = 0.0
    money_transfer: float = 0.0
    money_order: float = 0.0
    money_order_fees: float = 0.0
    check_cashing_fees: float = 0.0
    return_check_hold_fees: float = 0.0
    forward_balance: float = 0.0
    # What the carry WOULD produce, recomputed on every read (M-1).
    # Shown beside an override so a diverged chain is visible: fix
    # yesterday and this moves while the pinned value does not. None
    # on the genuine first day — nothing to carry from.
    forward_balance_carry: float | None = None
    # True when the operator has pinned this day's opening balance.
    forward_balance_overridden: bool = False
    # True when the CARRY is deciding the number and the editor
    # renders it read-only. False on the first logged day
    # (operator-seeded) and whenever an override is in force.
    forward_balance_auto: bool = False
    from_bank: float = 0.0
    rebates_commissions: float = 0.0
    # Receipts (line-item derived — read-only in editor)
    return_check_paid_back: float = 0.0
    other_cash_in: float = 0.0
    # Disbursements (operator-editable)
    cash_deposit: float = 0.0
    safe_balance: float = 0.0
    payroll_expense: float = 0.0
    payroll_check: float = 0.0
    # Disbursements (line-item derived — read-only in editor)
    cash_purchases: float = 0.0
    cash_expense: float = 0.0
    check_purchases: float = 0.0
    check_expense: float = 0.0
    outside_cash_drops: float = 0.0
    checks_deposit: float = 0.0
    other_cash_out: float = 0.0
    # Held checks (line-item derived). `checks_held` is in the Out
    # total; `held_checks_deposited` is in no total — the cash left
    # on the day of the hold.
    checks_held: float = 0.0
    held_checks_deposited: float = 0.0
    # Other
    over_short: float = 0.0
    # The over / short that counts (Services/cash_count.py): null while
    # nobody has counted the day's cash. `over_short` is the day's own
    # formula, which then calls the whole drawer missing. `counted_with`
    # are earlier uncounted days this count also covers, or will once
    # the day is counted, and `over_short_brought` what they add
    # (two readings when a day nobody filled in is among them).
    over_short_counted: float | None = 0.0
    counted_with: list[date] = []
    over_short_brought: list[float] = []
    locked: bool = False
    notes: str = ""
    # ISO datetime, or "" when unlocked
    locked_at: str = ""
    # Derived
    total_receipts: float
    total_disbursements: float
    net: float


class DailyReportResponse(BaseModel):
    """Wrapped single-report response. None when the store hasn't
    logged a report on that date — clients distinguish via 404 at
    the Controller layer."""

    model_config = ConfigDict(extra="forbid")

    report: DailyReportRow


class PeriodSummaryResponse(BaseModel):
    """Date-range payload. `rows` are per-day; summary fields are
    sums across them."""

    model_config = ConfigDict(extra="forbid")

    rows: list[DailyReportRow] = Field(default_factory=list)
    total_receipts: float
    total_disbursements: float
    net: float
    days_logged: int


class LineItemRow(BaseModel):
    """One DailyLineItem (drop, check deposit, cash expense,
    return payback, etc.) on a daily report. The line-item
    family is discriminated by `kind`; see LINE_ITEM_KINDS."""

    model_config = ConfigDict(extra="forbid")

    id: int
    kind: str
    at_time: str  # HH:MM
    amount: float
    note: str = ""
    # Non-null when the line item was auto-created by marking a
    # ReturnCheck recovered. Manual deletes are blocked for these
    # — the SPA disables the delete button when this is set so the
    # cashier can't strip a payback that's mirrored from the
    # Return Checks page.
    return_check_id: int | None = None
    # Settlements (Services/settlements.py). `expects_settlement`
    # marks money lent out / borrowed; `settled` is how much has come
    # back so far. `settles_item_id` is set on an entry that is (part
    # of) the return of another one.
    expects_settlement: bool = False
    settle_by: date | None = None
    settled: float = 0.0
    settles_item_id: int | None = None
    # The bank has this entry (store with bank matching on):
    # "added" = the bank feed put it here, "matched" = a bank
    # transaction was matched to it; None = not seen at the bank yet.
    # `bank_date` is the day the bank dated it.
    in_bank: Literal["added", "matched"] | None = None
    bank_date: date | None = None


class LineItemListResponse(BaseModel):
    """Wrapped list. Optional kind filter narrows the result;
    omit to return every kind for the day."""

    model_config = ConfigDict(extra="forbid")

    items: list[LineItemRow]


class LineItemCreateRequest(BaseModel):
    """POST body for /daily/{store}/{date}/line-items. Validates
    against the same parsers the legacy form uses (`parse_at_time`,
    `parse_amount`) so error messages match for cutover parity."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    kind: str  # validated server-side against LINE_ITEM_KINDS
    at_time: str = ""  # HH:MM; empty = no time recorded
    amount: float  # > 0; the Service rejects ≤0
    note: str = ""
    # Mark an other_cash_out / other_cash_in as money that comes back.
    # A check_hold is always marked, whatever this says.
    expects_settlement: bool = False
    settle_by: date | None = None
    # Book this entry as (part of) the return of an open entry.
    settles_item_id: int | None = None


class LineItemUpdateRequest(BaseModel):
    """PATCH body for /daily/{store}/line-items/{item_id}.  All
    fields optional — only the ones the SPA included get
    written.  `kind` is NOT mutable post-creation (would change
    which DailyReport field the row rolls up into, breaking the
    derivation in surprising ways)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    at_time: str | None = None  # HH:MM
    amount: float | None = None  # > 0; the Service rejects ≤0
    note: str | None = None
    # Tick / untick "comes back". Unticking closes an open entry.
    expects_settlement: bool | None = None
    # Sent as null to clear the date; omitted to leave it alone.
    settle_by: date | None = None


class TransferCompanyTotalsResponse(BaseModel):
    """One company's roll-up inside the day's transfer-summary
    response. Mirrors the editable columns the legacy Jinja MT
    table showed; the React Money Transfers tab renders this
    read-only with an "Auto" pill — operator overrides go through
    the receipts tab's `money_transfer` field."""

    model_config = ConfigDict(extra="forbid")

    company: str
    count: int
    amount: float
    fees: float
    federal_tax: float
    commission: float
    # Off the total: debit card sends' total collected, and payouts.
    debit_card: float = 0.0
    payouts: float = 0.0
    payout_count: int = 0
    total: float


class TransfersSummaryResponse(BaseModel):
    """Auto-fill payload for the Daily Book's Money Transfers tab.
    Aggregates active (non-cancelled) Transfer rows by company for
    a single (store, send_date). Zero-row days still return one
    entry per active company so the table renders consistently."""

    model_config = ConfigDict(extra="forbid")

    companies: list[str]
    by_company: list[TransferCompanyTotalsResponse]
    grand_total: float


class MTBreakdownRowResponse(BaseModel):
    """One company's row in the MT breakdown read response.

    Carries BOTH `saved_*` (operator-edited persisted values) and
    `auto_*` (transfer-log aggregate). The React editor pre-fills
    each input from saved when present, falls back to auto on a
    fresh day, and renders a "reset to auto" affordance when the
    two diverge."""

    model_config = ConfigDict(extra="forbid")

    company: str
    saved_amount: float
    saved_fees: float
    saved_federal_tax: float
    saved_commission: float
    saved_total: float
    auto_amount: float
    auto_fees: float
    auto_federal_tax: float
    auto_commission: float
    auto_count: int
    auto_total: float
    # Off the company's total (cash): paid by debit card, paid out.
    saved_debit_card: float = 0.0
    saved_payouts: float = 0.0
    auto_debit_card: float = 0.0
    auto_payouts: float = 0.0
    auto_payout_count: int = 0


# Keys of `mt_breakdown.SERVICE_KINDS`; a test pins the two together.
ServiceKind = Literal["bill_payment", "top_up", "recharge", "money_order"]


class MTServiceRow(BaseModel):
    """One company's bill payments, top-ups or recharges for the day:
    amount and fee only (no federal tax or commission on these). Same
    shape on read and write."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    company: str
    service: ServiceKind
    amount: float = 0.0
    fees: float = 0.0
    # How many were sold. Optional (null = not counted); typed on the
    # Money orders tab, where the Monthly P&L takes the company's
    # per-order charge off the fees. Not part of any total.
    count: int | None = Field(None, ge=0)


class MTBreakdownResponse(BaseModel):
    """Per-company MT breakdown for a single (store, date). Empty
    `rows` means the store has no MT companies configured (a fresh
    install before the company list is populated). `services` holds
    only the saved non-zero service rows; `saved_total` covers
    transfers and services — the In column's Services box."""

    model_config = ConfigDict(extra="forbid")

    rows: list[MTBreakdownRowResponse]
    services: list[MTServiceRow]
    saved_total: float
    auto_total: float
    # Active companies that sell money orders (Settings switch), in
    # roster order — the rows of the Services box's Money orders tab.
    money_order_companies: list[str] = []
    # Per tab of the Services box: the active companies that handle
    # that service (Settings → Money services → a company → Services),
    # in roster order. Keys: transfer, bill_payment, top_up, recharge,
    # money_order. Display only: the box adds any company that already
    # has figures that day, and the saved rows never change.
    service_companies: dict[str, list[str]] = {}


class MTBreakdownWriteRow(BaseModel):
    """Operator-edited per-company values. Sent as a list inside
    MTBreakdownWriteRequest."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    company: str
    amount: float = 0.0
    fees: float = 0.0
    federal_tax: float = 0.0
    commission: float = 0.0
    # Both come OFF the company's total. Optional, so a client that
    # predates them (or the Intermex import) saves exactly as before.
    debit_card: float = Field(0.0, ge=0)
    payouts: float = Field(0.0, ge=0)


class MTBreakdownWriteRequest(BaseModel):
    """Bulk-replace payload for the per-company MT breakdown. Every
    row in `rows` becomes a `MoneyTransferSummary` insert (or no
    insert at all when every field is zero), and the daily
    report's `money_transfer` field is updated to the new grand
    total in one transaction."""

    model_config = ConfigDict(extra="forbid")

    rows: list[MTBreakdownWriteRow]
    # Omitted (null) = leave the day's services as they are. A list
    # replaces every service row for the day (an empty list clears).
    services: list[MTServiceRow] | None = None


class DailyReportUpdateRequest(BaseModel):
    """PUT body for /daily/{store_id}/{date}. Only the editable
    top-level totals + notes — line-item-derived fields
    (cash_purchases, drops, etc.) come from their own tables and
    aren't writable here. Every numeric field is optional so the
    SPA can submit a partial form (only what the cashier edited).
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    taxable_sales:           float | None = None
    non_taxable:             float | None = None
    sales_tax:               float | None = None
    bill_payment_charge:     float | None = None
    phone_recargas:          float | None = None
    boost_mobile:            float | None = None
    money_order_fees:        float | None = None
    check_cashing_fees:      float | None = None
    return_check_hold_fees:  float | None = None
    forward_balance:         float | None = None
    # Pin this day's opening cash (M-1). Explicit and separate from
    # `forward_balance`, which is still ignored whenever a carry
    # exists — that is the stale-form guard and it stays. Send a
    # number to pin, or null to release the day back to the carry.
    # Because "null" is meaningful here, the controller reads it
    # from the raw payload rather than the None-dropping float map.
    forward_balance_override: float | None = None
    rebates_commissions:     float | None = None
    cash_deposit:            float | None = None
    safe_balance:            float | None = None
    # NB: no `over_short` — it's a derived cash reconciliation computed
    # server-side (DailyReport.computed_over_short), never sent by the
    # client. `extra="forbid"` above means a stray over_short → 422.
    notes:                   str = ""


class SettlementReturnRow(BaseModel):
    """One entry that settled part of an open one."""

    model_config = ConfigDict(extra="forbid")

    id: int
    report_date: date
    amount: float


class OpenSettlementRow(BaseModel):
    """A lent-out (`other_cash_out`), borrowed (`other_cash_in`) or
    held-check (`check_hold`) entry with money still outstanding —
    for a hold, "outstanding" is the checks not yet deposited."""

    model_config = ConfigDict(extra="forbid")

    id: int
    kind: str
    report_date: date
    amount: float
    note: str = ""
    settle_by: date | None = None
    settled: float
    outstanding: float
    returns: list[SettlementReturnRow]
    # The entry's own day is locked: it is view only there, so the
    # SPA hides Change date / Close. A return still books on the
    # (unlocked) day the money moves.
    day_locked: bool = False


class OpenSettlementListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[OpenSettlementRow]

