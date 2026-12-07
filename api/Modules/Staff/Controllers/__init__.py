"""Staff — Controllers: staff roles and staff logins.

Mounted at ``/superadmin`` (``api/main.py``):

  GET    /superadmin/staff-areas          every permission + the caller's own
  GET    /superadmin/staff-roles          sa_staff_roles.read (or sa_staff.read)
  POST   /superadmin/staff-roles          sa_staff_roles.create
  GET    /superadmin/staff-roles/{id}     sa_staff_roles.read
  PUT    /superadmin/staff-roles/{id}     sa_staff_roles.update
  DELETE /superadmin/staff-roles/{id}     sa_staff_roles.delete
  GET    /superadmin/staff                sa_staff.read
  POST   /superadmin/staff                sa_staff.create
  PATCH  /superadmin/staff/{id}           sa_staff.update
  DELETE /superadmin/staff/{id}           sa_staff.delete

Every write is audited (``audit_superadmin``: the actor is the
superadmin or the staff user, by name).
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.Core.Audit import audit_superadmin
from api.Core.Database import get_db
from api.Core.Responses import OkResponse
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Staff.Models import StaffRole
from api.Modules.Staff.Requests import (
    StaffAreasResponse, StaffCreateRequest, StaffListResponse,
    StaffRoleDetailResponse, StaffRoleListResponse, StaffRoleWriteRequest,
    StaffUpdateRequest,
)
from api.Modules.Staff.Services import (
    StaffError, areas_payload, create_role, create_staff, delete_role,
    delete_staff, get_role, get_staff, has_platform, is_superadmin,
    list_roles, list_staff, may_delete, member_counts, platform_user,
    require_platform, role_grants, role_members, role_store_grants,
    staff_grants, staff_store_grants, update_role, update_staff,
)
from api.Modules.Staff.Services.areas import grant_strings, store_areas
from api.Modules.Tenancy.Models import User

router = APIRouter()


def _parse_grants(grants: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for g in grants:
        area, _, action = str(g).partition(".")
        if not area or not action:
            raise StaffError(422, f"Unknown permission: {g}.")
        out.append((area, action))
    return out


def _mine_store(db: Session, actor: User) -> list[str]:
    """The Store boxes ``actor`` may hand out: every one for the
    superadmin, else their own role's Store tab."""
    own = staff_store_grants(db, actor)
    if own is None:
        return sorted(f"{r}.{a}" for r, actions in store_areas() for a in actions)
    return grant_strings(own)


