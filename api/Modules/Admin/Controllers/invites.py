"""A store's invites, and the people from other stores who work there.

Mounted at ``/admin`` (``api/main.py``). The owner (2026-12-04,
2026-12-08): a store brings someone in by inviting their email with a
role; the person accepts (``Auth/Controllers/invites.py``). Rules in
``Auth/Services/invites.py``.

Every route asks a box (Users View / Add / Edit) and the rank rule:
an invite may hand out only a role at or below the inviter's rank and
only boxes they hold (``_require_assignable_role`` +
``_require_within_ceiling``), exactly like ``POST /admin/users``.
People from other stores are judged by what they hold HERE.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from sqlalchemy.orm import Session

from api.Core.Database import get_db
from api.Core.RateLimit import limiter as _rate_limiter
from api.Core.Responses import OkResponse
from api.Modules.Admin.Requests.invites import (
    InviteCreateRequest, MemberRoleRequest, StoreInviteListResponse,
    StoreInviteRow, StoreMemberListResponse, StoreMemberRow,
)
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services import resolve_store_scope
from api.Modules.Auth.Services.principal import (
    require_permission, revoke_refresh_tokens,
)

router = APIRouter()


def _name(user: Any) -> str:
    if user is None:
        return ""
    return str(user.full_name or user.username or f"#{user.id}")[:80]


def _iso(value: Any) -> str:
    return value.isoformat() if value is not None else ""


def role_names(db: Session, store_id: int) -> dict[int, str]:
    from api.Modules.Admin.Services.roles import list_roles
    return {int(r.id): str(r.name) for r in list_roles(db, store_id)}


def invite_row(
    db: Session, invite: Any, names: dict[int, str],
) -> StoreInviteRow:
    """One open invite as the store's list shows it; the superadmin's
    store page lists them the same way."""
    from api.Modules.Auth.Services.invites import inviter_label, status_of
    from api.Modules.Tenancy.Models import User
    inviter = (
        db.get(User, int(invite.invited_by))
        if invite.invited_by is not None else None
    )
    state = status_of(invite)
    return StoreInviteRow(
        id=int(invite.id), email=str(invite.email), role=str(invite.role),
        store_role_id=invite.store_role_id,
        role_name=(
            names.get(int(invite.store_role_id), "")
            if invite.store_role_id is not None else ""
        ),
        invited_by_name=inviter_label(inviter),
        created_at=_iso(invite.created_at),
        expires_at=_iso(invite.expires_at),
        status="expired" if state == "expired" else "pending",
        store_employee_id=invite.store_employee_id,
    )


def invite_http_error(exc: Any) -> HTTPException:
    """An ``InviteError`` / ``MemberError`` as the route's answer; a
    refusal tied to a form box names it (``field_errors``)."""
    field = getattr(exc, "field", None)
    if field:
        return HTTPException(
            status_code=exc.status,
            detail={"message": exc.message,
                    "field_errors": {field: exc.message}},
        )
    return HTTPException(status_code=exc.status, detail=exc.message)


def _require_role_allowed(
    db: Session, claims: dict[str, Any], store_id: int,
    role: str, store_role_id: int | None,
) -> None:
    """The rank rule for handing out ``role`` / the saved role."""
    from api.Modules.Admin.Controllers import (
        _require_assignable_role, _require_within_ceiling,
    )
    from api.Modules.Admin.Services.roles import (
        RoleNotFoundError, get_role, role_matrix,
    )
    _require_assignable_role(claims, role)
    if role == "admin":
        return
    if store_role_id is None:
        raise HTTPException(
            status_code=422,
            detail={"message": "Choose a role.",
                    "field_errors": {"role": "Choose a role."}},
        )
    try:
        saved = get_role(db, store_id, int(store_role_id))
    except RoleNotFoundError:
        raise HTTPException(status_code=404, detail="Role not found")
    _require_within_ceiling(claims, store_id, matrix=role_matrix(saved))


# ── Invites ──────────────────────────────────────────────────────


@router.get("/invites", response_model=StoreInviteListResponse)
def list_invites_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreInviteListResponse:
    """The store's open invites, expired ones included (the store
    sees them and invites again), newest first."""
    from api.Modules.Auth.Services.invites import pending_store_invites
    require_permission(claims, "users", "read")
    store_id = resolve_store_scope(claims)
    names = role_names(db, store_id)
    return StoreInviteListResponse(rows=[
        invite_row(db, i, names)
        for i in pending_store_invites(db, store_id)
    ])


@router.post("/invites", response_model=StoreInviteRow, status_code=201)
@_rate_limiter.limit("30/hour;100/day")
def create_invite_route(
    request: Request,
    body: InviteCreateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreInviteRow:
    """Invite an email with a role. The answer is the same whether or
    not the email already has a login (the store never learns that);
    a person already working here is a 409. A new invite to the same
    email replaces the open one."""
    from api.Core.Jobs import enqueue
    from api.Modules.Admin.Controllers import _audit_admin_action
    from api.Modules.Auth.Services.invites import InviteError, create_invite
    from api.Modules.Notifications.Services.store_invite import (
        send_store_invite_email,
    )
    require_permission(claims, "users", "create")
    store_id = resolve_store_scope(claims)
    _require_role_allowed(db, claims, store_id, body.role, body.store_role_id)
    sub = claims.get("sub")
    try:
        sent = create_invite(
            db, store_id=store_id, email=body.email, role=body.role,
            store_role_id=body.store_role_id,
            invited_by=int(sub) if sub is not None else None,
            store_employee_id=body.store_employee_id,
        )
    except InviteError as exc:
        raise invite_http_error(exc)
    names = role_names(db, store_id)
    row = invite_row(db, sent.invite, names)
    _audit_admin_action(
        db, claims=claims, action="invite_sent", target_type="invite",
        target_id=str(sent.invite.id), target_label=row.email,
        summary=(
            f"Invited {row.email} as "
            f"{row.role_name or 'Admin'}"
        ),
    )
    db.commit()
    try:
        enqueue(send_store_invite_email, int(sent.invite.id), sent.raw_token)
    except Exception:  # pragma: no cover — the invite stands; invite again
        import logging
        logging.getLogger(__name__).exception(
            "store invite %s: email not queued", sent.invite.id,
        )
    return row


@router.delete("/invites/{invite_id}", response_model=OkResponse)
def cancel_invite_route(
    invite_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Cancel an open invite: its link and its bell item stop."""
    from api.Modules.Admin.Controllers import _audit_admin_action
    from api.Modules.Auth.Services.invites import InviteError, cancel_invite
    require_permission(claims, "users", "create")
    store_id = resolve_store_scope(claims)
    try:
        invite = cancel_invite(db, store_id, invite_id)
    except InviteError as exc:
        raise invite_http_error(exc)
    _audit_admin_action(
        db, claims=claims, action="invite_cancelled", target_type="invite",
        target_id=str(invite.id), target_label=str(invite.email),
        summary=f"Cancelled the invite to {invite.email}",
    )
    db.commit()
    return OkResponse(ok=True)


