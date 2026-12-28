"""Employees: every person at a store, once — request/response
schemas."""
from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class EmployeeLoginInfo(BaseModel):
    """The login half of a person, when one is linked."""

    model_config = ConfigDict(extra="forbid")

    user_id:   int
    username:  str
    role:      str
    is_active: bool
    has_custom_permissions: bool
    # R-3: name the saved role instead of the generic "Custom
    # access" pill — "Shift lead" tells the reader something.
    store_role_name: str = ""
    # The saved role itself, for the role picker.
    store_role_id: int | None
    # Their own store is another one: the role is the one held HERE,
    # and their login and profile are not this store's to change.
    from_other_store: bool
    # The store's only Admin: no change of role, no remove.
    is_last_admin: bool
    # Rank rule: False when this login outranks the asker (an
    # admin's account seen by an employee). Hides "Manage access".
    can_manage: bool


class EmployeeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id:          int
    name:        str
    is_active:   bool
    # In payroll or not: the switch over the payroll fields.
    payroll_enabled: bool
    hourly_rate: float
    hired_on:      str | None  # ISO date or null
    date_of_birth: str | None
    email:         str
    phone:         str
    address_line1: str
    address_line2: str
    city:          str
    state:         str
    zip_code:      str
    payroll_schedule: str
    login: EmployeeLoginInfo | None


class EmployeesListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[EmployeeRecord]


class EmployeeCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str = Field(..., min_length=1, max_length=120)
    hourly_rate: float | None = Field(None, ge=0, le=10_000)
    hired_on:      date | None = None
    date_of_birth: date | None = None
    email:         str | None = Field(None, max_length=255)
    phone:         str | None = Field(None, max_length=40)
    address_line1: str | None = Field(None, max_length=255)
    address_line2: str | None = Field(None, max_length=255)
    # The rest of the US address (api/Core/Address.py checks it).
    city:          str | None = Field(None, max_length=60)
    state:         str | None = Field(None, max_length=2)
    zip_code:      str | None = Field(None, max_length=10)
    payroll_schedule: str | None = Field(None, max_length=20)
    payroll_enabled: bool = True


class EmployeeUpdateRequest(BaseModel):
    """PATCH semantics — omitted fields stay unchanged. The two
    ``clear_*`` flags reset the nullable dates (None can't be the
    clear sentinel on an optional field)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name:        str | None = Field(None, min_length=1, max_length=120)
    is_active:   bool | None = None
    hourly_rate: float | None = Field(None, ge=0, le=10_000)
    hired_on:      date | None = None
    date_of_birth: date | None = None
    clear_hired_on:      bool | None = None
    clear_date_of_birth: bool | None = None
    email:         str | None = Field(None, max_length=255)
    phone:         str | None = Field(None, max_length=40)
    address_line1: str | None = Field(None, max_length=255)
    address_line2: str | None = Field(None, max_length=255)
    city:          str | None = Field(None, max_length=60)
    state:         str | None = Field(None, max_length=2)
    zip_code:      str | None = Field(None, max_length=10)
    payroll_schedule: str | None = Field(None, max_length=20)
    payroll_enabled:  bool | None = None


class EmployeeLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(..., ge=1)
