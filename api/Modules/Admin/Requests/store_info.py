"""Pydantic schemas for the admin store-info endpoints."""
from pydantic import BaseModel, ConfigDict, Field


class StoreHourEntry(BaseModel):
    """One row in the weekly schedule. ``day`` is 0..6 (ISO,
    0=Monday). ``open`` / ``close`` are "HH:MM" 24-hour strings.
    ``closed`` overrides the open/close pair — when True the
    times are ignored at the gating layer.

    Pydantic-level validation is intentionally light (string
    presence + range) — the deeper checks (open < close, no
    duplicate days, exactly 7 entries) live in
    ``Services.store_hours.validate_hours_payload`` so they can
    be tested without instantiating a request."""

    model_config = ConfigDict(extra="forbid")

    day:    int  = Field(..., ge=0, le=6)
    open:   str  = Field(..., max_length=5)
    close:  str  = Field(..., max_length=5)
    closed: bool = False


class CompanyServices(BaseModel):
    """Which services a company handles, besides money orders (which
    keep their own ``money_orders`` switch). Every one defaults to
    True: a company handles everything until a store switches it off.
    ``Transfers.Services.COMPANY_SERVICES`` lists the same keys."""

    model_config = ConfigDict(extra="forbid")

    transfer:     bool = True
    bill_payment: bool = True
    top_up:       bool = True
    recharge:     bool = True


class MTCompanyEntry(BaseModel):
    """One money-transfer company on the store's roster. ``enabled``
    False hides it from the daily book + transfer form without
    losing the name (historical MT-summary rows keep referencing
    it). Deep validation (dedupe, caps, no commas) lives in
    ``Transfers.Services.encode_mt_companies``."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name:    str  = Field(..., max_length=80)
    enabled: bool = True
    # Sells money orders: the company appears on the daily book's
    # Money orders tab. Missing = True (the default for every store).
    money_orders: bool = True
    # What the company charges the store per money order, in dollars.
    # The Monthly P&L takes count × charge off the money order fees.
    # Missing (None) on a save keeps the saved charge; 0 clears it.
    money_order_charge: float | None = Field(None, ge=0, le=100)
    # The services the company handles. Missing (None) on a save
    # keeps the saved ones, so a client that predates the field
    # cannot switch anything back on.
    services: CompanyServices | None = None
    # The store's agent (location) number with this company, shown in
    # Settings for the store's own reference. Missing (None) on a save
    # keeps the saved number; "" clears it.
    agent_number: str | None = Field(None, max_length=30)


class StoreInfoRow(BaseModel):
    """Read shape — fields the SPA's settings page renders.
    Slug / plan / billing fields are read-only here; the
    superadmin owns those.

    Receipt customization fields drive ``/app/transfers/{id}/receipt``
    — empty values fall back to the default layout (store name +
    system footer)."""

    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    slug: str
    email: str = ""
    phone: str = ""
    address: str = ""
    address_line2: str = ""
    city: str = ""
    state: str = ""
    zip_code: str = ""
    plan: str = "trial"
    federal_tax_rate: float = 0.01
    sales_tax_rate: float = 0.0
    is_active: bool = True
    receipt_logo_url: str = ""
    receipt_footer:   str = ""
    receipt_tax_id:   str = ""
    timezone:         str = ""
    timezone_choices: list[str] = []
    # Always exactly 7 entries on the read side (the adapter
    # substitutes defaults when the column is NULL) so the SPA
    # can render a complete schedule without nullability checks.
    store_hours:      list[StoreHourEntry] = []
    enforce_business_hours: bool = False
    timeclock_require_passkey: bool = False
    timeclock_geofence_lat:       float | None = None
    timeclock_geofence_lng:       float | None = None
    timeclock_geofence_radius_m:  int  = 100
    timeclock_require_geofence:   bool = False
    timeclock_late_minutes_threshold: int = 5
    legal_name:       str = ""
    ein:              str = ""
    business_address: str = ""
    # Full MT-company roster (enabled + disabled) for the Settings
    # section. The daily book / transfer form consume only the
    # enabled subset via store_mt_companies().
    mt_companies: list[MTCompanyEntry] = []
    # The transfer form's country picker, in order (the built-in
    # list until the store edits it).
    transfer_countries: list[str] = []


class StoreInfoResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    store: StoreInfoRow
    referral_code: str | None = None


class StoreInfoUpdateRequest(BaseModel):
    """PUT body. Only the operator-editable fields. Slug,
    plan, billing, retention etc. stay server-managed."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name:             str | None = Field(None, max_length=120)
    email:            str | None = Field(None, max_length=120)
    phone:            str | None = Field(None, max_length=40)
    address:          str | None = Field(None, max_length=255)
    address_line2:    str | None = Field(None, max_length=255)
    city:             str | None = Field(None, max_length=60)
    state:            str | None = Field(None, max_length=2)
    zip_code:         str | None = Field(None, max_length=10)
    federal_tax_rate: float | None = Field(None, ge=0, le=1)
    sales_tax_rate:   float | None = Field(None, ge=0, le=1)
    receipt_logo_url: str | None = Field(None, max_length=500)
    receipt_footer:   str | None = Field(None, max_length=500)
    receipt_tax_id:   str | None = Field(None, max_length=40)
    timezone:         str | None = Field(None, max_length=60)
    store_hours:      list[StoreHourEntry] | None = None
    enforce_business_hours: bool | None = None
    timeclock_require_passkey: bool | None = None
    timeclock_geofence_lat:       float | None = Field(None, ge=-90, le=90)
    timeclock_geofence_lng:       float | None = Field(None, ge=-180, le=180)
    timeclock_geofence_radius_m:  int   | None = Field(None, ge=10, le=10_000)
    timeclock_require_geofence:   bool  | None = None
    timeclock_late_minutes_threshold: int | None = Field(None, ge=0, le=240)
    # Compliance / receipt identity fields. These are in the read
    # schema + EDITABLE_STORE_FIELDS and the Settings form sends them
    # on every save — they MUST be accepted here too, or `extra=forbid`
    # 422s the whole store-info PUT (regressed the General tab save).
    legal_name:       str | None = Field(None, max_length=200)
    ein:              str | None = Field(None, max_length=20)
    business_address: str | None = Field(None, max_length=500)
    # Replaces the whole roster in one save (same all-fields-at-once
    # posture as the rest of the Settings form). None = untouched.
    mt_companies: list[MTCompanyEntry] | None = None
    # Replaces the whole country list. None = untouched. Deep
    # validation in ``Transfers.Services.encode_transfer_countries``.
    transfer_countries: list[str] | None = Field(None, max_length=100)
