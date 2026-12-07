"""Staff — Services: the gate every superadmin route asks, the
"downward only" reach, staff roles and staff logins.

The rules (owner, 2026-11-30; ``api/Modules/Staff/CLAUDE.md``):

* ONE superadmin. It has every power; nobody in the app can change
  or delete it.
* A staff login does only what its staff role allows
  (``require_platform``), checked live on every request.
* A staff user who may make roles or logins gives only what they
  hold themselves (``ceiling``).
* Delete reaches downward only: what the actor made, or the staff
  below them made (``may_delete``). Edit reaches every item, except
  logins: a staff user sees and manages only the staff below them.
* Nobody changes their own role or deletes their own login.
* Deleting a staff login also deletes the staff it made, down the
  chain. A login is marked deleted, never removed, so the audit log
  keeps its name; what they made moves to whoever deleted them.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy.orm import Session

from api.Core.Clock import utc_now
from api.Modules.Staff.Models import StaffRole, StaffRoleGrant
from api.Modules.Staff.Services.areas import (
    ALL_STAFF_GRANTS, READ, STAFF_AREAS, STORE_PREFIX, grant_strings, is_grant,
    is_store_grant, with_implied_read, with_implied_store_read,
)
from api.Modules.Tenancy.Models import User

SUPERADMIN = "superadmin"
STAFF = "staff"
PLATFORM_ROLES = (SUPERADMIN, STAFF)

MAX_ROLE_NAME = 60
NOT_ALLOWED = "You do not have permission to do this."


class StaffError(HTTPException):
    """A refusal with its status: 403 not allowed, 404 not found
    (or not yours to see), 409 in the way, 422 bad input."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(status_code=status_code, detail=detail)


# ── Who is asking ──────────────────────────────────────────────


def _subject(db: Session, claims: dict[str, Any]) -> User:
    sub = claims.get("sub")
    if sub is None:
        raise HTTPException(
            status_code=401, detail="JWT is missing the subject claim.",
        )
    user = db.get(User, int(sub))
    if user is None:
        raise HTTPException(
            status_code=401, detail="JWT subject does not resolve to a user.",
        )
    return user


def is_superadmin(user: User | None) -> bool:
    return bool(user is not None and user.role == SUPERADMIN)


def staff_grants(db: Session, user: User | None) -> set[tuple[str, str]]:
    """What a staff login may do, live from its role. Everything for
    the superadmin; nothing for anyone else, a disabled or deleted
    login, or a staff login with no role."""
    if user is None:
        return set()
    if user.role == SUPERADMIN:
        return set(ALL_STAFF_GRANTS)
    if (
        user.role != STAFF or not user.is_active
        or user.deleted_at is not None or user.staff_role_id is None
    ):
        return set()
    rows = (
        db.query(StaffRoleGrant.area, StaffRoleGrant.action)
        .filter(StaffRoleGrant.role_id == int(user.staff_role_id))
        .all()
    )
    return with_implied_read({
        (str(a), str(b)) for a, b in rows if is_grant(str(a), str(b))
    })


def _live_role_id(user: User | None) -> int | None:
    """The staff role of a live staff login, else None."""
    if (
        user is None or user.role != STAFF or not user.is_active
        or user.deleted_at is not None or user.staff_role_id is None
    ):
        return None
    return int(user.staff_role_id)


def staff_store_grants(
    db: Session, user: User | None,
) -> set[tuple[str, str]] | None:
    """The Store tab of a login's staff role, live: what they may do
    while signed in as a store login. None (no limit) for the
    superadmin; nothing for anyone else, a disabled or deleted login,
    or a staff login with no role."""
    if is_superadmin(user):
        return None
    role_id = _live_role_id(user)
    if role_id is None:
        return set()
    rows = (
        db.query(StaffRoleGrant.area, StaffRoleGrant.action)
        .filter(
            StaffRoleGrant.role_id == role_id,
            StaffRoleGrant.area.like(STORE_PREFIX + "%"),
        )
        .all()
    )
    out: set[tuple[str, str]] = set()
    for area, action in rows:
        resource = str(area)[len(STORE_PREFIX):]
        if is_store_grant(resource, str(action)):
            out.add((resource, str(action)))
    return with_implied_store_read(out)