# ── People from other stores ─────────────────────────────────────


def _member_or_404(db: Session, store_id: int, user_id: int) -> tuple[Any, Any]:
    from api.Modules.Auth.Services.members import member_row
    from api.Modules.Tenancy.Models import User
    row = member_row(db, int(user_id), int(store_id))
    user = db.get(User, int(user_id)) if row is not None else None
    if row is None or user is None or user.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Not found")
    return row, user


@router.get("/members", response_model=StoreMemberListResponse)
def list_members_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreMemberListResponse:
    """The people whose own store is elsewhere and who work here (an
    accepted invite), with the role they hold HERE."""
    from api.Modules.Admin.Controllers import _can_manage_member
    from api.Modules.Auth.Services.members import (
        store_admin_ids, store_member_rows,
    )
    require_permission(claims, "users", "read")
    store_id = resolve_store_scope(claims)
    names = role_names(db, store_id)
    admins = store_admin_ids(db, store_id)
    return StoreMemberListResponse(rows=[
        StoreMemberRow(
            user_id=int(u.id), name=_name(u), email=str(u.email or ""),
            role=str(m.role), store_role_id=m.store_role_id,
            role_name=(
                names.get(int(m.store_role_id), "")
                if m.store_role_id is not None else ""
            ),
            added_at=_iso(m.created_at),
            can_manage=_can_manage_member(claims, store_id, u, str(m.role)),
            is_last_admin=(admins == {int(u.id)}),
        )
        for m, u in store_member_rows(db, store_id)
    ])


