"""Superadmin module — Controllers (FastAPI router).

Mounts at `/api/v2/superadmin/*`. Endpoints:

  GET /superadmin/stores      → list every store with plan, trial
       state, retention timer, and Stripe linkage.
  GET /superadmin/audit-log   → paginated platform-wide audit log
       (every superadmin mutation, with actor + target).

Auth: requires JWT principal with role="superadmin". Subsequent
PRs add the controls dashboard, anomaly feed, discounts/
announcements/feature-flag CRUD, and impersonation.
"""
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from dataclasses import astuple
from api.Modules.BankSync.Requests.banks import (
    BankCatalogListResponse, BankCatalogResponse, BankCatalogRow,
    BankCatalogWriteRequest, BuiltinRuleRow,
)
from api.Modules.Monthly.Requests.transactions import (
    CategoryTemplateListResponse, CategoryTemplateResponse, CategoryTemplateRow,
    CategoryTemplateWriteRequest,
)
from api.Modules.StoreBook.Requests import (
    StarterLineListResponse, StarterLineResponse, StarterLineRow,
    StarterLineWriteRequest,
)
from api.Core.Address import (
    AddressError, address_of, address_row, clean_address,
    format_address, set_address, update_address,
)
from api.Core.Database import get_db
from api.Core.RateLimit import limiter as _rate_limiter
from api.Core.Pagination import (
    PaginationParams, paginate, paginate_list, pagination_dep,
)
from api.Core.Sorting import SORT_DIR_PATTERN
from api.Modules.Audit.Services import record_superadmin_action
from api.Modules.Auth.Controllers import (
    clear_access_token_cookie, get_principal, set_access_token_cookie,
)
from api.Modules.Auth.Models import User
from api.Modules.Auth.Services import resolve_superadmin_user
from api.Modules.Auth.Services.principal import revoke_refresh_tokens
from api.Modules.Staff.Services import platform_user, require_platform
from api.Modules.Admin.Requests.responses import (
    AccessRoleDeleteResponse, AccessRoleListResponse, AccessRoleRow,
    AccessRoleUpdateResponse,
)
from api.Modules.Admin.Requests.invites import (
    InviteCreateRequest, StoreInviteListResponse, StoreInviteRow,
)
from api.Modules.Admin.Requests.roles import (
    RoleCreateRequest, RoleUpdateRequest,
)
from api.Modules.Superadmin.Requests.responses import (
    SuperadminBillingOverviewResponse,
    SuperadminBulkActionResponse,
    SuperadminClearRetentionResponse,
    SuperadminDashboardResponse,
    SuperadminImpersonateResponse,
    SuperadminRestartRetentionResponse,
    SuperadminRetentionDryRunResponse,
    SuperadminRevokeSessionsResponse,
    SuperadminStoreAdminRoleResponse,
    SuperadminStoreRoleAssignResponse,
    SuperadminStoreUserDeleteResponse,
    SuperadminStoreDrillResponse,
    SuperadminStoreEmailResponse,
    SuperadminTempPasswordResponse,
    SuperadminToggleActiveResponse,
    SuperadminUserListResponse,
)
from api.Modules.Superadmin.Requests import (
    DiscountCodeListResponse,
    SuperadminBulkActionRequest,
    SuperadminCompPlanRequest,
    SuperadminCompPlanResponse,
    SuperadminExtendTrialRequest,
    SuperadminExtendTrialResponse,
    SuperadminMaintenanceRequest,
    SuperadminStoreEmailRequest,
    SuperadminStoreFeatureListResponse,
    SuperadminStoreFeatureRow,
    DiscountCodeResponse,
    DiscountCodeRow,
    DiscountCodeToggleRequest,
    SuperadminAnomalyListResponse,
    SuperadminAnomalyRow,
    SuperadminAuditListResponse,
    SuperadminAuditRow,
    SuperadminStoreMemberListResponse,
    SuperadminStoreMemberRow,
    SuperadminStoreAdminRoleRequest,
    SuperadminStoreRoleRequest,
    SuperadminStoreCreateRequest,
    SuperadminStoreCreditRequest,
    SuperadminStoreCreditResponse,
    SuperadminStoreDetailResponse,
    SuperadminStoreDetailRow,
    SuperadminStoreFreezeRequest,
    SuperadminStoreFreezeResponse,
    SuperadminStoreListResponse,
    SuperadminStoreRow,
    SuperadminStoreUpdateRequest,
)
from typing import Any
from api.Core.Clock import utc_now
from api.Core.Responses import MaintenanceState, OkResponse
from api.Modules.DayClose.Requests import (
    DepartmentTypeChangesResponse,
    DepartmentTypeGroupOrderRequest, DepartmentTypeGroupResponse,
    DepartmentTypeGroupWriteRequest, DepartmentTypeListResponse,
    DepartmentTypeResponse, DepartmentTypeWriteRequest,
)
from api.Modules.Superadmin.Services.trials import (
    TrialWindowError, apply_plan_change, extend_store_trial,
)
from api.Modules.Superadmin.Services.comp import (
    NotCompedError, comp_store, end_comp, is_comped,
)


router = APIRouter()


def _gate(db: Session, claims: dict[str, Any], area: str, action: str) -> User:
    """The superadmin, or a staff login whose role allows
    ``area.action`` (api/Modules/Staff). Returns the caller's row."""
    return require_platform(db, claims, area, action)


_STORE_ROLES = ("admin", "employee", "accountant")


def _require_store_login_for_staff(actor: User, target: User) -> None:
    """A staff user acts on store logins only: never the superadmin
    or another staff login (those are managed on the Users page's
    Team tab, downward only). Shown as not found, the way a login
    outside one's reach does not exist for them."""
    if actor.role != "superadmin" and (target.role or "") not in _STORE_ROLES:
        raise HTTPException(status_code=404, detail="User not found")


def _require_superadmin(claims: dict[str, Any]) -> None:
    if claims.get("role") != "superadmin":
        raise HTTPException(
            status_code=403,
            detail="Superadmin scope required.",
        )


def _audit_store(db: Session, user: User, action: str,
                 *, target_id: str = "", details: str = "") -> None:
    """Record a superadmin action with target_type='store' — or, for
    an action whose target is a login, a department type or the
    platform (``NON_STORE_TARGETS``), that type, so the audit log
    never calls a login "store #4".
    Delegates to ``api.Core.Audit.audit_superadmin``. Per CLAUDE.md
    invariant #7: every superadmin mutation MUST call record_audit."""
    from api.Core.Audit import audit_superadmin
    from api.Modules.Superadmin.Repositories import audit_target_type
    audit_superadmin(
        db, user,
        action=action,
        target_type=audit_target_type(action, "store"),
        target_id=target_id,
        details=details,
    )


def _audit_and_commit(db: Session, user: User, action: str,
                      *, target_id: str = "", details: str = "") -> None:
    """Record a superadmin audit row and commit it in one call.

    The audit recorder only ``db.add()``s the row — it never
    flushes or commits (see ``api.Modules.Audit.Services.recorder``).
    So an audit row added *after* the route's own ``db.commit()``,
    or added with no commit at all, is silently rolled back by
    ``get_db()``'s ``finally: db.close()`` — the mutation lands but
    the audit trail doesn't, violating CLAUDE.md invariant #7.

    Every superadmin mutation MUST end with this helper (audit +
    commit together) instead of a bare ``db.commit()`` followed by a
    separate ``_audit_store(...)`` — co-locating the two makes it
    impossible for the ordering to drift back to the buggy form.
    Callers must have already applied their state changes to the
    session; this commits the audit row alongside them atomically."""
    _audit_store(db, user, action, target_id=target_id, details=details)
    db.commit()


from api.Core.Clock import iso as _iso


def _normalize_slug(raw: str) -> str:
    """Mirrors the legacy `superadmin_new_store` slug normalization:
    strip + lowercase + spaces-to-dashes. Centralized here so the
    create + patch paths agree on what 'the same slug' means."""
    return (raw or "").strip().lower().replace(" ", "-")


def _store_on(store: Any) -> bool:
    """One rule for a store's switch on every platform page (audit
    2026-12-17 S12): only ``is_active = False`` is off; an empty value
    counts as on, the way sign-in reads it (``store_access``)."""
    from api.Modules.Auth.Services.store_access import store_is_active
    return store_is_active(store)


def _adapt_detail(s) -> SuperadminStoreDetailRow:
    return SuperadminStoreDetailRow(
        store_id=s.id,
        name=s.name or "",
        slug=s.slug or "",
        email=s.email or "",
        phone=s.phone or "",
        **address_row(s),
        plan=s.plan or "trial",
        business_type=s.business_type or "msb_hybrid",
        billing_cycle=s.billing_cycle or "",
        is_active=_store_on(s),
        federal_tax_rate=float(s.federal_tax_rate or 0.0),
        created_at=_iso(s.created_at),
        trial_ends_at=_iso(s.trial_ends_at),
        grace_ends_at=_iso(s.grace_ends_at),
        data_retention_until=_iso(s.data_retention_until),
        stripe_customer_id=s.stripe_customer_id or "",
        stripe_subscription_id=s.stripe_subscription_id or "",
    )


@router.get(
    "/dashboard", response_model=None,
    responses={200: {"model": SuperadminDashboardResponse}},
)
def dashboard_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """The platform dashboard's store counts: every store, the ones not
    disabled, and the stores on a trial, a paid plan or no plan."""
    _gate(db, claims, "sa_dashboard", "read")
    from api.Modules.Superadmin.Services.dashboard import (
        superadmin_dashboard_counts,
    )
    return superadmin_dashboard_counts(db)


# ── Maintenance mode ───────────────────────────────────────


@router.get(
    "/maintenance", response_model=None,
    responses={200: {"model": MaintenanceState}},
)
def get_maintenance_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    _gate(db, claims, "sa_maintenance", "read")
    from api.Modules.Superadmin.Models import get_setting
    enabled = get_setting(db, "maintenance_mode", "false") == "true"
    message = get_setting(db, "maintenance_message", "")
    return {"enabled": enabled, "message": message}


