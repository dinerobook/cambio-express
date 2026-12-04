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
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Core.Database import get_db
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
from api.Modules.Staff.Services import (
    limit_store_permissions, platform_user, require_may_delete,
    require_platform,
)
from api.Core.Permissions.matrix_update import (
    GlobalPermissionMatrix, NamedStorePermissionMatrix,
    PermissionMatrixBody, ResetRoleBody, apply_matrix_reset,
    apply_matrix_update,
)
from api.Modules.Superadmin.Requests.responses import (
    SuperadminBillingOverviewResponse,
    SuperadminBulkActionResponse,
    SuperadminChangeRoleResponse,
    SuperadminClearRetentionResponse,
    SuperadminDashboardResponse,
    SuperadminEmailLogResponse,
    SuperadminImpersonateResponse,
    SuperadminPlatformUserResponse,
    SuperadminReportDrilldownResponse,
    SuperadminRetentionDryRunResponse,
    SuperadminRevokeSessionsResponse,
    SuperadminSetupProgressResponse,
    SuperadminStoreDrillResponse,
    SuperadminStoreEmailResponse,
    SuperadminSystemHealthResponse,
    SuperadminTempPasswordResponse,
    SuperadminToggleActiveResponse,
    SuperadminUserListResponse,
)
from api.Modules.Superadmin.Requests import (
    DiscountCodeListResponse,
    PlatformUserCreateRequest,
    SuperadminBulkActionRequest,
    SuperadminChangeRoleRequest,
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
    SuperadminReportCategory,
    SuperadminReportListResponse,
    SuperadminReportRow,
    SuperadminOwnerLinkCreateRequest,
    SuperadminOwnerLinkListResponse,
    SuperadminOwnerLinkRow,
    SuperadminStoreMemberCreateRequest,
    SuperadminStoreMemberListResponse,
    SuperadminStoreMemberRow,
    SuperadminStoreMemberUpdateRequest,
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
from api.Modules.Superadmin.Services.trials import (
    TrialWindowError, apply_plan_change, extend_store_trial,
)
from api.Modules.Superadmin.Services.comp import (
    NotCompedError, comp_store, end_comp, is_comped,
)


router = APIRouter()


# CSV exports register first so `/reports/{slug}.csv` matches before
# the JSON drilldown's open-ended `/reports/{slug}` catch-all
# (Starlette picks the first declared route that matches).
from api.Modules.Reports.Controllers.csv_export import (  # noqa: E402
    register_superadmin as _register_superadmin_csv,
)

_register_superadmin_csv(router)


def _gate(db: Session, claims: dict[str, Any], area: str, action: str) -> User:
    """The superadmin, or a staff login whose role allows
    ``area.action`` (api/Modules/Staff). Returns the caller's row."""
    return require_platform(db, claims, area, action)


_STORE_ROLES = ("admin", "employee", "owner", "accountant")


def _require_store_login_for_staff(actor: User, target: User) -> None:
    """A staff user acts on store logins only: never the superadmin,
    a support login or another staff login (those are managed on the
    Staff page, downward only). Shown as not found, the way a login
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
    """Record a superadmin action with target_type='store'.
    Delegates to ``api.Core.Audit.audit_superadmin``. Per CLAUDE.md
    invariant #7: every superadmin mutation MUST call record_audit."""
    from api.Core.Audit import audit_superadmin
    audit_superadmin(
        db, user,
        action=action,
        target_type="store",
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


def _adapt_detail(s) -> SuperadminStoreDetailRow:
    return SuperadminStoreDetailRow(
        store_id=s.id,
        name=s.name or "",
        slug=s.slug or "",
        email=s.email or "",
        phone=s.phone or "",
        address=s.address or "",
        plan=s.plan or "trial",
        business_type=s.business_type or "msb_hybrid",
        billing_cycle=s.billing_cycle or "",
        is_active=bool(s.is_active),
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
    set_setting(db, "maintenance_mode", "true" if enabled else "false")
    set_setting(db, "maintenance_message", str(message)[:500])
    # `set_setting` already committed the settings; the audit row is
    # added afterward so it needs its own commit or `db.close()`
    # rolls it back (invariant #7).
    _audit_and_commit(
        db, sa,
        "maintenance_mode_toggle",
        target_id="platform",
        details=f"{'Enabled' if enabled else 'Disabled'}: {message[:100]}",
    )
    return {"enabled": enabled, "message": message}


# ── Permissions matrix ─────────────────────────────────────


@router.get(
    "/permissions", response_model=None,
    responses={200: {"model": GlobalPermissionMatrix}},
)
def get_permissions_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Return the full RBAC matrix for the editor."""
    _gate(db, claims, "sa_permissions", "read")
    from api.Core.Permissions import get_global_matrix
    return get_global_matrix()


@router.put(
    "/permissions", response_model=None,
    responses={200: {"model": GlobalPermissionMatrix}},
)
def update_permissions_route(
    body: PermissionMatrixBody,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Replace the GLOBAL matrix of one or more roles — the layer
    every store inherits unless it has its own row for the role.
    Every active login of an affected role, at every store, is
    signed out."""
    _gate(db, claims, "sa_permissions", "update")
    sa = platform_user(db, claims)
    affected = apply_matrix_update(
        db, store_id=None, matrix=body.matrix,
        editable_roles=("admin", "employee", "owner"),
    )
    _audit_and_commit(
        db, sa,
        "update_permissions",
        target_id="role_permission",
        details=f"Updated global permissions for roles: {', '.join(affected)}",
    )
    return get_permissions_route(db=db, claims=claims)


# ── Global user management ─────────────────────────────────


@router.get(
    "/users", response_model=None,
    responses={200: {"model": SuperadminUserListResponse}},
)
def list_users_route(
    q: str | None = Query(None),
    role: str | None = Query(None),
    store_id: int | None = Query(None),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """List all users across all stores with search + filters.

    A deleted staff login never shows. A staff caller sees store
    logins only: the superadmin, support and staff logins are not
    theirs to touch (staff below them are on the Staff page)."""
    actor = _gate(db, claims, "sa_users", "read")
    from api.Modules.Superadmin.Repositories import list_users_with_store_query
    from api.Modules.Tenancy.Models import User
    query = list_users_with_store_query(db).filter(User.deleted_at.is_(None))
    if actor.role != "superadmin":
        query = query.filter(User.role.in_(_STORE_ROLES))
    if q:
        needle = f"%{q}%"
        query = query.filter(
            User.username.ilike(needle)
            | User.full_name.ilike(needle)
            | User.email.ilike(needle)
        )
    if role:
        query = query.filter(User.role == role)
    if store_id:
        query = query.filter(User.store_id == store_id)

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
            "is_active": bool(u.is_active),
            "has_2fa": bool(u.totp_enrolled_at),
            "last_login_at": _iso(u.last_login_at),
            "created_at": _iso(u.created_at),
        }

    return paginate(query, pagination, adapter=_row)


@router.post(
    "/users/{user_id}/change-role", response_model=None,
    responses={200: {"model": SuperadminChangeRoleResponse}},
)
def change_user_role_route(
    body: SuperadminChangeRoleRequest,
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Change a user's role. Valid roles: admin, employee, owner.

    Ends the person's sessions (their next call signs them out and
    the new role applies at the next login, the same as the store-
    admin path). Promoting to ``owner`` also links their home store
    into the owner umbrella, the shape self-service signup and the
    store-create route produce, so the store switcher works at
    once."""
    actor = _gate(db, claims, "sa_users", "update")
    from api.Modules.Tenancy.Models import StoreOwnerLink, User
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role == "superadmin":
        raise HTTPException(status_code=403, detail="Cannot change superadmin role")
    _require_store_login_for_staff(actor, user)
    if user.role == "support":
        # Store-less platform login — converting it to a store role
        # would leave store_id=NULL on a role that requires one.
        # Deactivate + recreate instead.
        raise HTTPException(status_code=403, detail="Cannot change support role")
    if user.role == "staff":
        # A staff login's role is a staff role, set on the Staff page.
        raise HTTPException(status_code=403, detail="Cannot change staff role")
    new_role = body.role
    sa = platform_user(db, claims)
    old_role = user.role
    user.role = new_role
    linked = False
    if new_role == "owner" and user.store_id is not None:
        exists = (
            db.query(StoreOwnerLink)
              .filter_by(owner_id=user.id, store_id=user.store_id)
              .first()
        )
        if exists is None:
            db.add(StoreOwnerLink(owner_id=user.id, store_id=user.store_id))
            linked = True
    revoked = revoke_refresh_tokens(db, user_id=user.id)
    _audit_and_commit(
        db, sa,
        "change_user_role",
        target_id=str(user.id),
        details=(
            f"User {user.username}: {old_role} → {new_role}"
            + (" (home store linked to the owner umbrella)" if linked else "")
            + f"; {revoked} sessions ended"
        ),
    )
    return {"ok": True, "role": new_role}


@router.post(
    "/platform-users", status_code=201, response_model=None,
    responses={201: {"model": SuperadminPlatformUserResponse}},
)
def create_platform_user_route(
    body: PlatformUserCreateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Create a store-less platform login with the tickets-only
    ``support`` role. Superadmin only; the role is fixed server-
    side. Support signs in with password only (no TOTP) but its
    refresh chain hard-expires 7 days after login — see
    ``refresh_ttl_for_role``.

    Username must be unique across the WHOLE platform (not just
    among platform users): the cross-store login lookup is
    first-match-by-username, so a collision with any store user
    would shadow one of the two accounts."""
    _require_superadmin(claims)
    sa = resolve_superadmin_user(db, claims)
    from api.Modules.Tenancy.Models import User
    username = body.username.strip()
    if db.query(User).filter(User.username == username).first() is not None:
        raise HTTPException(
            status_code=409, detail="Username is already taken.",
        )
    user = User(
        username=username,
        full_name=body.full_name.strip(),
        email=body.email.strip(),
        role="support",
        store_id=None,
        is_active=True,
    )
    user.set_password(body.password)
    db.add(user)
    db.flush()
    _audit_and_commit(
        db, sa,
        "create_platform_user",
        target_id=str(user.id),
        details=f"Support login {user.username!r} created",
    )
    return {
        "ok": True,
        "user": {
            "id": user.id,
            "username": user.username,
            "full_name": user.full_name or "",
            "email": user.email or "",
            "role": user.role,
        },
    }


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
    if user is None:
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
    if user is None:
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
    if user is None:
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
    if user is None:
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
    if sa is None or sa.role != "superadmin":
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
    if user is None:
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
    # A staff user gets only what the login may do AND their role's
    # Store tab allows; the server enforces it on every call
    # (``has_permission``), this keeps the token's list the same.
    issuer = JWTIssuer(
        sub=user.id,
        role=user.role or "employee",
        store_id=user.store_id,
        permissions=limit_store_permissions(
            {"impersonator_role": sa.role or "", "impersonated_by": sa.id},
            permissions_for(
                user.role or "employee", db,
                store_id=user.store_id, user_id=user.id,
            ),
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
    """Billing health: trials expiring, grace, retention queue,
    recent cancellations, webhook events."""
    _gate(db, claims, "sa_billing", "read")
    from datetime import timedelta
    from api.Modules.Billing.Services.trial import get_trial_status
    from api.Modules.Superadmin.Repositories import list_all_stores
    from api.Modules.Webhooks.Models import WebhookEvent

    now = utc_now()
    stores = list_all_stores(db)

    expiring_soon: list[dict[str, Any]] = []
    in_grace: list[dict[str, Any]] = []
    retention_queue: list[dict[str, Any]] = []
    recent_cancels: list[dict[str, Any]] = []

    for s in stores:
        status = get_trial_status(s)
        row = {
            "store_id": s.id, "name": s.name or "", "slug": s.slug or "",
            "plan": s.plan or "", "email": s.email or "",
        }
        if status == "expiring_soon":
            row["trial_ends_at"] = _iso(s.trial_ends_at)
            expiring_soon.append(row)
        elif status == "grace":
            row["grace_ends_at"] = _iso(s.grace_ends_at)
            in_grace.append(row)
        if (s.plan == "inactive" and s.data_retention_until
                and s.data_retention_until > now):
            days_left = (s.data_retention_until - now).days
            row2 = {**row, "data_retention_until": _iso(s.data_retention_until),
                    "days_left": days_left}
            retention_queue.append(row2)
        if s.canceled_at and s.canceled_at >= now - timedelta(days=30):
            row3 = {**row, "canceled_at": _iso(s.canceled_at)}
            recent_cancels.append(row3)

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
        pass

    return {
        "expiring_soon": expiring_soon,
        "in_grace": in_grace,
        "retention_queue": retention_queue,
        "recent_cancels": recent_cancels,
        "webhook_stats": webhook_stats,
    }


# ── Email log ──────────────────────────────────────────────


@router.get(
    "/email-log", response_model=None,
    responses={200: {"model": SuperadminEmailLogResponse}},
)
def email_log_route(
    q: str | None = Query(None),
    event_type: str | None = Query(None),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Paginated email event log with search + type filter."""
    _gate(db, claims, "sa_email_log", "read")
    from api.Modules.Tenancy.Models import User
    from api.Modules.Superadmin.Repositories import email_events_query

    query = email_events_query(db, search=q, event_type=event_type)

    # Suppressed addresses
    suppressed = (
        db.query(User.id, User.username, User.email, User.email_bounced_at)
        .filter(User.email_bounced_at.isnot(None))
        .all()
    )
    suppressed_rows = [
        {"user_id": u.id, "username": u.username, "email": u.email,
         "bounced_at": _iso(u.email_bounced_at)}
        for u in suppressed
    ]

    def _row(e: Any) -> dict[str, Any]:
        return {
            "id": e.id,
            "to_addr": e.to_addr or "",
            "event_type": e.event_type or "",
            "bounce_type": e.bounce_type or "",
            "message_id": e.message_id or "",
            "created_at": _iso(e.created_at),
        }

    return paginate(
        query, pagination, adapter=_row,
        extras={"suppressed": suppressed_rows},
    )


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
    freeze, comp), its logins and its last 30 days in numbers. The
    store's own records (transfers, employees, activity) are read by
    signing in as the store, not from here."""
    _gate(db, claims, "sa_stores", "read")
    from datetime import timedelta
    from api.Modules.Billing.Services.trial import get_trial_status
    from api.Modules.Tenancy.Models import Store
    from api.Modules.Owners.Services import OWNER_TRANSFER_EXCLUDED
    from api.Modules.Transfers.Models import Transfer

    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")

    # Team
    from api.Modules.Superadmin.Repositories import list_users_in_store
    users = list_users_in_store(db, store_id)
    team = [
        {"id": u.id, "username": u.username, "full_name": u.full_name or "",
         "role": u.role or "", "email": u.email or "",
         "is_active": bool(u.is_active), "has_2fa": bool(u.totp_enrolled_at),
         "last_login_at": _iso(u.last_login_at)}
        for u in users
    ]

    # Transfer stats
    now = utc_now()
    stats_30d = (
        db.query(
            func.count(Transfer.id),
            func.coalesce(func.sum(Transfer.send_amount_cents), 0) / 100.0,
            func.coalesce(func.sum(Transfer.fee_cents), 0) / 100.0,
        )
        .filter(
            Transfer.store_id == store_id,
            Transfer.created_at >= now - timedelta(days=30),
            Transfer.status.notin_(OWNER_TRANSFER_EXCLUDED),
            Transfer.is_send,  # a payout is cash out, not volume
        )
        .first()
    )
    transfer_count_30d = stats_30d[0] if stats_30d else 0
    volume_30d = float(stats_30d[1]) if stats_30d else 0.0
    fees_30d = float(stats_30d[2]) if stats_30d else 0.0

    return {
        "store": {
            "id": store.id, "name": store.name or "", "slug": store.slug or "",
            "email": store.email or "", "phone": store.phone or "",
            "address": store.address or "",
            "plan": store.plan or "", "billing_cycle": store.billing_cycle or "",
            "is_active": store.is_active is not False,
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
        "stats_30d": {
            "transfer_count": transfer_count_30d,
            "volume": volume_30d,
            "fees": fees_30d,
        },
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

    Read-only. Changes go through the existing
    ``PUT`` / ``DELETE /feature-flags/{key}/stores/{store_id}``, so
    the store page and the Feature-flags page stay one mechanism.
    Rows come from the flag registry (``DEFAULT_FEATURE_FLAGS``)
    plus any flag a superadmin added; modules first."""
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
    keys = list(registry) + sorted(k for k in flags if k not in registry)

    def _kind(key: str) -> str:
        if key in MODULE_FLAG_KEYS:
            return "module"
        if key.startswith("addon_"):
            return "addon"
        return "flag"

    rows: list[SuperadminStoreFeatureRow] = []
    for key in keys:
        flag = flags.get(key)
        label, desc, reg_default = registry.get(key, ("", "", True))
        bundled = module_bundle_default(store.business_type, key)
        default = bundled if bundled is not None else (
            bool(flag.enabled_by_default) if flag is not None else reg_default
        )
        rows.append(SuperadminStoreFeatureRow(
            key=key,
            label=(flag.label if flag is not None and flag.label else label) or key,
            description=(
                flag.description if flag is not None and flag.description
                else desc
            ) or "",
            kind=_kind(key),  # type: ignore[arg-type]
            default=bool(default),
            override=overrides.get(key),
            effective=store_feature_enabled(db, store, key),
        ))
    order = {"module": 0, "addon": 1, "flag": 2}
    rows.sort(key=lambda r: (order[r.kind], keys.index(r.key)))
    return SuperadminStoreFeatureListResponse(
        store_id=store.id,
        business_type=store.business_type or "msb_hybrid",
        rows=rows,
    )


@router.get(
    "/system-health", response_model=None,
    responses={200: {"model": SuperadminSystemHealthResponse}},
)
def system_health_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Platform health dashboard — DB, Stripe, SMTP, queue status."""
    _gate(db, claims, "sa_health", "read")
    import os
    import platform

    from api.Modules.Transfers.Models import Transfer

    # DB stats
    from api.Modules.Superadmin.Repositories import count_all_stores, count_all_users
    total_users = count_all_users(db)
    total_stores = count_all_stores(db)
    total_transfers = db.query(Transfer).count()
    db_ok = True
    db_error = ""

    # Stripe health (wrapped — may hit the network)
    stripe_health: dict[str, Any] = {}
    try:
        from api.Modules.Billing.Services.health import check_stripe_integration
        stripe_health = check_stripe_integration()
    except Exception as e:
        stripe_health = {"ok": False, "error": str(e)[:200]}

    # SMTP / email health
    email_health: dict[str, Any] = {}
    try:
        from api.Modules.Notifications.Services.smtp import health_check
        raw = health_check(db)
        email_health = {
            "configured": raw.get("configured", False),
            "status": raw.get("status", "unknown"),
            "error": raw.get("error", ""),
            "recent_events": raw.get("recent_events", {}),
            "suppressed_count": raw.get("suppressed_count", 0),
            "last_event_at": (
                raw["last_event_at"].isoformat()
                if raw.get("last_event_at") else None
            ),
        }
    except Exception as e:
        email_health = {"configured": False, "error": str(e)[:200]}

    # Job queue
    queue_enabled = os.environ.get("JOB_QUEUE_ENABLED") == "1"
    redis_url = bool(os.environ.get("REDIS_URL"))

    # Rate limiting
    rate_limit_enabled = os.environ.get("RATELIMIT_ENABLED", "1") != "0"

    # Environment
    env_info = {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "server_time": utc_now().isoformat(),
        "database_url_set": bool(os.environ.get("DATABASE_URL")),
        "secret_key_set": bool(os.environ.get("SECRET_KEY") or os.environ.get("AUTH_JWT_SECRET")),
        "sentry_dsn_set": bool(os.environ.get("SENTRY_DSN")),
        "webauthn_rp_id": os.environ.get("WEBAUTHN_RP_ID", "(auto)"),
    }

    return {
        "db": {
            "ok": db_ok,
            "error": db_error,
            "total_users": total_users,
            "total_stores": total_stores,
            "total_transfers": total_transfers,
        },
        "stripe": stripe_health,
        "email": email_health,
        "queue": {
            "enabled": queue_enabled,
            "redis_configured": redis_url,
        },
        "rate_limiting": {
            "enabled": rate_limit_enabled,
        },
        "env": env_info,
    }


@router.get("/stores", response_model=SuperadminStoreListResponse)
def list_stores_route(
    q: str = Query("", max_length=200, description="Search name, slug or email."),
    sort: str = Query("", description="name, plan, status or created; empty = newest first."),
    dir: str = Query("desc", pattern=SORT_DIR_PATTERN),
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
    query = stores_query(db, q=q, sort=sort, direction=dir)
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
        is_active=bool(s.is_active),
        created_at=_iso(s.created_at),
        trial_ends_at=_iso(s.trial_ends_at),
        grace_ends_at=_iso(s.grace_ends_at),
        data_retention_until=_iso(s.data_retention_until),
        stripe_customer_id=s.stripe_customer_id or "",
        stripe_subscription_id=s.stripe_subscription_id or "",
    )


@router.get(
    "/setup-progress", response_model=None,
    responses={200: {"model": SuperadminSetupProgressResponse}},
)
def setup_progress_route(
    q: str = Query("", max_length=200, description="Search name, slug or email."),
    status: str = Query(
        "open", pattern="^(open|done|all)$",
        description="open = setup not finished (default), done, or all.",
    ),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Setup progress per store, newest store first: companies added,
    charge per money order set, bank connected, first day locked.
    Read-only. Its own route so the dashboard summary stays light."""
    _gate(db, claims, "sa_setup_progress", "read")
    from api.Modules.Superadmin.Repositories import stores_query
    from api.Modules.Superadmin.Services.setup_progress import (
        filter_setup_rows, setup_progress_rows,
    )
    stores = stores_query(db, q=q).all()
    rows = filter_setup_rows(setup_progress_rows(db, stores), status)
    return paginate_list(rows, pagination)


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
        address=body.address.strip(),
        plan=body.plan,
        business_type=body.business_type,
    )
    db.add(s)
    db.flush()
    a = User(
        store_id=s.id,
        username=body.admin_username.strip(),
        full_name=body.admin_name.strip(),
        role=body.initial_role,
    )
    a.set_password(body.admin_password)
    db.add(a)
    if body.initial_role == "owner":
        # Concierge onboarding (U-5b): mirror self-service signup —
        # the owner's home store also gets a StoreOwnerLink row so
        # the umbrella + sibling-store logic see it.
        from api.Modules.Tenancy.Models import StoreOwnerLink
        db.flush()
        db.add(StoreOwnerLink(owner_id=a.id, store_id=s.id))
    _audit_and_commit(
        db, user, "create_store",
        target_id=str(s.id),
        details=f"{s.slug} (initial {body.initial_role})",
    )
    return SuperadminStoreDetailResponse(store=_adapt_detail(s))


# ── Owner links (U-5b concierge onboarding) ─────────────────
#
# "We the software company create the logins and connect the
# stores to the owner login on the customer's instruction." The
# invite-code dance stays for self-service; these routes let the
# superadmin do the connection directly, audited.


@router.get(
    "/stores/{store_id}/owner-links",
    response_model=SuperadminOwnerLinkListResponse,
)
def store_owner_links_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminOwnerLinkListResponse:
    """Owners connected to this store (home-store links included)."""
    _gate(db, claims, "sa_owner_links", "read")
    from api.Modules.Tenancy.Models import Store, StoreOwnerLink
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    rows = (
        db.query(StoreOwnerLink, User)
          .join(User, User.id == StoreOwnerLink.owner_id)
          .filter(StoreOwnerLink.store_id == store_id)
          .order_by(User.username)
          .all()
    )
    return SuperadminOwnerLinkListResponse(rows=[
        SuperadminOwnerLinkRow(
            owner_id=u.id,
            username=u.username or "",
            full_name=u.full_name or "",
            is_active=bool(u.is_active),
            linked_at=link.linked_at.isoformat() if link.linked_at else "",
        )
        for link, u in rows
    ])


@router.post(
    "/stores/{store_id}/owner-links",
    response_model=SuperadminOwnerLinkListResponse, status_code=201,
)
def store_owner_link_create_route(
    store_id: int = Path(..., ge=1),
    body: SuperadminOwnerLinkCreateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminOwnerLinkListResponse:
    """Connect an existing owner login to this store. The target
    user must be role=owner and active; duplicates return 409."""
    user = _gate(db, claims, "sa_owner_links", "create")
    from api.Modules.Tenancy.Models import Store, StoreOwnerLink
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    uname = body.owner_username.strip().lower()
    owner = (
        db.query(User)
          .filter(User.username == uname, User.role == "owner")
          .first()
    )
    if owner is None or not owner.is_active:
        raise HTTPException(
            status_code=404,
            detail={
                "field": "owner_username",
                "message": "No active owner account with that username.",
            },
        )
    existing = (
        db.query(StoreOwnerLink)
          .filter_by(owner_id=owner.id, store_id=store_id)
          .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail={
                "field": "owner_username",
                "message": "That owner is already connected to this store.",
            },
        )
    db.add(StoreOwnerLink(
        owner_id=owner.id, store_id=store_id, created_by=int(user.id),
    ))
    _audit_and_commit(
        db, user, "link_owner",
        target_id=str(store_id),
        details=f"owner {owner.username} -> store {store.slug}",
    )
    return store_owner_links_route(store_id=store_id, db=db, claims=claims)


@router.delete(
    "/stores/{store_id}/owner-links/{owner_id}",
    response_model=SuperadminOwnerLinkListResponse,
)
def store_owner_link_delete_route(
    store_id: int = Path(..., ge=1),
    owner_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminOwnerLinkListResponse:
    """Disconnect an owner from a store (on customer instruction).
    Won't remove an owner's link to their HOME store — that pairing
    is the account's anchor; deactivate the owner instead."""
    user = _gate(db, claims, "sa_owner_links", "delete")
    from api.Modules.Tenancy.Models import Store, StoreOwnerLink
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    link = (
        db.query(StoreOwnerLink)
          .filter_by(owner_id=owner_id, store_id=store_id)
          .first()
    )
    if link is None:
        raise HTTPException(status_code=404, detail="Link not found")
    target = db.get(User, owner_id)
    if target is not None and target.store_id == store_id:
        raise HTTPException(
            status_code=422,
            detail="This is the owner's home store — deactivate the "
                   "owner account instead of unlinking it.",
        )
    # Delete reaches downward only (api/Modules/Staff).
    require_may_delete(db, user, link.created_by)
    db.delete(link)
    _audit_and_commit(
        db, user, "unlink_owner",
        target_id=str(store_id),
        details=(
            f"owner {(target.username if target else owner_id)} "
            f"-x- store {store.slug}"
        ),
    )
    return store_owner_links_route(store_id=store_id, db=db, claims=claims)


# ── Store members: a person from another store works here too ──
#
# One login, more than one store (owner, 2026-12-04). The person's
# own store stays theirs; these rows are the further stores, each
# with the role they have there (api/Modules/Auth/Services/members.py).
# The superadmin adds directly, no approval (the owner's call).


def _member_rows(
    db: Session, store_id: int,
) -> SuperadminStoreMemberListResponse:
    from api.Modules.Tenancy.Models import Store, StoreMember
    rows = (
        db.query(StoreMember, User)
          .join(User, User.id == StoreMember.user_id)
          .filter(StoreMember.store_id == store_id)
          .order_by(User.full_name, User.username)
          .all()
    )
    home_ids = {int(u.store_id) for _, u in rows if u.store_id is not None}
    names = {
        int(sid): str(name or "") for sid, name in
        db.query(Store.id, Store.name).filter(Store.id.in_(home_ids)).all()
    } if home_ids else {}
    return SuperadminStoreMemberListResponse(rows=[
        SuperadminStoreMemberRow(
            user_id=int(u.id),
            username=u.username or "",
            full_name=u.full_name or "",
            email=u.email or "",
            role=str(m.role or ""),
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


def _member_or_404(db: Session, store_id: int, user_id: int) -> Any:
    from api.Modules.Auth.Services.members import member_row
    row = member_row(db, user_id, store_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Member not found")
    return row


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


@router.post(
    "/stores/{store_id}/members",
    response_model=SuperadminStoreMemberListResponse, status_code=201,
)
def store_member_create_route(
    store_id: int = Path(..., ge=1),
    body: SuperadminStoreMemberCreateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreMemberListResponse:
    """An existing store login starts working at this store too.

    ``identifier`` is the person's username or email. Exactly one
    login must match: an email two logins share is a 409 that asks
    for the username instead."""
    from sqlalchemy import func as _func
    from api.Modules.Auth.Services.members import (
        MEMBER_ROLES, MemberError, add_member,
    )
    actor = _gate(db, claims, "sa_users", "update")
    store = _member_store(db, store_id)
    ident = body.identifier.strip().lower()
    matches = (
        db.query(User)
          .filter(User.deleted_at.is_(None),
                  User.store_id.isnot(None),
                  User.role.in_(MEMBER_ROLES),
                  (_func.lower(User.username) == ident)
                  | (_func.lower(User.email) == ident))
          .all()
    )
    if not matches:
        raise HTTPException(
            status_code=404,
            detail={
                "field": "identifier",
                "message": "No store admin or employee login with that "
                           "username or email.",
            },
        )
    if len(matches) > 1:
        raise HTTPException(
            status_code=409,
            detail={
                "field": "identifier",
                "message": "More than one login uses that email. Type "
                           "the username instead.",
            },
        )
    target = matches[0]
    _require_store_login_for_staff(actor, target)
    try:
        add_member(db, target, store_id, body.role, added_by=int(actor.id))
    except MemberError as e:
        raise HTTPException(
            status_code=e.status,
            detail={"field": "identifier", "message": e.message},
        )
    _audit_and_commit(
        db, actor, "add_store_member",
        target_id=str(store_id),
        details=f"user {target.username} -> store {store.slug} as {body.role}",
    )
    return _member_rows(db, store_id)


@router.patch(
    "/stores/{store_id}/members/{user_id}",
    response_model=SuperadminStoreMemberListResponse,
)
def store_member_update_route(
    store_id: int = Path(..., ge=1),
    user_id: int = Path(..., ge=1),
    body: SuperadminStoreMemberUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreMemberListResponse:
    """Change the person's role at this store. Their session here
    ends on its next call (the live principal re-checks the role)."""
    from api.Modules.Auth.Services.members import set_member_role
    actor = _gate(db, claims, "sa_users", "update")
    store = _member_store(db, store_id)
    row = _member_or_404(db, store_id, user_id)
    target = db.get(User, user_id)
    if target is not None:
        _require_store_login_for_staff(actor, target)
    old = str(row.role or "")
    set_member_role(db, row, body.role)
    _audit_and_commit(
        db, actor, "change_store_member_role",
        target_id=str(store_id),
        details=(
            f"user {target.username if target else user_id} at store "
            f"{store.slug}: {old} -> {body.role}"
        ),
    )
    return _member_rows(db, store_id)


@router.delete(
    "/stores/{store_id}/members/{user_id}",
    response_model=SuperadminStoreMemberListResponse,
)
def store_member_delete_route(
    store_id: int = Path(..., ge=1),
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminStoreMemberListResponse:
    """The person stops working at this store. Their own store and
    login are untouched; a session here ends on its next call."""
    from api.Modules.Auth.Services.members import remove_member
    actor = _gate(db, claims, "sa_users", "update")
    store = _member_store(db, store_id)
    row = _member_or_404(db, store_id, user_id)
    target = db.get(User, user_id)
    if target is not None:
        _require_store_login_for_staff(actor, target)
    remove_member(db, row)
    _audit_and_commit(
        db, actor, "remove_store_member",
        target_id=str(store_id),
        details=(
            f"user {target.username if target else user_id} -x- store "
            f"{store.slug}"
        ),
    )
    return _member_rows(db, store_id)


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
    if body.address is not None and body.address.strip() != (s.address or ""):
        s.address = body.address.strip()
        changed.append("address")
    if body.plan is not None:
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
        _audit_store(
            db, user, "update_store",
            target_id=str(s.id),
            details=",".join(changed),
        )
    db.commit()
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
    # active, so the first toggle of a NULL row disables it.
    from api.Modules.Auth.Services.store_access import store_is_active
    s.is_active = not store_is_active(s)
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
    """Cancel a store's retention timer so the purge cron will
    leave it alone — does NOT reactivate the Stripe subscription
    (that goes through Checkout). Use when:
      * a stuck `customer.subscription.deleted` retry stamped a
        fresh window on a near-expired store
      * the operator asks for an extension while they decide
        whether to reactivate
      * forensic / support-investigation hold
    """
    _gate(db, claims, "sa_store_retention", "update")
    from api.Modules.Billing.Services import clear_cancellation_state
    from api.Modules.Tenancy.Models import Store
    s = db.get(Store, store_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Store not found")
    if s.data_retention_until is None and s.canceled_at is None:
        return {"ok": True, "already_clear": True}
    sa = platform_user(db, claims)
    prior = (
        s.data_retention_until.isoformat()
        if s.data_retention_until else "(none)"
    )
    clear_cancellation_state(s)
    _audit_and_commit(
        db, sa, "clear_retention",
        target_id=str(s.id),
        details=f"prior retention_until={prior}",
    )
    return {"ok": True}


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
    enable, disable. ``extend_trial`` uses the same arithmetic as
    the single-store route; a paid store in the list is skipped
    and reported rather than failing the batch."""
    _gate(db, claims, "sa_store_bulk", "update")
    sa = platform_user(db, claims)
    store_ids = body.store_ids
    action = body.action

    from api.Modules.Superadmin.Repositories import list_stores_by_ids
    stores = list_stores_by_ids(db, store_ids)
    if not stores:
        raise HTTPException(status_code=404, detail="No stores found")

    results = []
    for s in stores:
        if action == "extend_trial":
            try:
                extend_store_trial(s, days=body.days)
            except TrialWindowError as exc:
                results.append({"store_id": s.id, "name": s.name,
                                "skipped": str(exc)})
                continue
            results.append({"store_id": s.id, "name": s.name,
                           "trial_ends_at": s.trial_ends_at.isoformat()})
        elif action == "enable":
            s.is_active = True
            results.append({"store_id": s.id, "name": s.name, "is_active": True})
        elif action == "disable":
            s.is_active = False
            results.append({"store_id": s.id, "name": s.name, "is_active": False})

    _audit_and_commit(db, sa, f"bulk_{action}",
                      target_id=",".join(str(s.id) for s in stores),
                      details=f"{len(stores)} stores")
    return {"ok": True, "count": len(stores), "results": results}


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
    """Send an email to a store's admin(s)."""
    _gate(db, claims, "sa_store_email", "update")
    from api.Modules.Notifications.Services.smtp import send_email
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
    sent_to = []
    for u in recipients:
        ok = send_email(db, u.email, subject, message)
        if ok:
            sent_to.append(u.email)
    _audit_and_commit(db, sa, "email_store", target_id=str(store_id),
                      details=f"Subject: {subject[:60]} → {len(sent_to)} recipient(s)")
    return {"ok": True, "sent_to": sent_to, "total": len(sent_to)}


@router.get("/audit-log", response_model=SuperadminAuditListResponse)
def list_audit_route(
    pagination: PaginationParams = Depends(pagination_dep),
    action: str = Query("", description="Optional substring filter on action"),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminAuditListResponse:
    """Paginated platform-wide audit log. Newest entries first.
    `action` is a case-insensitive substring filter so the
    superadmin can drill into a specific event type (e.g. "trial",
    "comp_plan", "feature_toggle"). The legacy report at
    `/superadmin/reports/audit-log` covers the same data; this
    endpoint feeds the SPA equivalent."""
    _gate(db, claims, "sa_audit_log", "read")
    from api.Modules.Superadmin.Repositories import superadmin_audit_query
    q = superadmin_audit_query(db, action=action)

    def _row(r: Any) -> SuperadminAuditRow:
        return SuperadminAuditRow(
            id=r.id,
            admin_id=r.admin_id,
            admin_name=r.admin_name or "",
            action=r.action or "",
            target_type=r.target_type or "",
            target_id=r.target_id or "",
            details=r.details or "",
            created_at=_iso(r.created_at),
        )

    payload = paginate(q, pagination, adapter=_row)
    return SuperadminAuditListResponse(
        rows=payload["rows"],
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
    big over/short variances) computed against today's date.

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
            store_id=a["store"].id,
            store_name=a["store"].name or "",
            store_slug=a["store"].slug or "",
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
    """List every minted promo code (newest first). Read-only by
    design — Stripe coupon mint + new-code generation stays on the
    legacy site for now (those need careful Stripe error handling).
    This endpoint only renders + toggles; it never makes Stripe
    API calls."""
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
    """Flip a discount's `is_active` flag without touching Stripe.
    Inactive codes still exist in the DB + Stripe (so historical
    invoices keep their references) but new Checkout sessions
    that try to apply them are rejected by `is_redeemable`."""
    user = _gate(db, claims, "sa_discounts", "update")
    from api.Modules.Superadmin.Repositories import get_discount_code
    d = get_discount_code(db, discount_id)
    if d is None:
        raise HTTPException(status_code=404, detail="Discount code not found")
    d.is_active = body.is_active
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
        details=f"code={d.code or ''}, is_active={body.is_active}",
    )
    db.commit()
    return DiscountCodeResponse(discount=_adapt_discount(d))


# ── Report center index ─────────────────────────────────────


@router.get("/reports", response_model=SuperadminReportListResponse)
def list_reports_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SuperadminReportListResponse:
    """Platform-wide report-center categories (Platform Health,
    Revenue, Stripe, Trial Funnel, Feature Adoption, Support / Audit).
    Each report carries a Flask drilldown URL — the individual
    report templates haven't migrated yet, so the SPA links straight
    back into the legacy render path on click. As each report
    migrates, its URL will start pointing at /app/superadmin/reports/<slug>.

    The same registry that backs the legacy Jinja page is reused
    here (canonical home: ``api.Modules.Reports.Services.categories``)
    so categories never drift between the two surfaces."""
    _gate(db, claims, "sa_reports", "read")
    from api.Modules.Reports.Services.categories import (
        SUPERADMIN_REPORT_CATEGORIES, resolved_categories,
    )
    # Pure resolver — no Flask request context needed (every
    # superadmin drilldown is SPA-served, so the legacy ``url_for``
    # path always raised + fell through to the convention helper).
    resolved = resolved_categories(SUPERADMIN_REPORT_CATEGORIES)
    out: list[SuperadminReportCategory] = []
    for cat in resolved:
        out.append(SuperadminReportCategory(
            key=cat["key"],
            label=cat["label"],
            icon=cat["icon"],
            reports=[
                SuperadminReportRow(
                    key=r["key"],
                    label=r["label"],
                    description=r["description"],
                    url=r.get("url"),
                    status=r["status"],
                )
                for r in cat["reports"]
            ],
        ))
    return SuperadminReportListResponse(categories=out)


# ── Generic BI-drilldown endpoint ───────────────────────────
#
# The legacy Jinja superadmin drilldowns each had their own
# _make_superadmin_report_routes(...) registration with custom
# KPI lambdas + per-template renderers. To migrate the SPA in
# one shot, this single endpoint dispatches by slug into the
# matching Service function. The SPA's <SuperadminBIDrilldown>
# renders the result generically — KPIs are derived from the
# `totals` dict keys; columns from the first row's keys.

_SA_SERVICE_DISPATCH = {
    "active-stores-by-plan":    "active_stores_by_plan",
    "login-activity":           "login_activity",
    "conversion-rate":          "conversion_rate",
    "time-to-convert":          "time_to_convert",
    "trial-expiry-timing":      "trial_expiry_timing",
    "bank-sync-adoption":       "bank_sync_adoption",
    "tv-display-adoption":      "tv_display_adoption",
    "owner-adoption":           "owner_adoption",
    "passkey-adoption":         "passkey_adoption",
    "password-resets":          "password_resets",
    "suspended-stores":         "suspended_stores",
    "retention-queue":          "retention_queue",
    "refunds":                  "refunds",
    "failed-payments":          "failed_payments",
    "payouts":                  "payouts",
    "dau-mau":                  "dau_mau",
    "webhook-health":           "webhook_health",
}


@router.get(
    "/reports/{slug}", response_model=None,
    responses={200: {"model": SuperadminReportDrilldownResponse}},
)
def superadmin_report_drilldown_route(
    slug: str,
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
):
    """Generic drilldown for all superadmin BI reports. Dispatches by
    slug into the matching Service function in
    api.Modules.Superadmin.Services.

    Returns `{rows, totals}` (or `{rows, totals, ...extras}` when the
    service includes extras). The SPA renders KPIs from the totals
    keys and columns from the first row's keys — no per-slug config
    duplication.

    Unknown slugs return 404 so a typo doesn't fall back to a
    silently-empty page."""
    _gate(db, claims, "sa_reports", "read")
    fn_name = _SA_SERVICE_DISPATCH.get(slug)
    if fn_name is None:
        raise HTTPException(status_code=404, detail=f"Unknown report '{slug}'.")
    from datetime import date as _date
    from api.Core.Clock import resolve_period
    d_from, d_to = resolve_period(from_, to, today=_date.today())

    import api.Modules.Superadmin.Services as svc
    service = getattr(svc, fn_name, None)
    if service is None:
        raise HTTPException(
            status_code=500,
            detail=f"Service '{fn_name}' is registered but not exported.",
        )
    result = service(db, d_from, d_to)
    # Most services return `(rows, totals)`; a few return three-tuples
    # for extras (e.g. dau-mau ships a series alongside totals).
    if isinstance(result, tuple):
        rows = result[0]
        totals = result[1] if len(result) > 1 else {}
        extras = result[2] if len(result) > 2 else {}
    else:
        # Defensive — if a future service returns a dict envelope,
        # forward it verbatim.
        return result
    payload = {"rows": rows, "totals": totals}
    if isinstance(extras, dict):
        payload.update(extras)
    return payload


# ── Per-store permission overrides (from store drill) ──────


@router.get(
    "/stores/{store_id}/permissions", response_model=None,
    responses={200: {"model": NamedStorePermissionMatrix}},
)
def superadmin_store_permissions_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """Permission matrix for a specific store. Superadmin can see
    and edit admin + employee roles."""
    _gate(db, claims, "sa_store_permissions", "read")
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")

    from api.Core.Permissions import get_permission_matrix
    visible_roles = ["admin", "employee"]
    editable_roles = ["admin", "employee"]
    result = get_permission_matrix(store_id, visible_roles, editable_roles)
    result["store_name"] = store.name or ""
    return result


@router.put(
    "/stores/{store_id}/permissions", response_model=None,
    responses={200: {"model": NamedStorePermissionMatrix}},
)
def superadmin_update_store_permissions_route(
    body: PermissionMatrixBody,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """Replace a store's matrix for the admin and/or employee role."""
    _gate(db, claims, "sa_store_permissions", "update")
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")
    affected = apply_matrix_update(
        db, store_id=store_id, matrix=body.matrix,
        editable_roles=("admin", "employee"),
    )
    sa = platform_user(db, claims)
    _audit_and_commit(
        db, sa,
        "update_store_permissions",
        target_id=str(store_id),
        details=(
            f"superadmin updated {', '.join(affected)} permissions "
            f"for store '{store.name}'"
        ),
    )
    return superadmin_store_permissions_route(
        store_id=store_id, db=db, claims=claims,
    )


@router.post(
    "/stores/{store_id}/permissions/reset", response_model=None,
    responses={200: {"model": NamedStorePermissionMatrix}},
)
def superadmin_reset_store_permissions_route(
    body: ResetRoleBody,
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """Reset a role's per-store overrides to global defaults."""
    _gate(db, claims, "sa_store_permissions", "update")
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")
    apply_matrix_reset(
        db, store_id=store_id, role=body.role,
        editable_roles=("admin", "employee"),
    )
    sa = platform_user(db, claims)
    _audit_and_commit(
        db, sa,
        "reset_store_permissions",
        target_id=str(store_id),
        details=f"superadmin reset {body.role} permissions to global defaults for store '{store.name}'",
    )
    return superadmin_store_permissions_route(
        store_id=store_id, db=db, claims=claims,
    )

