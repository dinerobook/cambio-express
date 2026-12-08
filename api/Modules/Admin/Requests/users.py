"""Pydantic schemas for the per-store user-management endpoints."""
from pydantic import BaseModel, ConfigDict, Field

from api.Modules.Auth.Requests.new_login import NewLoginBody


class AdminUserRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id:         int
    username:   str
    full_name:  str
    # The login's own contact fields (owner, 2026-12-06: every login
    # has the same fields; Auth/Services/new_login).
    email:      str = ""
    phone:      str = ""
    address:    str = ""
    address_line2: str = ""
    city:       str = ""
    state:      str = ""
    zip_code:   str = ""
    role:       str
    is_active:  bool
    created_at: str  # ISO timestamp; "" if missing
    # None = every module the store has; a list restricts this
    # user's visible modules (subset of MODULE_FLAG_KEYS).
    module_access: list[str] | None
    # True when the user carries a per-user permission overlay
    # (R-1) — custom access instead of their role's defaults.
    has_custom_permissions: bool = False
    # R-3: the saved access role this user follows, if any. The
    # roster and the user form show the role's NAME rather than a
    # generic "Custom access" pill.
    store_role_id: int | None = None
    store_role_name: str = ""
    # The rank rule (api/Core/Permissions/ranks.py): False when this
    # row outranks the person asking, e.g. an admin's login seen
    # by an employee with the Team permission. The SPA hides the edit controls; the
    # API refuses the write either way.
    can_manage: bool = True
    # True for the store's only active Admin: the store side cannot
    # change their role or switch their login off (only the platform
    # can), so the SPA hides those controls.
    is_last_admin: bool = False


class AdminUserListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[AdminUserRow]
    # Account types the asker may hand out: at or below their own
    # rank. Feeds the account-type picker so it never offers a
    # choice the server would refuse.
    assignable_roles: list[str] = ["admin", "employee", "accountant"]


class AdminUserDetailResponse(BaseModel):
    """Single-user fetch payload for the Edit form prefill."""

    model_config = ConfigDict(extra="forbid")

    user: AdminUserRow


class AdminUserCreateRequest(NewLoginBody):
    """A new store login: the five fields every new login has
    (``NewLoginBody``: name, email required, phone, address,
    password), then what it may do here. The person signs in with
    the email (owner, 2026-12-06)."""

    model_config = ConfigDict(extra="forbid")

    role:      str = Field("employee", min_length=1, max_length=20)
    module_access: list[str] | None = Field(None, max_length=20)
    # R-2: optional custom-access overlay written at creation time
    # (resource → action → bool). None = pure role permissions.
    permissions: dict[str, dict[str, bool]] | None = None
    # R-3: put the new hire straight into a saved role. Takes
    # precedence over `permissions` — a named role IS a matrix, and
    # honouring both would leave the label describing access the
    # user does not have.
    store_role_id: int | None = None


class AdminUserUpdateRequest(BaseModel):
    """PATCH-style update — fields omitted are left alone.

    `password` is treated as "blank → keep current hash" by the
    Service, mirroring the legacy form. Required-min-length on
    the field would force every Edit submit to include a
    password, breaking the existing UX, so we accept an empty
    string and let the Service skip it.
    """

    model_config = ConfigDict(extra="forbid")

    full_name: str  | None = Field(None, max_length=120)
    address:   str  | None = Field(None, max_length=255)
    address_line2: str | None = Field(None, max_length=255)
    city:      str  | None = Field(None, max_length=60)
    state:     str  | None = Field(None, max_length=2)
    zip_code:  str  | None = Field(None, max_length=10)
    # PATCH semantics: omitted = unchanged; null = all modules;
    # a list = restrict to those modules.
    module_access: list[str] | None = Field(None, max_length=20)
    role:      str  | None = Field(None, min_length=1, max_length=20)
    is_active: bool | None = None
    password:  str  | None = Field(None, max_length=200)