def impersonation_store_limit(
    claims: dict[str, Any],
) -> frozenset[tuple[str, str]] | None:
    """What a staff user signed in as a store login may do there: the
    Store tab of their role, read live on every call, so unticking a
    box bites on the next request. None when the session is not a
    staff impersonation (the superadmin's sign-in has no limit)."""
    if claims.get("impersonator_role") != STAFF:
        return None
    by = claims.get("impersonated_by")
    if by is None:
        return frozenset()
    from api.Core.Database import SessionLocal
    db = SessionLocal()
    try:
        grants = staff_store_grants(db, db.get(User, int(by)))
    finally:
        db.close()
    # The claim says staff, so a None here (the row is now the
    # superadmin) never lifts the limit: refuse instead.
    return frozenset(grants or ())


def limit_store_permissions(
    claims: dict[str, Any], perms: Iterable[str],
) -> list[str]:
    """A session's permission list as the SPA should see it: during a
    staff impersonation, store permissions outside the Store tab are
    dropped; role markers (``store.admin`` ...) stay."""
    limit = impersonation_store_limit(claims)
    out = list(perms)
    if limit is None:
        return out
    from api.Core.Permissions import RBAC_RESOURCES
    kept = []
    for p in out:
        resource, _, action = p.partition(".")
        if resource in RBAC_RESOURCES and (resource, action) not in limit:
            continue
        kept.append(p)
    return kept


def staff_permission_strings(db: Session, user_id: int) -> list[str]:
    """A staff login's grants as session permissions
    (``sa_stores.read``)."""
    return grant_strings(staff_grants(db, db.get(User, user_id)))


def require_platform(
    db: Session, claims: dict[str, Any], area: str, action: str,
) -> User:
    """THE gate on every superadmin route: the superadmin, or a staff
    login whose role allows ``(area, action)``. Returns the caller's
    row for the audit entry. Checked against the database on every
    call, so taking a permission away bites on the next request."""
    assert is_grant(area, action), f"unknown staff permission {area}.{action}"
    role = claims.get("role")
    if role not in PLATFORM_ROLES:
        raise HTTPException(status_code=403, detail="Superadmin scope required.")
    user = _subject(db, claims)
    if user.role != role:
        raise HTTPException(status_code=403, detail="Superadmin scope required.")
    if role == SUPERADMIN:
        return user
    if (area, action) not in staff_grants(db, user):
        raise HTTPException(status_code=403, detail=NOT_ALLOWED)
    return user


def has_platform(
    db: Session, claims: dict[str, Any], area: str, action: str,
) -> bool:
    try:
        require_platform(db, claims, area, action)
    except HTTPException:
        return False
    return True


def platform_user(db: Session, claims: dict[str, Any]) -> User:
    """The superadmin or a staff login, whatever it may do. For the
    audit entry of a route whose gate has already run."""
    role = claims.get("role")
    if role not in PLATFORM_ROLES:
        raise HTTPException(status_code=403, detail="Superadmin scope required.")
    user = _subject(db, claims)
    if user.role != role:
        raise HTTPException(status_code=403, detail="Superadmin scope required.")
    return user


# ── Downward reach ─────────────────────────────────────────────


def staff_below(db: Session, actor_id: int) -> set[int]:
    """Every live staff login made by ``actor_id`` or by one of the
    staff below them, down the whole chain. Never the actor."""
    found: set[int] = set()
    frontier = {actor_id}
    while frontier:
        rows = (
            db.query(User.id)
            .filter(
                User.role == STAFF,
                User.deleted_at.is_(None),
                User.created_by_id.in_(frontier),
            )
            .all()
        )
        nxt = {int(r[0]) for r in rows} - found - {actor_id}
        found |= nxt
        frontier = nxt
    return found


