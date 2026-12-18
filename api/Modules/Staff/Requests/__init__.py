"""Staff — request and response models (``/superadmin/staff*``)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from api.Modules.Auth.Requests.new_login import NewLoginBody


class StaffAreaRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    area: str
    actions: list[str]


class StaffAreaGroupRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group: str
    areas: list[StaffAreaRow]


class StaffAreasResponse(BaseModel):
    """Every staff permission, grouped, plus what the caller may hand
    out (``mine``; every grant for the superadmin)."""
    model_config = ConfigDict(extra="forbid")
    groups: list[StaffAreaGroupRow]
    mine: list[str]
    is_superadmin: bool


class StaffRoleRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    name: str
    grants: list[str]
    members: int
    created_by_name: str
    can_delete: bool
    # False for the caller's own role and, for a staff caller, a role
    # someone outside the staff below them has (the editor opens
    # read-only).
    can_edit: bool
    is_mine: bool


class StaffRoleListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roles: list[StaffRoleRow]


class StaffRoleMember(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    username: str
    full_name: str


class StaffRoleDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: StaffRoleRow
    member_list: list[StaffRoleMember]


class StaffRoleWriteRequest(BaseModel):
    """``grants`` are ``area.action`` strings (``sa_stores.read``).
    A staff role holds only platform permissions (owner, 2026-12-07)."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=60)
    grants: list[str] = Field(default_factory=list, max_length=200)


class StaffRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    username: str
    full_name: str
    email: str
    phone: str = ""
    address: str = ""
    address_line2: str = ""
    city: str = ""
    state: str = ""
    zip_code: str = ""
    is_active: bool
    role_id: int | None
    role_name: str
    created_by_name: str
    last_login_at: datetime | None
    # False when the login's role has permissions the caller does not
    # have: they may not change or delete it.
    can_manage: bool
    can_delete: bool
    # The staff below this login, deleted along with it.
    goes_with: list[str]


class StaffListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    staff: list[StaffRow]


class StaffCreateRequest(NewLoginBody):
    """A staff login: the five fields every new login has, then its
    staff role. It signs in with the email (owner, 2026-12-06)."""
    model_config = ConfigDict(extra="forbid")
    role_id: int


class StaffUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str | None = Field(None, max_length=120)
    email: str | None = Field(None, max_length=255)
    phone: str | None = Field(None, max_length=40)
    address: str | None = Field(None, max_length=255)
    address_line2: str | None = Field(None, max_length=255)
    city: str | None = Field(None, max_length=60)
    state: str | None = Field(None, max_length=2)
    zip_code: str | None = Field(None, max_length=10)
    role_id: int | None = None
    is_active: bool | None = None
    password: str | None = Field(None, min_length=8, max_length=200)


__all__ = [
    "StaffAreaGroupRow", "StaffAreaRow", "StaffAreasResponse",
    "StaffCreateRequest", "StaffListResponse", "StaffRoleDetailResponse",
    "StaffRoleListResponse", "StaffRoleMember", "StaffRoleRow",
    "StaffRoleWriteRequest", "StaffRow", "StaffUpdateRequest",
]
