"""Check cashing — request / response schemas.

Money crosses the API as dollars (the app-wide contract); cents stay
in the database. A fee is ``fee_kind`` + ``fee_value``: for
``percent`` the value is a percent (1.5 = 1.5%), for ``flat`` it is
dollars (3.00). Both are stored as the value × 100 (basis points or
cents). Lists use the shared pagination envelope.
"""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FeeKind = Literal["percent", "flat"]
PartyStatus = Literal["normal", "trusted", "blocked"]
ExpiredIdMode = Literal["warn", "block"]
IdType = Literal[
    "drivers_license", "state_id", "passport", "matricula",
    "military_id", "other",
]

# A percent fee above 100% or a flat fee above $10,000 is a typo.
MAX_PERCENT = 100.0
MAX_FLAT = 10_000.0
# Base charge limits (dollars).
MAX_MONEY = 1_000_000.0


def _check_fee(kind: str | None, value: float | None, *, required: bool) -> None:
    if kind is None:
        if value is not None:
            raise ValueError("Pick percent or dollar amount for the fee.")
        if required:
            raise ValueError("A fee type is required.")
        return
    if value is None:
        raise ValueError("Enter the fee amount.")
    cap = MAX_PERCENT if kind == "percent" else MAX_FLAT
    if value > cap:
        raise ValueError(
            "The fee percent cannot be over 100." if kind == "percent"
            else "The fee cannot be over $10,000.",
        )


