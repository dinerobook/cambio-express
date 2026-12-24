"""DayClose — Request/response schemas.

Money crosses the API as dollars floats (the app-wide contract);
cents stay in the DB + Services (P0-3 convention). ``cash_counted``
is nullable end-to-end: null means "drawer not counted", which is
different from a counted $0.00.
"""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from api.Core.Uploads import b64_len

# A department type's key. The list is the superadmin's
# (``retail_department_type``, owner 2026-12-10), so it is checked
# against the table, not spelled out here.
DepartmentType = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9_]{1,30}$"),
]
RevenueMode = Literal["full_sale", "commission_only", "pass_through", "offset_expense"]
# A department type group's key. The list is the superadmin's
# (``retail_department_type_group``, owner 2026-12-14), checked against
# the table.
TypeGroupKey = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9_]{1,20}$"),
]
# Which Daily book column a store's line for the type sits in.
BookSide = Literal["in", "out"]

# A name of spaces is no name.
DepartmentName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80),
]
TypeName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60),
]


class DepartmentTypeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    key: str
    name: str
    group_key: TypeGroupKey
    revenue_mode: RevenueMode
    commission_rate: float | None
    allow_tax: bool
    default_track_inventory: bool
    allow_negative_sales: bool
    enable_margin: bool
    book_side: BookSide
    # Where the Daily book puts the type's sales: null = the store's own
    # line for the type, "merchandise" = the tax report's Taxable / Non
    # tax, else a built-in line's key ("fuel_amount").
    book_line: str | None
    # Whether a department of the type may keep a commission.
    takes_commission: bool
    sort_order: int
    # How many of the stores' departments have it, deleted ones too:
    # the count Delete is refused on (superadmin list only; 0 on the
    # store's own read).
    department_count: int
    # The departments stores still use (not deleted): the number the
    # superadmin's list shows.
    active_department_count: int = 0


class DepartmentTypeGroupRow(BaseModel):
    """The heading a kind of type sits under in a type picker."""
    model_config = ConfigDict(extra="forbid")

    id: int
    key: str
    name: str
    # What belongs under it, in a few words ("" = none).
    example: str
    sort_order: int
    # How many types sit in it (a group with any cannot be deleted).
    type_count: int


class DepartmentTypeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    types: list[DepartmentTypeRow]
    # Every group, in order, with or without types.
    groups: list[DepartmentTypeGroupRow]
    # What a type's `book_line` may be ("merchandise" = the tax report's
    # split, then the built-in Daily book lines), for the type form.
    book_lines: list[str]


class DepartmentTypeGroupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group: DepartmentTypeGroupRow


class DepartmentTypeGroupWriteRequest(BaseModel):
    """A group's words (superadmin): a new group goes last. No example
    = it stays as it is."""
    model_config = ConfigDict(extra="forbid")

    name: TypeName
    example: str | None = Field(None, max_length=120)


class DepartmentTypeGroupOrderRequest(BaseModel):
    """Every group's id, in the new order."""
    model_config = ConfigDict(extra="forbid")

    ids: list[int] = Field(..., min_length=1, max_length=200)


class DepartmentTypeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: DepartmentTypeRow


class DepartmentTypeChangesResponse(BaseModel):
    """What saving a type's rules would change in the stores (read
    only): how many departments lose tax, "negative sales" or their
    margin, and in how many stores. The edit popup asks first when
    it is not 0."""
    model_config = ConfigDict(extra="forbid")

    departments: int
    stores: int


class DepartmentTypeWriteRequest(BaseModel):
    """A type and its rules (superadmin). On an edit, an omitted field
    is left as it is; ``commission_rate`` 0 clears it."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: TypeName | None = None
    group_key: TypeGroupKey | None = None
    revenue_mode: RevenueMode | None = None
    # A fraction (0.06 = 6 %), only for commission_only.
    commission_rate: float | None = Field(None, ge=0, le=1)
    allow_tax: bool | None = None
    default_track_inventory: bool | None = None
    allow_negative_sales: bool | None = None
    enable_margin: bool | None = None
    # Sales (money in) or Tenders (money paid out). Decides where a
    # store's line for the type is made; a line made already stays.
    book_side: BookSide | None = None
    # "" = the store's own line for the type; "merchandise" = the tax
    # report's split; else a built-in Daily book line's key.
    book_line: str | None = Field(None, max_length=30)
    sort_order: int | None = Field(None, ge=0, le=10000)


class _DepartmentExtras(BaseModel):
    """A department's own settings (owner, 2026-12-10). None leaves one
    as it is; 0 clears the margin and the ring limits."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    track_inventory: bool | None = None
    is_negative_sales: bool | None = None
    is_ebt: bool | None = None
    # A fraction (0.30 = 30 %).
    retail_margin: float | None = Field(None, ge=0, le=1)
    # The share of its sales the store keeps, a fraction (0.05 = 5 %).
    # 0 clears it; a type that keeps no commission never has one.
    commission_rate: float | None = Field(None, ge=0, le=1)
    min_ring_cents: int | None = Field(None, ge=0, le=100_000_000)
    max_ring_cents: int | None = Field(None, ge=0, le=100_000_000)
    age_time_restricted: bool | None = None
    import_to_deli: bool | None = None
    pos_icon: str | None = Field(None, max_length=40)