def may_delete(db: Session, actor: User, created_by: int | None) -> bool:
    """Delete reaches downward only: the superadmin deletes anything;
    a staff user what they made or the staff below them made. A thing
    with no maker recorded counts as the superadmin's."""
    if is_superadmin(actor):
        return True
    if created_by is None:
        return False
    return int(created_by) == int(actor.id) or int(created_by) in staff_below(
        db, int(actor.id),
    )


def require_may_delete(db: Session, actor: User, created_by: int | None) -> None:
    if not may_delete(db, actor, created_by):
        raise StaffError(
            403,
            "You can delete only what you or the staff you made created.",
        )


def ceiling(db: Session, actor: User) -> set[tuple[str, str]] | None:
    """What ``actor`` may hand out: everything for the superadmin
    (None), else their own grants: Platform boxes as they are, Store
    boxes as ``("store:<resource>", action)``."""
    if is_superadmin(actor):
        return None
    return staff_grants(db, actor) | _as_store_rows(
        staff_store_grants(db, actor) or set(),
    )


def _as_store_rows(grants: Iterable[tuple[str, str]]) -> set[tuple[str, str]]:
    return {(STORE_PREFIX + r, a) for r, a in grants}


def _over_ceiling(
    grants: Iterable[tuple[str, str]], limit: set[tuple[str, str]] | None,
) -> list[str]:
    if limit is None:
        return []
    return grant_strings({g for g in grants if g not in limit})


# ── Staff roles ────────────────────────────────────────────────


def _clean_role_name(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(name or "")).strip()
    if not cleaned:
        raise StaffError(422, "Give the role a name.")
    if len(cleaned) > MAX_ROLE_NAME:
        raise StaffError(422, f"Keep the name to {MAX_ROLE_NAME} characters.")
    return cleaned


def _clean_grants(grants: Iterable[tuple[str, str]]) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for area, action in grants:
        if not is_grant(area, action):
            raise StaffError(422, f"Unknown permission: {area}.{action}.")
        out.add((area, action))
    return with_implied_read(out)


def _clean_store_grants(
    grants: Iterable[tuple[str, str]],
) -> set[tuple[str, str]]:
    """Store tab boxes, checked against the store permission list and
    stored as ``("store:<resource>", action)`` rows."""
    out: set[tuple[str, str]] = set()
    for resource, action in grants:
        if not is_store_grant(resource, action):
            raise StaffError(
                422, f"Unknown store permission: {resource}.{action}.",
            )
        out.add((resource, action))
    return _as_store_rows(with_implied_store_read(out))


def _assert_free_name(db: Session, name: str, role_id: int | None = None) -> None:
    q = db.query(StaffRole).filter(StaffRole.name.ilike(name))
    if role_id is not None:
        q = q.filter(StaffRole.id != role_id)
    if q.first() is not None:
        raise StaffError(409, "A staff role with this name already exists.")


def _role_rows(role: StaffRole) -> set[tuple[str, str]]:
    """Every box on a role, both tabs (store ones prefixed)."""
    return {(str(g.area), str(g.action)) for g in role.grants}


def role_grants(role: StaffRole) -> set[tuple[str, str]]:
    """The role's Platform tab. A stored box that is no longer a
    permission (an area or action since removed, e.g. the Feature
    flags page's view / create / delete) is left out, so the editor
    never sends it back and a save is never refused for it."""
    return {
        g for g in _role_rows(role)
        if not g[0].startswith(STORE_PREFIX) and is_grant(*g)
    }


def role_store_grants(role: StaffRole) -> set[tuple[str, str]]:
    """The role's Store tab, as ``(resource, action)``."""
    return {
        (a[len(STORE_PREFIX):], b) for a, b in _role_rows(role)
        if a.startswith(STORE_PREFIX)
    }


def get_role(db: Session, role_id: int) -> StaffRole:
    role = db.get(StaffRole, role_id)
    if role is None:
        raise StaffError(404, "Staff role not found.")
    return role


