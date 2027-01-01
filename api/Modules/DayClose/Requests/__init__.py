"""DayClose — Request/response schemas.

Money crosses the API as dollars floats (the app-wide contract);
cents stay in the DB + Services (P0-3 convention).
"""
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from api.Core.Uploads import b64_len

# A department type's key: a row of ``retail_department_type``, so it is
# checked against the table, not spelled out here.
DepartmentType = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9_]{1,30}$"),
]
RevenueMode = Literal["full_sale", "commission_only", "pass_through", "offset_expense"]
# One of the five types a person picks (its group's key), checked
# against ``retail_department_type_group``.
TypeGroupKey = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9_]{1,20}$"),
]
# Which Daily book column a store's line for the type sits in.

# A name of spaces is no name.
DepartmentName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80),
]


class DepartmentTypeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    name: str
    group_key: TypeGroupKey
    revenue_mode: RevenueMode
    commission_rate: float | None
    allow_tax: bool


class DepartmentTypeGroupRow(BaseModel):
    """A department type as a person picks it."""
    model_config = ConfigDict(extra="forbid")

    key: str
    name: str
    # What belongs under it, in a few words ("" = none).
    example: str


class DepartmentTypeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    types: list[DepartmentTypeRow]
    # Every group, in order.
    groups: list[DepartmentTypeGroupRow]