def _names(db: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = db.query(User.id, User.full_name, User.username).filter(
        User.id.in_(ids),
    ).all()
    return {int(i): (full or user or "") for i, full, user in rows}


def _role_row(
    db: Session, actor: User, role: StaffRole, members: int,
    names: dict[int, str],
) -> dict[str, Any]:
    return {
        "id": int(role.id),
        "name": str(role.name),
        "grants": grant_strings(role_grants(role)),
        "store_grants": grant_strings(role_store_grants(role)),
        "members": members,
        "created_by_name": names.get(int(role.created_by), "")
        if role.created_by is not None else "",
        "can_delete": members == 0 and may_delete(db, actor, role.created_by),
        "is_mine": actor.staff_role_id == role.id,
    }


@router.get("/staff-areas", response_model=StaffAreasResponse)
def staff_areas_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    actor = platform_user(db, claims)
    return {
        "groups": areas_payload(),
        "mine": grant_strings(staff_grants(db, actor)),
        "store_areas": [
            {"area": r, "actions": list(actions)} for r, actions in store_areas()
        ],
        "mine_store": _mine_store(db, actor),
        "is_superadmin": is_superadmin(actor),
    }


@router.get("/staff-roles", response_model=StaffRoleListResponse)
def list_staff_roles_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    # The staff page's role picker reads this list too.
    if not (
        has_platform(db, claims, "sa_staff_roles", "read")
        or has_platform(db, claims, "sa_staff", "read")
    ):
        require_platform(db, claims, "sa_staff_roles", "read")
    actor = platform_user(db, claims)
    roles = list_roles(db)
    counts = member_counts(db)
    names = _names(db, {int(r.created_by) for r in roles if r.created_by is not None})
    return {
        "roles": [
            _role_row(db, actor, r, counts.get(int(r.id), 0), names) for r in roles
        ],
    }


@router.post(
    "/staff-roles", status_code=201, response_model=StaffRoleDetailResponse,
)
def create_staff_role_route(
    body: StaffRoleWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    actor = require_platform(db, claims, "sa_staff_roles", "create")
    role = create_role(
        db, actor, body.name, _parse_grants(body.grants),
        _parse_grants(body.store_grants or []),
    )
    given = grant_strings(role_grants(role)) + [
        f"store {g}" for g in grant_strings(role_store_grants(role))
    ]
    audit_superadmin(
        db, actor, action="staff_role_created", target_type="staff_role",
        target_id=str(role.id),
        details=f"{role.name}: " + (", ".join(given) or "nothing"),
    )
    db.commit()
    db.refresh(role)
    return {
        "role": _role_row(db, actor, role, 0, _names(db, {int(actor.id)})),
        "member_list": [],
    }


@router.get("/staff-roles/{role_id}", response_model=StaffRoleDetailResponse)
def get_staff_role_route(
    role_id: int,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    actor = require_platform(db, claims, "sa_staff_roles", "read")
    role = get_role(db, role_id)
    members = role_members(db, role_id)
    ids = {int(role.created_by)} if role.created_by is not None else set()
    return {
        "role": _role_row(db, actor, role, len(members), _names(db, ids)),
        "member_list": [
            {"id": int(u.id), "username": str(u.username), "full_name": u.full_name or ""}
            for u in members
        ],
    }


@router.put("/staff-roles/{role_id}", response_model=StaffRoleDetailResponse)
def update_staff_role_route(
    role_id: int,
    body: StaffRoleWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    actor = require_platform(db, claims, "sa_staff_roles", "update")
    role = get_role(db, role_id)
    old_name = str(role.name)
    added, removed = update_role(
        db, actor, role, body.name, _parse_grants(body.grants),
        None if body.store_grants is None else _parse_grants(body.store_grants),
    )
    parts = []
    if old_name != role.name:
        parts.append(f"renamed {old_name} → {role.name}")
    if added:
        parts.append("added " + ", ".join(grant_strings(added)))
    if removed:
        parts.append("removed " + ", ".join(grant_strings(removed)))
    audit_superadmin(
        db, actor, action="staff_role_updated", target_type="staff_role",
        target_id=str(role.id), details=f"{role.name}: " + ("; ".join(parts) or "no change"),
    )
    db.commit()
    return get_staff_role_route(role_id, db, claims)


@router.delete("/staff-roles/{role_id}", response_model=OkResponse)
def delete_staff_role_route(
    role_id: int,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    actor = require_platform(db, claims, "sa_staff_roles", "delete")
    name = delete_role(db, actor, get_role(db, role_id))
    audit_superadmin(
        db, actor, action="staff_role_deleted", target_type="staff_role",
        target_id=str(role_id), details=name,
    )
    db.commit()
    return {"ok": True}


def _staff_row(
    db: Session, actor: User, user: User, roles: dict[int, str],
    names: dict[int, str],
) -> dict[str, Any]:
    return {
        "id": int(user.id),
        "username": str(user.username),
        "full_name": user.full_name or "",
        "email": user.email or "",
        "phone": user.phone or "",
        "address": user.address or "",
        "is_active": bool(user.is_active),
        "role_id": int(user.staff_role_id) if user.staff_role_id is not None else None,
        "role_name": roles.get(int(user.staff_role_id), "")
        if user.staff_role_id is not None else "",
        "created_by_name": names.get(int(user.created_by_id), "")
        if user.created_by_id is not None else "",
        "last_login_at": user.last_login_at,
        "can_delete": has_delete(db, actor),
    }


def has_delete(db: Session, actor: User) -> bool:
    return "sa_staff.delete" in grant_strings(staff_grants(db, actor))


def _role_names(db: Session) -> dict[int, str]:
    return {int(r.id): str(r.name) for r in list_roles(db)}


@router.get("/staff", response_model=StaffListResponse)
def list_staff_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    actor = require_platform(db, claims, "sa_staff", "read")
    staff = list_staff(db, actor)
    names = _names(db, {int(u.created_by_id) for u in staff if u.created_by_id is not None})
    roles = _role_names(db)
    return {"staff": [_staff_row(db, actor, u, roles, names) for u in staff]}


@router.post("/staff", status_code=201, response_model=StaffListResponse)
def create_staff_route(
    body: StaffCreateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    actor = require_platform(db, claims, "sa_staff", "create")
    user = create_staff(
        db, actor, full_name=body.full_name, email=body.email,
        phone=body.phone, address=body.address,
        password=body.password, role_id=body.role_id,
    )
    roles = _role_names(db)
    audit_superadmin(
        db, actor, action="staff_created", target_type="staff",
        target_id=str(user.id),
        details=f"{user.username} ({roles.get(int(user.staff_role_id or 0), '')})",
    )
    db.commit()
    return list_staff_route(db, claims)


@router.patch("/staff/{user_id}", response_model=StaffListResponse)
def update_staff_route(
    user_id: int,
    body: StaffUpdateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    actor = require_platform(db, claims, "sa_staff", "update")
    target = get_staff(db, actor, user_id)
    changes = update_staff(
        db, actor, target, full_name=body.full_name, email=body.email,
        role_id=body.role_id, is_active=body.is_active, password=body.password,
        phone=body.phone, address=body.address,
    )
    if changes:
        audit_superadmin(
            db, actor, action="staff_updated", target_type="staff",
            target_id=str(target.id),
            details=f"{target.username}: " + ", ".join(changes),
        )
    db.commit()
    return list_staff_route(db, claims)


@router.delete("/staff/{user_id}", response_model=StaffListResponse)
def delete_staff_route(
    user_id: int,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    actor = require_platform(db, claims, "sa_staff", "delete")
    if int(user_id) == int(actor.id):
        raise HTTPException(status_code=403, detail="You cannot delete your own login.")
    target = get_staff(db, actor, user_id)
    names = delete_staff(db, actor, target)
    audit_superadmin(
        db, actor, action="staff_deleted", target_type="staff",
        target_id=str(user_id), details=", ".join(names),
    )
    db.commit()
    return list_staff_route(db, claims)


__all__ = ["router"]