def role_members(db: Session, role_id: int) -> list[User]:
    return (
        db.query(User)
        .filter(
            User.role == STAFF, User.staff_role_id == role_id,
            User.deleted_at.is_(None),
        )
        .order_by(User.full_name, User.username)
        .all()
    )


def list_roles(db: Session) -> list[StaffRole]:
    return db.query(StaffRole).order_by(StaffRole.name).all()


def member_counts(db: Session) -> dict[int, int]:
    from sqlalchemy import func
    rows = (
        db.query(User.staff_role_id, func.count(User.id))
        .filter(
            User.role == STAFF, User.staff_role_id.isnot(None),
            User.deleted_at.is_(None),
        )
        .group_by(User.staff_role_id)
        .all()
    )
    return {int(r): int(n) for r, n in rows}


def _set_grants(role: StaffRole, grants: set[tuple[str, str]]) -> None:
    keep = {(g.area, g.action): g for g in role.grants}
    for key, row in list(keep.items()):
        if key not in grants:
            role.grants.remove(row)
    for area, action in sorted(grants - set(keep)):
        role.grants.append(StaffRoleGrant(area=area, action=action))


def create_role(
    db: Session, actor: User, name: str, grants: Iterable[tuple[str, str]],
    store_grants: Iterable[tuple[str, str]] = (),
) -> StaffRole:
    clean = _clean_role_name(name)
    _assert_free_name(db, clean)
    wanted = _clean_grants(grants) | _clean_store_grants(store_grants)
    extra = _over_ceiling(wanted, ceiling(db, actor))
    if extra:
        raise StaffError(
            403, "You can give only permissions you have: " + ", ".join(extra),
        )
    role = StaffRole(name=clean, created_by=int(actor.id))
    _set_grants(role, wanted)
    db.add(role)
    db.flush()
    return role


def update_role(
    db: Session, actor: User, role: StaffRole, name: str,
    grants: Iterable[tuple[str, str]],
    store_grants: Iterable[tuple[str, str]] | None = None,
) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """Rename a role and set what it allows, on both tabs. A staff
    user changes only the boxes they hold themselves: the others stay
    exactly as they are, whatever was sent. Nobody edits the role
    they are in. ``store_grants`` None leaves the Store tab as it is
    (a caller that never sent it). Returns (added, removed), Store
    boxes as ``("store:<resource>", action)``."""
    if not is_superadmin(actor) and actor.staff_role_id == role.id:
        raise StaffError(403, "You cannot change your own role.")
    clean = _clean_role_name(name)
    _assert_free_name(db, clean, int(role.id))
    before = _role_rows(role)
    store_wanted = (
        _as_store_rows(role_store_grants(role)) if store_grants is None
        else _clean_store_grants(store_grants)
    )
    wanted = _clean_grants(grants) | store_wanted
    limit = ceiling(db, actor)
    if limit is not None:
        outside_before = before - limit
        outside_wanted = wanted - limit
        if outside_wanted - outside_before:
            raise StaffError(
                403, "You can give only permissions you have: "
                + ", ".join(grant_strings(outside_wanted - outside_before)),
            )
        wanted = (wanted & limit) | outside_before
    role.name = clean
    _set_grants(role, wanted)
    role.updated_at = utc_now()
    db.flush()
    return wanted - before, before - wanted


def delete_role(db: Session, actor: User, role: StaffRole) -> str:
    require_may_delete(db, actor, role.created_by)
    if role_members(db, int(role.id)):
        raise StaffError(
            409, "People still have this role. Give them another role first.",
        )
    name = str(role.name)
    db.delete(role)
    db.flush()
    return name


# ── Staff logins ───────────────────────────────────────────────


def _norm_email(email: str) -> str:
    return str(email or "").strip().lower()