@router.post(
    "/maintenance", response_model=None,
    responses={200: {"model": MaintenanceState}},
)
def set_maintenance_route(
    body: SuperadminMaintenanceRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    _gate(db, claims, "sa_maintenance", "update")
    from api.Modules.Superadmin.Models import set_setting
    sa = platform_user(db, claims)
    enabled = body.enabled
    message = body.message
    # The switch, its message and the audit row commit together
    # (invariant 7): a failed audit write leaves the switch as it was.
    set_setting(
        db, "maintenance_mode", "true" if enabled else "false", commit=False,
    )
    set_setting(db, "maintenance_message", str(message)[:500], commit=False)
    _audit_and_commit(
        db, sa,
        "maintenance_mode_toggle",
        target_id="platform",
        details=f"{'Enabled' if enabled else 'Disabled'}: {message[:100]}",
    )
    return {"enabled": enabled, "message": message}


# ── Global user management ─────────────────────────────────


@router.get(
    "/users", response_model=None,
    responses={200: {"model": SuperadminUserListResponse}},
)
def list_users_route(
    q: str | None = Query(
        None, max_length=200,
        description=(
            "Search a login by name, sign-in name, email, phone, role, "
            "address or ZIP, store name or slug, or number."
        ),
    ),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Every store login across all stores, with one search over every
    field (owner, 2026-12-08: no role or store filter): the Users
    page's Users tab. The superadmin and staff logins are
    on its Team tab (``/superadmin/staff``), for everyone (owner,
    2026-12-05: one Users page)."""
    _gate(db, claims, "sa_users", "read")
    from api.Modules.Superadmin.Repositories import list_users_with_store_query
    from api.Modules.Superadmin.Repositories.users import user_search_filter
    from api.Modules.Tenancy.Models import User
    query = list_users_with_store_query(db).filter(
        User.deleted_at.is_(None), User.role.in_(_STORE_ROLES),
    )
    needle = (q or "").strip()
    if needle:
        query = query.filter(user_search_filter(needle))

    def _row(pair: Any) -> dict[str, Any]:
        u, store_name = pair
        return {
            "id": u.id,
            "username": u.username,
            "full_name": u.full_name or "",
            "email": u.email or "",
            "role": u.role or "",
            "store_id": u.store_id,
            "store_name": store_name or "",
            "other_store_names": [],
            "is_active": bool(u.is_active),
            "has_2fa": bool(u.totp_enrolled_at),
            "last_login_at": _iso(u.last_login_at),
            "created_at": _iso(u.created_at),
        }

    from api.Modules.Superadmin.Repositories.users import other_store_names
    payload = paginate(query, pagination, adapter=_row)
    others = other_store_names(db, [int(r["id"]) for r in payload["rows"]])
    for r in payload["rows"]:
        r["other_store_names"] = others.get(int(r["id"]), [])
    return payload



@router.post(
    "/users/{user_id}/toggle-active", response_model=None,
    responses={200: {"model": SuperadminToggleActiveResponse}},
)
def toggle_user_active_route(
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Enable / disable a user account."""
    actor = _gate(db, claims, "sa_user_active", "update")
    from api.Modules.Tenancy.Models import User
    user = db.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role == "superadmin":
        raise HTTPException(status_code=403, detail="Cannot disable superadmin")
    _require_store_login_for_staff(actor, user)
    sa = platform_user(db, claims)
    user.is_active = not user.is_active
    # Disabling ends the sessions too: the live-principal check
    # already refuses the next call, and the refresh rows must not
    # outlive the account so a later re-enable starts clean.
    revoked = revoke_refresh_tokens(db, user_id=user.id) if not user.is_active else 0
    _audit_and_commit(
        db, sa,
        "disable_user" if not user.is_active else "enable_user",
        target_id=str(user.id),
        details=(
            f"User {user.username} (role={user.role})"
            + (f"; {revoked} sessions ended" if not user.is_active else "")
        ),
    )
    return {"ok": True, "is_active": user.is_active}


@router.post(
    "/users/{user_id}/reset-2fa", response_model=None,
    responses={200: {"model": OkResponse}},
)
def reset_2fa_route(
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Force-clear a user's TOTP enrollment so they can re-enroll."""
    actor = _gate(db, claims, "sa_user_2fa", "update")
    from api.Modules.Tenancy.Models import User
    user = db.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role == "superadmin":
        raise HTTPException(status_code=403, detail="Cannot reset superadmin 2FA via API")
    _require_store_login_for_staff(actor, user)
    sa = platform_user(db, claims)
    user.totp_secret = None
    user.totp_enrolled_at = None
    _audit_and_commit(
        db, sa,
        "reset_2fa",
        target_id=str(user.id),
        details=f"User {user.username}",
    )
    return {"ok": True}


@router.post(
    "/users/{user_id}/force-password-reset", response_model=None,
    responses={200: {"model": SuperadminTempPasswordResponse}},
)
def force_password_reset_route(
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Reset a user's password to a random temporary one and return it."""
    actor = _gate(db, claims, "sa_user_password", "update")
    from api.Modules.Tenancy.Models import User
    import secrets
    user = db.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role == "superadmin":
        raise HTTPException(status_code=403, detail="Cannot reset superadmin password via API")
    _require_store_login_for_staff(actor, user)
    sa = platform_user(db, claims)
    temp_pw = secrets.token_urlsafe(12)
    user.set_password(temp_pw)
    # A reset password ends every session the old one opened — the
    # same rule the store-admin reset follows (Auth INVARIANTS).
    revoked = revoke_refresh_tokens(db, user_id=user.id)
    _audit_and_commit(
        db, sa,
        "force_password_reset",
        target_id=str(user.id),
        details=f"User {user.username}; {revoked} sessions ended",
    )
    return {"ok": True, "temp_password": temp_pw}


@router.post(
    "/users/{user_id}/revoke-sessions", response_model=None,
    responses={200: {"model": SuperadminRevokeSessionsResponse}},
)
def revoke_user_sessions_route(
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Revoke every active refresh token for a user — they're
    bounced to /login on next API call. Use when: credentials are
    reported compromised, an employee leaves mid-shift, or a stuck
    session needs nuking.

    Sessions for the targeted user only — does NOT touch the
    superadmin's own sessions. Bouncing every store-admin is the
    role-wide revoke path on `PUT /superadmin/permissions`, which
    already exists.
    """
    actor = _gate(db, claims, "sa_user_sessions", "update")
    user = db.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role == "superadmin":
        raise HTTPException(
            status_code=403,
            detail="Cannot revoke superadmin sessions via API",
        )
    _require_store_login_for_staff(actor, user)
    revoked = revoke_refresh_tokens(db, user_id=user.id)
    sa = platform_user(db, claims)
    _audit_and_commit(
        db, sa, "revoke_user_sessions",
        target_id=str(user.id),
        details=f"User {user.username} ({revoked} tokens revoked)",
    )
    return {"ok": True, "revoked_count": revoked}


# ── Impersonation ──────────────────────────────────────────


IMPERSONATION_TTL_SECONDS = 3600


@router.post(
    "/impersonate/stop", response_model=None,
    responses={200: {"model": OkResponse}},
)
def stop_impersonation_route(
    response: Response,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """End an impersonation: audit it against the superadmin behind
    the token and drop the access cookie. The superadmin's own
    refresh cookie was never touched, so the SPA re-mints their
    session with one ``/auth/refresh`` call and returns to the
    platform pages.

    Runs on the IMPERSONATION token (the principal is the customer),
    so the superadmin gate is the ``impersonated_by`` claim, not
    the role. A token without that claim gets a 400 — there is no
    impersonation to end — whatever role it carries. Registered
    before ``/impersonate/{user_id}`` so the literal path wins."""
    by = claims.get("impersonated_by")
    if by is None:
        raise HTTPException(
            status_code=400, detail="This session is not an impersonation.",
        )
    from api.Modules.Tenancy.Models import User
    sa = db.get(User, int(by))
    target = db.get(User, int(claims["sub"]))
    # The superadmin or a platform staff login (``sa_impersonate``)
    # started it; either one's end is audited and the cookie dropped
    # (audit 2026-12-17 S6: a staff session used to get a 400 here,
    # with no audit row and the customer's cookie left in place).
    if sa is None or sa.role not in ("superadmin", "staff"):
        raise HTTPException(status_code=400, detail="Impersonation is no longer valid.")
    _audit_and_commit(
        db, sa, "impersonation_ended",
        target_id=str(claims["sub"]),
        details=(
            f"User {target.username if target else claims.get('username', '')}"
            f" (role={claims.get('role', '')}, store_id={claims.get('store_id')})"
        ),
    )
    clear_access_token_cookie(response)
    return {"ok": True}


@router.post(
    "/impersonate/{user_id}", response_model=None,
    responses={200: {"model": SuperadminImpersonateResponse}},
)
def impersonate_route(
    response: Response,
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Sign the superadmin in AS another user so support can see
    exactly what the customer sees.

    The token is minted with the person's live role, store and
    permission overlay (the same resolution login does), a
    ``IMPERSONATION_TTL_SECONDS`` TTL and two extra claims —
    ``impersonated_by`` (the superadmin's user id) and
    ``impersonator_name`` — that ``/auth/session-status`` surfaces
    for the banner and ``audit_operator`` writes on every action
    taken during the session. The SPA authenticates with the
    httpOnly cookie, so the token is set there (the JSON copy is for
    API callers and tests). The superadmin's refresh cookie is left
    alone: ``POST /impersonate/stop`` + ``/auth/refresh`` is the
    way back.

    An inactive login is refused (409): the live-principal check
    would 401 every call and the superadmin would only see a login
    bounce. Enable the login first, impersonate, disable again.

    There is one kind of session: the person's own (owner,
    2026-12-02, no view-only sign-in). Platform staff need the one
    switch ``sa_impersonate`` and sign in only as store logins."""
    actor = _gate(db, claims, "sa_impersonate", "update")
    from api.Modules.Auth.Services.jwt_issuer import JWTIssuer, issue_access_token
    from api.Modules.Auth.Services.login import permissions_for
    from api.Modules.Tenancy.Models import User
    user = db.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role == "superadmin":
        raise HTTPException(status_code=403, detail="Cannot impersonate superadmin")
    _require_store_login_for_staff(actor, user)
    if not user.is_active:
        raise HTTPException(
            status_code=409,
            detail=(
                "This login is disabled, so every call would be refused. "
                "Enable it first, then sign in as them."
            ),
        )
    sa = actor
    # Superadmin and staff alike get what the login may do (owner,
    # 2026-12-07: the staff role's Store tab is gone).
    issuer = JWTIssuer(
        sub=user.id,
        role=user.role or "employee",
        store_id=user.store_id,
        permissions=permissions_for(
            user.role or "employee", db,
            store_id=user.store_id, user_id=user.id,
        ),
        full_name=user.full_name or "",
        username=user.username,
    )
    extra: dict[str, Any] = {
        "impersonated_by": sa.id,
        "impersonator_name": sa.full_name or sa.username or "",
        # "superadmin" or "staff": the audit suffix names which.
        "impersonator_role": sa.role or "",
    }
    token = issue_access_token(
        issuer, ttl_seconds=IMPERSONATION_TTL_SECONDS, extra=extra,
    )
    _audit_and_commit(
        db, sa,
        "impersonate_user",
        target_id=str(user.id),
        details=(
            f"User {user.username} (role={user.role}, store_id={user.store_id})"
        ),
    )
    set_access_token_cookie(response, token)
    return {
        "token": token,
        "user": {
            "id": user.id,
            "username": user.username,
            "role": user.role,
            "store_id": user.store_id,
            "full_name": user.full_name or "",
        },
    }


# ── System health ──────────────────────────────────────────


# ── Billing overview ────────────────────────────────────────


@router.get(
    "/billing-overview", response_model=None,
    responses={200: {"model": SuperadminBillingOverviewResponse}},
)
def billing_overview_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Billing health: trials expiring, in grace and ended, the stores
    whose data will be deleted and the ones whose data is kept,
    recent cancellations, webhook events."""
    _gate(db, claims, "sa_billing", "read")
    from datetime import timedelta
    from api.Modules.Billing.Services import (
        DEFAULT_RETENTION_DAYS, data_retention_days_left,
    )
    from api.Modules.Billing.Services.trial import get_trial_status
    from api.Modules.Superadmin.Repositories import list_all_stores
    from api.Modules.Webhooks.Models import WebhookEvent

    now = utc_now()
    stores = list_all_stores(db)

    expiring_soon: list[dict[str, Any]] = []
    in_grace: list[dict[str, Any]] = []
    trial_ended: list[dict[str, Any]] = []
    retention_queue: list[dict[str, Any]] = []
    data_kept: list[dict[str, Any]] = []
    recent_cancels: list[dict[str, Any]] = []

    for s in stores:
        status = get_trial_status(s)
        row: dict[str, Any] = {
            "store_id": s.id, "name": s.name or "", "slug": s.slug or "",
            "plan": s.plan or "", "email": s.email or "",
        }
        if status == "expiring_soon":
            expiring_soon.append({**row, "trial_ends_at": _iso(s.trial_ends_at)})
        elif status == "grace":
            in_grace.append({**row, "grace_ends_at": _iso(s.grace_ends_at)})
        elif status == "expired" and s.plan == "trial":
            # The trial and its grace both ran out and the daily
            # clean-up has not yet given it its deletion clock
            # (``start_lapsed_trial_clocks``: plan "inactive", data
            # deleted 180 days later). Listed on its own until then.
            trial_ended.append({
                **row, "trial_ends_at": _iso(s.trial_ends_at),
                "grace_ends_at": _iso(s.grace_ends_at),
            })
        if s.plan == "inactive":
            if s.data_retention_until is None:
                data_kept.append({**row, "canceled_at": _iso(s.canceled_at)})
            elif s.data_retention_until > now:
                retention_queue.append({
                    **row,
                    "data_retention_until": _iso(s.data_retention_until),
                    "days_left": data_retention_days_left(s),
                })
        if s.canceled_at and s.canceled_at >= now - timedelta(days=30):
            recent_cancels.append({
                **row, "canceled_at": _iso(s.canceled_at),
                # When its data goes; None while it is kept.
                "data_retention_until": (
                    _iso(s.data_retention_until) if s.data_retention_until else None
                ),
            })

    # Stripe webhook health (7d)
    webhook_stats: dict[str, int] = {}
    try:
        since = now - timedelta(days=7)
        rows = (
            db.query(WebhookEvent.status, func.count(WebhookEvent.id))
            .filter(WebhookEvent.received_at >= since)
            .group_by(WebhookEvent.status)
            .all()
        )
        for st, cnt in rows:
            webhook_stats[st] = cnt
    except Exception:
        # The rest of the page still answers; the failure is logged so
        # an empty webhook card is never mistaken for "no events".
        import logging
        logging.getLogger(__name__).exception(
            "billing overview: webhook counts failed",
        )
        db.rollback()

    return {
        "expiring_soon": expiring_soon,
        "in_grace": in_grace,
        "trial_ended": trial_ended,
        "retention_queue": retention_queue,
        "data_kept": data_kept,
        "recent_cancels": recent_cancels,
        "webhook_stats": webhook_stats,
        "retention_days": DEFAULT_RETENTION_DAYS,
    }


# ── Store deep-drill ───────────────────────────────────────


@router.get(
    "/stores/{store_id}/drill", response_model=None,
    responses={200: {"model": SuperadminStoreDrillResponse}},
)
def store_drill_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """The platform's view of one store: its account (plan, trial,
    freeze, comp) and its logins. The store's own records and numbers
    (transfers, volume, fees, employees, activity) are read by signing
    in as the store, not from here (owner, 2026-12-04)."""
    _gate(db, claims, "sa_stores", "read")
    from api.Modules.Billing.Services.trial import get_trial_status
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    # Team
    from api.Modules.Superadmin.Repositories import list_users_in_store
    users = list_users_in_store(db, store_id)
    from api.Modules.Admin.Services.roles import list_roles
    role_names = {int(r.id): r.name or "" for r in list_roles(db, store_id)}
    team = [
        {"id": u.id, "username": u.username, "full_name": u.full_name or "",
         "role": u.role or "", "email": u.email or "",
         "is_active": bool(u.is_active), "has_2fa": bool(u.totp_enrolled_at),
         "last_login_at": _iso(u.last_login_at),
         "store_role_id": u.store_role_id,
         "store_role_name": role_names.get(int(u.store_role_id))
         if u.store_role_id is not None else None}
        for u in users
    ]

    return {
        "store": {
            "id": store.id, "name": store.name or "", "slug": store.slug or "",
            "email": store.email or "", "phone": store.phone or "",
            "address": format_address(*astuple(address_of(store))),
            "plan": store.plan or "", "billing_cycle": store.billing_cycle or "",
            "is_active": _store_on(store),
            "trial_status": get_trial_status(store),
            "created_at": _iso(store.created_at),
            "trial_ends_at": _iso(store.trial_ends_at),
            "canceled_at": _iso(store.canceled_at),
            "stripe_customer_id": store.stripe_customer_id or "",
            "frozen": store.frozen_at is not None,
            "frozen_at": _iso(store.frozen_at),
            "frozen_reason": store.frozen_reason or "",
            "comped": is_comped(store),
            "comped_at": _iso(store.comped_at),
            "comp_reason": store.comp_reason or "",
        },
        "team": team,
    }


def _comp_response(s: Any, **flags: bool) -> SuperadminCompPlanResponse:
    return SuperadminCompPlanResponse(
        ok=True, plan=s.plan or "", billing_cycle=s.billing_cycle or "",
        comped=is_comped(s), comped_at=_iso(s.comped_at),
        comp_reason=s.comp_reason or "", **flags,
    )


@router.post(
    "/stores/{store_id}/comp-plan",
    response_model=SuperadminCompPlanResponse,
)
def comp_plan_route(
    body: SuperadminCompPlanRequest,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminCompPlanResponse:
    """Give a store a paid plan for free. A live Stripe subscription
    is paused (not cancelled) first, so a Stripe failure leaves the
    store untouched: 503 when Stripe is not configured but the store
    has a subscription, 502 when Stripe refuses. See
    ``Superadmin.Services.comp``."""
    _gate(db, claims, "sa_store_plan", "update")
    from api.Modules.Billing.Services.checkout import StripeServiceError
    from api.Modules.Billing.Services.config import StripeNotConfiguredError
    from api.Modules.Tenancy.Models import Store
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    sa = platform_user(db, claims)
    try:
        result = comp_store(s, plan=body.plan, reason=body.reason)
    except StripeNotConfiguredError:
        raise HTTPException(
            status_code=503,
            detail=(
                "This store has a Stripe subscription and billing isn't "
                "configured on this server, so it can't be paused. Set "
                "STRIPE_SECRET_KEY first."
            ),
        )
    except StripeServiceError:
        raise HTTPException(
            status_code=502,
            detail="Stripe refused to pause the subscription. Nothing was changed.",
        )
    _audit_and_commit(
        db, sa, "comp_plan", target_id=str(s.id),
        details=(
            f"{s.name} ({s.slug}) → {body.plan}"
            + (" (Stripe paused)" if result["stripe_paused"] else "")
            + (f" — {body.reason.strip()[:80]}" if body.reason.strip() else "")
        ),
    )
    return _comp_response(s, stripe_paused=bool(result["stripe_paused"]))


@router.post(
    "/stores/{store_id}/end-comp",
    response_model=SuperadminCompPlanResponse,
)
def end_comp_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminCompPlanResponse:
    """Take the comp off: resume Stripe collection and put the plan
    back to what the subscription says, or, for a store that never
    paid, open a fresh trial window. 409 when not comped."""
    _gate(db, claims, "sa_store_plan", "update")
    from api.Modules.Billing.Services.checkout import StripeServiceError
    from api.Modules.Billing.Services.config import StripeNotConfiguredError
    from api.Modules.Tenancy.Models import Store
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    sa = platform_user(db, claims)
    try:
        result = end_comp(s)
    except NotCompedError:
        raise HTTPException(status_code=409, detail="This store is not comped.")
    except StripeNotConfiguredError:
        raise HTTPException(
            status_code=503,
            detail="Billing isn't configured on this server; the subscription can't be resumed.",
        )
    except StripeServiceError:
        raise HTTPException(
            status_code=502,
            detail="Stripe refused to resume the subscription. Nothing was changed.",
        )
    _audit_and_commit(
        db, sa, "end_comp", target_id=str(s.id),
        details=(
            f"{s.name} ({s.slug}) → {s.plan}"
            + (" (Stripe resumed)" if result["stripe_resumed"] else "")
        ),
    )
    return _comp_response(s, stripe_resumed=bool(result["stripe_resumed"]))


@router.get(
    "/stores/{store_id}/features",
    response_model=SuperadminStoreFeatureListResponse,
)
def store_features_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreFeatureListResponse:
    """Every module, add-on and platform flag as it applies to ONE
    store: the default it would get (business-type bundle for
    ``module_*``, global default otherwise), the per-store override
    if any, and the effective value its users see right now.

    Read-only. Changes go through
    ``PUT`` / ``DELETE /feature-flags/{key}/stores/{store_id}``.
    Rows come from the flag registry (``DEFAULT_FEATURE_FLAGS``)
    plus any other flag row in the database; modules first."""
    _gate(db, claims, "sa_stores", "read")
    from api.Core.Bootstrap import DEFAULT_FEATURE_FLAGS
    from api.Modules.Billing.Models import FeatureFlag, StoreFeatureOverride
    from api.Modules.Billing.Services.feature_flags import (
        MODULE_FLAG_KEYS, module_bundle_default, store_feature_enabled,
    )
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    overrides = {
        o.flag_key: bool(o.enabled)
        for o in db.query(StoreFeatureOverride)
                    .filter(StoreFeatureOverride.store_id == store_id)
                    .all()
    }
    flags = {f.key: f for f in db.query(FeatureFlag).all()}
    registry = {key: (label, desc, enabled)
                for key, label, desc, enabled in DEFAULT_FEATURE_FLAGS}
    from api.Modules.Billing.Services.feature_flags import PERMANENT_FLAG_KEYS
    # A permanent feature has no switch, whatever row the database
    # still holds for it (owner, 2026-12-16).
    keys = list(registry) + sorted(
        k for k in flags if k not in registry and k not in PERMANENT_FLAG_KEYS)

    def _kind(key: str) -> str:
        if key in MODULE_FLAG_KEYS:
            return "module"
        if key.startswith("addon_"):
            return "addon"
        if key.startswith("email_"):
            return "email"
        return "flag"

    rows: list[SuperadminStoreFeatureRow] = []
    for key in keys:
        flag = flags.get(key)
        label, desc, reg_default = registry.get(key, ("", "", True))
        bundled = module_bundle_default(store.business_type, key)
        default = bundled if bundled is not None else (
            bool(flag.enabled_by_default) if flag is not None else reg_default
        )
        # A registered flag's words come from the registry, so a
        # renamed label reaches live stores (the boot seed only adds
        # missing rows, and no screen edits a flag's words since the
        # Feature flags page went in #1093). A flag only the database
        # knows keeps its stored words.
        stored_label = flag.label if flag is not None else ""
        stored_desc = flag.description if flag is not None else ""
        rows.append(SuperadminStoreFeatureRow(
            key=key,
            label=(label or stored_label or key),
            description=(desc or stored_desc or ""),
            kind=_kind(key),  # type: ignore[arg-type]
            default=bool(default),
            override=overrides.get(key),
            effective=store_feature_enabled(db, store, key),
        ))
    order = {"module": 0, "addon": 1, "flag": 2, "email": 3}
    rows.sort(key=lambda r: (order[r.kind], keys.index(r.key)))
    return SuperadminStoreFeatureListResponse(
        store_id=store.id,
        business_type=store.business_type or "msb_hybrid",
        rows=rows,
    )


@router.get("/stores", response_model=SuperadminStoreListResponse)
def list_stores_route(
    q: str = Query("", max_length=200, description=(
        "Search a store by name, slug, email, phone (digits), any "
        "address part or ZIP, legal name, Stripe customer, number, or "
        "any of its logins' name, email or phone."
    )),
    sort: str = Query("", description="name, plan, status or created; empty = newest first."),
    dir: str = Query("desc", pattern=SORT_DIR_PATTERN),
    plan: str = Query("", pattern=r"^(|trial|paid|inactive)$", description=(
        "trial, paid (Basic or Pro) or inactive (cancelled); empty = any. "
        "The dashboard's tiles open the list with it."
    )),
    status: str = Query("", pattern=r"^(|on|off)$", description=(
        "on = the store is turned on (an empty switch counts as on), "
        "off = turned off; empty = any."
    )),
    page: int | None = Query(
        None, ge=1,
        description="1-based page. Omit for every store (pickers use this).",
    ),
    per_page: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreListResponse:
    _gate(db, claims, "sa_stores", "read")
    from api.Modules.Superadmin.Repositories import stores_query
    query = stores_query(
        db, q=q, sort=sort, direction=dir, plan=plan, status=status,
    )
    if page is None:
        rows = [_store_row(s) for s in query.all()]
        return SuperadminStoreListResponse(rows=rows, total=len(rows))
    payload = paginate(
        query, PaginationParams(page=page, per_page=per_page), adapter=_store_row,
    )
    return SuperadminStoreListResponse(
        rows=payload["rows"], total=payload["total"],
        page=payload["page"], total_pages=payload["total_pages"],
    )


def _store_row(s: Any) -> SuperadminStoreRow:
    return SuperadminStoreRow(
        store_id=s.id,
        name=s.name or "",
        slug=s.slug or "",
        email=s.email or "",
        phone=s.phone or "",
        plan=s.plan or "trial",
        billing_cycle=s.billing_cycle or "",
        is_active=_store_on(s),
        created_at=_iso(s.created_at),
        trial_ends_at=_iso(s.trial_ends_at),
        grace_ends_at=_iso(s.grace_ends_at),
        data_retention_until=_iso(s.data_retention_until),
        stripe_customer_id=s.stripe_customer_id or "",
        stripe_subscription_id=s.stripe_subscription_id or "",
    )


@router.get("/stores/{store_id}", response_model=SuperadminStoreDetailResponse)
def get_store_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreDetailResponse:
    """Single-store payload for the SPA edit form.

    Read-only — feeds `/app/superadmin/stores/:id/edit`. Returns
    every field the edit form binds against (identity + plan +
    federal_tax_rate). 404 when the row doesn't exist."""
    _gate(db, claims, "sa_stores", "read")
    from api.Modules.Tenancy.Models import Store
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    return SuperadminStoreDetailResponse(store=_adapt_detail(s))


@router.post(
    "/stores",
    response_model=SuperadminStoreDetailResponse,
    status_code=201,
)
def create_store_route(
    body: SuperadminStoreCreateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreDetailResponse:
    """Mint a new store + its initial admin user in one transaction.

    Mirrors the legacy `superadmin_new_store` POST handler: builds a
    `Store` row, attaches the operator-supplied admin User, and
    records a `create_store` audit entry. The transaction is atomic
    — if the admin User insert fails the Store row rolls back.

    Slug normalization (lowercase + dashes) matches the legacy
    handler. Duplicate slugs return 409 with `field=slug` so the SPA
    can render the field-level error inline."""
    user = _gate(db, claims, "sa_stores", "create")
    from api.Modules.Tenancy.Models import Store
    slug = _normalize_slug(body.slug)
    if not slug:
        raise HTTPException(
            status_code=422,
            detail={"field": "slug", "message": "Slug cannot be empty."},
        )
    # The store's first Admin: the same five fields as every new
    # login (owner, 2026-12-06), checked before anything is written.
    from api.Modules.Auth.Services.new_login import (
        NewLoginError, clean_new_login,
    )
    try:
        who = clean_new_login(
            db, full_name=body.admin_name, email=body.admin_email,
            phone=body.admin_phone, address=body.admin_address,
            address_line2=body.admin_address_line2, city=body.admin_city,
            state=body.admin_state, zip_code=body.admin_zip_code,
        )
    except NewLoginError as e:
        field = "admin_name" if e.field == "full_name" else f"admin_{e.field}"
        raise HTTPException(
            status_code=e.status,
            detail={"field": field, "message": e.message},
        )
    try:
        store_addr = clean_address(
            address=body.address, address_line2=body.address_line2,
            city=body.city, state=body.state, zip_code=body.zip_code,
        )
    except AddressError as e:
        raise HTTPException(
            status_code=422, detail={"field": e.field, "message": e.message},
        )
    from api.Modules.Superadmin.Repositories import get_store_by_slug
    if get_store_by_slug(db, slug):
        raise HTTPException(
            status_code=409,
            detail={
                "field": "slug",
                "message": f"Slug '{slug}' is already taken.",
            },
        )
    s = Store(
        name=body.name.strip(),
        slug=slug,
        email=body.email.strip(),
        phone=body.phone.strip(),
        plan=body.plan,
        business_type=body.business_type,
    )
    set_address(s, store_addr)
    db.add(s)
    db.flush()
    a = User(
        store_id=s.id,
        username=who.email,
        email=who.email,
        full_name=who.full_name,
        role=body.initial_role,
    )
    set_address(a, who.addr)
    a.set_login_phone(who.phone)
    a.set_password(body.admin_password)
    db.add(a)
    # Every store starts with its Employee and Accountant roles.
    from api.Modules.Admin.Services.starter_roles import seed_starter_roles
    seed_starter_roles(db, int(s.id))
    from api.Modules.Monthly.Services.starter_categories import give_starting_lists
    give_starting_lists(db, int(s.id), body.business_type)
    _audit_and_commit(
        db, user, "create_store",
        target_id=str(s.id),
        details=f"{s.slug} (initial {body.initial_role})",
    )
    return SuperadminStoreDetailResponse(store=_adapt_detail(s))


# ── Store members: a person from another store works here too ──
#
# One login, more than one store (owner, 2026-12-04). The person's
# own store stays theirs; these rows are the further stores, each
# with the role they have there (api/Modules/Auth/Services/members.py).
# The platform only lists them (the store page's People count and who
# holds a role): changing or removing one is the store's own Employees
# page (owner, 2026-12-10: "hata do card aur uska code"), and nobody
# here adds anyone (owner, 2026-12-06).


def _member_rows(
    db: Session, store_id: int,
) -> SuperadminStoreMemberListResponse:
    from api.Modules.Auth.Services.members import store_member_rows
    from api.Modules.Tenancy.Models import Store, StoreRole
    rows = store_member_rows(db, store_id)
    home_ids = {int(u.store_id) for _, u in rows if u.store_id is not None}
    names = {
        int(sid): str(name or "") for sid, name in
        db.query(Store.id, Store.name).filter(Store.id.in_(home_ids)).all()
    } if home_ids else {}
    role_ids = {int(m.store_role_id) for m, _ in rows if m.store_role_id}
    role_names = {
        int(rid): str(name or "") for rid, name in
        db.query(StoreRole.id, StoreRole.name)
          .filter(StoreRole.id.in_(role_ids)).all()
    } if role_ids else {}
    return SuperadminStoreMemberListResponse(rows=[
        SuperadminStoreMemberRow(
            user_id=int(u.id),
            username=u.username or "",
            full_name=u.full_name or "",
            email=u.email or "",
            role=str(m.role or ""),
            store_role_id=int(m.store_role_id) if m.store_role_id else None,
            store_role_name=role_names.get(int(m.store_role_id or 0), ""),
            is_active=bool(u.is_active),
            home_store_id=int(u.store_id or 0),
            home_store_name=names.get(int(u.store_id or 0), ""),
            added_at=m.created_at.isoformat() if m.created_at else "",
        )
        for m, u in rows
    ])


def _member_store(db: Session, store_id: int) -> Any:
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    return store


@router.get(
    "/stores/{store_id}/members",
    response_model=SuperadminStoreMemberListResponse,
)
def store_members_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreMemberListResponse:
    """People who work at this store besides their own store."""
    _gate(db, claims, "sa_users", "read")
    _member_store(db, store_id)
    return _member_rows(db, store_id)


# ── A store's invites, from its page (owner, 2026-12-09) ─────────
#
# "user bana sake store page k ander jese role ban raha ha phir user
# banate waqt role aur email invitation": the superadmin (or staff
# with Users Edit) invites an email to the store with the store's
# Admin or one of its saved roles, the same invite the store sends
# from its Employees page (Auth/Services/invites.py). Nobody types a
# password: the person accepts from the email, or approves it in
# their bell when they already have a login. The invite says it is
# from DineroBook (``inviter_label``).


def _invite_store(db: Session, store_id: int) -> Any:
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    return store


@router.get(
    "/stores/{store_id}/invites",
    response_model=StoreInviteListResponse,
)
def store_invites_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreInviteListResponse:
    """The store's open invites, expired ones included, newest
    first: whoever sent them, the store or the platform."""
    from api.Modules.Admin.Controllers.invites import invite_row, role_names
    from api.Modules.Auth.Services.invites import pending_store_invites
    _gate(db, claims, "sa_users", "read")
    _invite_store(db, store_id)
    names = role_names(db, store_id)
    return StoreInviteListResponse(rows=[
        invite_row(db, i, names) for i in pending_store_invites(db, store_id)
    ])


@router.post(
    "/stores/{store_id}/invites",
    response_model=StoreInviteRow, status_code=201,
)
@_rate_limiter.limit("60/hour;300/day")
def store_invite_create_route(
    request: Request,
    body: InviteCreateRequest,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreInviteRow:
    """Invite an email to the store with its Admin or one of its
    saved roles. Same answer whether or not the email has a login; a
    person already working there is a 409; a new invite to the same
    email replaces the open one."""
    from api.Core.Jobs import enqueue
    from api.Modules.Admin.Controllers.invites import (
        invite_http_error, invite_row, role_names,
    )
    from api.Modules.Admin.Services.roles import RoleNotFoundError, get_role
    from api.Modules.Auth.Services.invites import InviteError, create_invite
    from api.Modules.Notifications.Services.store_invite import (
        send_store_invite_email,
    )
    actor = _gate(db, claims, "sa_users", "update")
    store = _invite_store(db, store_id)
    if body.role == "admin":
        # Making someone the store's Admin hands out every box of its
        # modules: the same right as the store page's role picker
        # (audit 2026-12-17 S2), not Users Edit alone.
        _gate(db, claims, "sa_store_permissions", "update")
    if body.role == "employee":
        if body.store_role_id is None:
            raise HTTPException(
                status_code=422,
                detail={"message": "Choose a role.",
                        "field_errors": {"role": "Choose a role."}},
            )
        try:
            get_role(db, store_id, int(body.store_role_id))
        except RoleNotFoundError:
            raise HTTPException(status_code=404, detail="Role not found")
    try:
        sent = create_invite(
            db, store_id=store_id, email=body.email, role=body.role,
            store_role_id=body.store_role_id, invited_by=int(actor.id),
            # "Invite again" on an invite the store made for one
            # person's record keeps it for that record.
            store_employee_id=body.store_employee_id,
        )
    except InviteError as exc:
        raise invite_http_error(exc)
    row = invite_row(db, sent.invite, role_names(db, store_id))
    _audit_and_commit(
        db, actor, "store_invite_sent",
        target_id=str(store_id),
        details=(
            f"invited {row.email} to store {store.slug} as "
            f"{row.role_name or 'Admin'}"
        ),
    )
    try:
        enqueue(send_store_invite_email, int(sent.invite.id), sent.raw_token)
    except Exception:  # pragma: no cover — the invite stands; invite again
        import logging
        logging.getLogger(__name__).exception(
            "store invite %s: email not queued", sent.invite.id,
        )
    return row


@router.delete(
    "/stores/{store_id}/invites/{invite_id}",
    response_model=OkResponse,
)
def store_invite_cancel_route(
    store_id: int = Path(..., ge=1),
    invite_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Cancel an open invite to the store: its link and its bell
    item stop."""
    from api.Modules.Admin.Controllers.invites import invite_http_error
    from api.Modules.Auth.Services.invites import InviteError, cancel_invite
    actor = _gate(db, claims, "sa_users", "update")
    store = _invite_store(db, store_id)
    try:
        invite = cancel_invite(db, store_id, invite_id)
    except InviteError as exc:
        raise invite_http_error(exc)
    _audit_and_commit(
        db, actor, "store_invite_cancelled",
        target_id=str(store_id),
        details=f"cancelled the invite to {invite.email} at store {store.slug}",
    )
    return OkResponse(ok=True)


@router.patch(
    "/stores/{store_id}",
    response_model=SuperadminStoreDetailResponse,
)
def update_store_route(
    body: SuperadminStoreUpdateRequest,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreDetailResponse:
    """Update an existing store's identity / plan fields.

    Every field is optional — only the keys present in the body get
    applied. Slug uniqueness is re-validated on rename (a duplicate
    returns 409 with `field=slug`). The audit row's `details` lists
    the keys that changed so the audit log shows what was touched
    even when the values are sensitive (email).

    Out of scope (use the dedicated endpoints):
      - Trial extension → POST /superadmin/stores/{id}/extend-trial
      - Toggle active   → POST /superadmin/stores/{id}/toggle-active
      - Comp plan       → POST /superadmin/stores/{id}/comp-plan
      - Add-on toggle   → POST /superadmin/stores/{id}/addons/...
    Those flows ship separately because they have their own audit
    actions + side effects (cancel-related state cleanup, retention
    timer reset, etc.)."""
    user = _gate(db, claims, "sa_stores", "update")
    from api.Modules.Tenancy.Models import Store
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")

    # A plan change is the plan right's, not the store-details right's
    # (audit 2026-12-17 S1), and never a way around billing: a store
    # paying through Stripe follows its subscription, and a comped
    # store comes off its comp through End comp. Checked before any
    # field is touched, so a refusal changes nothing.
    old_plan = s.plan or ""
    plan_moves = body.plan is not None and body.plan != old_plan
    if plan_moves:
        _gate(db, claims, "sa_store_plan", "update")
        if is_comped(s):
            raise HTTPException(status_code=409, detail=(
                "This store is on a free (comped) plan. Use End comp on "
                "its Billing tab to change its plan."
            ))
        if s.stripe_subscription_id:
            raise HTTPException(status_code=409, detail=(
                "This store pays through Stripe, so its plan follows its "
                "subscription. Use Comp on its Billing tab to give it a "
                "plan for free."
            ))

    changed: list[str] = []
    if body.slug is not None:
        new_slug = _normalize_slug(body.slug)
        if not new_slug:
            raise HTTPException(
                status_code=422,
                detail={"field": "slug", "message": "Slug cannot be empty."},
            )
        if new_slug != s.slug:
            dup = (
                db.query(Store)
                  .filter(Store.slug == new_slug, Store.id != s.id)
                  .one_or_none()
            )
            if dup is not None:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "field": "slug",
                        "message": f"Slug '{new_slug}' is already taken.",
                    },
                )
            s.slug = new_slug
            changed.append("slug")
    if body.name is not None and body.name.strip() != (s.name or ""):
        s.name = body.name.strip()
        changed.append("name")
    if body.email is not None and body.email.strip() != (s.email or ""):
        s.email = body.email.strip()
        changed.append("email")
    if body.phone is not None and body.phone.strip() != (s.phone or ""):
        s.phone = body.phone.strip()
        changed.append("phone")
    try:
        if update_address(
            s, address=body.address, address_line2=body.address_line2,
            city=body.city, state=body.state, zip_code=body.zip_code,
        ):
            changed.append("address")
    except AddressError as e:
        raise HTTPException(
            status_code=422, detail={"field": e.field, "message": e.message},
        )
    if plan_moves and body.plan is not None:
        # Off "inactive" clears the retention timer; onto "trial"
        # with no running window opens one — see
        # ``Superadmin.Services.trials.apply_plan_change``.
        changed += apply_plan_change(s, body.plan)
    if (
        body.business_type is not None
        and body.business_type != (s.business_type or "msb_hybrid")
    ):
        s.business_type = body.business_type
        changed.append("business_type")
    if (
        body.federal_tax_rate is not None
        and float(body.federal_tax_rate) != float(s.federal_tax_rate or 0.0)
    ):
        s.federal_tax_rate = float(body.federal_tax_rate)
        changed.append("federal_tax_rate")

    if changed:
        details = ",".join(changed)
        if "plan" in changed:
            details += f"; plan {old_plan or '(none)'} → {s.plan}"
        _audit_store(
            db, user, "update_store",
            target_id=str(s.id),
            details=details,
        )
    db.commit()
    if "business_type" in changed:
        # The business type picks the default modules: the Admin
        # follows at once.
        from api.Core.Permissions.admin_modules import forget_store_modules
        forget_store_modules(int(s.id))
    return SuperadminStoreDetailResponse(store=_adapt_detail(s))


# ── Store actions (single + bulk) ──────────────────────────


@router.post(
    "/stores/{store_id}/extend-trial",
    response_model=SuperadminExtendTrialResponse,
)
def extend_trial_route(
    body: SuperadminExtendTrialRequest | None = None,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminExtendTrialResponse:
    """Give a store more trial: ``days`` (default 14) counted from
    the later of its current end and today, or an explicit
    ``ends_on`` date. Revives an inactive store (plan back to
    trial, retention timer cleared). 409 on a paid plan. The
    arithmetic is ``Superadmin.Services.trials.extend_store_trial``
    and is shared with the bulk action."""
    _gate(db, claims, "sa_store_trial", "update")
    from api.Modules.Billing.Services.trial import get_trial_status
    from api.Modules.Tenancy.Models import Store
    body = body or SuperadminExtendTrialRequest()
    sa = platform_user(db, claims)
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    try:
        result = extend_store_trial(s, days=body.days, ends_on=body.ends_on)
    except TrialWindowError as exc:
        status = 409 if s.plan in ("basic", "pro") else 422
        raise HTTPException(status_code=status, detail=str(exc))
    how = (
        f"until {body.ends_on.isoformat()}" if body.ends_on is not None
        else f"+{body.days} days"
    )
    _audit_and_commit(
        db, sa, "extend_trial", target_id=str(s.id),
        details=(
            f"{how} → {result['trial_ends_at'].isoformat()[:10]}"
            + (" (revived from inactive)" if "plan" in result["changed"] else "")
        ),
    )
    return SuperadminExtendTrialResponse(
        ok=True, plan=s.plan or "",
        trial_ends_at=_iso(s.trial_ends_at),
        grace_ends_at=_iso(s.grace_ends_at),
        trial_status=get_trial_status(s),
    )


def _set_store_active(store: Any, on: bool) -> None:
    """Turn a store on or off: the one write the single toggle and
    the bulk action share. What a disabled store refuses is
    ``Auth/Services/store_access.py``'s business; this only stores
    the switch."""
    store.is_active = bool(on)


@router.post(
    "/stores/{store_id}/toggle-active", response_model=None,
    responses={200: {"model": SuperadminToggleActiveResponse}},
)
def toggle_store_active_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Enable / disable a store."""
    _gate(db, claims, "sa_store_active", "update")
    from api.Modules.Tenancy.Models import Store
    sa = platform_user(db, claims)
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    # Disabling ends the store's sessions and refuses its staff's
    # logins (Auth INVARIANTS "Disabled stores"); NULL counts as
    # active, so the first toggle of a NULL row disables it. The bulk
    # action turns stores on / off through the same helper.
    from api.Modules.Auth.Services.store_access import store_is_active
    _set_store_active(s, not store_is_active(s))
    act ="enable_store" if s.is_active else "disable_store"
    _audit_and_commit(db, sa, act, target_id=str(s.id),
                      details=f"{s.name} ({s.slug})")
    return {"ok": True, "is_active": s.is_active}


@router.get(
    "/retention-dry-run", response_model=None,
    responses={200: {"model": SuperadminRetentionDryRunResponse}},
)
def retention_dry_run_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Preview what `purge_expired_stores` would delete on its
    next run. Read-only, no audit (no mutation).

    Use cases:
      * "did the retention timer get re-stamped by a Stripe retry?"
        verification
      * sanity check before re-enabling the daily purge cron after
        a deploy
      * answering "if I run the cron now, how many stores die"
    """
    _gate(db, claims, "sa_billing", "read")
    from api.Modules.Billing.Services import retention_purge_dry_run
    return retention_purge_dry_run(db)


@router.post(
    "/stores/{store_id}/clear-retention", response_model=None,
    responses={200: {"model": SuperadminClearRetentionResponse}},
)
def clear_retention_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """"Keep this store's data": take the deletion date off so the
    purge leaves the store alone — does NOT reactivate the Stripe
    subscription (that goes through Checkout). The cancellation
    date stays, so the store is still listed as cancelled, and the
    overview lists it under "Data kept" with a way to start the
    clock again (``restart-retention``). Use when:
      * a stuck `customer.subscription.deleted` retry stamped a
        fresh window on a near-expired store
      * the operator asks for an extension while they decide
        whether to reactivate
      * forensic / support-investigation hold
    """
    _gate(db, claims, "sa_store_retention", "update")
    from api.Modules.Billing.Services import pause_retention_clock
    from api.Modules.Tenancy.Models import Store
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    if s.data_retention_until is None:
        return {"ok": True, "already_clear": True}
    sa = platform_user(db, claims)
    prior = s.data_retention_until.isoformat()
    pause_retention_clock(s)
    _audit_and_commit(
        db, sa, "clear_retention",
        target_id=str(s.id),
        details=f"prior retention_until={prior}",
    )
    return {"ok": True}


@router.post(
    "/stores/{store_id}/restart-retention",
    response_model=SuperadminRestartRetentionResponse,
)
def restart_retention_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminRestartRetentionResponse:
    """Undo "Keep this store's data": a store with no plan and no
    deletion date gets one again, ``DEFAULT_RETENTION_DAYS`` from now
    (when the clock was stopped is not stored, so the time that was
    left cannot be given back). 409 for a store that still has a
    plan or already has a date."""
    _gate(db, claims, "sa_store_retention", "update")
    from api.Modules.Billing.Services import (
        DEFAULT_RETENTION_DAYS, restart_retention_clock,
    )
    from api.Modules.Tenancy.Models import Store
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    if s.plan != "inactive" or s.data_retention_until is not None:
        raise HTTPException(
            status_code=409,
            detail="Only a cancelled store whose data is being kept can get a deletion date.",
        )
    sa = platform_user(db, claims)
    restart_retention_clock(s)
    _audit_and_commit(
        db, sa, "restart_retention",
        target_id=str(s.id),
        details=(
            f"{s.name} ({s.slug}): data deleted on "
            f"{_iso(s.data_retention_until)[:10]} "
            f"(+{DEFAULT_RETENTION_DAYS} days)"
        ),
    )
    return SuperadminRestartRetentionResponse(
        ok=True, data_retention_until=_iso(s.data_retention_until),
    )


@router.post(
    "/bulk-action", response_model=None,
    responses={200: {"model": SuperadminBulkActionResponse}},
)
def bulk_action_route(
    body: SuperadminBulkActionRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Bulk action on multiple stores. Actions: extend_trial,
    enable, disable. Each needs the bulk right AND the right its
    single-store route needs (``sa_store_trial`` / ``sa_store_active``),
    and runs the same code that route does: ``extend_store_trial``
    and ``_set_store_active``.

    A store the action does not change (a paid store for a trial, a
    store already on / off) is reported with ``skipped`` and left
    out of ``count``, which is the stores actually changed. Every
    changed store gets its own audit row (``bulk_<action>``, target
    the store), so the log names each one."""
    _gate(db, claims, "sa_store_bulk", "update")
    action = body.action
    _gate(
        db, claims,
        "sa_store_trial" if action == "extend_trial" else "sa_store_active",
        "update",
    )
    sa = platform_user(db, claims)

    from api.Modules.Auth.Services.store_access import store_is_active
    from api.Modules.Superadmin.Repositories import list_stores_by_ids
    stores = list_stores_by_ids(db, body.store_ids)
    if not stores:
        raise HTTPException(status_code=404, detail="No stores found")

    results: list[dict[str, Any]] = []
    for s in sorted(stores, key=lambda st: int(st.id)):
        base = {"store_id": s.id, "name": s.name}
        if action == "extend_trial":
            try:
                extend_store_trial(s, days=body.days)
            except TrialWindowError as exc:
                results.append({**base, "skipped": str(exc)})
                continue
            results.append({**base, "trial_ends_at": s.trial_ends_at.isoformat()})
            details = f"{s.name} ({s.slug}) +{body.days} days → {s.trial_ends_at.isoformat()[:10]}"
        else:
            on = action == "enable"
            if store_is_active(s) == on:
                results.append({**base, "skipped": (
                    "Already turned on." if on else "Already turned off."
                )})
                continue
            _set_store_active(s, on)
            results.append({**base, "is_active": on})
            details = f"{s.name} ({s.slug})"
        _audit_store(db, sa, f"bulk_{action}", target_id=str(s.id), details=details)

    db.commit()
    changed = sum(1 for r in results if not r.get("skipped"))
    return {"ok": True, "count": changed, "results": results}


# ── Store account credit (Stripe balance) ──────────────────


@router.post(
    "/stores/{store_id}/credit",
    response_model=SuperadminStoreCreditResponse,
)
def credit_store_route(
    body: SuperadminStoreCreditRequest,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreCreditResponse:
    """Issue a goodwill credit to a store's Stripe customer balance.

    The credit lands on the Stripe customer balance and Stripe applies
    it to the store's next invoice automatically. Use for make-goods:
    downtime compensation, a billing dispute, or a promised discount
    that never made it onto an invoice.

    Same Stripe primitive as the referral-credit path
    (``create_balance_transaction`` with a negative amount) but this is
    an interactive action, so failures surface instead of being
    swallowed:
      422 — amount outside the guardrail range (1..500000 cents).
      409 — store has no Stripe customer (put it on a plan first).
      503 — Stripe isn't configured (operator must set STRIPE_SECRET_KEY).
      502 — Stripe returned an error.

    Per CLAUDE.md invariant #7 the credit records an audit row; the
    Stripe call happens first, then the audit + commit are atomic on
    our side (a post-credit commit failure leaves the credit posted
    but that's inherent to any external side-effect — the exception
    surfaces it)."""
    _gate(db, claims, "sa_store_credit", "update")
    from api.Modules.Billing.Services import (
        InvalidCreditAmountError,
        NoBillingCustomerError,
        StripeServiceError,
        issue_store_credit,
    )
    from api.Modules.Billing.Services.config import StripeNotConfiguredError
    from api.Modules.Tenancy.Models import Store
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    sa = platform_user(db, claims)
    try:
        txn_id = issue_store_credit(
            db, s, body.amount_cents,
            reason=body.reason,
            superadmin_username=sa.username or "",
        )
    except InvalidCreditAmountError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except StripeNotConfiguredError:
        raise HTTPException(
            status_code=503,
            detail=(
                "Billing isn't configured on this server yet. "
                "An administrator needs to set STRIPE_SECRET_KEY before "
                "credits can be issued."
            ),
        )
    except NoBillingCustomerError:
        raise HTTPException(
            status_code=409,
            detail=(
                "This store has no Stripe billing account. "
                "Put it on a paid plan before issuing a credit."
            ),
        )
    except StripeServiceError:
        raise HTTPException(
            status_code=502,
            detail="Stripe rejected the credit. Please try again.",
        )
    dollars = body.amount_cents / 100
    _audit_and_commit(
        db, sa, "credit_store",
        target_id=str(s.id),
        details=(
            f"${dollars:,.2f} credit "
            f"(txn={txn_id or 'n/a'})"
            + (f" — {body.reason[:80]}" if body.reason.strip() else "")
        ),
    )
    return SuperadminStoreCreditResponse(
        ok=True, amount_cents=body.amount_cents, stripe_txn_id=txn_id,
    )


# ── Store freeze / unfreeze (PR C) ─────────────────────────


@router.post(
    "/stores/{store_id}/freeze",
    response_model=SuperadminStoreFreezeResponse,
)
def freeze_store_route(
    body: SuperadminStoreFreezeRequest,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreFreezeResponse:
    """Suspend a store. Its users get gated to a "suspended, contact
    support" screen by the SPA shell (via `GET /auth/session-status`).

    Distinct from trial-expired and retention-pause: a frozen store can
    be on any plan, and re-subscribing does NOT lift the freeze — only
    a superadmin unfreeze does. Use for abuse, billing disputes, or a
    non-payment follow-up hold.

    Idempotent-ish: re-freezing an already-frozen store just refreshes
    the reason (and re-stamps `frozen_at`). Records an audit row."""
    _gate(db, claims, "sa_store_freeze", "update")
    from api.Modules.Tenancy.Models import Store
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    sa = platform_user(db, claims)
    s.frozen_at = utc_now()
    s.frozen_reason = (body.reason or "").strip()[:200]
    _audit_and_commit(
        db, sa, "freeze_store",
        target_id=str(s.id),
        details=(
            f"{s.name} ({s.slug})"
            + (f" — {s.frozen_reason[:80]}" if s.frozen_reason else "")
        ),
    )
    return SuperadminStoreFreezeResponse(
        ok=True, frozen=True,
        frozen_at=_iso(s.frozen_at), frozen_reason=s.frozen_reason or "",
    )


@router.post(
    "/stores/{store_id}/unfreeze",
    response_model=SuperadminStoreFreezeResponse,
)
def unfreeze_store_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreFreezeResponse:
    """Lift a store's suspension so its users can log in + use the app
    again. No-op-safe on an already-unfrozen store. Records an audit
    row (unfreeze is a state change worth trailing even when the store
    wasn't frozen)."""
    _gate(db, claims, "sa_store_freeze", "update")
    from api.Modules.Tenancy.Models import Store
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    sa = platform_user(db, claims)
    was_frozen = s.frozen_at is not None
    s.frozen_at = None
    s.frozen_reason = ""
    _audit_and_commit(
        db, sa, "unfreeze_store",
        target_id=str(s.id),
        details=f"{s.name} ({s.slug})" + ("" if was_frozen else " (was not frozen)"),
    )
    return SuperadminStoreFreezeResponse(
        ok=True, frozen=False, frozen_at="", frozen_reason="",
    )


# ── Store communication ─────────────────────────────────────


@router.post(
    "/stores/{store_id}/email", response_model=None,
    responses={200: {"model": SuperadminStoreEmailResponse}},
)
def email_store_route(
    body: SuperadminStoreEmailRequest,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Send an email to a store's admin(s). The sending goes through
    the job queue (invariant 16, audit 2026-12-17 S7): ``sent_to`` is
    who the mail server took when the queue is off, and who it was
    queued for when it is on."""
    _gate(db, claims, "sa_store_email", "update")
    from api.Core.Jobs import enqueue
    from api.Modules.Superadmin.Services.store_email import send_store_admin_email
    from api.Modules.Tenancy.Models import Store
    sa = platform_user(db, claims)
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    subject = body.subject.strip()
    message = body.message.strip()
    if not subject or not message:
        raise HTTPException(status_code=422, detail="Subject and message are required")
    from api.Modules.Superadmin.Repositories import list_active_admins_for_store
    admins = list_active_admins_for_store(db, store_id)
    recipients = [u for u in admins if u.email]
    if not recipients:
        raise HTTPException(status_code=422, detail="No admin with an email address found for this store")
    addresses = [str(u.email) for u in recipients]
    # The audit row lands first: the message is on its way whatever
    # one mail server answers.
    _audit_and_commit(db, sa, "email_store", target_id=str(store_id),
                      details=f"Subject: {subject[:60]} → {len(addresses)} recipient(s)")
    result = enqueue(send_store_admin_email, addresses, subject, message)
    sent_to = addresses if result is None else list(result)
    return {"ok": True, "sent_to": sent_to, "total": len(sent_to)}


@router.get("/audit-log", response_model=SuperadminAuditListResponse)
def list_audit_route(
    pagination: PaginationParams = Depends(pagination_dep),
    action: str = Query("", max_length=60, description="Optional substring filter on action"),
    q: str = Query(
        "", max_length=120,
        description=(
            "Search: the action (a space counts as '_'), who did it, the "
            "details, and the target's type and id."
        ),
    ),
    actions: str = Query(
        "", max_length=4000,
        description=(
            "Comma-separated action slugs whose words (in the reader's "
            "language) contain the search: their rows match `q` too."
        ),
    ),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminAuditListResponse:
    """Paginated platform-wide audit log. Newest entries first.
    `action` is a case-insensitive substring filter on the action;
    `q` is the page's search box. Each row says what its target
    really is (`target_type`, corrected for older rows) and names it
    (`target_name`), with the store a login or ticket belongs to
    (`target_store_id`) so the page can link to it."""
    _gate(db, claims, "sa_audit_log", "read")
    from api.Modules.Superadmin.Repositories import (
        audit_target_names, audit_target_type, superadmin_audit_query,
    )
    query = superadmin_audit_query(
        db, action=action, q=q,
        actions=[a.strip() for a in actions.split(",")[:200] if a.strip()],
    )
    payload = paginate(query, pagination)
    found = payload["rows"]
    names = audit_target_names(db, found)

    def _row(r: Any) -> SuperadminAuditRow:
        kind = audit_target_type(r.action or "", r.target_type or "")
        name, store_id = names.get((kind, str(r.target_id or "")), ("", None))
        return SuperadminAuditRow(
            id=r.id,
            admin_id=r.admin_id,
            admin_name=r.admin_name or "",
            action=r.action or "",
            target_type=kind,
            target_id=r.target_id or "",
            target_name=name,
            target_store_id=store_id,
            details=r.details or "",
            created_at=_iso(r.created_at),
        )

    return SuperadminAuditListResponse(
        rows=[_row(r) for r in found],
        total=payload["total"],
        page=payload["page"],
        per_page=pagination.per_page,
        total_pages=payload["total_pages"],
    )


@router.get("/anomalies", response_model=SuperadminAnomalyListResponse)
def list_anomalies_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminAnomalyListResponse:
    """Read-only feed of platform-wide anomalies (quiet stores,
    big over/short variances), each store measured from its own day.

    Backed by `compute_platform_anomalies()` — same Service the
    legacy /superadmin/controls overview already runs on every
    page load. Cheap to recompute on each call.
    """
    _gate(db, claims, "sa_dashboard", "read")
    from api.Modules.Superadmin.Services import compute_platform_anomalies
    raw = compute_platform_anomalies(db)
    rows = [
        SuperadminAnomalyRow(
            kind=a["kind"],
            severity=a["severity"],
            # A password-reset spike may be a login with no store.
            store_id=a["store"].id if a["store"] is not None else None,
            store_name=(a["store"].name or "") if a["store"] is not None else "",
            store_slug=(a["store"].slug or "") if a["store"] is not None else "",
            description=a["description"],
            href=a.get("href", ""),
        )
        for a in raw
    ]
    return SuperadminAnomalyListResponse(rows=rows, total=len(rows))


# ── Discount codes (list + toggle) ──────────────────────────


def _adapt_discount(d) -> DiscountCodeRow:
    expired = (
        d.expires_at is not None and d.expires_at < utc_now()
    )
    capped = (
        d.max_redemptions is not None
        and (d.redeemed_count or 0) >= d.max_redemptions
    )
    return DiscountCodeRow(
        id=d.id,
        code=d.code,
        label=d.label or "",
        percent_off=d.percent_off,
        amount_off_cents=d.amount_off_cents,
        value_label=d.value_label,
        duration=d.duration or "once",
        duration_in_months=d.duration_in_months,
        max_redemptions=d.max_redemptions,
        redeemed_count=d.redeemed_count or 0,
        expires_at=_iso(d.expires_at),
        is_active=bool(d.is_active),
        is_redeemable=bool(d.is_active) and not expired and not capped,
        stripe_coupon_id=d.stripe_coupon_id or "",
        stripe_promotion_code_id=d.stripe_promotion_code_id or "",
        created_at=_iso(d.created_at),
    )


@router.get("/discounts", response_model=DiscountCodeListResponse)
def list_discounts_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DiscountCodeListResponse:
    """List every promo code saved in this database (newest first).
    Nothing in the app creates these rows any more (codes are made
    in the Stripe Dashboard and work at checkout without a row
    here), so the list is often empty; the page says so. Reads
    only the database."""
    _gate(db, claims, "sa_discounts", "read")
    from api.Modules.Superadmin.Repositories import list_discount_codes
    rows = list_discount_codes(db)
    return DiscountCodeListResponse(
        rows=[_adapt_discount(d) for d in rows], total=len(rows),
    )


@router.post(
    "/discounts/{discount_id}/toggle",
    response_model=DiscountCodeResponse,
)
def toggle_discount_route(
    body: DiscountCodeToggleRequest,
    discount_id: int,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DiscountCodeResponse:
    """Turn a discount code on or off. Checkout lets Stripe decide
    which codes work (``allow_promotion_codes``), so a code saved
    with a Stripe promotion code is switched in Stripe FIRST: 503
    when Stripe is not configured here, 502 when Stripe refuses, and
    nothing is changed either way. The code stays in the DB + Stripe
    (historical invoices keep their references)."""
    user = _gate(db, claims, "sa_discounts", "update")
    from api.Modules.Billing.Services.checkout import StripeServiceError
    from api.Modules.Billing.Services.config import StripeNotConfiguredError
    from api.Modules.Superadmin.Repositories import get_discount_code
    from api.Modules.Superadmin.Services.discounts import set_discount_active
    d = get_discount_code(db, discount_id)
    if d is None:
        raise HTTPException(status_code=404, detail="Discount code not found")
    try:
        in_stripe = set_discount_active(d, body.is_active)
    except StripeNotConfiguredError:
        raise HTTPException(
            status_code=503,
            detail=(
                "Billing isn't set up on this server, so the code can't be "
                "changed in Stripe. Nothing was changed."
            ),
        )
    except StripeServiceError:
        raise HTTPException(
            status_code=502,
            detail="Stripe refused to change this code. Nothing was changed.",
        )
    # CLAUDE.md invariant #7: every superadmin mutation records an
    # audit entry. ``_audit_store`` is hardcoded to target_type="store";
    # this toggles a DiscountCode, so call the underlying service
    # directly with the right target_type.
    record_superadmin_action(
        db,
        admin_id=user.id,
        admin_name=user.full_name or user.username or "",
        action="toggle_discount",
        target_type="discount",
        target_id=str(d.id),
        details=(
            f"code={d.code or ''}, is_active={body.is_active}"
            + (" (Stripe updated)" if in_stripe else "")
        ),
    )
    db.commit()
    return DiscountCodeResponse(discount=_adapt_discount(d))


# ── A store's roles, from its page (owner, 2026-12-08) ──────
#
# "role jo banegay woo store ka jo page ha us mein banegay": the
# superadmin makes a store's saved roles on the store page's Roles tab and
# gives one to an Employee on its Users tab. A role holds only the store Admin's
# boxes, which follow the modules switched on (``admin_grants``); a box
# a role already had for a module now off stays. The same services as
# the store's own Roles & access (``Admin/Services/roles``); every
# change is audited, and the people it touches are signed out so the
# new access applies at once.


def _store_or_404(db: Session, store_id: int) -> Any:
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    return store


def _store_role_row(role: Any, member_count: int) -> dict[str, Any]:
    from api.Modules.Admin.Services.roles import role_matrix
    return {
        "id": role.id,
        "name": role.name or "",
        "member_count": member_count,
        "matrix": role_matrix(role),
        "updated_at": role.updated_at.isoformat() if role.updated_at else None,
    }


def _require_admin_boxes(
    store_id: int, matrix: dict[str, Any],
    kept: "set[tuple[str, str]] | None" = None,
) -> None:
    from api.Core.Permissions.ranks import grants_beyond_admin, matrix_grants
    beyond = grants_beyond_admin(store_id, matrix_grants(matrix), kept=kept or set())
    if beyond:
        raise HTTPException(
            status_code=403,
            detail=(
                "Only the store Admin's permissions can be given. "
                "Not available at this store: " + ", ".join(beyond)
            ),
        )


def _member_name(user: Any) -> str:
    return (user.full_name or user.username or f"#{user.id}")[:80]


@router.get(
    "/stores/{store_id}/roles", response_model=None,
    responses={200: {"model": AccessRoleListResponse}},
)
def superadmin_store_roles_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """The store's saved roles with how many people hold each, and
    the boxes a role here may hold (the store Admin's)."""
    _gate(db, claims, "sa_store_permissions", "read")
    _store_or_404(db, store_id)
    from api.Core.Permissions import RBAC_ACTIONS, RBAC_RESOURCES
    from api.Core.Permissions.admin_modules import admin_grants
    from api.Modules.Admin.Services.roles import list_roles, member_counts
    counts = member_counts(db, store_id)
    return {
        "resources": RBAC_RESOURCES,
        "actions": RBAC_ACTIONS,
        "admin_grants": sorted(
            f"{r}.{a}" for r, a in admin_grants(store_id, RBAC_RESOURCES)
        ),
        "roles": [
            _store_role_row(r, counts.get(r.id, 0))
            for r in list_roles(db, store_id)
        ],
    }


@router.post(
    "/stores/{store_id}/roles", status_code=201, response_model=None,
    responses={201: {"model": AccessRoleRow}},
)
def superadmin_create_store_role_route(
    body: RoleCreateRequest,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    sa = _gate(db, claims, "sa_store_permissions", "update")
    store = _store_or_404(db, store_id)
    from api.Core.Permissions.matrix_update import validate_role_matrix
    validate_role_matrix(body.matrix)
    _require_admin_boxes(store_id, body.matrix)
    from api.Modules.Admin.Services.roles import RoleError, create_role
    try:
        role = create_role(
            db, store_id, name=body.name, matrix=body.matrix,
            created_by=int(sa.id),
        )
    except RoleError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_and_commit(
        db, sa, "create_store_role", target_id=str(store_id),
        details=f"role {role.name!r} at store '{store.name}'",
    )
    return _store_role_row(role, 0)


@router.put(
    "/stores/{store_id}/roles/{role_id}", response_model=None,
    responses={200: {"model": AccessRoleUpdateResponse}},
)
def superadmin_update_store_role_route(
    body: RoleUpdateRequest,
    store_id: int = Path(..., ge=1),
    role_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Rename and/or change a role. Its members get the new access at
    once: their overlays are rewritten and their sessions end."""
    sa = _gate(db, claims, "sa_store_permissions", "update")
    store = _store_or_404(db, store_id)
    from api.Modules.Admin.Services.roles import (
        RoleError, RoleNotFoundError, get_role, member_counts, role_matrix,
        update_role,
    )
    if body.matrix is not None:
        from api.Core.Permissions.matrix_update import validate_role_matrix
        from api.Core.Permissions.ranks import matrix_grants
        validate_role_matrix(body.matrix)
        try:
            had = matrix_grants(role_matrix(get_role(db, store_id, role_id)))
        except RoleNotFoundError:
            raise HTTPException(status_code=404, detail="Role not found")
        _require_admin_boxes(store_id, body.matrix, kept=had)
    try:
        role, affected = update_role(
            db, store_id, role_id, name=body.name, matrix=body.matrix,
        )
    except RoleNotFoundError:
        raise HTTPException(status_code=404, detail="Role not found")
    except RoleError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    for user in affected:
        revoke_refresh_tokens(db, user_id=user.id)
    names = ", ".join(_member_name(u) for u in affected)
    _audit_and_commit(
        db, sa, "update_store_role", target_id=str(store_id),
        details=(
            f"role {role.name!r} at store '{store.name}'"
            + (f"; reapplied to {names}" if affected else " (name only)")
        ),
    )
    out = _store_role_row(role, member_counts(db, store_id).get(role.id, 0))
    out["affected_members"] = [
        {"id": u.id, "name": _member_name(u)} for u in affected
    ]
    return out


@router.delete(
    "/stores/{store_id}/roles/{role_id}", response_model=None,
    responses={200: {"model": AccessRoleDeleteResponse}},
)
def superadmin_delete_store_role_route(
    store_id: int = Path(..., ge=1),
    role_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Delete a role nobody holds; one still given to someone is a 409
    naming them."""
    sa = _gate(db, claims, "sa_store_permissions", "update")
    store = _store_or_404(db, store_id)
    from api.Modules.Admin.Services.roles import (
        RoleInUseError, RoleNotFoundError, delete_role,
    )
    try:
        name = delete_role(db, store_id, role_id)
    except RoleNotFoundError:
        raise HTTPException(status_code=404, detail="Role not found")
    except RoleInUseError as exc:
        names = ", ".join(_member_name(u) for u in exc.holders)
        raise HTTPException(
            status_code=409,
            detail=(
                f"This role is still given to {names}. "
                "Give them another role first."
            ),
        )
    _audit_and_commit(
        db, sa, "delete_store_role", target_id=str(store_id),
        details=f"role {name!r} at store '{store.name}'",
    )
    return {"deleted": name}


# ── Retail department types (owner, 2026-12-10) ──────────────────
#
# "Department Types … Super Admin creates and manages from a UI screen",
# "Sirf superadmin, sab stores ke liye": one list for every retail
# store, each type with its rules (DayClose/Services/department_types).


def _types_answer(db: Session) -> DepartmentTypeListResponse:
    from api.Modules.DayClose.Controllers import group_rows, type_row
    from api.Modules.DayClose.Services.department_types import (
        book_lines, department_counts, list_types,
    )
    # Deleted departments too: the count Delete is refused on; the
    # list shows the ones stores still use.
    counts = department_counts(db)
    active = department_counts(db, active_only=True)
    types = list_types(db)
    return DepartmentTypeListResponse(
        types=[
            type_row(t, int(counts.get(t.key, 0)), int(active.get(t.key, 0)))
            for t in types
        ],
        groups=group_rows(db, types),
        book_lines=list(book_lines()),
    )


@router.get("/department-types", response_model=DepartmentTypeListResponse)
def superadmin_department_types_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentTypeListResponse:
    """Every department type, its rules and how many departments use it."""
    _gate(db, claims, "sa_department_types", "read")
    return _types_answer(db)


@router.post(
    "/department-types", response_model=DepartmentTypeResponse,
    status_code=201,
)
def superadmin_create_department_type_route(
    body: DepartmentTypeWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentTypeResponse:
    from api.Modules.DayClose.Controllers import type_row
    from api.Modules.DayClose.Services.department_types import (
        DepartmentTypeError, create_type,
    )
    sa = _gate(db, claims, "sa_department_types", "create")
    if not body.name:
        raise HTTPException(
            status_code=422,
            detail={"message": "Give the type a name.",
                    "field_errors": {"name": "Give the type a name."}},
        )
    fields = body.model_dump(exclude_none=True, exclude={"name"})
    try:
        typ = create_type(db, name=body.name, **fields)
    except DepartmentTypeError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    _audit_and_commit(
        db, sa, "create_department_type", target_id=str(typ.id),
        details=f"{typ.name} ({typ.key}, {typ.group_key}, {typ.revenue_mode})",
    )
    return DepartmentTypeResponse(type=type_row(typ))


@router.get(
    "/department-types/{type_id}/changes",
    response_model=DepartmentTypeChangesResponse,
)
def superadmin_department_type_changes_route(
    type_id: int = Path(..., ge=1),
    allow_tax: bool | None = Query(None),
    allow_negative_sales: bool | None = Query(None),
    enable_margin: bool | None = Query(None),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentTypeChangesResponse:
    """What saving these rules would change in the stores, read only:
    the departments that would lose tax, "negative sales" or their
    margin, and how many stores they are in. The edit popup asks
    first, naming both, before the PUT."""
    from api.Modules.DayClose.Models import DepartmentType
    from api.Modules.DayClose.Services.department_types import rule_changes
    _gate(db, claims, "sa_department_types", "update")
    typ = db.get(DepartmentType, type_id)
    if typ is None:
        raise HTTPException(status_code=404, detail="Department type not found")
    departments, stores = rule_changes(
        db, typ, allow_tax=allow_tax,
        allow_negative_sales=allow_negative_sales, enable_margin=enable_margin,
    )
    return DepartmentTypeChangesResponse(departments=departments, stores=stores)


@router.put(
    "/department-types/{type_id}", response_model=DepartmentTypeResponse,
)
def superadmin_update_department_type_route(
    body: DepartmentTypeWriteRequest,
    type_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentTypeResponse:
    """Change a type's name, group or rules. The rules reach every
    store's departments of the type at once (a type that stops
    allowing tax takes tax off them)."""
    from api.Modules.DayClose.Controllers import type_row
    from api.Modules.DayClose.Models import DepartmentType
    from api.Modules.DayClose.Services.department_types import (
        DepartmentTypeError, departments_using, rule_changes, type_values,
        update_type,
    )
    sa = _gate(db, claims, "sa_department_types", "update")
    before = db.get(DepartmentType, type_id)
    old = type_values(before) if before is not None else {}
    reached = (0, 0)
    if before is not None:
        reached = rule_changes(
            db, before, allow_tax=body.allow_tax,
            allow_negative_sales=body.allow_negative_sales,
            enable_margin=body.enable_margin,
        )
    try:
        typ = update_type(db, type_id, **body.model_dump())
    except DepartmentTypeError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    new = type_values(typ)
    # Old and new values, so a change that reached every store's
    # departments can be put back by hand.
    changed = ", ".join(
        f"{k}: {old.get(k)!r} -> {v!r}" for k, v in new.items()
        if old.get(k) != v
    )
    reach = (
        f"; departments changed: {reached[0]} in {reached[1]} store(s)"
        if reached[0] else ""
    )
    _audit_and_commit(
        db, sa, "update_department_type", target_id=str(typ.id),
        details=f"{typ.name} ({typ.key}): {changed or 'no change'}{reach}",
    )
    from api.Modules.DayClose.Services.department_types import (
        department_counts,
    )
    return DepartmentTypeResponse(
        type=type_row(
            typ, departments_using(db, typ.key),
            department_counts(db, active_only=True).get(str(typ.key), 0),
        ),
    )


@router.delete("/department-types/{type_id}", response_model=OkResponse)
def superadmin_delete_department_type_route(
    type_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Delete a type no department has (409 names how many have it)."""
    from api.Modules.DayClose.Services.department_types import (
        DepartmentTypeError, delete_type,
    )
    sa = _gate(db, claims, "sa_department_types", "delete")
    try:
        typ = delete_type(db, type_id)
    except DepartmentTypeError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    _audit_and_commit(
        db, sa, "delete_department_type", target_id=str(type_id),
        details=f"{typ.name} ({typ.key})",
    )
    return OkResponse(ok=True)


# ── Starting P&L categories (owner, 2026-12-18) ──────────────────
#
# One list per kind of business, kept here; a store takes one or more
# lists on Setup → Categories (Monthly INVARIANTS "Starting
# categories"). Changing a list changes no store.


def _template_row(t: Any) -> CategoryTemplateRow:
    return CategoryTemplateRow(
        id=int(t.id), business_type=str(t.business_type),
        section="income" if t.section == "income" else "expense",
        name=str(t.name), parent=str(t.parent or ""),
    )


def _template_or_404(db: Session, template_id: int) -> Any:
    from api.Modules.Monthly.Models import CategoryTemplate
    row = db.get(CategoryTemplate, template_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Category not found")
    return row


def _template_refused(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail={"field": "name", "message": str(exc)})


@router.get("/category-templates", response_model=CategoryTemplateListResponse)
def superadmin_category_templates_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategoryTemplateListResponse:
    """Every starting category, by kind of business."""
    from api.Modules.Monthly.Services.starter_categories import list_templates
    _gate(db, claims, "sa_category_templates", "read")
    return CategoryTemplateListResponse(rows=[_template_row(t) for t in list_templates(db)])


@router.post(
    "/category-templates", response_model=CategoryTemplateResponse, status_code=201,
)
def superadmin_create_category_template_route(
    body: CategoryTemplateWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategoryTemplateResponse:
    from api.Modules.Monthly.Services.starter_categories import (
        TemplateError, create_template,
    )
    sa = _gate(db, claims, "sa_category_templates", "create")
    try:
        row = create_template(db, body.business_type, body.section, body.name, body.parent)
    except TemplateError as exc:
        raise _template_refused(exc)
    _audit_and_commit(
        db, sa, "create_category_template", target_id=str(row.id),
        details=f"{row.name} ({row.business_type}, {row.section}"
                + (f", under {row.parent}" if row.parent else "") + ")",
    )
    return CategoryTemplateResponse(row=_template_row(row))


@router.put(
    "/category-templates/{template_id}", response_model=CategoryTemplateResponse,
)
def superadmin_update_category_template_route(
    body: CategoryTemplateWriteRequest,
    template_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategoryTemplateResponse:
    """Rename one, move it under another or change its half. The kind
    of business stays; no store changes."""
    from api.Modules.Monthly.Services.starter_categories import (
        TemplateError, update_template,
    )
    sa = _gate(db, claims, "sa_category_templates", "update")
    row = _template_or_404(db, template_id)
    before = f"{row.name} ({row.section}, under {row.parent or '-'})"
    try:
        update_template(db, row, body.section, body.name, body.parent)
    except TemplateError as exc:
        raise _template_refused(exc)
    _audit_and_commit(
        db, sa, "update_category_template", target_id=str(row.id),
        details=f"{before} -> {row.name} ({row.section}, under {row.parent or '-'})"[:500],
    )
    return CategoryTemplateResponse(row=_template_row(row))


@router.delete("/category-templates/{template_id}", response_model=OkResponse)
def superadmin_delete_category_template_route(
    template_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Delete one (its sub-categories go with it). No store changes."""
    from api.Modules.Monthly.Services.starter_categories import delete_template
    sa = _gate(db, claims, "sa_category_templates", "delete")
    row = _template_or_404(db, template_id)
    details = f"{row.name} ({row.business_type})"
    delete_template(db, row)
    _audit_and_commit(
        db, sa, "delete_category_template", target_id=str(template_id), details=details,
    )
    return OkResponse(ok=True)


# ── Starting lines (owner, 2026-12-22) ───────────────────────────
#
# The ready-made Daily book lines, basic to advanced, one list for
# every retail store; a store ticks what it needs on Chart of accounts
# → Lines. Changing the list changes no store.


def _starter_or_404(db: Session, line_id: int) -> Any:
    from api.Modules.StoreBook.Models import StarterLine
    row = db.get(StarterLine, line_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Line not found")
    return row


def _starter_row(row: Any) -> StarterLineRow:
    from api.Modules.StoreBook.Controllers import starter_fields
    return StarterLineRow(**starter_fields(row))


@router.get("/starter-lines", response_model=StarterLineListResponse)
def superadmin_starter_lines_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StarterLineListResponse:
    """Every ready-made line, basic first."""
    from api.Modules.StoreBook.Services.starter_lines import list_starters
    _gate(db, claims, "sa_starter_lines", "read")
    return StarterLineListResponse(rows=[_starter_row(r) for r in list_starters(db)])


@router.post(
    "/starter-lines", response_model=StarterLineResponse, status_code=201,
)
def superadmin_create_starter_line_route(
    body: StarterLineWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StarterLineResponse:
    from api.Modules.StoreBook.Services import StoreBookError
    from api.Modules.StoreBook.Services.starter_lines import create_starter
    sa = _gate(db, claims, "sa_starter_lines", "create")
    try:
        row = create_starter(db, **body.model_dump())
    except StoreBookError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_and_commit(
        db, sa, "create_starter_line", target_id=str(row.id),
        details=f"{row.name} ({row.level}, {row.column}, {row.category})",
    )
    return StarterLineResponse(row=_starter_row(row))


@router.put("/starter-lines/{line_id}", response_model=StarterLineResponse)
def superadmin_update_starter_line_route(
    body: StarterLineWriteRequest,
    line_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StarterLineResponse:
    """Change one. A store that took it already keeps its own."""
    from api.Modules.StoreBook.Services import StoreBookError
    from api.Modules.StoreBook.Services.starter_lines import update_starter
    sa = _gate(db, claims, "sa_starter_lines", "update")
    row = _starter_or_404(db, line_id)
    before = f"{row.name} ({row.level}, {row.column}, {row.category})"
    try:
        update_starter(db, row, **body.model_dump())
    except StoreBookError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_and_commit(
        db, sa, "update_starter_line", target_id=str(row.id),
        details=f"{before} -> {row.name} ({row.level}, {row.column}, {row.category})",
    )
    return StarterLineResponse(row=_starter_row(row))


@router.delete("/starter-lines/{line_id}", response_model=OkResponse)
def superadmin_delete_starter_line_route(
    line_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Delete one from the list. No store changes."""
    sa = _gate(db, claims, "sa_starter_lines", "delete")
    row = _starter_or_404(db, line_id)
    name = str(row.name)
    db.delete(row)
    _audit_and_commit(
        db, sa, "delete_starter_line", target_id=str(line_id), details=name,
    )
    return OkResponse(ok=True)


# ── Banks (owner, 2026-12-18, Q28) ───────────────────────────────
#
# The banks a store's money services can run through, with their own
# rules and transfer words. Stores pick one in Settings → Money
# services; no store's rows change when a bank is edited here (only
# bank rows that come in afterwards meet the new rules).


def _bank_row(db: Session, key: str) -> BankCatalogRow:
    from api.Modules.BankSync.Services.bank_catalog import (
        edited_keys, rule_dicts, store_counts,
    )
    from api.Modules.BankSync.Services.msb_banks import MSB_BANKS, catalog
    bank = catalog(db)[key]
    return BankCatalogRow(
        key=bank.key, name=bank.name, accounts=list(bank.accounts),
        transfer_words=list(bank.transfer_words),
        rules=[BuiltinRuleRow(**r) for r in rule_dicts(bank)],  # type: ignore[arg-type]
        built_in=key in MSB_BANKS,
        edited=key in edited_keys(db),
        stores=store_counts(db).get(key, 0),
    )


def _bank_rules_in(body: BankCatalogWriteRequest) -> list[Any]:
    from api.Modules.BankSync.Services.bank_catalog import RuleIn
    return [RuleIn(r.words, r.msb_only) for r in body.rules]


@router.get("/banks", response_model=BankCatalogListResponse)
def superadmin_banks_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankCatalogListResponse:
    """Every bank a store can pick, built-in ones first."""
    from api.Modules.BankSync.Services.msb_banks import catalog
    _gate(db, claims, "sa_banks", "read")
    return BankCatalogListResponse(rows=[_bank_row(db, k) for k in catalog(db)])


@router.post("/banks", response_model=BankCatalogResponse, status_code=201)
def superadmin_add_bank_route(
    body: BankCatalogWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankCatalogResponse:
    from api.Modules.BankSync.Services.bank_catalog import add_bank
    sa = _gate(db, claims, "sa_banks", "create")
    try:
        bank = add_bank(
            db, key=body.key, name=body.name, accounts=body.accounts,
            transfer_words=body.transfer_words, rules=_bank_rules_in(body),
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_and_commit(
        db, sa, "create_bank", target_id=bank.key,
        details=f"{bank.name}: {len(bank.rules)} rules",
    )
    return BankCatalogResponse(bank=_bank_row(db, bank.key))


@router.put("/banks/{key}", response_model=BankCatalogResponse)
def superadmin_edit_bank_route(
    body: BankCatalogWriteRequest,
    key: str = Path(..., max_length=40),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BankCatalogResponse:
    """Edit a bank's name, accounts, transfer words or rules. The key
    stays. Bank rows already answered keep their answers."""
    from api.Modules.BankSync.Services.bank_catalog import edit_bank
    sa = _gate(db, claims, "sa_banks", "update")
    try:
        bank = edit_bank(
            db, key, name=body.name, accounts=body.accounts,
            transfer_words=body.transfer_words, rules=_bank_rules_in(body),
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Bank not found.")
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_and_commit(
        db, sa, "update_bank", target_id=bank.key,
        details=f"{bank.name}: {len(bank.rules)} rules",
    )
    return BankCatalogResponse(bank=_bank_row(db, bank.key))


@router.delete("/banks/{key}", response_model=OkResponse)
def superadmin_remove_bank_route(
    key: str = Path(..., max_length=40),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """A built-in bank goes back to how it came; an added bank is
    deleted, unless a store picked it (409)."""
    from api.Modules.BankSync.Services.bank_catalog import BankInUse, remove_bank
    sa = _gate(db, claims, "sa_banks", "delete")
    try:
        what = remove_bank(db, key)
    except LookupError:
        raise HTTPException(status_code=404, detail="Bank not found.")
    except BankInUse:
        raise HTTPException(
            status_code=409,
            detail="A store uses this bank. It can be deleted once no store has it picked.",
        )
    _audit_and_commit(
        db, sa, "reset_bank" if what == "reset" else "delete_bank", target_id=key,
        details=what,
    )
    return OkResponse(ok=True)


# ── Department type groups (owner, 2026-12-14) ───────────────────
#
# "superadmin khud group bana aur badal sake": the headings the types
# sit under are the superadmin's list too. Same permission as the types.


def _group_answer(db: Session, group: Any) -> DepartmentTypeGroupResponse:
    from api.Modules.DayClose.Controllers import group_rows
    from api.Modules.DayClose.Services.department_types import list_types
    row = next(
        r for r in group_rows(db, list_types(db)) if r.id == int(group.id)
    )
    return DepartmentTypeGroupResponse(group=row)


@router.post(
    "/department-type-groups", response_model=DepartmentTypeGroupResponse,
    status_code=201,
)
def superadmin_create_department_type_group_route(
    body: DepartmentTypeGroupWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentTypeGroupResponse:
    """A new group, last in the list."""
    from api.Modules.DayClose.Services.department_types import (
        DepartmentTypeError, create_group,
    )
    sa = _gate(db, claims, "sa_department_types", "create")
    if not body.name.strip():
        raise HTTPException(
            status_code=422,
            detail={"message": "Give the group a name.",
                    "field_errors": {"name": "Give the group a name."}},
        )
    try:
        group = create_group(db, body.name, body.example or "")
    except DepartmentTypeError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    _audit_and_commit(
        db, sa, "create_department_type_group", target_id=str(group.id),
        details=f"{group.name} ({group.key})",
    )
    return _group_answer(db, group)


@router.put(
    "/department-type-groups", response_model=DepartmentTypeListResponse,
)
def superadmin_order_department_type_groups_route(
    body: DepartmentTypeGroupOrderRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentTypeListResponse:
    """Put the groups in a new order (every group's id, once)."""
    from api.Modules.DayClose.Services.department_types import (
        DepartmentTypeError, order_groups,
    )
    sa = _gate(db, claims, "sa_department_types", "update")
    try:
        groups = order_groups(db, list(body.ids))
    except DepartmentTypeError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    _audit_and_commit(
        db, sa, "order_department_type_groups", target_id="",
        details=", ".join(str(g.name) for g in groups),
    )
    return _types_answer(db)


@router.put(
    "/department-type-groups/{group_id}",
    response_model=DepartmentTypeGroupResponse,
)
def superadmin_rename_department_type_group_route(
    body: DepartmentTypeGroupWriteRequest,
    group_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentTypeGroupResponse:
    """Change a group's words. Its key, and every type in it, stay."""
    from api.Modules.DayClose.Models import DepartmentTypeGroup
    from api.Modules.DayClose.Services.department_types import (
        DepartmentTypeError, rename_group,
    )
    sa = _gate(db, claims, "sa_department_types", "update")
    before = db.get(DepartmentTypeGroup, group_id)
    old_name = str(before.name) if before is not None else ""
    try:
        group = rename_group(db, group_id, body.name, body.example)
    except DepartmentTypeError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    _audit_and_commit(
        db, sa, "update_department_type_group", target_id=str(group.id),
        details=f"{old_name} -> {group.name} ({group.key})",
    )
    return _group_answer(db, group)


@router.delete(
    "/department-type-groups/{group_id}", response_model=OkResponse,
)
def superadmin_delete_department_type_group_route(
    group_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Delete a group no type sits in (409 names how many do)."""
    from api.Modules.DayClose.Services.department_types import (
        DepartmentTypeError, delete_group,
    )
    sa = _gate(db, claims, "sa_department_types", "delete")
    try:
        group = delete_group(db, group_id)
    except DepartmentTypeError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    _audit_and_commit(
        db, sa, "delete_department_type_group", target_id=str(group_id),
        details=f"{group.name} ({group.key})",
    )
    return OkResponse(ok=True)


# ── The store's Admin role (owner, 2026-12-10) ───────────────────
#
# "admin ka bolo ya owner ka role bolo toh woo super admin edit kar
# sake": the platform turns the store Admin's boxes on or off, store by
# store (``Store.admin_boxes``, read by ``admin_modules.admin_grants``).
# Only boxes of an area the store's modules open; a module that is off
# still takes its boxes away. No store login ever changes it.


def _admin_role_answer(store_id: int) -> dict[str, Any]:
    from api.Core.Permissions import RBAC_RESOURCES, actions_for
    from api.Core.Permissions.admin_modules import (
        ADMIN_OFF_BY_DEFAULT, admin_boxes_open, admin_grants,
        store_admin_boxes,
    )
    open_boxes = admin_boxes_open(store_id, RBAC_RESOURCES)
    names = sorted(f"{r}.{a}" for r, a in open_boxes)
    return {
        "resources": RBAC_RESOURCES,
        "actions": {r: actions_for(r) for r in RBAC_RESOURCES},
        "open": names,
        "held": sorted(
            f"{r}.{a}" for r, a in admin_grants(store_id, RBAC_RESOURCES)
        ),
        "off_by_default": sorted(f"{r}.{a}" for r, a in ADMIN_OFF_BY_DEFAULT),
        "changed": sorted(
            k for k in store_admin_boxes(store_id) if k in set(names)
        ),
    }


@router.get(
    "/stores/{store_id}/admin-role", response_model=None,
    responses={200: {"model": SuperadminStoreAdminRoleResponse}},
)
def superadmin_store_admin_role_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """The boxes the store's Admin holds, for the Admin role's grid."""
    _gate(db, claims, "sa_store_permissions", "read")
    _store_or_404(db, store_id)
    return _admin_role_answer(store_id)


@router.put(
    "/stores/{store_id}/admin-role", response_model=None,
    responses={200: {"model": SuperadminStoreAdminRoleResponse}},
)
def superadmin_store_admin_role_update_route(
    body: SuperadminStoreAdminRoleRequest,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Save the store Admin's boxes. Only what differs from every
    store's default is kept, so a later default reaches the store;
    what was saved for an area that is off now is kept for the day
    its module comes back. Audited."""
    from api.Core.Permissions import RBAC_RESOURCES
    from api.Core.Permissions.admin_modules import (
        ADMIN_OFF_BY_DEFAULT, admin_boxes_open, clean_admin_boxes,
        forget_store_modules,
    )
    sa = _gate(db, claims, "sa_store_permissions", "update")
    store = _store_or_404(db, store_id)
    open_boxes = admin_boxes_open(store_id, RBAC_RESOURCES)
    open_names = {f"{r}.{a}" for r, a in open_boxes}
    wanted = {str(g) for g in body.grants}
    unknown = sorted(wanted - open_names)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Not a box this store's modules open: {', '.join(unknown)}.",
        )
    default_off = {f"{r}.{a}" for r, a in ADMIN_OFF_BY_DEFAULT}
    saved = {
        k: v for k, v in clean_admin_boxes(store.admin_boxes).items()
        if k not in open_names
    }
    for name in sorted(open_names):
        on = name in wanted
        if on != (name not in default_off):
            saved[name] = on
    before = clean_admin_boxes(store.admin_boxes)
    store.admin_boxes = saved or None
    turned = sorted(
        f"{k} {'on' if v else 'off'}" for k, v in saved.items()
        if before.get(k) != v
    ) + sorted(
        f"{k} back to default" for k in before if k not in saved
    )
    _audit_and_commit(
        db, sa, "update_store_admin_role", target_id=str(store_id),
        details=(
            f"Admin role at store '{store.name}': "
            + (", ".join(turned) if turned else "no change")
        ),
    )
    forget_store_modules(store_id)
    return _admin_role_answer(store_id)


@router.put(
    "/stores/{store_id}/users/{user_id}/role", response_model=None,
    responses={200: {"model": SuperadminStoreRoleAssignResponse}},
)
def superadmin_assign_store_role_route(
    body: SuperadminStoreRoleRequest,
    store_id: int = Path(..., ge=1),
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """What one of the store's own logins holds there.

    * ``role: admin``: they become the store's Admin (owner,
      2026-12-09: "admin ka bhi role dikhao"); a saved role or grid
      they carried goes, the Admin follows the store's modules.
    * ``role: employee`` + ``role_id``: one of the store's saved
      roles. An Admin who gets one stops being an Admin ("kisi ko
      admin se hatana bhi ho"), but never the store's last ("ek admin
      hona zaruri ha"): that is a 409.
    * no ``role``: ``role_id`` gives an Employee a saved role,
      ``null`` takes a saved role off anyone (their access stays), so
      a role never blocks its own deletion.

    Every change ends the person's sessions and is audited."""
    sa = _gate(db, claims, "sa_store_permissions", "update")
    store = _store_or_404(db, store_id)
    from api.Modules.Tenancy.Models import User as _User
    user = db.get(_User, user_id)
    if (
        user is None or user.deleted_at is not None
        or user.store_id != store_id
    ):
        raise HTTPException(status_code=404, detail="User not found")
    if body.role == "admin":
        return _make_store_admin(db, sa, store, user)
    if body.role == "employee":
        if body.role_id is None:
            raise HTTPException(
                status_code=422,
                detail={"message": "Choose a role.",
                        "field_errors": {"role": "Choose a role."}},
            )
        if (user.role or "") == "admin":
            from api.Modules.Auth.Services.members import is_last_admin
            if is_last_admin(db, store_id, int(user.id)):
                raise HTTPException(
                    status_code=409,
                    detail="A store must keep at least one Admin. Make "
                           "someone else Admin first.",
                )
            user.role = "employee"
    elif body.role_id is not None and (user.role or "") != "employee":
        raise HTTPException(
            status_code=422, detail="Only an Employee can be given a role.",
        )
    from api.Modules.Admin.Services.roles import RoleNotFoundError, assign_role
    try:
        role = assign_role(db, store_id, user, body.role_id)
    except RoleNotFoundError:
        raise HTTPException(status_code=404, detail="Role not found")
    revoke_refresh_tokens(db, user_id=user.id)
    _audit_and_commit(
        db, sa, "assign_store_role", target_id=str(store_id),
        details=(
            f"gave {user.username!r} the role {role.name!r} at store '{store.name}'"
            if role is not None else
            f"took the role from {user.username!r} at store '{store.name}' (access unchanged)"
        ),
    )
    return {
        "user_id": int(user.id),
        "store_role_id": user.store_role_id,
        "store_role_name": role.name if role is not None else None,
    }


def _make_store_admin(db: Session, sa: Any, store: Any, user: Any) -> dict[str, Any]:
    """The store's own login becomes its Admin: the Admin holds every
    box of the store's modules, so a saved role or grid they carried
    goes (a later move back starts from the role given then)."""
    from api.Core.Permissions import clear_user_permissions
    from api.Modules.Admin.Services.roles import detach_member
    was = str(user.role or "")
    if was != "admin":
        user.role = "admin"
        clear_user_permissions(int(store.id), int(user.id), session=db)
        detach_member(db, user)
        revoke_refresh_tokens(db, user_id=user.id)
        _audit_and_commit(
            db, sa, "assign_store_role", target_id=str(store.id),
            details=f"made {user.username!r} an Admin at store '{store.name}' (was {was})",
        )
    return {
        "user_id": int(user.id),
        "store_role_id": user.store_role_id,
        "store_role_name": None,
    }


@router.post(
    "/stores/{store_id}/roles/{role_id}/unassign", response_model=None,
    responses={200: {"model": AccessRoleUpdateResponse}},
)
def superadmin_unassign_store_role_route(
    store_id: int = Path(..., ge=1),
    role_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Take a role off everyone who has it (owner, 2026-12-08: "role
    delete karne se phele unassign karna phare aur role per unassign
    ka bhi ho"). Their access stays as it was; a role nobody has can
    then be deleted."""
    sa = _gate(db, claims, "sa_store_permissions", "update")
    store = _store_or_404(db, store_id)
    from api.Modules.Admin.Services.roles import (
        RoleNotFoundError, assign_role, detach_member_holders, get_role,
        members,
    )
    try:
        role = get_role(db, store_id, role_id)
    except RoleNotFoundError:
        raise HTTPException(status_code=404, detail="Role not found")
    holders = list(members(db, store_id, int(role.id)))
    for user in holders:
        assign_role(db, store_id, user, None)
    # People from other stores who hold it here (an accepted invite).
    holders += detach_member_holders(db, store_id, int(role.id))
    for user in holders:
        revoke_refresh_tokens(db, user_id=user.id)
    names = ", ".join(_member_name(u) for u in holders)
    _audit_and_commit(
        db, sa, "unassign_store_role", target_id=str(store_id),
        details=(
            f"took the role {role.name!r} off {names} at store '{store.name}'"
            if holders else
            f"role {role.name!r} at store '{store.name}' had nobody"
        ),
    )
    out = _store_role_row(role, 0)
    out["affected_members"] = [
        {"id": u.id, "name": _member_name(u)} for u in holders
    ]
    return out


@router.delete(
    "/stores/{store_id}/users/{user_id}", response_model=None,
    responses={200: {"model": SuperadminStoreUserDeleteResponse}},
)
def superadmin_delete_store_user_route(
    store_id: int = Path(..., ge=1),
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Delete one of the store's own logins from its page (owner,
    2026-12-08). Its role is taken off first, then it is deleted
    (``delete_store_login``). Never the store's last Admin (409)."""
    sa = _gate(db, claims, "sa_users", "update")
    store = _store_or_404(db, store_id)
    from api.Modules.Tenancy.Models import User as _User
    user = db.get(_User, user_id)
    if (
        user is None or user.deleted_at is not None
        or user.store_id != store_id
        or (user.role or "") not in _STORE_ROLES
    ):
        raise HTTPException(status_code=404, detail="User not found")
    from api.Modules.Admin.Services.users import (
        LastAdminError, delete_store_login,
    )
    had_role = user.store_role_id is not None
    try:
        old = delete_store_login(db, store_id, user)
    except LastAdminError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    _audit_and_commit(
        db, sa, "delete_store_user", target_id=str(store_id),
        details=(
            f"deleted {old!r} at store '{store.name}'"
            + (" (its role was taken off first)" if had_role else "")
        ),
    )
    return {"deleted": old}

