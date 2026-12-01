"""Staff — request and response models (``/superadmin/staff*``)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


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
    """``grants`` are ``area.action`` strings (``sa_stores.read``)."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=60)
    grants: list[str] = Field(default_factory=list, max_length=200)


class StaffRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    username: str
    full_name: str
    email: str
    is_active: bool
    role_id: int | None
    role_name: str
    created_by_name: str
    last_login_at: datetime | None
    can_delete: bool


class StaffListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    staff: list[StaffRow]


class StaffCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(..., min_length=3, max_length=80)
    full_name: str = Field("", max_length=120)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=8, max_length=200)
    role_id: int


class StaffUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: str | None = Field(None, max_length=120)
    email: str | None = Field(None, max_length=255)
    role_id: int | None = None
    is_active: bool | None = None
    password: str | None = Field(None, min_length=8, max_length=200)


__all__ = [
    "StaffAreaGroupRow", "StaffAreaRow", "StaffAreasResponse",
    "StaffCreateRequest", "StaffListResponse", "StaffRoleDetailResponse",
    "StaffRoleListResponse", "StaffRoleMember", "StaffRoleRow",
    "StaffRoleWriteRequest", "StaffRow", "StaffUpdateRequest",
]