class _FeeFields(BaseModel):
    """Optional own fee — the customer's or the company's. NULL kind
    means "use the next rule" (company, then the store default)."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    fee_kind:  FeeKind | None = None
    fee_value: float | None = Field(None, ge=0)

    @model_validator(mode="after")
    def _fee_pair(self) -> "_FeeFields":
        _check_fee(self.fee_kind, self.fee_value, required=False)
        return self


# ── Settings ───────────────────────────────────────────────


class CheckSettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    default_fee_kind:  FeeKind
    default_fee_value: float = Field(..., ge=0)
    # Both set = checks under ``base_charge_under`` pay at least
    # ``base_charge``; both empty = no base charge.
    base_charge:       float | None = Field(None, gt=0, le=MAX_MONEY)
    base_charge_under: float | None = Field(None, gt=0, le=MAX_MONEY)
    expired_id_mode:   ExpiredIdMode = "warn"
    # Most one customer may cash in one store day across the owner's
    # stores before a manager must approve; empty = no limit.
    daily_limit:       float | None = Field(None, gt=0, le=MAX_MONEY)
    # The business as FinCEN knows it, for CTRs (PR 6a). All optional;
    # the CTR page says what is still missing.
    legal_name:        str = Field("", max_length=150)
    ein:               str = Field("", pattern=r"^(\d{9})?$")
    street:            str = Field("", max_length=100)
    city:              str = Field("", max_length=50)
    state:             str = Field("", pattern=r"^([A-Z]{2})?$")
    zip_code:          str = Field("", pattern=r"^(\d{5}|\d{9})?$")
    contact_name:      str = Field("", max_length=100)
    contact_phone:     str = Field("", pattern=r"^\d{0,16}$")
    msb_registration:  str = Field("", max_length=30)
    # FinCEN's Southwest Border order: report cash from $1,000.
    gto_enabled:       bool = False
    # Compare names with the OFAC list; missing (an older page) = keep.
    ofac_enabled:      bool | None = None

    @model_validator(mode="after")
    def _rules(self) -> "CheckSettingsBody":
        _check_fee(self.default_fee_kind, self.default_fee_value, required=True)
        if (self.base_charge is None) != (self.base_charge_under is None):
            raise ValueError(
                "Enter both the base charge and the check amount it applies under, "
                "or leave both empty.",
            )
        return self


class CheckSettingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_fee_kind:  FeeKind
    default_fee_value: float
    base_charge:       float | None
    base_charge_under: float | None
    expired_id_mode:   ExpiredIdMode
    daily_limit:       float | None
    legal_name:        str
    ein:               str
    street:            str
    city:              str
    state:             str
    zip_code:          str
    contact_name:      str
    contact_phone:     str
    msb_registration:  str
    gto_enabled:       bool
    ofac_enabled:      bool


# ── Customers ──────────────────────────────────────────────


class CheckCustomerIdBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id_type:    IdType
    id_number:  str = Field(..., min_length=1, max_length=60)
    issuer:     str = Field("", max_length=60)
    expires_on: date | None = None


class CheckCustomerIdRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    id_type: str
    id_number: str
    issuer: str
    expires_on: date | None
    expired: bool
    # Pictures of this ID (picture ids; null = none yet).
    front_picture_id: int | None = None
    back_picture_id: int | None = None


class _CheckCustomerFields(_FeeFields):
    full_name:     str = Field(..., min_length=1, max_length=120)
    dob:           date | None = None
    phone_country: str = Field("+1", max_length=8)
    phone_number:  str = Field("", max_length=40)
    address:       str = Field("", max_length=255)
    status:        PartyStatus = "normal"
    status_reason: str = Field("", max_length=255)
    notes:         str = Field("", max_length=4000)


class CheckCustomerCreateBody(_CheckCustomerFields):
    # No check is cashed without an ID on file (owner, 2026-11-07),
    # so a customer is born with at least one.
    ids: list[CheckCustomerIdBody] = Field(..., min_length=1, max_length=10)


class CheckCustomerUpdateBody(_CheckCustomerFields):
    """The whole profile except the IDs, which have their own routes."""


class CheckCustomerRow(BaseModel):
    """One line of the customer list."""
    model_config = ConfigDict(extra="forbid")

    id: int
    full_name: str
    phone_country: str
    phone_number: str
    status: str
    # The first ID, masked to its last 4 characters, for the list.
    id_summary: str
    has_expired_id: bool
    home_store_name: str
    created_at: str


class CheckCustomerDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    full_name: str
    dob: date | None
    phone_country: str
    phone_number: str
    address: str
    status: str
    status_reason: str
    fee_kind: str | None
    fee_value: float | None
    notes: str
    ids: list[CheckCustomerIdRow]
    # CTR details (PR 6a). The SSN / ITIN shows masked (``tin_masked``);
    # a manager reveals it with POST /customers/{id}/reveal-tin.
    tin_type: str
    tin_masked: str
    occupation: str
    city: str
    state: str
    zip_code: str
    country: str
    gender: str
    # What a CTR would still need from this profile.
    ctr_missing: list[str]
    # The customer's photo (picture id; null = none yet).
    photo_picture_id: int | None = None
    home_store_name: str
    created_at: str
    updated_at: str


class CheckCustomerListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[CheckCustomerRow]
    total: int
    page: int
    total_pages: int


class CheckCustomerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer: CheckCustomerDetail


# ── Companies ──────────────────────────────────────────────


class CheckCompanyBody(_FeeFields):
    name:           str = Field(..., min_length=1, max_length=160)
    # 9-digit ABA routing number; the service checks its check digit.
    routing_number: str = Field("", pattern=r"^(\d{9})?$")
    account_number: str = Field("", pattern=r"^\d{0,20}$")
    address:        str = Field("", max_length=255)
    phone:          str = Field("", max_length=40)
    status:         PartyStatus = "normal"
    status_reason:  str = Field("", max_length=255)
    notes:          str = Field("", max_length=4000)

    @model_validator(mode="after")
    def _numbers_together(self) -> "CheckCompanyBody":
        if bool(self.routing_number) != bool(self.account_number):
            raise ValueError(
                "Enter both the routing and the account number, or neither.",
            )
        return self


class CheckCompanyRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    routing_number: str
    # Masked to the last 4 digits.
    account_last4: str
    phone: str
    status: str
    home_store_name: str
    created_at: str


class CheckCompanyDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    routing_number: str
    account_number: str
    address: str
    phone: str
    status: str
    status_reason: str
    fee_kind: str | None
    fee_value: float | None
    notes: str
    home_store_name: str
    created_at: str
    updated_at: str


class CheckCompanyListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[CheckCompanyRow]
    total: int
    page: int
    total_pages: int


class CheckCompanyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: CheckCompanyDetail


# ── Cash a check ───────────────────────────────────────────

ReviewLevel = Literal["info", "warn", "approve", "block"]
CheckStatus = Literal["cashed", "declined", "voided"]
BadCheckReason = Literal["nsf", "closed_account", "stop_payment", "fraud", "other"]
BadCheckStatus = Literal["open", "paid", "written_off"]


class CheckReviewBody(BaseModel):
    """What the cashier has typed so far; the answer is the fee and
    the review. Changes nothing."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    customer_id:  int | None = Field(None, ge=1)
    company_id:   int | None = Field(None, ge=1)
    check_number: str = Field("", max_length=20)
    check_date:   date | None = None
    amount:       float = Field(0, ge=0, le=MAX_MONEY)


class CheckFeeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str | None
    # Percent (1.5) or dollars, as on the settings page.
    value: float | None
    fee: float
    # customer, company or store: whose fee rule this is.
    source: str
    base_applied: bool


class OfacHitOut(BaseModel):
    """An entry of the OFAC list a name brings up, as published."""
    model_config = ConfigDict(extra="forbid")

    uid: int
    kind: Literal["individual", "entity"]
    name: str
    aliases: list[str]
    programs: str
    # Dates and places of birth, nationality, documents.
    remarks: str
    # The whole name, not just part of it.
    same_name: bool


class CheckReviewItemOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    level: ReviewLevel
    count: int | None
    amount: float | None
    day: date | None
    # ``ctr_details``: the profile fields the CTR still needs.
    fields: list[str] = []
    # ``customer_ofac_*`` / ``company_ofac_*``: the entries to compare.
    hits: list[OfacHitOut] = []


class CheckReviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fee: CheckFeeOut | None
    items: list[CheckReviewItemOut]
    today_count: int
    today_total: float


class CashCheckBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    customer_id:  int = Field(..., ge=1)
    company_id:   int = Field(..., ge=1)
    check_number: str = Field("", max_length=20)
    check_date:   date | None = None
    amount:       float = Field(..., gt=0, le=MAX_MONEY)
    # What the cashier charges; the suggested fee is saved beside it.
    fee:          float = Field(0, ge=0, le=MAX_MONEY)
    # Review codes the cashier ticked (warnings and approvals).
    acknowledged: list[str] = Field(default_factory=list, max_length=20)
    decision:     Literal["cash", "decline"] = "cash"
    reason:       str = Field("", max_length=255)
    micr:         str = Field("", max_length=120)
    # Pictures of this check saved first with POST /pictures.
    picture_ids:  list[int] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def _decline_reason(self) -> "CashCheckBody":
        if self.decision == "decline" and not self.reason.strip():
            raise ValueError("Say why the check is not accepted.")
        return self


class BadCheckBrief(BaseModel):
    """A cashed check's bad check, on its row."""
    model_config = ConfigDict(extra="forbid")

    id: int
    status: BadCheckStatus
    reason: BadCheckReason
    balance: float


class CashedCheckRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    store_name: str
    store_day: date
    created_at: str
    customer_id: int
    customer_name: str
    company_id: int
    company_name: str
    check_number: str
    check_date: date | None
    amount: float
    fee: float
    cash: float
    status: CheckStatus
    reason: str
    void_reason: str
    cashier_name: str
    warnings: list[str]
    approved: bool
    # A manager, at the store that cashed it, on that store day.
    can_void: bool
    front_picture_id: int | None = None
    back_picture_id: int | None = None
    # Set once the bank sent the check back.
    bad_check: BadCheckBrief | None = None
    # A manager, at the store that cashed it, while it is not one yet.
    can_report_bad: bool = False
    # check_cashing_checks.update / .delete, at the store that took it.
    can_edit: bool = False
    can_delete: bool = False
    # When the OFAC list the names were compared with was current;
    # empty = not compared.
    ofac_list_at: str = ""


class CashedCheckResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check: CashedCheckRow


class CashedCheckListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[CashedCheckRow]
    total: int
    page: int
    total_pages: int


class EditCheckBody(BaseModel):
    """Correct a check brought to the counter."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    customer_id:  int = Field(..., ge=1)
    company_id:   int = Field(..., ge=1)
    check_number: str = Field("", max_length=20)
    check_date:   date | None = None
    amount:       float = Field(..., gt=0, le=MAX_MONEY)
    fee:          float = Field(0, ge=0, le=MAX_MONEY)


class VoidCheckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(..., min_length=1, max_length=255)


class CheckStatsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # store = this store; all = every store under the same owner.
    scope: Literal["store", "all"]
    count: int
    total: float
    biggest: float
    average: float
    last_day: date | None
    last_amount: float | None
    declined: int
    voided: int


class CheckActivityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # "all" only when the owner has more than one store.
    stats: list[CheckStatsOut]
    recent: list[CashedCheckRow]


class CompanyCustomerRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    full_name: str
    status: str
    checks: int
    last_day: date


class CompanyCustomersResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[CompanyCustomerRow]


class CompanyLookupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # None when no company with these numbers is on file.
    company: CheckCompanyDetail | None


# ── Bad checks ─────────────────────────────────────────────


class ReportBadCheckBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    reason:      BadCheckReason
    # The store day the bank's notice came in.
    returned_on: date
    # The returned-check fee charged to the customer (dollars).
    fee:         float = Field(0, ge=0, le=MAX_FLAT)
    note:        str = Field("", max_length=255)


class BadCheckPaymentBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    amount: float = Field(..., gt=0, le=MAX_MONEY)
    note:   str = Field("", max_length=255)


class WriteOffBadCheckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(..., min_length=1, max_length=255)

    @model_validator(mode="after")
    def _say_why(self) -> "WriteOffBadCheckBody":
        if not self.note.strip():
            raise ValueError("Say why it is written off.")
        return self


class BadCheckRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    # The store that cashed the check.
    store_name: str
    cashed_check_id: int
    cashed_on: date
    customer_id: int
    customer_name: str
    company_id: int
    company_name: str
    check_number: str
    amount: float
    reason: BadCheckReason
    returned_on: date
    fee: float
    owed: float
    paid: float
    balance: float
    status: BadCheckStatus
    note: str
    write_off_note: str
    created_at: str


class BadCheckListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[BadCheckRow]
    total: int
    page: int
    total_pages: int
    # Every open bad check of the owner's stores, whatever the filters.
    open_count: int
    open_owed: float


class BadCheckPaymentRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    paid_on: date
    amount: float
    note: str
    store_name: str
    taken_by: str
    can_delete: bool = False


class BadCheckDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bad_check: BadCheckRow
    check: CashedCheckRow
    payments: list[BadCheckPaymentRow]
    # check_cashing.create while open; a manager writes off.
    can_pay: bool
    can_write_off: bool
    # check_cashing_checks.update / .delete, at the store that cashed
    # it; undoing a write-off is a correction.
    can_edit: bool = False
    can_delete: bool = False


# ── Checks and reports ─────────────────────────────────────


class CheckTotalsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cashed: int
    amount: float
    fees: float
    cash: float
    average: float
    declined: int
    voided: int


class CheckReportStoreRow(CheckTotalsOut):
    store_id: int
    store_name: str


class CheckReportDayRow(CheckTotalsOut):
    day: date


class CheckReportPartyRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    cashed: int
    amount: float


class CheckReportBadChecks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Right now, whatever the period.
    open_count: int
    open_owed: float
    # Sent back by the bank in the period (owed = check + fee).
    returned: int
    returned_owed: float
    # Paid back in the period.
    paid_back: float


class CheckReportStoreOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str


class CheckReportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_day: date
    to_day: date
    totals: CheckTotalsOut
    # Every store in the report (each with check cashing on); one row
    # per store with activity.
    store_options: list[CheckReportStoreOption]
    stores: list[CheckReportStoreRow]
    days: list[CheckReportDayRow]
    companies: list[CheckReportPartyRow]
    customers: list[CheckReportPartyRow]
    bad_checks: CheckReportBadChecks


# ── The activated computer ─────────────────────────────────

class CheckDeviceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The Admin's name for this computer ("Front counter").
    name: str = Field(..., min_length=1, max_length=60)
    # The Check Desk Windows app's signature. Missing from a plain
    # browser, which cannot be activated (409).
    proof: "CheckDeviceProofBody | None" = None


class CheckDeviceProofBody(BaseModel):
    """The computer's key signing a challenge from GET /device/challenge."""
    model_config = ConfigDict(extra="forbid")

    public_key: str = Field(..., min_length=1, max_length=255)
    challenge: str = Field(..., min_length=1, max_length=2000)
    signature: str = Field(..., min_length=1, max_length=255)


class CheckDeviceChallengeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge: str


class CheckStoreDeviceResponse(BaseModel):
    """A store's check cashing computer as the platform sees it."""
    model_config = ConfigDict(extra="forbid")

    # Empty when no computer is activated.
    name: str
    last_seen_at: str
    # When the store may move it itself; empty = now.
    next_move_at: str


class CheckDeviceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # this: the activated computer; other: another one is; none: no
    # computer is activated for the store yet.
    state: Literal["this", "other", "none"]
    name: str
    activated_at: str
    activated_by: str
    last_seen_at: str
    # When another computer may take over; empty = now.
    next_move_at: str


# ── Pictures ──────────────────────────────────────────────

# The base64 text of the largest picture accepted (8 MB → ~10.7 MB).
MAX_PICTURE_BASE64 = 11 * 1024 * 1024

PictureKind = Literal["check_front", "check_back", "id_front", "id_back", "photo"]


class CheckPictureBody(BaseModel):
    """A picture from a file or the computer's camera, as base64. A
    check picture needs nothing else; an ID picture names the customer
    and the ID; the photo names the customer."""
    model_config = ConfigDict(extra="forbid")

    kind:           PictureKind
    content_base64: str = Field(..., min_length=1, max_length=MAX_PICTURE_BASE64)
    customer_id:    int | None = Field(None, ge=1)
    id_row_id:      int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def _owner(self) -> "CheckPictureBody":
        if self.kind in ("id_front", "id_back"):
            if not (self.customer_id and self.id_row_id):
                raise ValueError("Name the customer and the ID.")
        elif self.kind == "photo":
            if not self.customer_id or self.id_row_id:
                raise ValueError("Name the customer.")
        elif self.customer_id or self.id_row_id:
            raise ValueError("A check picture belongs to the check.")
        return self


class CheckPictureResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    kind: PictureKind
    width: int
    height: int
    size_bytes: int


# ── CTR (PR 6a) ────────────────────────────────────────────

TinType = Literal["ssn", "itin", "foreign"]
Gender = Literal["", "male", "female", "unknown"]


