"""Pydantic schemas for the transfer ledger.

`TransferRow` matches the fields the React frontend (and the legacy
JS in `_transfers_table.html`) consumes — not every column on the
`Transfer` model. The single-transfer responses use `TransferDetail`,
which adds the fields the edit form has to round-trip.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TransferRow(BaseModel):
    """One row in the `/transfers` table. Optional fields default to
    empty/zero so the controller's adapter can treat empty DB cells
    as legal placeholders rather than 422-ing the response."""

    model_config = ConfigDict(extra="forbid")

    id: int
    send_date: str  # YYYY-MM-DD
    company: str
    service_type: str = "Money Transfer"
    # "cash" or "debit_card"; rows saved before the column existed
    # read as "cash". A "Payout" service row is always "cash".
    payment_method: str = "cash"
    sender_name: str
    recipient_name: str = ""
    country: str = ""
    confirm_number: str = ""
    send_amount: float
    fee: float = 0.0
    federal_tax: float = 0.0
    total_collected: float
    status: str = "Sent"
    batch_id: str = ""
    employee_name: str = ""


class TransferListResponse(BaseModel):
    """Paginated response envelope. Mirrors the legacy `partial=1`
    JSON shape (rows + pagination meta + page-amount header) so the
    React frontend and the legacy JS swap pattern can consume the
    same payload."""

    model_config = ConfigDict(extra="forbid")

    rows: list[TransferRow] = Field(default_factory=list)
    total: int
    page: int
    per_page: int
    total_pages: int
    page_amount: float


class TransferDetail(TransferRow):
    """One transfer with every field the edit form round-trips.

    PUT /transfers/{id} replaces every field, so the edit form must
    be able to read back each one it sends. With only the list row
    it sent blanks, and saving an edit wiped the sender's phone,
    address and date of birth, the recipient's phone, the
    commission and the notes."""

    sender_phone: str = ""
    sender_phone_country: str = "+1"
    sender_address: str = ""
    sender_dob: str = ""  # YYYY-MM-DD or empty
    recipient_phone: str = ""
    commission: float = 0.0
    status_notes: str = ""
    internal_notes: str = ""
    employee_id: int | None = None
    customer_id: int | None = None


class TransferResponse(BaseModel):
    """Single-transfer wrapped response: the list row plus the fields
    an edit has to carry through (see `TransferDetail`)."""

    model_config = ConfigDict(extra="forbid")

    transfer: TransferDetail


class EmployeeRow(BaseModel):
    """One active StoreEmployee for the "Processed by" dropdown.
    The legacy admin page (Settings → Team) holds the canonical
    list — this payload is just enough for the SPA's transfer form
    to populate a roster <select>."""

    model_config = ConfigDict(extra="forbid")

    id: int
    name: str


class RosterResponse(BaseModel):
    """Wrapped roster. Same shape pattern as the rest of the
    Transfers module's read-side payloads."""

    model_config = ConfigDict(extra="forbid")

    employees: list[EmployeeRow]


class TransferChoicesResponse(BaseModel):
    """The store's pick-lists for the transfer and ACH batch forms,
    both managed under Settings → Money services: ``companies`` is the
    ACTIVE money transfer company roster (the same list the MSB daily
    book uses), ``countries`` the store's transfer countries.
    ``federal_tax_rate`` (decimal, 0.01 = 1%) drives the form's live
    tax preview; it is here, not only on store-info, because store-info
    needs ``settings.read`` and a cashier without it saw $0."""

    model_config = ConfigDict(extra="forbid")

    companies: list[str]
    countries: list[str]
    federal_tax_rate: float
    # The companies the TRANSFER form offers: ``companies`` minus the
    # ones switched off for money transfers (Settings → Money services
    # → a company → Services). The batch form keeps ``companies``: a
    # bill-pay-only company still has ACH pulls.
    transfer_companies: list[str] = []


class CreateTransferRequest(BaseModel):
    """POST body for /transfers. Mirrors the legacy `new_transfer`
    Flask form fields. `federal_tax` is intentionally absent — the
    server always recomputes from `(send_amount, service_type,
    country, store)` so the client can't lie about the tax rate.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    send_date: str  # YYYY-MM-DD
    company: str = Field(..., min_length=1, max_length=30)
    service_type: str = Field("Money Transfer", max_length=30)
    # How the customer paid for a send. Debit card = paid on the
    # company's card terminal: no cash reached the drawer. A payout
    # (service_type "Payout") must stay "cash" — the service refuses
    # anything else with a 422.
    payment_method: Literal["cash", "debit_card"] = "cash"
    sender_name: str = Field(..., min_length=1, max_length=120)
    send_amount: float = Field(..., ge=0)
    fee: float = Field(0.0, ge=0)
    commission: float = Field(0.0, ge=0)
    recipient_name: str = Field("", max_length=120)
    country: str = Field("", max_length=60)
    recipient_phone: str = Field("", max_length=40)
    sender_phone: str = Field("", max_length=40)
    sender_phone_country: str = Field("+1", max_length=8)
    sender_address: str = Field("", max_length=255)
    sender_dob: str = Field("", max_length=10)  # YYYY-MM-DD or empty
    confirm_number: str = Field("", max_length=60)
    status: str = Field("Sent", max_length=30)
    status_notes: str = Field("", max_length=255)
    batch_id: str = Field("", max_length=60)
    internal_notes: str = Field("", max_length=255)
    employee_id: int | None = None
    customer_id: int | None = None