class _DepartmentExtras(BaseModel):
    """The ticks of Gilbarco's Department Maintenance and the type a
    person picks. None leaves one as it is."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    is_negative_sales: bool | None = None
    is_ebt: bool | None = None
    # The share of its sales the store keeps, a fraction (0.05 = 5 %).
    # 0 clears it; a type that keeps no commission never has one.
    commission_rate: float | None = Field(None, ge=0, le=1)
    is_discountable: bool | None = None
    is_department_key: bool | None = None
    is_coupon_key: bool | None = None
    on_till_report: bool | None = None
    # The type a person picked (Merchandise, Lottery, Service, Fuel,
    # Misc); its rule row follows from it. Wins over `department_type`.
    type_group: TypeGroupKey | None = None


# The register's department number ("POS Dept No"): digits as the
# register sends them, kept as text so leading zeros survive.
PosCode = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9A-Za-z]{1,20}$"),
]
NacsCode = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9A-Za-z]{0,10}$"),
]


class DepartmentWriteRequest(_DepartmentExtras):

    name:       DepartmentName
    department_type: DepartmentType = "merchandise"
    is_taxable: bool = True
    # A fraction (0.0825 = 8.25 %); None = not said. Stored as none
    # when not taxable.
    tax_rate:   float | None = Field(None, ge=0, le=1)
    min_age:    int | None = Field(None, ge=1, le=99)
    nacs_code:  NacsCode = ""
    pos_codes:  list[PosCode] = Field(default_factory=list, max_length=20)


class DepartmentUpdateRequest(_DepartmentExtras):

    name:       DepartmentName | None = None
    # No is_active: a department is deleted, never switched off
    # (owner, 2026-12-10).
    department_type: DepartmentType | None = None
    is_taxable: bool | None = None
    # 0 clears it, None = leave unchanged. Non Taxable clears it too.
    tax_rate:   float | None = Field(None, ge=0, le=1)
    # 0 clears the age limit (None = leave unchanged).
    min_age:    int | None = Field(None, ge=0, le=99)
    nacs_code:  NacsCode | None = None
    # The complete list of register numbers for this department
    # (None = leave unchanged, [] = none).
    pos_codes:  list[PosCode] | None = Field(None, max_length=20)
    # The first day a new commission counts; None = today. The days
    # before keep the one they had.
    commission_since: date | None = Field(None, ge=date(2000, 1, 1))

    @model_validator(mode="after")
    def _since_has_a_percent(self) -> "DepartmentUpdateRequest":
        if self.commission_since is not None and self.commission_rate is None:
            raise ValueError("commission_since needs commission_rate")
        return self


class DepartmentRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    # The type a person picks ("" when it is gone), and the rule row
    # behind it.
    type_group: str
    department_type: DepartmentType
    is_taxable: bool
    tax_rate: float | None
    min_age: int | None
    nacs_code: str
    pos_codes: list[str]
    is_negative_sales: bool
    is_ebt: bool
    # What the store keeps of it, a fraction: 1 for a fee.
    commission_rate: float | None
    # The day this commission started, null = from the start.
    commission_since: str | None
    is_discountable: bool
    is_department_key: bool
    is_coupon_key: bool
    on_till_report: bool
    # Where its sales go on the Daily book: a line's key, "merchandise"
    # (the tax report's split) or "none".
    book_line: str
    # Nobody has said on the Chart of accounts whether it shows there.
    waiting: bool
    # A person said what it is (and what is kept of its sales).
    answered: bool
    # Why the Departments page asks what this one is, None = settled:
    # "kind" (its name leaves a doubt or says something else),
    # "commission" (nobody said what the store keeps).
    needs: Literal["kind", "commission"] | None
    # In the last 30 days it came in the other way round on most of its
    # days: sales as a minus, or payouts as a plus.
    wrong_way: bool


class DepartmentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    departments: list[DepartmentRow]


class DepartmentSuggestionResponse(BaseModel):
    """What a department's name says. `type_group` is null when it could
    be more than one type and a person has to say; `commission_rate` is
    what its box starts with (1 for a fee). `sure` is false when the name
    is taken for goods only because nothing in it says otherwise."""
    model_config = ConfigDict(extra="forbid")

    type_group: TypeGroupKey | None
    is_negative_sales: bool
    commission_rate: float | None
    sure: bool


class FittingDepartment(BaseModel):
    """A department of the store without a number, that a number the
    register sold under looks like."""
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str


class MissingDepartmentNumber(BaseModel):
    """A department number the register sold under that no department
    holds. `name` is the register's own name for it; `last_amount` is
    what it sold on `last_day` (dollars, after refunds and promotions).
    `fits`: the department it most likely is, null = none or not sure."""
    model_config = ConfigDict(extra="forbid")

    code: str
    name: str
    first_day: str
    last_day: str
    last_amount: float
    fits: FittingDepartment | None


class MissingDepartmentNumbersResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    numbers: list[MissingDepartmentNumber]


class DepartmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department: DepartmentRow


# ── The ready-made departments ─────────────────────────────


class DefaultDepartmentRow(BaseModel):
    """A ready-made department as the store may take it. `pos_codes` is
    what its number box starts with: `fixed` when the number is the same
    in every store, else the one the register calls `register_name`.
    `existing_name`: the store has it already, under this name.
    `deleted`: the store had it and deleted it."""
    model_config = ConfigDict(extra="forbid")

    key: str
    name: str
    type_group: TypeGroupKey
    side: Literal["in", "out"]
    pos_codes: list[str]
    fixed: bool
    register_name: str | None
    existing_name: str | None
    deleted: bool


class DefaultDepartmentsResponse(BaseModel):
    """`places`: what is made goes In or Out on the Daily book at once
    (the register fills it, and this person may say so)."""
    model_config = ConfigDict(extra="forbid")

    departments: list[DefaultDepartmentRow]
    places: bool


class DefaultDepartmentPick(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: DepartmentType
    pos_codes: list[PosCode] = Field(default_factory=list, max_length=20)


class DefaultDepartmentsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    departments: list[DefaultDepartmentPick] = Field(..., min_length=1, max_length=40)


class DefaultDepartmentsAdded(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created: int


# ── Modisoft department import ─────────────────────────────

# A Modisoft departments export is a few kilobytes; this leaves room.
MAX_DEPARTMENT_IMPORT_BYTES = 2 * 1024 * 1024
MAX_DEPARTMENT_IMPORT_ROWS = 2_000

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
    # The type it would get: Modisoft's, unless the name says money and
    # Modisoft says something else ("Money Order Fee" under Misc). Not
    # sure = the person is asked to look.
    type_group: TypeGroupKey
    type_sure: bool
    is_negative_sales: bool
    is_taxable: bool | None
    tax_rate: float | None
    # 0 = no age limit, None = the cell was blank.
    min_age: int | None
    nacs_code: str | None
    items: int | None
    status: Literal["new", "update", "same", "skip"]
    existing_name: str
    existing_type_group: str | None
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
    columns_ignored: list[str]
    issues: list[DepartmentImportIssue]


class DepartmentImportRow(BaseModel):
    """A reviewed row: the file's values plus the type the person picked.
    None leaves a matched department's value alone."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name:       DepartmentName
    pos_code:   PosCode | None = None
    type_group: TypeGroupKey
    is_negative_sales: bool = False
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