class CheckCtrDetailsBody(BaseModel):
    """What a CTR needs about the customer. ``tin`` empty keeps the
    number on file; a new one replaces it."""

    model_config = ConfigDict(extra="forbid")

    dob:        date
    tin_type:   TinType
    tin:        str = Field("", max_length=25)
    occupation: str = Field(..., min_length=1, max_length=50)
    address:    str = Field(..., min_length=1, max_length=100)
    city:       str = Field(..., min_length=1, max_length=50)
    state:      str = Field(..., min_length=2, max_length=3)
    zip_code:   str = Field(..., pattern=r"^[0-9A-Za-z]{3,9}$")
    country:    str = Field("US", pattern=r"^[A-Z]{2}$")
    gender:     Gender = ""

    @model_validator(mode="after")
    def _tin(self) -> "CheckCtrDetailsBody":
        tin = self.tin.replace("-", "").replace(" ", "")
        if tin and self.tin_type in ("ssn", "itin") and not (len(tin) == 9 and tin.isdigit()):
            raise ValueError("An SSN or ITIN is 9 digits.")
        if tin and self.tin_type == "itin" and not tin.startswith("9"):
            raise ValueError("An ITIN starts with 9.")
        self.tin = tin
        return self


class CheckTinResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tin_type: str
    tin: str


class CheckCtrRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    customer_id: int
    customer_name: str
    store_day: date
    kind: str
    cash: float
    check_count: int
    status: str
    due_on: date
    overdue: bool
    bsa_id: str
    filed_on: date | None
    store_name: str


class CheckCtrCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to_file: int
    overdue: int
    due_soon: int


class CheckCtrListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[CheckCtrRow]
    total: int
    page: int
    total_pages: int
    counts: CheckCtrCounts


class CheckCtrCheckRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    store_name: str
    company_name: str
    check_number: str
    amount: float
    fee: float
    cash: float
    created_at: str


class CheckCtrFiler(BaseModel):
    """The store's FinCEN details (CTR Part III and the location)."""

    model_config = ConfigDict(extra="forbid")

    legal_name: str
    dba_name: str
    ein: str
    street: str
    city: str
    state: str
    zip_code: str
    contact_name: str
    contact_phone: str
    msb_registration: str
    # The settings a CTR needs that are still blank.
    missing: list[str]


class CheckCtrPerson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str
    dob: date | None
    tin_type: str
    tin_masked: str
    occupation: str
    address: str
    city: str
    state: str
    zip_code: str
    country: str
    gender: str
    phone: str
    id_type: str
    id_number: str
    id_issuer: str
    missing: list[str]


class CheckCtrDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row: CheckCtrRow
    filer: CheckCtrFiler
    person: CheckCtrPerson
    checks: list[CheckCtrCheckRow]
    # Field 45 note for a Southwest Border report ("" otherwise).
    gto_mark: str
    filed_by: str


class CheckCtrResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ctr: CheckCtrDetail


class CheckCtrFileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bsa_id:   str = Field(..., pattern=r"^\d{14}$")
    filed_on: date


# ── OFAC ───────────────────────────────────────────────────

OfacAnswer = Literal["not_same", "same"]
OfacParty = Literal["customer", "company"]


class OfacDecisionBody(BaseModel):
    """A manager compared a customer or a company with one entry."""
    model_config = ConfigDict(extra="forbid")

    party:     OfacParty
    party_id:  int = Field(..., ge=1)
    entry_uid: int = Field(..., ge=1)
    decision:  OfacAnswer
    note:      str = Field(..., min_length=1, max_length=255)


class OfacDecisionRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    party: OfacParty
    party_id: int
    party_name: str
    party_dob: date | None
    entry_uid: int
    entry_name: str
    decision: OfacAnswer
    # The latest answer about this party and entry.
    counts: bool
    note: str
    decided_by: str
    decided_at: str
    store_name: str


class OfacDecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row: OfacDecisionRow


class OfacListStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    # False until the first copy of the list is in.
    ready: bool
    stale: bool
    entry_count: int
    checked_at: str


class OfacDecisionListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: OfacListStatus
    rows: list[OfacDecisionRow]
    total: int
    page: int
    total_pages: int