def _require_member_change(
    db: Session, claims: dict[str, Any], store_id: int, user: Any,
    row: Any, *, leaves_admin: bool = True,
) -> None:
    """Rank on what they hold here; never yourself; never the store's
    last Admin (owner, 2026-12-04: only the superadmin can)."""
    from api.Modules.Admin.Controllers import _require_can_manage_member
    from api.Modules.Auth.Services.members import is_last_admin
    sub = claims.get("sub")
    if sub is not None and int(sub) == int(user.id):
        raise HTTPException(
            status_code=403, detail="You can't change your own access.",
        )
    _require_can_manage_member(claims, store_id, user, str(row.role))
    if (leaves_admin and str(row.role) == "admin"
            and is_last_admin(db, store_id, int(user.id))):
        raise HTTPException(
            status_code=409,
            detail="This is the store's only Admin. Make someone else "
                   "Admin first.",
        )


@router.patch("/members/{user_id}", response_model=OkResponse)
def change_member_role_route(
    body: MemberRoleRequest,
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Change what someone from another store holds here. Their
    sessions end (the token carries the old boxes); their own store's
    access is untouched."""
    from api.Modules.Admin.Controllers import _audit_admin_action
    from api.Modules.Admin.Services.roles import get_role
    from api.Modules.Auth.Services.members import MemberError, give_member_role
    require_permission(claims, "users", "update")
    store_id = resolve_store_scope(claims)
    row, user = _member_or_404(db, store_id, user_id)
    _require_member_change(
        db, claims, store_id, user, row, leaves_admin=body.role != "admin",
    )
    _require_role_allowed(db, claims, store_id, body.role, body.store_role_id)
    saved = (
        get_role(db, store_id, int(body.store_role_id))
        if body.role == "employee" and body.store_role_id is not None
        else None
    )
    try:
        give_member_role(db, row, role=body.role, saved_role=saved)
    except MemberError as exc:
        raise invite_http_error(exc)
    revoke_refresh_tokens(db, user_id=int(user.id))
    _audit_admin_action(
        db, claims=claims, action="member_role_changed",
        target_type="user", target_id=str(user.id), target_label=_name(user),
        summary=(
            f"{_name(user)} is now "
            f"{saved.name if saved is not None else 'Admin'} here"
        ),
    )
    db.commit()
    return OkResponse(ok=True)


@router.delete("/members/{user_id}", response_model=OkResponse)
def remove_member_route(
    user_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Take someone from another store off this store. Their own
    store and login stay; this store drops off their list."""
    from api.Modules.Admin.Controllers import _audit_admin_action
    from api.Modules.Auth.Services.members import remove_member
    require_permission(claims, "users", "update")
    store_id = resolve_store_scope(claims)
    row, user = _member_or_404(db, store_id, user_id)
    _require_member_change(db, claims, store_id, user, row)
    was_admin = str(row.role) == "admin"
    remove_member(db, row)
    _audit_admin_action(
        db, claims=claims, action="member_removed",
        target_type="user", target_id=str(user.id), target_label=_name(user),
        summary=(
            f"Removed {_name(user)} from this store"
            + (" (removed Admin)" if was_admin else "")
        ),
    )
    db.commit()
    return OkResponse(ok=True)
