"""Admin module — Controllers (FastAPI router).

Mounts at `/api/v2/admin/*`. Endpoints:

  GET /admin/store-info → the JWT principal's store row
  PUT /admin/store-info → update editable fields

JWT-required, scoped to the principal's store. Superadmin (no
store scope) → 403.
"""
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from sqlalchemy.orm import Session

from api.Core.Address import address_row
from api.Core.Database import get_db
from api.Modules.Auth.Services.new_login import (
    NewLoginError, field_errors as new_login_field_errors,
)
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services import resolve_store_scope
from api.Modules.Auth.Services.principal import (
    has_permission, require_permission, revoke_refresh_tokens,
)
from api.Core.Permissions.matrix_update import (
    PermissionMatrixBody, ResetRoleBody, RoleMatrixBody,
    StorePermissionMatrix, UserPermissionMatrix,
    apply_matrix_reset, apply_matrix_update, validate_role_matrix,
)
from api.Modules.Admin.Requests.responses import (
    AccessRoleDeleteResponse, AccessRoleListResponse,
    AccessRoleMembersResponse, AccessRoleRow, AccessRoleUpdateResponse,
    SubscriptionSummaryResponse,
    UserRoleAssignmentResponse,
)
from api.Modules.Admin.Requests.roles import (
    AssignRoleRequest, RoleCreateRequest, RoleUpdateRequest,
)
from api.Modules.Admin.Repositories import (
    find_store,
    find_store_user,
    find_team_member,
    list_store_users,
)

from api.Modules.Admin.Requests.employees import (
    EmployeeCreateRequest,
    EmployeeLinkRequest,
    EmployeeLoginInfo,
    EmployeeRecord,
    EmployeesListResponse,
    EmployeeUpdateRequest,
)
from api.Modules.Admin.Services.employees import (
    EmployeeLinkError,
    PersonExistsError,
    email_changes,
    ensure_record_for_login,
    line_waiting_for,
    fill_from_login,
    link_employee_user,
    list_employees,
    person_address,
    person_email,
    person_phone,
    person_with_email,
    sync_employee_from_login,
    sync_login_identity,
    sync_login_profile,
    unlink_employee_user,
    update_employee_hr,
)
from api.Modules.Tenancy.Models import User
from api.Modules.Admin.Requests import (
    AddonRow,
    AddonToggleResponse,
    AdminAuditLogResponse,
    AdminAuditRow,
    AdminAuditUserOption,
    AdminUserCreateRequest,
    AdminUserDetailResponse,
    AdminUserListResponse,
    AdminUserRow,
    AdminUserUpdateRequest,
    ReferralCodeResponse,
    ReferralRedemptionRow,
    StoreInfoResponse,
    StoreInfoRow,
    StoreInfoUpdateRequest,
    TaxExportYearsResponse,
)
from api.Modules.Admin.Services import (
    SelfDemotionError,
    TrialPlanError,
    add_team_member,
    build_tax_pack_zip,
    create_store_user,
    get_referral_payload,
    list_audit_rows,
    tax_export_default_year,
    tax_export_year_choices,
    update_store_info,
    update_store_user,
    update_team_member,
)
from typing import Any
from api.Core.Clock import store_local_today, utc_now


router = APIRouter()


def _to_row(s) -> StoreInfoRow:
    # Lazy import — keeps Admin Controllers from pulling Services
    # at module-load time.
    from api.Modules.Admin.Services.store_info import ALLOWED_TIMEZONES
    from api.Modules.Admin.Services.store_hours import parse_stored_hours
    from api.Modules.Transfers.Services import store_transfer_countries
    from api.Modules.Admin.Services.money_services import mt_company_rows
    return StoreInfoRow(
        id=s.id,
        name=s.name or "",
        slug=s.slug or "",
        email=s.email or "",
        phone=s.phone or "",
        **address_row(s),
        plan=s.plan or "trial",
        federal_tax_rate=float(s.federal_tax_rate or 0),
        sales_tax_rate=float(getattr(s, "sales_tax_rate", 0) or 0),
        is_active=bool(s.is_active),
        receipt_logo_url=s.receipt_logo_url or "",
        receipt_footer=s.receipt_footer or "",
        receipt_tax_id=s.receipt_tax_id or "",
        timezone=s.timezone or "",
        # Drop the leading "" sentinel for the SPA dropdown — the
        # UI surfaces "Use default" as its own option.
        timezone_choices=[tz for tz in ALLOWED_TIMEZONES if tz],
        # Always 7 entries — defaults fill in if the column is
        # NULL or malformed.
        store_hours=parse_stored_hours(s.store_hours),
        enforce_business_hours=bool(s.enforce_business_hours),
        timeclock_require_passkey=bool(
            getattr(s, "timeclock_require_passkey", False)
        ),
        timeclock_geofence_lat=getattr(s, "timeclock_geofence_lat", None),
        timeclock_geofence_lng=getattr(s, "timeclock_geofence_lng", None),
        timeclock_geofence_radius_m=int(
            getattr(s, "timeclock_geofence_radius_m", 100) or 100
        ),
        timeclock_require_geofence=bool(
            getattr(s, "timeclock_require_geofence", False)
        ),
        timeclock_late_minutes_threshold=int(
            getattr(s, "timeclock_late_minutes_threshold", 5) or 5
        ),
        legal_name=getattr(s, "legal_name", "") or "",
        ein=getattr(s, "ein", "") or "",
        business_address=getattr(s, "business_address", "") or "",
        mt_companies=mt_company_rows(s),
        transfer_countries=store_transfer_countries(s),
    )


def _sees_referrals(claims: dict[str, Any]) -> bool:
    """The referral code and the $100 badge go with the Billing box
    (they were the store admin's alone before it existed). Employees
    can hold ``settings.read`` for store info, which is not enough.
    Mirrors ``/settings/referrals`` in ``frontend/src/lib/access.ts``.
    A store login only (the token carries a store)."""
    return claims.get("store_id") is not None and has_permission(
        claims, "billing", "update",
    )