def list_staff(db: Session, actor: User) -> list[User]:
    """The staff logins ``actor`` may see: every one for the
    superadmin, else the staff below them (never themselves, never
    the staff above or beside them)."""
    q = db.query(User).filter(User.role == STAFF, User.deleted_at.is_(None))
    if not is_superadmin(actor):
        below = staff_below(db, int(actor.id))
        if not below:
            return []
        q = q.filter(User.id.in_(below))
    return q.order_by(User.full_name, User.username).all()


def get_staff(db: Session, actor: User, user_id: int) -> User:
    """A staff login ``actor`` may manage, or 404: one outside their
    reach does not exist for them."""
    user = db.get(User, user_id)
    if (
        user is None or user.role != STAFF or user.deleted_at is not None
        or int(user.id) == int(actor.id)
    ):
        raise StaffError(404, "Staff login not found.")
    if not is_superadmin(actor) and int(user.id) not in staff_below(
        db, int(actor.id),
    ):
        raise StaffError(404, "Staff login not found.")
    return user


def _assignable_role(db: Session, actor: User, role_id: int) -> StaffRole:
    role = get_role(db, role_id)
    extra = _over_ceiling(_role_rows(role), ceiling(db, actor))
    if extra:
        raise StaffError(
            403, "That role has permissions you do not have: " + ", ".join(extra),
        )
    return role


def _assert_free_login(
    db: Session, username: str, email: str, user_id: int | None = None,
) -> None:
    """A username is unique across the whole platform (sign-in finds
    a login by it), and a staff login's email is never another
    login's: a staff person who also owns a store signs in there
    with a different email (owner, 2026-11-30)."""
    from sqlalchemy import func
    if username:
        q = db.query(User.id).filter(func.lower(User.username) == username.lower())
        if user_id is not None:
            q = q.filter(User.id != user_id)
        if q.first() is not None:
            raise StaffError(409, "Username is already taken.")
    if email:
        q = db.query(User.id).filter(
            func.lower(User.email) == email, User.deleted_at.is_(None),
        )
        if user_id is not None:
            q = q.filter(User.id != user_id)
        if q.first() is not None:
            raise StaffError(
                409, "Another login already uses this email. "
                "Use a different email for a staff login.",
            )


def create_staff(
    db: Session, actor: User, *, full_name: str, email: str,
    password: str, role_id: int, phone: str = "", address: str = "",
) -> User:
    """A staff login with the five fields every new login has (owner,
    2026-12-06): it signs in with its email."""
    from api.Modules.Auth.Services.new_login import (
        NewLoginError, clean_new_login,
    )
    role = _assignable_role(db, actor, role_id)
    try:
        who = clean_new_login(
            db, full_name=full_name, email=email, phone=phone,
            address=address,
        )
    except NewLoginError as e:
        raise HTTPException(
            status_code=e.status, detail={"field_errors": {e.field: e.message}},
        )
    _assert_free_login(db, who.email, who.email)
    user = User(
        username=who.email,
        full_name=who.full_name,
        email=who.email,
        phone=who.phone,
        address=who.address,
        role=STAFF,
        store_id=None,
        is_active=True,
        staff_role_id=int(role.id),
        created_by_id=int(actor.id),
    )
    user.set_password(password)
    db.add(user)
    db.flush()
    return user


def _end_sessions(db: Session, user_id: int) -> int:
    from api.Modules.Auth.Services.principal import revoke_refresh_tokens
    return int(revoke_refresh_tokens(db, user_id=user_id) or 0)


