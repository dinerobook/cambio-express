"""A store's invites and the people from other stores who work there
(``Admin/Controllers/invites.py``)."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InviteCreateRequest(_Strict):
    """``role: admin`` needs no saved role; ``employee`` names one of
    the store's roles. ``store_employee_id``: the employee record the
    invite is for (Add employee with "Can sign in" on); the login the
    link makes becomes that record's login."""

    email: str = Field(..., min_length=3, max_length=255)
    role: Literal["admin", "employee"]
    store_role_id: int | None = Field(None, ge=1)
    store_employee_id: int | None = Field(None, ge=1)


class MemberRoleRequest(_Strict):
    role: Literal["admin", "employee"]
    store_role_id: int | None = Field(None, ge=1)


class StoreInviteRow(_Strict):
    id: int
    email: str
    role: str
    store_role_id: int | None
    # The saved role's name; "" for an Admin invite.
    role_name: str
    invited_by_name: str
    created_at: str
    expires_at: str
    status: Literal["pending", "expired"]
    # The employee record the invite was made for, if any.
    store_employee_id: int | None


class StoreInviteListResponse(_Strict):
    rows: list[StoreInviteRow]


class StoreMemberRow(_Strict):
    """Someone whose own store is elsewhere and who works here."""

    user_id: int
    name: str
    email: str
    # Their role HERE: admin or employee.
    role: str
    store_role_id: int | None
    role_name: str
    added_at: str
    can_manage: bool
    is_last_admin: bool


class StoreMemberListResponse(_Strict):
    rows: list[StoreMemberRow]