@router.get("/store-info", response_model=StoreInfoResponse)
def get_store_info(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreInfoResponse:
    require_permission(claims, "settings", "read")
    store_id = resolve_store_scope(claims)
    store = find_store(db, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    from api.Modules.Billing.Services import (
        ensure_referral_code, store_has_paid_plan,
    )
    ref_code: str | None = None
    if _sees_referrals(claims) and store_has_paid_plan(store):
        rc = ensure_referral_code(db, store)
        if rc:
            # ensure_referral_code only flushes; without this commit the
            # freshly minted code is rolled back and the next load shows
            # a different one.
            db.commit()
            ref_code = rc.code
    return StoreInfoResponse(store=_to_row(store), referral_code=ref_code)


@router.put("/store-info", response_model=StoreInfoResponse)
def update_store_info_route(
    body: StoreInfoUpdateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreInfoResponse:
    """Update operator-editable store fields. Only the role
    `admin` (or superadmin / owner) is allowed — the legacy
    settings page is gated by `admin_required`. Cashiers
    (role `employee`) hitting this endpoint return 403."""
    require_permission(claims, "settings", "update")
    store_id = resolve_store_scope(claims)
    store = find_store(db, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    fields = body.model_dump(exclude_unset=True)
    # The company roster, countries, federal tax rate and receipt are
    # Money services settings (Store settings -> Money services): a
    # change to any of them needs that box too. A stale General tab
    # re-sending the stored tax rate or receipt changes nothing and
    # passes.
    from api.Modules.Admin.Services.money_services import (
        changes_money_services,
    )
    if changes_money_services(store, fields):
        require_permission(claims, "money_services", "update")
    try:
        update_store_info(db, store, fields)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if fields:
        # Summary lists the field names the operator touched (not the
        # values — addresses + tax rates are sensitive).  Materially-
        # important fields like `federal_tax_rate` + `timezone` need
        # a paper trail so a "wait, why are transfers calculating
        # differently?" question has an answer.
        _audit_admin_action(
            db, claims=claims, action="update_store_info",
            target_type="store",
            target_id=str(store.id),
            target_label=(store.name or "")[:160],
            summary=f"changed: {', '.join(sorted(fields.keys()))}",
        )
    db.commit()
    return StoreInfoResponse(store=_to_row(store))


# ── Unified Employees hub (E-1) ────────────────────────────
#
# One place manages the person: StoreEmployee is the HR record;
# the optional user link attaches their login. These endpoints
# power /app/employees (the old /team roster API was its duplicate
# and is gone; transfer attribution + time clock keep using the
# same StoreEmployee ids).


# ── The rank rule (api/Core/Permissions/ranks.py) ──────────
#
# Who may change whom. Every route below that touches another
# person's role, password, active flag, custom access or saved
# role calls one of these first, so the rule lives in one place
# and a reviewer can grep for it.


def _require_can_manage(claims: dict[str, Any], user: User) -> None:
    """403 when the target outranks the actor (an employee with the
    Team permission editing an admin), or holds a box the actor does
    not (``ranks.target_beyond_reach``). Self-edits are governed by
    the self-edit guards."""
    from api.Core.Permissions.ranks import can_manage, target_beyond_reach
    sub = claims.get("sub")
    if sub is not None and int(sub) == user.id:
        return
    if not can_manage(claims, user.role):
        raise HTTPException(
            status_code=403,
            detail=(
                "You can't change this account: it has a higher "
                "account type than yours."
            ),
        )
    if user.store_id is not None and target_beyond_reach(
        claims, int(user.store_id), user,
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "You can't change this account: it has permissions "
                "you don't have."
            ),
        )


def _require_assignable_role(claims: dict[str, Any], role: str | None) -> None:
    """403 when the actor hands out a role above their own rank."""
    if role is None:
        return
    from api.Core.Permissions.ranks import ASSIGNABLE_ROLES, can_assign_role
    if (role or "").strip() not in ASSIGNABLE_ROLES:
        return  # not a role at all: the Service's 422 names it
    if not can_assign_role(claims, role):
        raise HTTPException(
            status_code=403,
            detail=(
                "You can't give someone a higher account type "
                "than your own."
            ),
        )


def _refuse_fixed_role(role: str | None) -> None:
    """422 when someone tries to give custom access or a saved role
    to a role whose access is fixed in code (the accountant). The
    resolver ignores such rows anyway; refusing keeps the screens
    from claiming access the person does not have."""
    from api.Core.Permissions import is_fixed_role
    if is_fixed_role(role):
        raise HTTPException(
            status_code=422,
            detail=(
                "An accountant's access is fixed: view only reports, "
                "the P&L, the expenses and the tax pack."
            ),
        )


def _require_within_ceiling(
    claims: dict[str, Any], store_id: int,
    *, matrix: dict | None = None,
    grants: set[tuple[str, str]] | None = None,
) -> None:
    """403 when the access being handed out exceeds what the actor
    holds. Unbounded for admin rank and above; an employee with the
    Team permission can only pass on their own access."""
    from api.Core.Permissions.ranks import (
        grants_beyond_ceiling, matrix_grants,
    )
    wanted = set(grants or set())
    if matrix is not None:
        wanted |= matrix_grants(matrix)
    beyond = grants_beyond_ceiling(claims, store_id, wanted)
    if beyond:
        raise HTTPException(
            status_code=403,
            detail=(
                "You can't grant access you don't have yourself: "
                + ", ".join(beyond)
            ),
        )


def _require_within_admin(
    store_id: int, *, matrix: dict | None = None,
    kept: set[tuple[str, str]] | None = None,
) -> None:
    """403 when a role, the Employee row or a person's own grid would
    get a box the store's Admin does not hold (owner, 2026-12-06).
    ``kept`` is what the role or person already had: that stays."""
    from api.Core.Permissions.ranks import (
        grants_beyond_admin, matrix_grants,
    )
    if matrix is None:
        return
    beyond = grants_beyond_admin(
        store_id, matrix_grants(matrix), kept=kept or set(),
    )
    if beyond:
        raise HTTPException(
            status_code=403,
            detail=(
                "Only the store Admin's permissions can be given. "
                "Not available at this store: " + ", ".join(beyond)
            ),
        )


def _require_can_manage_login(
    db: Session, claims: dict[str, Any], store_id: int, user_id: int | None,
    *, linking: bool = False,
) -> None:
    """Rank rule for the Employees page: linking, unlinking or
    re-identifying a person's login is a change to that login,
    so the actor must be allowed to manage it — the same 403 as
    ``PATCH /admin/users/{id}``. A person from another store is judged
    by what they hold here. An id that is not a login at this
    store, or (``linking``) a login that can never be linked, is
    left to the Service's 422 so those answers stay as they were."""
    if user_id is None:
        return
    target = db.get(User, int(user_id))
    if target is None:
        return
    if target.store_id != store_id:
        from api.Modules.Auth.Services.members import member_row
        here = member_row(db, int(user_id), store_id)
        if here is not None and not linking:
            _require_can_manage_member(claims, store_id, target, str(here.role))
        return
    if linking:
        from api.Modules.Admin.Services.employees import _LINKABLE_ROLES
        if (target.role or "") not in _LINKABLE_ROLES:
            return
    _require_can_manage(claims, target)


def _require_can_manage_role_members(
    db: Session, claims: dict[str, Any], store_id: int, role_id: int,
) -> None:
    """A saved role OWNS its members' access: editing it rewrites
    every member's overlay, deleting it detaches them. So the actor
    must be allowed to manage every member, or an employee with the
    Team permission could strip (or reshape) an admin's access
    through a role the admin wears. 404 for an unknown role first."""
    from api.Modules.Admin.Services.roles import (
        RoleNotFoundError, get_role, member_holders, members,
    )
    try:
        role = get_role(db, store_id, role_id)
    except RoleNotFoundError:
        raise HTTPException(status_code=404, detail="Role not found")
    for member in members(db, store_id, role.id):
        _require_can_manage(claims, member)
    for user in member_holders(db, store_id, role.id):
        _require_can_manage_member(claims, store_id, user, "employee")


def _can_manage_member(
    claims: dict[str, Any], store_id: int, user, member_role: str,
) -> bool:
    """The rank rule for someone from another store, judged by what
    they hold HERE (their member row's role and their grid in this
    store's domain), never by their own store's role."""
    from types import SimpleNamespace
    from api.Core.Permissions.ranks import can_manage, target_beyond_reach
    sub = claims.get("sub")
    if sub is not None and int(sub) == int(user.id):
        return True
    if not can_manage(claims, member_role):
        return False
    here = SimpleNamespace(id=int(user.id), role=member_role)
    return not target_beyond_reach(claims, int(store_id), here)


def _require_can_manage_member(
    claims: dict[str, Any], store_id: int, user, member_role: str,
) -> None:
    if not _can_manage_member(claims, store_id, user, member_role):
        raise HTTPException(
            status_code=403,
            detail="You can't change this person: they have permissions "
                   "you don't have.",
        )


def _can_manage(claims: dict[str, Any], u) -> bool:
    from api.Core.Permissions.ranks import can_manage, target_beyond_reach
    sub = claims.get("sub")
    if sub is not None and int(sub) == u.id:
        return True
    if not can_manage(claims, u.role):
        return False
    return u.store_id is None or not target_beyond_reach(
        claims, int(u.store_id), u,
    )


def _login_here(
    e, u, member, claims: dict[str, Any], last_admin_id: int | None,
) -> EmployeeLoginInfo:
    """The login on a person's row, with what they hold at THIS store
    (``member`` for a person whose own store is another one)."""
    from api.Core.Permissions import user_has_custom_permissions
    held = member if member is not None else u
    role_name = _role_name_for(held)
    return EmployeeLoginInfo(
        user_id=u.id,
        # Another store's sign-in name is that store's business; the
        # email is how this store knows them.
        username=(u.username if member is None else u.email) or "",
        role=held.role or "employee",
        is_active=bool(u.is_active),
        has_custom_permissions=(
            user_has_custom_permissions(u.id, e.store_id)
        ),
        store_role_id=held.store_role_id,
        store_role_name=role_name,
        from_other_store=member is not None,
        is_last_admin=last_admin_id == int(u.id),
        can_manage=(
            _can_manage(claims, u) if member is None
            else _can_manage_member(claims, e.store_id, u, str(member.role))
        ),
    )


def _employee_row(
    e, u, member, claims: dict[str, Any], last_admin_id: int | None,
) -> "EmployeeRecord":
    own = u if u is not None and u.store_id == e.store_id else None
    addr = person_address(e, own)
    return EmployeeRecord(
        id=e.id,
        name=e.name or "",
        is_active=bool(e.is_active),
        payroll_enabled=bool(e.payroll_enabled),
        hourly_rate=float(e.hourly_rate or 0.0),
        hired_on=e.hired_on.isoformat() if e.hired_on else None,
        date_of_birth=(
            e.date_of_birth.isoformat() if e.date_of_birth else None
        ),
        email=person_email(e, u),
        phone=person_phone(e, own),
        address_line1=addr.address,
        address_line2=addr.address_line2,
        city=addr.city, state=addr.state, zip_code=addr.zip_code,
        payroll_schedule=e.payroll_schedule or "",
        login=(
            _login_here(e, u, member, claims, last_admin_id)
            if u is not None else None
        ),
    )


def _one_employee(
    db: Session, e, claims: dict[str, Any],
) -> "EmployeeRecord":
    """A route's answer after it changed one person."""
    from api.Modules.Auth.Services.members import member_row
    u = db.get(User, e.user_id) if e.user_id else None
    member = (
        member_row(db, int(u.id), int(e.store_id))
        if u is not None and u.store_id != e.store_id else None
    )
    return _employee_row(
        e, u, member, claims, _last_admin_id(db, int(e.store_id)),
    )


def _person_exists(exc: PersonExistsError) -> HTTPException:
    """Refused, and who it is: the page opens that person instead."""
    return HTTPException(status_code=409, detail={
        "message": str(exc),
        "field_errors": {"email": str(exc)},
        "employee_id": int(exc.person.id),
    })


@router.get("/employees", response_model=EmployeesListResponse)
def list_employees_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> EmployeesListResponse:
    """Everybody at the store, once each: Admins, employees, people with
    no login and people from other stores who work here."""
    require_permission(claims, "users", "read")
    store_id = resolve_store_scope(claims)
    last_admin = _last_admin_id(db, store_id)
    return EmployeesListResponse(rows=[
        _employee_row(e, u, member, claims, last_admin)
        for e, u, member in list_employees(db, store_id)
    ])


@router.post(
    "/employees", response_model=EmployeeRecord, status_code=201,
)
def create_employee_route(
    body: EmployeeCreateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> EmployeeRecord:
    require_permission(claims, "users", "create")
    store_id = resolve_store_scope(claims)
    try:
        twin = person_with_email(db, store_id, body.email)
        if twin is not None:
            raise PersonExistsError(twin)
        emp = add_team_member(
            db, store_id, body.name,
            hourly_rate=body.hourly_rate or 0.0,
        )
        update_employee_hr(
            db, emp,
            hired_on=body.hired_on,
            date_of_birth=body.date_of_birth,
            email=body.email, phone=body.phone,
            address_line1=body.address_line1,
            address_line2=body.address_line2,
            city=body.city, state=body.state, zip_code=body.zip_code,
            payroll_schedule=body.payroll_schedule,
            payroll_enabled=body.payroll_enabled,
        )
    except PersonExistsError as exc:
        raise _person_exists(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_admin_action(
        db, claims=claims, action="create_employee",
        target_type="team_member",
        target_id=str(emp.id),
        target_label=(emp.name or "")[:160],
        summary="created employee record",
    )
    db.commit()
    return _one_employee(db, emp, claims)


@router.patch(
    "/employees/{employee_id}", response_model=EmployeeRecord,
)
def update_employee_route(
    employee_id: int = Path(..., ge=1),
    body: EmployeeUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> EmployeeRecord:
    require_permission(claims, "users", "update")
    store_id = resolve_store_scope(claims)
    emp = find_team_member(db, store_id, employee_id)
    if emp is None:
        raise HTTPException(status_code=404, detail="Employee not found")
    fields = body.model_dump(exclude_unset=True)
    address_keys = ("address_line1", "address_line2", "city", "state", "zip_code")
    # Every field, pay and the switches too: since every Admin has a row
    # here, a person above the caller is not theirs to change at all.
    _require_can_manage_login(db, claims, store_id, emp.user_id)
    login = db.get(User, emp.user_id) if emp.user_id else None
    if fields.get("email") is not None and not email_changes(
        emp, login, fields["email"],
    ):
        # Saved as it was: nothing to check, nothing to move.
        fields["email"] = None
    if fields.get("email") is not None:
        if login is not None and login.store_id != store_id:
            raise HTTPException(status_code=422, detail=(
                "This person signs in with this email at their own store. "
                "Only they can change it."
            ))
        twin = person_with_email(db, store_id, fields["email"], but=emp)
        if twin is not None:
            raise _person_exists(PersonExistsError(twin))
    login_moved: tuple[str, str] | None = None
    try:
        # Sync the login FIRST. Email and phone are the login
        # identifier (L-2); validating and collision-checking before
        # any HR write means a rejected edit leaves both rows
        # untouched, rather than updating the HR record and leaving
        # the person signing in with the old address.
        login_moved = sync_login_identity(
            db, emp,
            email=fields.get("email"), phone=fields.get("phone"),
        )

        update_team_member(
            db, emp,
            name=fields.get("name"),
            is_active=fields.get("is_active"),
            hourly_rate=fields.get("hourly_rate"),
        )
        update_employee_hr(
            db, emp,
            hired_on=fields.get("hired_on"),
            date_of_birth=fields.get("date_of_birth"),
            clear_hired_on=bool(body.clear_hired_on),
            clear_date_of_birth=bool(body.clear_date_of_birth),
            email=fields.get("email"),
            phone=fields.get("phone"),
            address_line1=fields.get("address_line1"),
            address_line2=fields.get("address_line2"),
            city=fields.get("city"),
            state=fields.get("state"),
            zip_code=fields.get("zip_code"),
            payroll_schedule=fields.get("payroll_schedule"),
            payroll_enabled=fields.get("payroll_enabled"),
        )
        # The record's name and (checked) address are the login's too.
        sync_login_profile(
            db, emp,
            name=fields.get("name"),
            address=any(fields.get(k) is not None for k in address_keys),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    changed = [
        k for k in body.model_fields_set if not k.startswith("clear_")
    ] + [k for k in ("clear_hired_on", "clear_date_of_birth")
         if fields.get(k)]
    summary = f"changed: {', '.join(sorted(changed)) or 'nothing'}"
    if login_moved is not None:
        # Worth its own sentence in the log: this changed how a
        # person signs in, not just what a record says.
        summary += (
            f" — login identifier {login_moved[0]!r} → "
            f"{login_moved[1]!r}"
        )
    _audit_admin_action(
        db, claims=claims, action="update_employee",
        target_type="team_member",
        target_id=str(emp.id),
        target_label=(emp.name or "")[:160],
        summary=summary,
    )
    db.commit()
    return _one_employee(db, emp, claims)


@router.post(
    "/employees/{employee_id}/link", response_model=EmployeeRecord,
)
def link_employee_login_route(
    body: EmployeeLinkRequest,
    employee_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> EmployeeRecord:
    """This person and that login are one: one row is left."""
    require_permission(claims, "users", "update")
    store_id = resolve_store_scope(claims)
    emp = find_team_member(db, store_id, employee_id)
    if emp is None:
        raise HTTPException(status_code=404, detail="Employee not found")
    # The login the record currently holds AND the one it takes on.
    _require_can_manage_login(db, claims, store_id, emp.user_id)
    _require_can_manage_login(
        db, claims, store_id, body.user_id, linking=True,
    )
    try:
        link_employee_user(db, store_id, emp, body.user_id)
        fill_from_login(db, emp)
    except EmployeeLinkError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_admin_action(
        db, claims=claims, action="link_employee_login",
        target_type="team_member",
        target_id=str(emp.id),
        target_label=(emp.name or "")[:160],
        summary=f"linked login user_id={body.user_id}",
    )
    db.commit()
    return _one_employee(db, emp, claims)


@router.delete(
    "/employees/{employee_id}/link", response_model=EmployeeRecord,
)
def unlink_employee_login_route(
    employee_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> EmployeeRecord:
    """The login is somebody else's: it keeps signing in, with a row of
    its own, and this person has none."""
    require_permission(claims, "users", "update")
    store_id = resolve_store_scope(claims)
    emp = find_team_member(db, store_id, employee_id)
    if emp is None:
        raise HTTPException(status_code=404, detail="Employee not found")
    _require_can_manage_login(db, claims, store_id, emp.user_id)
    prior = emp.user_id
    try:
        unlink_employee_user(db, emp)
    except EmployeeLinkError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_admin_action(
        db, claims=claims, action="unlink_employee_login",
        target_type="team_member",
        target_id=str(emp.id),
        target_label=(emp.name or "")[:160],
        summary=f"unlinked login user_id={prior}",
    )
    db.commit()
    return _one_employee(db, emp, claims)


# ── Subscription add-ons ────────────────────────────────────


def _adapt_addon(key: str, addon: dict[str, Any], *, is_active: bool) -> "AddonRow":
    return AddonRow(
        key=key,
        name=addon.get("name", key),
        price_label=addon.get("price_label", ""),
        tagline=addon.get("tagline", ""),
        status=addon.get("status", "live"),
        is_active=is_active,
    )


@router.get(
    "/subscription", response_model=None,
    responses={200: {"model": SubscriptionSummaryResponse}},
)
def subscription_summary_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
):
    """Subscription page header data: current plan, trial status,
    retention countdown, account-snapshot fields, and the add-on
    catalog with each entry's `is_active` flag.

    Mirrors the legacy /admin/subscription Jinja context so the
    SPA can render the page without a second round-trip.
    """
    require_permission(claims, "billing", "update")
    sid = resolve_store_scope(claims)
    store = find_store(db, sid)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    from api.Modules.Billing.Services import (
        ADDONS_CATALOG, DEFAULT_RETENTION_DAYS as DATA_RETENTION_DAYS,
        data_retention_days_left, get_trial_status, plan_label,
        plan_price_label, store_addon_keys, store_feature_enabled,
        store_has_paid_plan,
    )
    from api.Modules.Billing.Services.plans import plan_key
    active_keys = store_addon_keys(store)
    addon_rows = []
    for key, addon in ADDONS_CATALOG.items():
        if not store_feature_enabled(db, store, f"addon_{key}"):
            continue
        addon_rows.append({
            "key": key,
            "name": addon.get("name", key),
            "price_label": addon.get("price_label", ""),
            "tagline": addon.get("tagline", ""),
            "description": addon.get("description", ""),
            "status": addon.get("status", "live"),
            "is_active": key in active_keys,
        })
    trial_status = (
        get_trial_status(store) if store.plan == "trial" else None
    )
    trial_days_left = None
    if store.plan == "trial" and store.trial_ends_at is not None:
        delta = store.trial_ends_at - utc_now()
        trial_days_left = max(0, delta.days)
    # Check with Stripe if the subscription is scheduled for
    # cancellation (cancel at end of billing period). This is a
    # lightweight API call — Stripe caches it and responds in <100ms.
    cancel_at_period_end = False
    cancel_at: str | None = None
    cancel_at_iso: str | None = None
    if store.stripe_subscription_id and store_has_paid_plan(store):
        try:
            import stripe
            sub = stripe.Subscription.retrieve(store.stripe_subscription_id)
            cancel_at_period_end = bool(sub.cancel_at_period_end)
            if cancel_at_period_end and sub.current_period_end:
                from api.Core.Clock import utc_from_timestamp
                ends = utc_from_timestamp(sub.current_period_end)
                cancel_at = ends.strftime("%B %d, %Y")
                # The same instant for the SPA to word in the
                # reader's language and the store's timezone;
                # `cancel_at` is English-only.
                cancel_at_iso = ends.isoformat()
        except Exception:
            pass

    # Referral code for the topbar crown. Only populated for paid
    # stores — the crown self-gates on plan, so trial/inactive
    # stores get None and the topbar hides the icon.
    referral_code_str: str | None = None
    if _sees_referrals(claims) and store_has_paid_plan(store):
        from api.Modules.Billing.Services import ensure_referral_code
        rc = ensure_referral_code(db, store)
        if rc:
            db.commit()  # persist a freshly minted code (flush-only helper)
            referral_code_str = rc.code

    comped = store.comped_at is not None
    return {
        "store": {
            "id": store.id,
            "name": store.name,
            "email": store.email,
            "plan": store.plan,
            "stripe_customer_id": store.stripe_customer_id,
            "stripe_subscription_id": store.stripe_subscription_id,
            "data_retention_until": (
                store.data_retention_until.isoformat()
                if store.data_retention_until else None
            ),
        },
        "plan_label": plan_label(store.plan, store.billing_cycle),
        # A comped store pays nothing, so its tier's price is not its
        # bill: no price line rather than "$45 / month".
        "plan_price": (
            "" if comped else plan_price_label(store.plan, store.billing_cycle)
        ),
        # The catalog key ("pro_yearly"), so the Subscribe page marks
        # the tile the store is actually billed on: `store.plan` is
        # only the tier ("pro") for both cadences.
        "plan_key": plan_key(store.plan, store.billing_cycle),
        "comped": comped,
        "has_paid_plan": store_has_paid_plan(store),
        "trial_status": trial_status,
        "trial_days_left": trial_days_left,
        "retention_days_left": data_retention_days_left(store),
        "retention_total_days": DATA_RETENTION_DAYS,
        "addons": addon_rows,
        "active_addon_count": len(active_keys),
        "cancel_at_period_end": cancel_at_period_end,
        "cancel_at": cancel_at,
        "cancel_at_iso": cancel_at_iso,
        "referral_code": referral_code_str,
    }


@router.post("/addons/{addon_key}/toggle", response_model=AddonToggleResponse)
def toggle_addon_route(
    addon_key: str,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AddonToggleResponse:
    """Toggle an add-on for the principal's store. Mirrors the
    legacy /admin/subscription/addons/<key> form. Requires an
    active paid plan; coming-soon add-ons can be requested but
    not flipped on."""
    require_permission(claims, "billing", "update")
    sid = resolve_store_scope(claims)
    from api.Modules.Billing.Services import (
        ADDONS_CATALOG,
        store_addon_keys, store_has_paid_plan,
    )
    store = find_store(db, sid)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    addon = ADDONS_CATALOG.get(addon_key)
    if addon is None:
        raise HTTPException(status_code=404, detail="Unknown add-on")
    if not store_has_paid_plan(store):
        raise HTTPException(
            status_code=409,
            detail="Add-ons require an active Basic or Pro subscription.",
        )
    if addon.get("status") == "coming_soon":
        raise HTTPException(
            status_code=409,
            detail=f"{addon.get('name', addon_key)} is coming soon.",
        )
    keys = store_addon_keys(store)
    if addon_key in keys:
        keys.discard(addon_key)
        new_state = "disabled"
    else:
        keys.add(addon_key)
        new_state = "enabled"
    store.addons = ",".join(sorted(keys))
    # Add-ons have a price — toggling them is a billable change, so
    # it deserves a paper trail even when the operator can flip it
    # themselves.
    _audit_admin_action(
        db, claims=claims, action=f"addon_{new_state}",
        target_type="addon",
        target_id=addon_key,
        target_label=str(addon.get("name") or addon_key)[:160],
        summary=f"{new_state} for store {store.slug or store.id}",
    )
    db.commit()
    return AddonToggleResponse(
        addon=_adapt_addon(addon_key, addon, is_active=(addon_key in keys)),
    )


@router.get("/tax-export/years", response_model=TaxExportYearsResponse)
def list_tax_export_years_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TaxExportYearsResponse:
    """Years offered in the tax-pack year picker, plus the default
    selection (last calendar year). Powers the year dropdown on
    ``/app/admin/tax-export``."""
    require_permission(claims, "reports", "read")
    store_id = resolve_store_scope(claims)
    years = tax_export_year_choices(db, store_id)
    return TaxExportYearsResponse(
        years=years,
        default_year=tax_export_default_year(
            years, today=store_local_today(db, store_id),
        ),
    )


from api.Core.RateLimit import limiter as _rate_limiter


@router.get("/tax-export.zip", response_class=Response)
@_rate_limiter.limit("5/minute")
def download_tax_pack_route(
    request: Request,
    year: int = Query(
        ..., ge=2000, le=2100,
        description="Calendar year to pack (inclusive both ends).",
    ),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> Response:
    """Bundle a calendar year of store data into a ZIP and stream
    the bytes.

    Whoever holds Reports. Each business's files go with its module,
    and the Retail P&L in it with its own box, as its page does: a shop's
    pack is nothing else, so there it asks for that box.
    Store scope comes from the JWT, never a query param, so a
    cashier swapping the URL can't pivot to another store.

    Memory-bound — the ZIP is built in a ``BytesIO`` and returned
    in one shot. Operators export once a year, so the simpler
    in-memory path is fine; a streaming generator would only pay
    off on multi-GB packs."""
    require_permission(claims, "reports", "read")
    store_id = resolve_store_scope(claims)
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found.")
    from api.Modules.Billing.Services.feature_flags import module_on
    money_services = module_on(db, store_id, "module_money_services")
    retail = module_on(db, store_id, "module_day_close")
    if retail and not money_services:
        require_permission(claims, "retail_pl", "read")
    payload = build_tax_pack_zip(
        db, store, year, money_services=money_services,
        retail=retail and has_permission(claims, "retail_pl", "read"),
    )
    slug = (store.slug or "store").replace("/", "-")
    filename = f"{slug}-tax-pack-{year}.zip"
    return Response(
        content=payload,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


# ── Operator audit log ──────────────────────────────────────


@router.get("/audit-log", response_model=AdminAuditLogResponse)
def get_admin_audit_log_route(
    target: str = Query("", max_length=40),
    action: str = Query("", max_length=40),
    user:   str = Query("", max_length=20),
    q: str = Query(
        "", max_length=120,
        description=(
            "Search: what was done (a space counts as '_'), who did it, "
            "what it was done to, and the details."
        ),
    ),
    actions: str = Query(
        "", max_length=4000,
        description=(
            "Comma-separated action slugs whose words (in the reader's "
            "language) contain the search: their rows match `q` too."
        ),
    ),
    page:   int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AdminAuditLogResponse:
    """Merged operator + transfer audit feed for the principal's
    store. Powers /app/admin/audit-log. Filters mirror the legacy
    Flask page exactly: target=transfer|daily_report|batch,
    action=create|update|delete|lock|unlock|status_changed,
    user=<id>. `page` is 1-based; `per_page` defaults to the legacy 50.
    Pages run over every row (no newest-500 cap)."""
    require_permission(claims, "reports", "read")
    store_id = resolve_store_scope(claims)
    payload = list_audit_rows(
        db, store_id=store_id,
        target_filter=target.strip(),
        action_filter=action.strip(),
        user_filter=user.strip(), q=q, actions=actions,
        page=page, per_page=per_page,
    )
    return AdminAuditLogResponse(
        rows=[AdminAuditRow(**r) for r in payload["rows"]],
        total=payload["total"],
        page=payload["page"],
        per_page=payload["per_page"],
        total_pages=payload["total_pages"],
        store_users=[
            AdminAuditUserOption(**u) for u in payload["store_users"]
        ],
        target_filter=target.strip(),
        action_filter=action.strip(),
        user_filter=user.strip(),
    )


@router.get("/audit-log.csv", response_class=Response)
@_rate_limiter.limit("5/minute")
def export_admin_audit_log_csv_route(
    request: Request,
    target: str = Query("", max_length=40),
    action: str = Query("", max_length=40),
    user:   str = Query("", max_length=20),
    q: str = Query(
        "", max_length=120,
        description=(
            "Search: what was done (a space counts as '_'), who did it, "
            "what it was done to, and the details."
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
) -> Response:
    """CSV export of the operator audit feed for the principal's
    store.  Honors the same filters and search as the paginated
    JSON endpoint above so the operator can preview filters in
    the UI, then click "Download CSV" to pull the same slice.

    Streams the full filtered set (no pagination) so a year-end
    compliance pull is one click — typical store has a few
    thousand rows / year which fits in memory comfortably.
    """
    require_permission(claims, "reports", "read")
    from api.Core.Csv import build_csv

    store_id = resolve_store_scope(claims)
    # Walk pagination to assemble the full filtered set, in the
    # largest pages ``list_audit_rows`` serves.
    page = 1
    all_rows: list[dict[str, Any]] = []
    while True:
        payload = list_audit_rows(
            db, store_id=store_id,
            target_filter=target.strip(),
            action_filter=action.strip(),
            user_filter=user.strip(), q=q, actions=actions,
            page=page, per_page=200,
        )
        all_rows.extend(payload["rows"])
        if page >= int(payload["total_pages"] or 1):
            break
        page += 1

    headers = [
        "Timestamp",
        "User",
        "Role",
        "Action",
        "Target type",
        "Target id",
        "Target label",
        "Summary",
        "Source",
    ]
    content = build_csv(headers, (
        [
            r.get("ts") or "",
            r.get("user_name") or "",
            r.get("user_role") or "",
            r.get("action") or "",
            r.get("target_type") or "",
            r.get("target_id") or "",
            r.get("target_label") or "",
            r.get("summary") or "",
            r.get("source") or "",
        ]
        for r in all_rows
    ))
    today = utc_now().strftime("%Y-%m-%d")
    return Response(
        content=content,
        media_type="text/csv",
        headers={
            "Content-Disposition":
                f'attachment; filename="audit_log_{today}.csv"',
        },
    )


# ── Per-store user management ───────────────────────────────


def _last_admin_id(db: Session, store_id: int) -> int | None:
    """The id of the store's only active Admin, or None when it has
    several (or none)."""
    from api.Modules.Auth.Services.members import store_admin_ids
    ids = store_admin_ids(db, store_id)
    return next(iter(ids)) if len(ids) == 1 else None


def _user_row(
    u, claims: dict[str, Any] | None = None,
    last_admin_id: int | None = None,
) -> AdminUserRow:
    from api.Core.Permissions import user_has_custom_permissions
    return AdminUserRow(
        id=u.id,
        username=u.username or "",
        full_name=u.full_name or "",
        email=u.email or "",
        phone=u.phone or "",
        **address_row(u),
        role=u.role or "employee",
        is_active=bool(u.is_active),
        created_at=u.created_at.isoformat() if u.created_at else "",
        has_custom_permissions=(
            user_has_custom_permissions(u.id, u.store_id)
            if u.store_id is not None else False
        ),
        store_role_id=getattr(u, "store_role_id", None),
        store_role_name=_role_name_for(u),
        can_manage=_can_manage(claims, u) if claims else True,
        is_last_admin=(last_admin_id is not None and u.id == last_admin_id),
    )


def _role_name_for(u) -> str:
    """The saved role's name, so the roster and the user form can
    say "Shift lead" rather than the generic "Custom access" (R-3).
    Reads through the loaded row; no query when there is no role."""
    role_id = getattr(u, "store_role_id", None)
    if role_id is None:
        return ""
    from sqlalchemy import inspect as _sa_inspect

    from api.Modules.Tenancy.Models import StoreRole

    # Read through the row's OWN session. Opening a fresh one here
    # would leak it — this is a display helper, and a detached row
    # simply reports no name rather than costing a connection.
    session = _sa_inspect(u).session
    if session is None:
        return ""
    role = session.get(StoreRole, int(role_id))
    return (role.name or "") if role is not None else ""


def _audit_user_action(
    db: Session, *, claims: dict[str, Any], action: str,
    target_user, summary: str,
) -> None:
    """Record a per-store operator-audit row for a user mutation.

    Mirrors invariant #7 (every mutating admin endpoint records
    audit) — the legacy `admin_new_user` / `admin_edit_user`
    routes pre-date the audit table, so this Service-level audit
    is the SPA's cutover-time addition. target_type 'user' is
    truncated to 30 chars by the recorder, well under the limit.
    """
    _audit_admin_action(
        db, claims=claims, action=action,
        target_type="user",
        target_id=str(target_user.id),
        target_label=(target_user.username or "")[:160],
        summary=summary,
    )


def _audit_admin_action(
    db: Session, *, claims: dict[str, Any], action: str,
    target_type: str, target_id: str, target_label: str,
    summary: str,
) -> None:
    """Per-store operator-audit row, deriving identity from JWT
    claims. Delegates to ``api.Core.Audit.audit_operator`` — kept
    here as a thin alias so existing call sites still read clearly
    at a glance.

    Use this for ``Store`` field edits, ``StoreEmployee`` roster
    CRUD, and the add-on toggle — any mutation that touches
    per-store operational state without going through the User
    path."""
    from api.Core.Audit import audit_operator
    audit_operator(
        db, claims,
        action=action,
        target_type=target_type,
        target_id=target_id,
        target_label=target_label,
        summary=summary,
    )


@router.get("/users", response_model=AdminUserListResponse)
def list_users_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AdminUserListResponse:
    """All User rows for the JWT principal's store. Powers the
    /app/admin/users roster. Includes inactive rows so admins
    can spot + reactivate them — the SPA filters/badges them
    in the UI."""
    require_permission(claims, "users", "read")
    store_id = resolve_store_scope(claims)
    rows = list_store_users(db, store_id)
    from api.Core.Permissions.ranks import assignable_roles
    return AdminUserListResponse(
        rows=[
            _user_row(u, claims, _last_admin_id(db, store_id))
            for u in rows
        ],
        assignable_roles=assignable_roles(claims),
    )


@router.post(
    "/users", response_model=AdminUserRow, status_code=201,
)
def create_user_route(
    body: AdminUserCreateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AdminUserRow:
    """Create a new User in the principal's store.

    The five fields every new login has (owner, 2026-12-06): name,
    email (required, unused by any login; the person signs in with
    it), phone and address (optional), password.
    Password is hashed via `User.set_password` (never stored raw).
    Role limited to 'admin' / 'employee'.
    """
    require_permission(claims, "users", "create")
    store_id = resolve_store_scope(claims)
    _require_assignable_role(claims, body.role)
    if (
        (body.role or "employee").strip() == "employee"
        and body.store_role_id is None and body.permissions is None
    ):
        # Access comes from a role's boxes (owner, 2026-12-08): a new
        # login that is not an Admin gets a role, or its own grid. The
        # form always sends one; a caller that sends neither gets the
        # store's Employee role (what the old "employee" account type
        # meant), and a 422 when the store deleted it.
        from api.Modules.Admin.Services.starter_roles import default_employee_role
        default = default_employee_role(db, store_id)
        if default is None:
            raise HTTPException(
                status_code=422,
                detail={"field_errors": {"role": "Choose a role."}},
            )
        body = body.model_copy(update={"store_role_id": int(default.id)})
    if body.store_role_id is not None or body.permissions is not None:
        _refuse_fixed_role(body.role)
    if body.store_role_id is not None:
        from api.Modules.Admin.Services.roles import (
            RoleNotFoundError as _RoleNotFound, get_role, role_matrix,
        )
        try:
            _require_within_ceiling(
                claims, store_id,
                matrix=role_matrix(get_role(db, store_id, body.store_role_id)),
            )
        except _RoleNotFound:
            raise HTTPException(status_code=404, detail="Role not found")
    elif body.permissions is not None:
        _require_within_ceiling(claims, store_id, matrix=body.permissions)
        # The form starts the grid from the role's row, so what that
        # row already gives stays allowed.
        from api.Core.Permissions import _resolve_grants
        _require_within_admin(
            store_id, matrix=body.permissions,
            kept=_resolve_grants(body.role, store_id),
        )
    twin = person_with_email(db, store_id, body.email, without_login=True)
    if twin is not None and line_waiting_for(
        db, store_id, body.email, body.full_name,
    ) is None:
        # The email is on somebody else's row: said, never a second row
        # with it and never this login on the wrong person.
        raise _person_exists(PersonExistsError(twin))
    try:
        user = create_store_user(
            db, store_id=store_id,
            email=body.email,
            phone=body.phone,
            address=body.address,
            address_line2=body.address_line2,
            city=body.city,
            state=body.state,
            zip_code=body.zip_code,
            password=body.password,
            full_name=body.full_name,
            role=body.role,
        )
    except NewLoginError as exc:
        raise HTTPException(
            status_code=exc.status, detail=new_login_field_errors(exc),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    ensure_record_for_login(db, user)
    custom = ""
    if body.store_role_id is not None:
        # R-3: a saved role wins over a hand-ticked matrix. Both
        # would leave the role label describing access the user does
        # not actually have.
        from api.Modules.Admin.Services.roles import (
            RoleNotFoundError, assign_role,
        )
        try:
            assigned = assign_role(db, store_id, user, body.store_role_id)
        except RoleNotFoundError:
            raise HTTPException(status_code=404, detail="Role not found")
        custom = f" in the {assigned.name!r} access role" if assigned else ""
    elif body.permissions is not None:
        # R-2: write the custom-access overlay in the same request
        # the operator submitted it from — a brand-new user has no
        # sessions to revoke yet.
        from api.Core.Permissions import set_user_permissions
        set_user_permissions(
            store_id, user.id, body.permissions, session=db,
        )
        custom = " with custom access"
    _audit_user_action(
        db, claims=claims, action="create",
        target_user=user,
        summary=(
            f"created {user.role} user "
            f"{user.username!r}{custom}"
        ),
    )
    db.commit()
    return _user_row(user, claims)


@router.get(
    "/users/{user_id}", response_model=AdminUserDetailResponse,
)
def get_user_route(
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AdminUserDetailResponse:
    """Single-user fetch for the Edit form prefill. Cross-store
    IDs and unknown IDs both return 404 — opaque tenancy."""
    require_permission(claims, "users", "read")
    store_id = resolve_store_scope(claims)
    user = find_store_user(db, store_id, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return AdminUserDetailResponse(
        user=_user_row(user, claims, _last_admin_id(db, store_id)),
    )


@router.patch(
    "/users/{user_id}", response_model=AdminUserRow,
)
def update_user_route(
    user_id: int = Path(..., ge=1),
    body: AdminUserUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AdminUserRow:
    """Edit full_name, role, is_active, and (optionally) password.
    Self-edit guard: an admin cannot demote / deactivate their
    own account through this endpoint — that returns 422 with a
    field-level error so the SPA can render it inline. Cross-
    store IDs return 404."""
    require_permission(claims, "users", "update")
    store_id = resolve_store_scope(claims)
    user = find_store_user(db, store_id, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    _require_can_manage(claims, user)
    fields = body.model_dump(exclude_unset=True)
    if fields.get("role") is not None:
        _require_assignable_role(claims, fields["role"])
    _refuse_removing_last_admin(db, claims, store_id, user, fields)
    actor_id_raw = claims.get("sub")
    actor_id = int(actor_id_raw) if actor_id_raw is not None else None
    standing_before = (user.role, bool(user.is_active))
    try:
        update_store_user(
            db, user,
            full_name=fields.get("full_name"),
            address=fields.get("address"),
            address_line2=fields.get("address_line2"),
            city=fields.get("city"),
            state=fields.get("state"),
            zip_code=fields.get("zip_code"),
            role=fields.get("role"),
            is_active=fields.get("is_active"),
            password=fields.get("password"),
            actor_id=actor_id,
        )
    except SelfDemotionError as exc:
        # Surface as a field error — SPA renders inline next to
        # whichever field the operator tried to change.
        bad_field = "role" if "role" in fields else "is_active"
        raise HTTPException(
            status_code=422,
            detail={"field_errors": {bad_field: str(exc)}},
        )
    except NewLoginError as exc:
        raise HTTPException(
            status_code=exc.status, detail=new_login_field_errors(exc),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if any(k in fields for k in (
        "full_name", "address", "address_line2", "city", "state", "zip_code",
    )):
        # One person, one set of fields: their employee record follows.
        sync_employee_from_login(db, user)
    if (
        standing_before[0] != user.role
        and (user.role or "") in ("admin", "accountant")
    ):
        # Made an Admin: the Admin holds every box of the store's
        # modules (owner, 2026-12-08), so a role or grid they carried
        # as an employee goes; a later move back starts from the role
        # they are then given, not a stale grid. (A leftover
        # accountant login's access is fixed the same way.)
        from api.Core.Permissions import clear_user_permissions
        from api.Modules.Admin.Services.roles import detach_member
        clear_user_permissions(store_id, user.id, session=db)
        detach_member(db, user)
    # Build a one-line summary listing which fields changed; keep
    # it short — recorder truncates at 2000 chars but the audit
    # page renders these inline.
    changed_keys = [k for k in fields if k != "password"]
    if "password" in fields and fields["password"]:
        changed_keys.append("password")
    summary = (
        f"updated user {user.username!r} "
        f"({', '.join(changed_keys) or 'no changes'})"
    )
    if standing_before[0] == "admin" and (
        user.role != "admin" or not user.is_active
    ):
        # Removing an Admin is its own line in the activity log
        # (owner, 2026-12-04).
        summary = (
            f"removed Admin {user.username!r} "
            + ("(login switched off)" if not user.is_active
               else f"(now {user.role})")
        )
    _audit_user_action(
        db, claims=claims, action="update",
        target_user=user, summary=summary,
    )
    # A change to WHO this person is (role, active flag) or to
    # their password signs them out everywhere: the refresh rows
    # die here and `get_principal` refuses the access token on its
    # next use. Name and module changes keep their sessions.
    if (
        (user.role, bool(user.is_active)) != standing_before
        or bool(fields.get("password"))
    ):
        revoke_refresh_tokens(db, user_id=user.id)
    db.commit()
    return _user_row(user, claims, _last_admin_id(db, store_id))


LAST_ADMIN_MESSAGE = (
    "This is the store's last Admin. Only the DineroBook platform "
    "can remove them."
)


def _refuse_removing_last_admin(
    db: Session, claims: dict[str, Any], store_id: int, user: Any,
    fields: dict[str, Any],
) -> None:
    """A store always keeps at least one Admin; the store side can
    never change the last one's role or switch their login off. Only
    the superadmin can (owner, 2026-12-04). Editing yourself is the
    self-edit guard's business (``SelfDemotionError``)."""
    if (user.role or "") != "admin":
        return
    if str(claims.get("sub")) == str(user.id):
        return
    demoted = fields.get("role") not in (None, "admin")
    switched_off = fields.get("is_active") is False
    if not (demoted or switched_off):
        return
    from api.Modules.Auth.Services.members import is_last_admin
    if is_last_admin(db, store_id, int(user.id)):
        field = "role" if demoted else "is_active"
        raise HTTPException(
            status_code=409,
            detail={"field_errors": {field: LAST_ADMIN_MESSAGE}},
        )


# ── Per-user permission overlays (R-1) ─────────────────────
#
# Custom access for ONE user — a Casbin overlay above their
# role's grants (see api/Core/Permissions "Per-user overlay").
# This is a SECURITY boundary. Guards on every write: opaque cross-store 404,
# no self-edit (can't lock yourself out — or quietly grant
# yourself more), audit entry, and the target's live sessions
# are revoked so old JWT perms die with the change.


def _find_permission_target(db, claims, store_id: int, user_id: int):
    """Resolve + guard the target user for the overlay routes."""
    user = find_store_user(db, store_id, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    sub = claims.get("sub")
    if sub is not None and int(sub) == user.id:
        raise HTTPException(
            status_code=422,
            detail="You cannot edit your own access.",
        )
    _require_can_manage(claims, user)
    return user


@router.get(
    "/users/{user_id}/permissions", response_model=None,
    responses={200: {"model": UserPermissionMatrix}},
)
def get_user_permissions_route(
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """Effective permission matrix for one user (their overlay
    applied over the role layers) + whether an overlay exists."""
    require_permission(claims, "users", "read")
    store_id = resolve_store_scope(claims)
    user = find_store_user(db, store_id, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    from api.Core.Permissions import get_user_permission_matrix
    return get_user_permission_matrix(
        user.id, user.role or "employee", store_id,
    )


@router.put(
    "/users/{user_id}/permissions", response_model=None,
    responses={200: {"model": UserPermissionMatrix}},
)
def set_user_permissions_route(
    body: RoleMatrixBody,
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """Replace the user's custom-access overlay with the submitted
    resource × action matrix."""
    require_permission(claims, "users", "update")
    store_id = resolve_store_scope(claims)
    user = _find_permission_target(db, claims, store_id, user_id)
    _refuse_fixed_role(user.role)
    validate_role_matrix(body.matrix)
    _require_within_ceiling(claims, store_id, matrix=body.matrix)
    from api.Core.Permissions import (
        get_user_permission_matrix, resolve_user_grants,
        set_user_permissions,
    )
    _require_within_admin(
        store_id, matrix=body.matrix,
        kept=resolve_user_grants(
            int(user.id), user.role or "employee", store_id,
        ),
    )
    set_user_permissions(store_id, user.id, body.matrix, session=db)
    # Editing one member by hand DETACHES them from their saved
    # role (R-3). They keep the matrix just given to them; leaving
    # them attached would let the next role edit silently revert an
    # edit someone watched succeed.
    from api.Modules.Admin.Services.roles import detach_member
    had_role = user.store_role_id is not None
    detach_member(db, user)
    _audit_user_action(
        db, claims=claims, action="set_user_permissions",
        target_user=user,
        summary=(
            f"set custom access for {user.username!r} "
            "(per-user permission overlay)"
            + (" — detached from their saved role" if had_role else "")
        ),
    )
    revoke_refresh_tokens(db, user_id=user.id)
    db.commit()
    return get_user_permission_matrix(
        user.id, user.role or "employee", store_id,
    )


@router.delete(
    "/users/{user_id}/permissions", response_model=None,
    responses={200: {"model": UserPermissionMatrix}},
)
def clear_user_permissions_route(
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """Remove the user's custom-access overlay — back to their
    role's permissions."""
    require_permission(claims, "users", "update")
    store_id = resolve_store_scope(claims)
    user = _find_permission_target(db, claims, store_id, user_id)
    from api.Core.Permissions import (
        _resolve_grants, clear_user_permissions, get_user_permission_matrix,
    )
    # Clearing hands them their role's access: that too must be
    # within what the actor may give.
    _require_within_ceiling(
        claims, store_id,
        grants=_resolve_grants(user.role or "employee", store_id),
    )
    clear_user_permissions(store_id, user.id, session=db)
    # No overlay means no saved role either — the label would claim
    # an access set that is no longer being applied.
    from api.Modules.Admin.Services.roles import detach_member
    detach_member(db, user)
    _audit_user_action(
        db, claims=claims, action="clear_user_permissions",
        target_user=user,
        summary=(
            f"cleared custom access for {user.username!r} "
            "(back to role permissions)"
        ),
    )
    revoke_refresh_tokens(db, user_id=user.id)
    db.commit()
    return get_user_permission_matrix(
        user.id, user.role or "employee", store_id,
    )


# ── Referrals (paid-plan self-service share + earn) ─────────


@router.get("/referrals", response_model=ReferralCodeResponse)
def get_admin_referrals_route(
    request: Request,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ReferralCodeResponse:
    """Self-service referral payload for the principal's store.
    Lazily mints a ReferralCode if missing (per CLAUDE.md
    invariant #12 — paid plans only; trial → 409). Powers
    /app/account/referrals."""
    require_permission(claims, "billing", "update")
    store_id = resolve_store_scope(claims)
    if not _sees_referrals(claims):
        raise HTTPException(
            status_code=403, detail="Only store admins can view referrals",
        )
    # Build the share URL on the canonical host so the SPA copy
    # button always offers a public-facing link, even when the
    # admin is using a custom domain or Render preview URL.
    host_origin = (
        f"{request.url.scheme}://{request.url.netloc}"
    )
    try:
        payload = get_referral_payload(
            db, store_id=store_id, host_origin=host_origin,
        )
    except TrialPlanError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    db.commit()
    return ReferralCodeResponse(
        code=payload["code"],
        is_active=payload["is_active"],
        reward_self_cents=payload["reward_self_cents"],
        reward_referee_cents=payload["reward_referee_cents"],
        redeemed_count=payload["redeemed_count"],
        credits_earned_cents=payload["credits_earned_cents"],
        share_url=payload["share_url"],
        redemptions=[
            ReferralRedemptionRow(**r) for r in payload["redemptions"]
        ],
    )


# ── Per-store role permissions ─────────────────────────────


@router.get(
    "/store-permissions", response_model=None,
    responses={200: {"model": StorePermissionMatrix}},
)
def get_store_permissions_route(
    db: Session = Depends(get_db),
    claims: dict = Depends(get_principal),
) -> dict:
    """Get the effective permission matrix for this store.
    Shows per-store overrides if any, else global defaults."""
    require_permission(claims, "roles", "read")
    sid = resolve_store_scope(claims)
    from api.Core.Permissions import get_permission_matrix
    return get_permission_matrix(
        sid, ["admin", "employee"], _editable_roles_for(claims),
    )


@router.put(
    "/store-permissions", response_model=None,
    responses={200: {"model": StorePermissionMatrix}},
)
def update_store_permissions_route(
    body: PermissionMatrixBody,
    db: Session = Depends(get_db),
    claims: dict = Depends(get_principal),
) -> dict:
    """Replace the per-store matrix of one or more roles. A store
    admin (or the owner working in the store) edits the Employee
    row only; the Admin row is the platform's."""
    require_permission(claims, "roles", "update")
    sid = resolve_store_scope(claims)
    from api.Core.Permissions import _resolve_grants
    employee_now = _resolve_grants("employee", sid)

    def _check(m: dict) -> None:
        _require_within_ceiling(claims, sid, matrix=m)
        _require_within_admin(sid, matrix=m, kept=employee_now)

    affected = apply_matrix_update(
        db, store_id=sid, matrix=body.matrix,
        editable_roles=_editable_roles_for(claims),
        check_ceiling=_check,
    )
    _audit_admin_action(
        db, claims=claims, action="update_store_permissions",
        target_type="store_role_override",
        target_id=str(sid),
        target_label=f"{len(affected)} role(s): {', '.join(affected)}",
        summary="updated store permission overrides",
    )
    db.commit()
    return get_store_permissions_route(db=db, claims=claims)


@router.post(
    "/store-permissions/reset", response_model=None,
    responses={200: {"model": StorePermissionMatrix}},
)
def reset_store_permissions_route(
    body: ResetRoleBody,
    db: Session = Depends(get_db),
    claims: dict = Depends(get_principal),
) -> dict:
    """Reset a role's permissions to global defaults (delete all overrides)."""
    require_permission(claims, "roles", "update")
    sid = resolve_store_scope(claims)
    # A reset puts the global defaults back: never more than the
    # caller holds, nor than the store's Admin (the same caps as a
    # save; owner 2026-12-08, the box decides who may reset).
    if body.role in _editable_roles_for(claims):
        from api.Core.Permissions import _global_grants
        defaults = _global_grants(body.role)
        _require_within_ceiling(claims, sid, grants=defaults)
        from api.Core.Permissions import _resolve_grants
        from api.Core.Permissions.ranks import grants_beyond_admin
        beyond = grants_beyond_admin(
            sid, defaults, kept=_resolve_grants(body.role, sid),
        )
        if beyond:
            raise HTTPException(
                status_code=403,
                detail=(
                    "Only the store Admin's permissions can be given. "
                    "Not available at this store: " + ", ".join(beyond)
                ),
            )
    apply_matrix_reset(
        db, store_id=sid, role=body.role,
        editable_roles=_editable_roles_for(claims),
    )
    _audit_admin_action(
        db, claims=claims, action="reset_store_permissions",
        target_type="store_role_override",
        target_id=str(sid),
        target_label=f"reset {body.role} permissions",
        summary=f"reset {body.role} permissions to global defaults",
    )
    db.commit()
    return get_store_permissions_route(db=db, claims=claims)


def _require_roles_list(claims: dict[str, Any]) -> None:
    """The store's saved roles: Roles & access View, or Users View
    (whoever gives people a role picks it from this list)."""
    if has_permission(claims, "roles", "read"):
        return
    require_permission(claims, "users", "read")


def _editable_roles_for(claims: dict) -> list[str]:
    """Which built-in roles the caller may edit at this store: the
    Employee row, for whoever holds Roles & access Edit (owner,
    2026-12-08: the box decides, not the role's name). What they can
    give stays capped at what they hold themselves
    (``_require_within_ceiling``) and at the store Admin's boxes."""
    if claims.get("store_id") is None:
        return []
    return ["employee"] if has_permission(claims, "roles", "update") else []


# ── Named access roles (R-3) ────────────────────────────────
#
# "Save this matrix as a role." A role OWNS its members' overlays:
# editing one rewrites every member's access and kills their live
# sessions. That is the same security write as editing one user,
# multiplied — so every mutation here audits and revokes, exactly
# like the per-user routes above.


def _role_row(role, member_count: int) -> dict:
    from api.Modules.Admin.Services.roles import role_matrix
    return {
        "id": role.id,
        "name": role.name or "",
        "member_count": member_count,
        "matrix": role_matrix(role),
        "updated_at": (
            role.updated_at.isoformat() if role.updated_at else None
        ),
    }


def _revoke_all(db: Session, users: list) -> None:
    for user in users:
        revoke_refresh_tokens(db, user_id=user.id)


def _member_label(user) -> str:
    return (user.full_name or user.username or f"#{user.id}")[:80]


@router.get(
    "/roles", response_model=None,
    responses={200: {"model": AccessRoleListResponse}},
)
def list_roles_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """The store's saved access roles, with how many people wear
    each — the count is what makes an edit's blast radius visible
    before you open it."""
    _require_roles_list(claims)
    store_id = resolve_store_scope(claims)
    from api.Core.Permissions import RBAC_ACTIONS, RBAC_RESOURCES
    from api.Core.Permissions.admin_modules import admin_grants
    from api.Modules.Admin.Services.roles import list_roles, member_counts
    counts = member_counts(db, store_id)
    return {
        "resources": RBAC_RESOURCES,
        "actions": RBAC_ACTIONS,
        # What a role here may hold: the store Admin's boxes (owner,
        # 2026-12-06). The editors show only these.
        "admin_grants": sorted(
            f"{r}.{a}" for r, a in admin_grants(store_id, RBAC_RESOURCES)
        ),
        "roles": [
            _role_row(r, counts.get(r.id, 0))
            for r in list_roles(db, store_id)
        ],
    }


@router.get(
    "/roles/{role_id}/members", response_model=None,
    responses={200: {"model": AccessRoleMembersResponse}},
)
def role_members_route(
    role_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """Who this edit would affect. The SPA names these people in
    the confirmation before a propagating save — "changes access
    for 6 people" with no names is not a confirmation."""
    _require_roles_list(claims)
    store_id = resolve_store_scope(claims)
    from api.Modules.Admin.Services.roles import (
        RoleNotFoundError, get_role, member_holders, members,
    )
    try:
        role = get_role(db, store_id, role_id)
    except RoleNotFoundError:
        raise HTTPException(status_code=404, detail="Role not found")
    return {
        "role_id": role.id,
        "name": role.name or "",
        "members": [
            {"id": u.id, "name": _member_label(u), "role": u.role or ""}
            for u in members(db, store_id, role.id)
        ] + [
            # From another store: what they are HERE.
            {"id": u.id, "name": _member_label(u), "role": "employee"}
            for u in member_holders(db, store_id, role.id)
        ],
    }


@router.post(
    "/roles", status_code=201, response_model=None,
    responses={201: {"model": AccessRoleRow}},
)
def create_role_route(
    body: RoleCreateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    require_permission(claims, "roles", "create")
    store_id = resolve_store_scope(claims)
    validate_role_matrix(body.matrix)
    _require_within_ceiling(claims, store_id, matrix=body.matrix)
    _require_within_admin(store_id, matrix=body.matrix)
    from api.Modules.Admin.Services.roles import RoleError, create_role
    try:
        role = create_role(
            db, store_id, name=body.name,
            matrix=body.matrix,
            created_by=int(claims["sub"]) if claims.get("sub") else None,
        )
    except RoleError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_admin_action(
        db, claims=claims, action="create_access_role",
        target_type="store_role", target_id=str(role.id),
        target_label=role.name[:160],
        summary=f"created access role {role.name!r}",
    )
    db.commit()
    return _role_row(role, 0)


@router.put(
    "/roles/{role_id}", response_model=None,
    responses={200: {"model": AccessRoleUpdateResponse}},
)
def update_role_route(
    body: RoleUpdateRequest,
    role_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """Rename and/or re-matrix a role.

    When the matrix changes this rewrites every member's overlay
    and revokes their sessions — the live propagation the feature
    exists for. The response reports who was affected so the SPA
    can say so rather than claiming a quiet success.
    """
    require_permission(claims, "roles", "update")
    store_id = resolve_store_scope(claims)
    _require_can_manage_role_members(db, claims, store_id, role_id)
    from api.Modules.Admin.Services.roles import (
        RoleError, RoleNotFoundError, get_role, member_counts,
        role_matrix, update_role,
    )
    if body.matrix is not None:
        validate_role_matrix(body.matrix)
        _require_within_ceiling(claims, store_id, matrix=body.matrix)
        from api.Core.Permissions.ranks import matrix_grants
        try:
            had = matrix_grants(role_matrix(get_role(db, store_id, role_id)))
        except RoleNotFoundError:
            raise HTTPException(status_code=404, detail="Role not found")
        _require_within_admin(store_id, matrix=body.matrix, kept=had)
    try:
        role, affected = update_role(
            db, store_id, role_id, name=body.name, matrix=body.matrix,
        )
    except RoleNotFoundError:
        raise HTTPException(status_code=404, detail="Role not found")
    except RoleError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    names = ", ".join(_member_label(u) for u in affected)
    _audit_admin_action(
        db, claims=claims, action="update_access_role",
        target_type="store_role", target_id=str(role.id),
        target_label=role.name[:160],
        summary=(
            f"updated access role {role.name!r}"
            + (
                f" — reapplied to {len(affected)} member(s): {names}"
                if affected else " (name only)"
            )
        ),
    )
    _revoke_all(db, affected)
    db.commit()
    out = _role_row(role, member_counts(db, store_id).get(role.id, 0))
    out["affected_members"] = [
        {"id": u.id, "name": _member_label(u)} for u in affected
    ]
    return out


@router.delete(
    "/roles/{role_id}", response_model=None,
    responses={200: {"model": AccessRoleDeleteResponse}},
)
def delete_role_route(
    role_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """Delete a role nobody holds. A role still given to someone is
    a 409 naming them (owner, 2026-12-04): give them another role
    first."""
    require_permission(claims, "roles", "delete")
    store_id = resolve_store_scope(claims)
    _require_can_manage_role_members(db, claims, store_id, role_id)
    from api.Modules.Admin.Services.roles import (
        RoleInUseError, RoleNotFoundError, delete_role,
    )
    try:
        name = delete_role(db, store_id, role_id)
    except RoleNotFoundError:
        raise HTTPException(status_code=404, detail="Role not found")
    except RoleInUseError as exc:
        names = ", ".join(_member_label(u) for u in exc.holders)
        raise HTTPException(
            status_code=409,
            detail=(
                f"This role is still given to {names}. "
                "Give them another role first."
            ),
        )
    _audit_admin_action(
        db, claims=claims, action="delete_access_role",
        target_type="store_role", target_id=str(role_id),
        target_label=name[:160],
        summary=f"deleted access role {name!r}",
    )
    db.commit()
    return {"deleted": name}


@router.put(
    "/users/{user_id}/role", response_model=None,
    responses={200: {"model": UserRoleAssignmentResponse}},
)
def assign_user_role_route(
    body: AssignRoleRequest,
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    """Put a user in a saved role, or take them out of one
    (``role_id: null``).

    Assigning writes the overlay immediately so the user is already
    restricted at first login. Removing leaves the overlay alone —
    they keep exactly the access they had.
    """
    require_permission(claims, "users", "update")
    store_id = resolve_store_scope(claims)
    user = _find_permission_target(db, claims, store_id, user_id)
    role_id = body.role_id
    if role_id is not None:
        _refuse_fixed_role(user.role)
    from api.Modules.Admin.Services.roles import (
        RoleNotFoundError, assign_role, get_role, role_matrix,
    )
    try:
        if role_id is not None:
            _require_within_ceiling(
                claims, store_id,
                matrix=role_matrix(get_role(db, store_id, role_id)),
            )
        role = assign_role(db, store_id, user, role_id)
    except RoleNotFoundError:
        raise HTTPException(status_code=404, detail="Role not found")
    _audit_user_action(
        db, claims=claims, action="assign_access_role",
        target_user=user,
        summary=(
            f"assigned access role {role.name!r} to {user.username!r}"
            if role is not None else
            f"removed the access role from {user.username!r} "
            "(access unchanged)"
        ),
    )
    revoke_refresh_tokens(db, user_id=user.id)
    db.commit()
    from api.Core.Permissions import get_user_permission_matrix
    out = get_user_permission_matrix(
        user.id, user.role or "employee", store_id,
    )
    out["store_role_id"] = user.store_role_id
    out["store_role_name"] = role.name if role is not None else None
    return out
