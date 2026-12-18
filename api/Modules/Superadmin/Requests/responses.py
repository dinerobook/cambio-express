"""Answers of the superadmin routes that build a plain dict.

Those routes declare ``response_model=None, responses={200: {"model":
X}}``: the dict leaves exactly as the route built it (nothing filtered,
so a live page can't lose a field), while the OpenAPI spec and the
SPA's generated types get the shape. The test suite's response
contract (``tests/_response_contract.py``) checks every answer a test
receives against these models — no missing key, no undocumented one.
"""
from pydantic import BaseModel, ConfigDict


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── Dashboard ────────────────────────────────────────────────────


class SuperadminDashboardResponse(_Strict):
    total_stores: int
    active_count: int
    trial_count: int
    paid_count: int
    inactive_count: int


# ── Users ────────────────────────────────────────────────────────


class SuperadminUserRow(_Strict):
    id: int
    username: str
    full_name: str
    email: str
    role: str
    store_id: int | None
    store_name: str
    # The further stores this login works at (store members), by name.
    other_store_names: list[str]
    is_active: bool
    has_2fa: bool
    last_login_at: str
    created_at: str


class SuperadminUserListResponse(_Strict):
    rows: list[SuperadminUserRow]
    total: int
    page: int
    total_pages: int


class SuperadminToggleActiveResponse(_Strict):
    ok: bool
    is_active: bool


class SuperadminTempPasswordResponse(_Strict):
    ok: bool
    temp_password: str


class SuperadminRevokeSessionsResponse(_Strict):
    ok: bool
    revoked_count: int


class SuperadminImpersonatedUser(_Strict):
    id: int
    username: str
    role: str | None
    store_id: int | None
    full_name: str


class SuperadminImpersonateResponse(_Strict):
    token: str
    user: SuperadminImpersonatedUser


# ── Billing overview ──────────────────────────────────


class SuperadminBillingStoreRow(_Strict):
    store_id: int
    name: str
    slug: str
    plan: str
    email: str
    trial_ends_at: str | None = None
    grace_ends_at: str | None = None
    data_retention_until: str | None = None
    days_left: int | None = None
    canceled_at: str | None = None


class SuperadminBillingOverviewResponse(_Strict):
    expiring_soon: list[SuperadminBillingStoreRow]
    in_grace: list[SuperadminBillingStoreRow]
    # Still on "trial" but past the grace window: locked out, never
    # moved to "inactive", so no retention clock runs for them.
    trial_ended: list[SuperadminBillingStoreRow]
    retention_queue: list[SuperadminBillingStoreRow]
    # No plan and no deletion date: the clock was paused ("Keep this
    # store's data"), or the plan was set to inactive by hand.
    data_kept: list[SuperadminBillingStoreRow]
    recent_cancels: list[SuperadminBillingStoreRow]
    webhook_stats: dict[str, int]
    # Days a restarted deletion clock gives (DEFAULT_RETENTION_DAYS),
    # so the page's question names the real number.
    retention_days: int


# ── Store drill, store activity ──────────────────────────────────


class SuperadminDrillStore(_Strict):
    id: int
    name: str
    slug: str
    email: str
    phone: str
    address: str
    plan: str
    billing_cycle: str
    is_active: bool
    trial_status: str
    created_at: str
    trial_ends_at: str
    canceled_at: str
    stripe_customer_id: str
    frozen: bool
    frozen_at: str
    frozen_reason: str
    comped: bool
    comped_at: str
    comp_reason: str


class SuperadminDrillTeamMember(_Strict):
    id: int
    username: str
    full_name: str
    role: str
    email: str
    is_active: bool
    has_2fa: bool
    last_login_at: str
    # The saved role the person holds at the store (the store page's Users tab).
    store_role_id: int | None = None
    store_role_name: str | None = None


class SuperadminStoreUserDeleteResponse(_Strict):
    deleted: str


class SuperadminStoreAdminRoleResponse(_Strict):
    """The store Admin's boxes: what the store's modules open (the
    grid's rows), what the Admin holds, and which of those differ
    from every store's default."""
    resources: list[str]
    # Every resource's own actions (a single switch lists one).
    actions: dict[str, list[str]]
    open: list[str]
    held: list[str]
    off_by_default: list[str]
    changed: list[str]


class SuperadminStoreRoleAssignResponse(_Strict):
    user_id: int
    store_role_id: int | None
    store_role_name: str | None


class SuperadminStoreDrillResponse(_Strict):
    store: SuperadminDrillStore
    team: list[SuperadminDrillTeamMember]


# ── Store actions ────────────────────────────────────────────────


class SuperadminRetentionStore(_Strict):
    store_id: int
    name: str
    slug: str
    canceled_at: str
    data_retention_until: str
    row_count: int
    row_counts: dict[str, int]


class SuperadminRetentionDryRunResponse(_Strict):
    now: str
    store_count: int
    total_child_rows: int
    stores: list[SuperadminRetentionStore]


class SuperadminClearRetentionResponse(_Strict):
    ok: bool
    already_clear: bool | None = None


class SuperadminRestartRetentionResponse(_Strict):
    ok: bool
    # When the store's data will now be deleted (naive UTC ISO).
    data_retention_until: str


class SuperadminBulkActionResult(_Strict):
    store_id: int
    name: str | None
    skipped: str | None = None
    trial_ends_at: str | None = None
    is_active: bool | None = None


class SuperadminBulkActionResponse(_Strict):
    ok: bool
    count: int
    results: list[SuperadminBulkActionResult]


class SuperadminStoreEmailResponse(_Strict):
    ok: bool
    sent_to: list[str]
    total: int
