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
* A staff role holds only platform permissions (owner, 2026-12-07:
  "new role mein srif platform ki hi permission dikhe store ki nahi").
  A staff user signed in as a store login may do what that login may.
* Deleting a staff login also deletes the staff it made, down the
  chain. A login is marked deleted, never removed, so the audit log
  keeps its name; what they made moves to whoever deleted them.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy.orm import Session

from api.Core.Address import AddressError, set_address, update_address
from api.Core.Clock import utc_now
from api.Modules.Staff.Models import StaffRole, StaffRoleGrant
from api.Modules.Staff.Services.areas import (
    ALL_STAFF_GRANTS, READ, STAFF_AREAS, grant_strings, is_grant,
    with_implied_read,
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
    (None), else their own grants."""
    if is_superadmin(actor):
        return None
    return staff_grants(db, actor)


def _over_ceiling(
    grants: Iterable[tuple[str, str]], limit: set[tuple[str, str]] | None,
) -> list[str]:
    if limit is None:
        return []
    return grant_strings({g for g in grants if g not in limit})


ABOVE_YOU = (
    "This person's role has permissions you do not have, so you cannot "
    "change or delete their login. Ask someone who has those permissions."
)


def _login_grants(db: Session, user: User) -> set[tuple[str, str]]:
    """What a staff login's role allows, whether or not the login is
    switched on (a disabled login switched back on gets them again)."""
    if user.staff_role_id is None:
        return set()
    role = db.get(StaffRole, int(user.staff_role_id))
    return role_grants(role) if role is not None else set()


def may_manage(
    db: Session, actor: User, target: User,
    limit: set[tuple[str, str]] | None = None,
) -> bool:
    """A staff user changes or deletes only a login whose role fits
    inside their own (owner's ceiling rule): setting the password of
    someone with more power would hand that power to the actor. The
    superadmin manages every staff login."""
    if is_superadmin(actor):
        return True
    if limit is None:
        limit = ceiling(db, actor)
    return not _over_ceiling(_login_grants(db, target), limit)


def require_may_manage(db: Session, actor: User, target: User) -> None:
    if not may_manage(db, actor, target):
        raise StaffError(403, ABOVE_YOU)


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


def _assert_free_name(db: Session, name: str, role_id: int | None = None) -> None:
    q = db.query(StaffRole).filter(StaffRole.name.ilike(name))
    if role_id is not None:
        q = q.filter(StaffRole.id != role_id)
    if q.first() is not None:
        raise StaffError(409, "A staff role with this name already exists.")


def role_grants(role: StaffRole) -> set[tuple[str, str]]:
    """What the role allows. A stored row that is no longer a
    permission (an area or action since removed, e.g. the Feature
    flags page's view / create / delete, or the old Store tab's
    ``store:<resource>`` rows) is left out, so the editor never sends
    it back and a save is never refused for it; the next save drops
    it."""
    return {
        (str(g.area), str(g.action)) for g in role.grants
        if is_grant(str(g.area), str(g.action))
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
) -> StaffRole:
    clean = _clean_role_name(name)
    _assert_free_name(db, clean)
    wanted = _clean_grants(grants)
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
) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """Rename a role and set what it allows. A staff user changes
    only the boxes they hold themselves: the others stay exactly as
    they are, whatever was sent. Nobody edits the role they are in.
    Returns (added, removed)."""
    if not is_superadmin(actor) and actor.staff_role_id == role.id:
        raise StaffError(403, "You cannot change your own role.")
    if not may_edit_role(db, actor, role):
        raise StaffError(
            403, "People outside your team have this role, so you cannot "
            "change it. Ask the person above you.",
        )
    clean = _clean_role_name(name)
    _assert_free_name(db, clean, int(role.id))
    before = role_grants(role)
    wanted = _clean_grants(grants)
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


def may_edit_role(
    db: Session, actor: User, role: StaffRole,
    below: set[int] | None = None,
) -> bool:
    """A staff user edits a role only while everyone who has it is
    below them: changing a role changes what its people may do, so a
    role held by the actor's maker (or anyone beside or above them)
    is not theirs to change. Never their own role. The superadmin
    edits every role."""
    if is_superadmin(actor):
        return True
    if actor.staff_role_id == role.id:
        return False
    if below is None:
        below = staff_below(db, int(actor.id))
    return all(int(u.id) in below for u in role_members(db, int(role.id)))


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
    extra = _over_ceiling(role_grants(role), ceiling(db, actor))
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
    address_line2: str = "", city: str = "", state: str = "",
    zip_code: str = "",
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
            address=address, address_line2=address_line2, city=city,
            state=state, zip_code=zip_code,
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
        role=STAFF,
        store_id=None,
        is_active=True,
        staff_role_id=int(role.id),
        created_by_id=int(actor.id),
    )
    set_address(user, who.addr)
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
    address_line2: str | None = None, city: str | None = None,
    state: str | None = None, zip_code: str | None = None,
) -> list[str]:
    """Change a staff login the actor manages. Returns what changed,
    for the audit entry. A new password or switching the login off
    signs it out everywhere. A login whose role is above the actor's
    own permissions is not theirs to change (``may_manage``).

    A login that signs in with its email (its username IS the email,
    every login made since 2026-12-06) keeps doing so: changing the
    email changes the username with it."""
    require_may_manage(db, actor, target)
    changes: list[str] = []
    if full_name is not None and full_name.strip() != (target.full_name or ""):
        target.full_name = full_name.strip()
        changes.append("name")
    if email is not None:
        clean = _norm_email(email)
        if not clean:
            raise StaffError(422, "Give the staff login an email.")
        old = _norm_email(target.email or "")
        if clean != old:
            follows = bool(old) and str(target.username or "").lower() == old
            _assert_free_login(
                db, clean if follows else "", clean, int(target.id),
            )
            target.email = clean
            if follows:
                target.username = clean
                changes.append("email and sign-in name")
            else:
                changes.append("email")
    if phone is not None and phone.strip() != (target.phone or ""):
        from api.Modules.Auth.Services.identity import normalize_phone
        if phone.strip() and not normalize_phone(phone):
            raise StaffError(422, "Enter a valid phone number.")
        target.phone = phone.strip()
        changes.append("phone")
    try:
        if update_address(
            target, address=address, address_line2=address_line2,
            city=city, state=state, zip_code=zip_code,
        ):
            changes.append("address")
    except AddressError as e:
        raise HTTPException(
            status_code=422, detail={"field_errors": {e.field: e.message}},
        )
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


def staff_going_with(db: Session, target: User) -> list[User]:
    """The live staff logins deleted along with ``target`` (the staff
    below them, down the chain), by name."""
    below = staff_below(db, int(target.id))
    if not below:
        return []
    return (
        db.query(User).filter(User.id.in_(below))
        .order_by(User.full_name, User.username).all()
    )


def delete_staff(
    db: Session, actor: User, target: User,
) -> tuple[list[str], list[str]]:
    """Delete a staff login and every staff login below it. Each is
    marked deleted (signed out, name kept for the audit log, username
    and email freed); the roles, flags, templates, announcements and
    owner links they made move to ``actor``, and a role they made that
    nobody has any more goes too. Stores and their data are never
    touched. Returns (the deleted usernames, the deleted role names).

    A staff actor may not delete a login whose role is above their
    own permissions, nor take over (as its maker) a role that is: the
    whole chain is checked before anything changes."""
    gone_ids = {int(target.id)} | staff_below(db, int(target.id))
    gone = db.query(User).filter(User.id.in_(gone_ids)).all()
    if not is_superadmin(actor):
        limit = ceiling(db, actor)
        if not all(may_manage(db, actor, u, limit) for u in gone):
            raise StaffError(403, ABOVE_YOU)
        kept = [
            r for r in db.query(StaffRole)
            .filter(StaffRole.created_by.in_(gone_ids)).all()
            if any(int(m.id) not in gone_ids for m in role_members(db, int(r.id)))
        ]
        if any(_over_ceiling(role_grants(r), limit) for r in kept):
            raise StaffError(
                403, "Someone you would delete made a role with permissions "
                "you do not have. Ask someone who has those permissions.",
            )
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
    roles_gone = _hand_over(db, gone_ids, int(actor.id))
    return names, roles_gone


def _hand_over(db: Session, gone_ids: set[int], to_id: int) -> list[str]:
    """Move what the deleted staff made to ``to_id``; a role they made
    that nobody has any more is deleted. Returns the deleted roles'
    names, for the audit row."""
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
    deleted: list[str] = []
    for role in db.query(StaffRole).filter(StaffRole.created_by.in_(gone_ids)).all():
        if role_members(db, int(role.id)):
            role.created_by = to_id
        else:
            deleted.append(str(role.name))
            db.delete(role)
    db.flush()
    return sorted(deleted)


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
    "may_delete", "may_edit_role", "may_manage", "member_counts",
    "platform_user", "require_may_delete", "require_may_manage",
    "require_platform", "role_grants", "role_members", "staff_below",
    "staff_going_with",
    "staff_grants", "staff_permission_strings", "update_role", "update_staff",
]
