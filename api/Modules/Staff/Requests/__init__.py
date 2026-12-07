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
    out (``mine``; every grant for the superadmin). The Store tab:
    every store permission (``store_areas``, in the store grid's
    order) and the caller's own Store boxes (``mine_store``)."""
    model_config = ConfigDict(extra="forbid")
    groups: list[StaffAreaGroupRow]
    mine: list[str]
    store_areas: list[StaffAreaRow]
    mine_store: list[str]
    is_superadmin: bool


class StaffRoleRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    name: str
    grants: list[str]
    # The Store tab: what a member may do while signed in as a store
    # login (``daily_book.read``).
    store_grants: list[str]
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
    """``grants`` are ``area.action`` strings (``sa_stores.read``);
    ``store_grants`` the Store tab's (``daily_book.read``). Leaving
    ``store_grants`` out keeps the role's Store tab as it is."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=60)
    grants: list[str] = Field(default_factory=list, max_length=200)
    store_grants: list[str] | None = Field(None, max_length=200)


class StaffRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int
    username: str
    full_name: str
    email: str
    phone: str = ""
    address: str = ""
    is_active: bool
    role_id: int | None
    role_name: str
    created_by_name: str
    last_login_at: datetime | None
    can_delete: bool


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
    role_id: int | None = None
    is_active: bool | None = None
    password: str | None = Field(None, min_length=8, max_length=200)


__all__ = [
    "StaffAreaGroupRow", "StaffAreaRow", "StaffAreasResponse",
    "StaffCreateRequest", "StaffListResponse", "StaffRoleDetailResponse",
    "StaffRoleListResponse", "StaffRoleMember", "StaffRoleRow",
    "StaffRoleWriteRequest", "StaffRow", "StaffUpdateRequest",
]