def update_staff(
    db: Session, actor: User, target: User, *, full_name: str | None = None,
    email: str | None = None, role_id: int | None = None,
    is_active: bool | None = None, password: str | None = None,
    phone: str | None = None, address: str | None = None,
) -> list[str]:
    """Change a staff login the actor manages. Returns what changed,
    for the audit entry. A new password or switching the login off
    signs it out everywhere."""
    changes: list[str] = []
    if full_name is not None and full_name.strip() != (target.full_name or ""):
        target.full_name = full_name.strip()
        changes.append("name")
    if email is not None:
        clean = _norm_email(email)
        if not clean:
            raise StaffError(422, "Give the staff login an email.")
        if clean != _norm_email(target.email or ""):
            _assert_free_login(db, "", clean, int(target.id))
            target.email = clean
            changes.append("email")
    if phone is not None and phone.strip() != (target.phone or ""):
        from api.Modules.Auth.Services.identity import normalize_phone
        if phone.strip() and not normalize_phone(phone):
            raise StaffError(422, "Enter a valid phone number.")
        target.phone = phone.strip()
        changes.append("phone")
    if address is not None and address.strip() != (target.address or ""):
        target.address = address.strip()
        changes.append("address")
    if role_id is not None and role_id != target.staff_role_id:
        role = _assignable_role(db, actor, role_id)
        target.staff_role_id = int(role.id)
        changes.append(f"role → {role.name}")
    sign_out = False
    if is_active is not None and bool(is_active) != bool(target.is_active):
        target.is_active = bool(is_active)
        changes.append("enabled" if is_active else "disabled")
        sign_out = sign_out or not is_active
    if password:
        target.set_password(password)
        changes.append("password")
        sign_out = True
    if sign_out:
        _end_sessions(db, int(target.id))
    db.flush()
    return changes


def delete_staff(db: Session, actor: User, target: User) -> list[str]:
    """Delete a staff login and every staff login below it. Each is
    marked deleted (signed out, name kept for the audit log, username
    and email freed); the roles, flags, templates, announcements and
    owner links they made move to ``actor``, and a role they made that
    nobody has any more goes too. Stores and their data are never
    touched. Returns the deleted usernames."""
    gone_ids = {int(target.id)} | staff_below(db, int(target.id))
    gone = db.query(User).filter(User.id.in_(gone_ids)).all()
    names: list[str] = []
    now = utc_now()
    for user in gone:
        names.append(str(user.username))
        _end_sessions(db, int(user.id))
        user.is_active = False
        user.deleted_at = now
        user.staff_role_id = None
        user.email = ""
        user.username = f"{user.username}~deleted~{user.id}"[:80]
    db.flush()
    _hand_over(db, gone_ids, int(actor.id))
    return names


def _hand_over(db: Session, gone_ids: set[int], to_id: int) -> None:
    from api.Modules.Announcements.Models import Announcement
    from api.Modules.BankSync.Models import BankRuleTemplate
    from api.Modules.Billing.Models import FeatureFlag
    from api.Modules.Tenancy.Models import StoreOwnerLink

    for model in (Announcement, BankRuleTemplate, FeatureFlag, StoreOwnerLink):
        (
            db.query(model)
            .filter(model.created_by.in_(gone_ids))
            .update({model.created_by: to_id}, synchronize_session=False)
        )
    for role in db.query(StaffRole).filter(StaffRole.created_by.in_(gone_ids)).all():
        if role_members(db, int(role.id)):
            role.created_by = to_id
        else:
            db.delete(role)
    db.flush()


def areas_payload() -> list[dict[str, Any]]:
    from api.Modules.Staff.Services.areas import STAFF_AREA_GROUPS
    return [
        {
            "group": group,
            "areas": [
                {"area": area, "actions": list(actions)} for area, actions in areas
            ],
        }
        for group, areas in STAFF_AREA_GROUPS
    ]


__all__ = [
    "NOT_ALLOWED", "PLATFORM_ROLES", "READ", "STAFF", "STAFF_AREAS",
    "SUPERADMIN", "StaffError", "areas_payload", "ceiling", "create_role",
    "create_staff", "delete_role", "delete_staff", "get_role", "get_staff",
    "has_platform", "is_superadmin", "list_roles", "list_staff",
    "may_delete", "member_counts", "platform_user", "require_may_delete",
    "require_platform", "role_grants", "role_members", "role_store_grants",
    "impersonation_store_limit", "limit_store_permissions",
    "staff_store_grants", "staff_below",
    "staff_grants", "staff_permission_strings", "update_role", "update_staff",
]