# The register's department number ("POS Dept No"): digits as the
# register sends them, kept as text so leading zeros survive.
PosCode = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9A-Za-z]{1,20}$"),
]
NacsCode = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9A-Za-z]{0,10}$"),
]


# Where a department's sales go on the store Daily book: "type" (what
# its type says), "new" (a line made now, named ``book_line_name``),
# "merchandise" (the tax report's split), "none", or a line's key.
BookLineChoice = Annotated[
    str, StringConstraints(
        strip_whitespace=True, max_length=40, pattern=r"^([a-z_]+|line:\d+)$",
    ),
]
BookLineName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40),
]


class DepartmentWriteRequest(_DepartmentExtras):

    name:       DepartmentName
    sort_order: int = Field(0, ge=0, le=10000)
    parent_id:  int | None = Field(None, ge=1)
    department_type: DepartmentType = "merchandise"
    is_taxable: bool = True
    # The department's own tax rate as a fraction (0.0825 = 8.25 %);
    # None = not set. Ignored (stored as none) when not taxable.
    tax_rate:   float | None = Field(None, ge=0, le=1)
    min_age:    int | None = Field(None, ge=1, le=99)
    nacs_code:  NacsCode = ""
    pos_codes:  list[PosCode] = Field(default_factory=list, max_length=20)
    # None = follows its type; sent only by a person who may change the
    # Chart of accounts.
    book_line:  BookLineChoice | None = None
    book_line_name: BookLineName | None = None


class DepartmentUpdateRequest(_DepartmentExtras):

    name:       DepartmentName | None = None
    sort_order: int | None = Field(None, ge=0, le=10000)
    # No is_active: a department is deleted, never switched off
    # (owner, 2026-12-10).
    # 0 clears the parent link (None = leave unchanged — see the
    # PATCH-style semantics in update_department).
    parent_id:  int | None = Field(None, ge=0)
    department_type: DepartmentType | None = None
    is_taxable: bool | None = None
    # A fraction (0.0825 = 8.25 %). 0 clears it, None = leave
    # unchanged. Turning taxable off clears it too.
    tax_rate:   float | None = Field(None, ge=0, le=1)
    # 0 clears the age limit (None = leave unchanged).
    min_age:    int | None = Field(None, ge=0, le=99)
    nacs_code:  NacsCode | None = None
    # The complete list of register numbers for this department
    # (None = leave unchanged, [] = none).
    pos_codes:  list[PosCode] | None = Field(None, max_length=20)
    # None = its Daily book line stays as it is.
    book_line:  BookLineChoice | None = None
    book_line_name: BookLineName | None = None


class DepartmentRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    sort_order: int
    is_active: bool
    parent_id: int | None
    parent_name: str
    department_type: DepartmentType
    is_taxable: bool
    tax_rate: float | None
    min_age: int | None
    nacs_code: str
    pos_codes: list[str]
    track_inventory: bool
    is_negative_sales: bool
    is_ebt: bool
    retail_margin: float | None
    commission_rate: float | None
    min_ring_cents: int | None
    max_ring_cents: int | None
    age_time_restricted: bool
    import_to_deli: bool
    pos_icon: str
    # Where its sales go on the Daily book: a line's key, "merchandise"
    # (the tax report's split) or "none"; and whether that is what its
    # type says rather than the store's own choice.
    book_line: str
    book_line_from_type: bool
    # A person said what it is (and what is kept of its sales).
    answered: bool
    # Why the Departments page asks what this one is, None = settled:
    # "kind" (its name leaves a doubt or says something else), "line"
    # (no Daily book line yet), "commission" (nobody said what the
    # store keeps).
    needs: Literal["kind", "line", "commission"] | None
    # In the last 30 days it came in the other way round on most of its
    # days: sales as a minus, or payouts as a plus.
    wrong_way: bool


class DepartmentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    departments: list[DepartmentRow]


class DepartmentSuggestionResponse(BaseModel):
    """What a department's name says. `department_type` is null when a
    person has to say it; `by_way` is the type it gets when its money
    comes "in" and when it goes "out"."""
    model_config = ConfigDict(extra="forbid")

    department_type: DepartmentType | None
    by_way: dict[Literal["in", "out"], DepartmentType]


class MissingDepartmentNumber(BaseModel):
    """A department number the register sold under that no department
    holds. `name` is the register's own name for it; `last_amount` is
    what it sold on `last_day` (dollars, after refunds and promotions)."""
    model_config = ConfigDict(extra="forbid")

    code: str
    name: str
    first_day: str
    last_day: str
    last_amount: float


class MissingDepartmentNumbersResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    numbers: list[MissingDepartmentNumber]


class DepartmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department: DepartmentRow


# ── Modisoft department import ─────────────────────────────

# A Modisoft departments export is a few kilobytes; this leaves room.
MAX_DEPARTMENT_IMPORT_BYTES = 2 * 1024 * 1024
MAX_DEPARTMENT_IMPORT_ROWS = 2_000

# DineroBook's type group for a Modisoft type ("" = blank or unknown).
TypeGroup = Literal["merchandise", "fuel", "lottery", "services", "misc", ""]


class DepartmentImportCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_base64: str = Field(
        ..., min_length=1, max_length=b64_len(MAX_DEPARTMENT_IMPORT_BYTES),
    )


class DepartmentImportCheckRow(BaseModel):
    """One department of the file, planned against the store."""
    model_config = ConfigDict(extra="forbid")

    line: int
    name: str
    pos_code: str | None
    modisoft_type: str
    type_group: TypeGroup
    # DineroBook's type: from Modisoft's for Fuel / Merchandise / Misc,
    # from the name for Lottery / Services (type_sure false when the
    # name leaves a doubt).
    department_type: DepartmentType
    type_sure: bool
    # Its money goes out; the type it gets when the person picks In or
    # Out.
    money_out: bool
    by_way: dict[Literal["in", "out"], DepartmentType]
    is_taxable: bool | None
    tax_rate: float | None
    # 0 = no age limit, None = the cell was blank.
    min_age: int | None
    nacs_code: str | None
    items: int | None
    status: Literal["new", "update", "same", "skip"]
    existing_id: int | None
    existing_name: str
    existing_type: DepartmentType | None
    changes: list[Literal["name", "type", "tax", "age", "nacs", "pos"]]
    problem: Literal["duplicate_name", "duplicate_pos", "pos_taken", "name_taken"] | None
    problem_name: str
    # Not on the register (Modisoft's -1) and no items: offered unticked.
    unused: bool
    include: bool


class DepartmentImportIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal["no_name", "bad_number", "bad_pos", "bad_nacs"]
    count: int
    lines: list[int]


class DepartmentImportCheckResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[DepartmentImportCheckRow]
    columns_used: list[str]
    columns_ignored: list[str]
    issues: list[DepartmentImportIssue]


class DepartmentImportRow(BaseModel):
    """A reviewed row: the file's values plus the type the person chose.
    None leaves a matched department's value alone."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name:       DepartmentName
    pos_code:   PosCode | None = None
    department_type: DepartmentType
    # The person's In (false) or Out (true); None leaves it.
    money_out:  bool | None = None
    is_taxable: bool | None = None
    tax_rate:   float | None = Field(None, ge=0, le=1)
    # 0 = no age limit.
    min_age:    int | None = Field(None, ge=0, le=99)
    nacs_code:  NacsCode | None = None
    # false: the type is a guess nobody looked at. The Departments page
    # then goes on asking what it is.
    answered:   bool = True


class DepartmentImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    rows: list[DepartmentImportRow] = Field(
        ..., min_length=1, max_length=MAX_DEPARTMENT_IMPORT_ROWS,
    )


class DepartmentImportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created: int
    updated: int
    unchanged: int


class DepartmentSaleLine(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    department_id: int = Field(..., ge=1)
    # May be below zero: a paid-out department (lottery cashed) is a
    # minus line on a register's close. The register import writes
    # such lines, and saving that close again by hand (to count its
    # drawer) sends them back, so this route must take them.
    amount:        float


class RegisterCloseWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    register_label: str = Field(..., min_length=1, max_length=40)
    shift_label:    str = Field("", max_length=40)
    gross_sales:    float = Field(..., ge=0)
    sales_tax:      float = Field(0, ge=0)
    cash_total:     float = Field(0, ge=0)
    card_total:     float = Field(0, ge=0)
    other_total:    float = Field(0, ge=0)
    cash_counted:   float | None = Field(None, ge=0)
    notes:          str = Field("", max_length=500)
    department_sales: list[DepartmentSaleLine] = Field(
        default_factory=list, max_length=200,
    )


class DepartmentSaleRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: int
    department_name: str
    amount: float


class RegisterCloseRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    register_label: str
    shift_label: str
    gross_sales: float
    sales_tax: float
    cash_total: float
    card_total: float
    other_total: float
    cash_counted: float | None
    over_short: float | None
    tender_variance: float
    notes: str
    source: str
    department_sales: list[DepartmentSaleRow]


class DepartmentTotalRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: int
    department_name: str
    amount: float


class DayCloseSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str
    closes: list[RegisterCloseRow]
    department_totals: list[DepartmentTotalRow]
    gross_sales: float
    sales_tax: float
    cash_total: float
    card_total: float
    other_total: float
    over_short: float | None
    tender_variance: float
    uncounted_drawers: int
