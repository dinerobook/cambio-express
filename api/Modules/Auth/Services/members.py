"""Store members — one login, more than one store.

The owner (2026-12-04): a person who works at store A can work at
store B too, two or three jobs, with one login and a role at each.

How it is stored (``tenancy_store_member``, model ``StoreMember``):

* A person's OWN store is unchanged: ``User.store_id`` with
  ``User.role``. A one-store login works exactly as before and has no
  member row.
* Each further store is one member row with the role the person has
  THERE (``admin`` or ``employee``).

The rules (``api/Modules/Auth/INVARIANTS.md``, "Store members"):

* **Who can be a member.** An active store login whose own role is
  ``admin`` or ``employee``. Accountants keep their linked logins,
  platform logins have no store.
* **Who adds one.** The superadmin (or staff with ``sa_users``
  update), from the store's page, never the store itself (for now).
  No approval: the owner's call for a superadmin add.
* **The token.** ``/auth/switch-store`` mints a token for the member
  store with the role there (``role_at_store``). The live principal
  checks the row on every request: a token for a store the person is
  no longer a member of, or with a role they no longer hold there, is
  a 401 on its next call.
* **Removing a row** therefore ends that store's sessions at once and
  leaves the person's own store untouched.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

# Roles a person may hold at a further store, and the own-store roles
# that may hold one.
MEMBER_ROLES: tuple[str, ...] = ("admin", "employee")


class MemberError(Exception):
    """A refused member change: ``status`` is the HTTP code."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def member_row(db: Session, user_id: int, store_id: int) -> Any:
    """The member row for ``(user_id, store_id)``, or None."""
    from api.Modules.Tenancy.Models import StoreMember
    return (
        db.query(StoreMember)
          .filter(StoreMember.user_id == int(user_id),
                  StoreMember.store_id == int(store_id))
          .first()
    )


def can_be_member(user: Any) -> bool:
    """True for an active store login whose own role may also work
    at a further store."""
    return (
        user is not None
        and bool(getattr(user, "is_active", False))
        and getattr(user, "store_id", None) is not None
        and (getattr(user, "role", "") or "") in MEMBER_ROLES
    )


def role_at_store(db: Session, user: Any, store_id: Any) -> str | None:
    """The role ``user`` holds at ``store_id``: their own role at
    their own store, the member row's role at a further store, None
    anywhere else."""
    sid = _int_or_none(store_id)
    if user is None or sid is None:
        return None
    if _int_or_none(getattr(user, "store_id", None)) == sid:
        return str(getattr(user, "role", "") or "")
    if not can_be_member(user):
        return None
    row = member_row(db, int(user.id), sid)
    return str(row.role) if row is not None else None


def member_store_ids(db: Session, user_id: int) -> list[int]:
    """The further stores ``user_id`` is a member of (not their own)."""
    from api.Modules.Tenancy.Models import StoreMember
    return [
        int(sid) for (sid,) in
        db.query(StoreMember.store_id)
          .filter(StoreMember.user_id == int(user_id))
          .all()
    ]


def user_store_ids(db: Session, user: Any) -> list[int]:
    """Every store this person may enter: their own first, then the
    further ones. Empty for a store-less login."""
    own = _int_or_none(getattr(user, "store_id", None))
    if own is None:
        return []
    ids = [own]
    if can_be_member(user):
        ids += [s for s in member_store_ids(db, int(user.id)) if s != own]
    return ids


def sign_in_store(db: Session, user: Any) -> tuple[int | None, str]:
    """``(store_id, role)`` a sign-in or refresh lands on.

    The person's own store when it is open. When the superadmin has
    disabled it (a subscription that ended) but the person works at
    another store that is open, the first such store (lowest id) with
    the role they hold there: one closed store never locks them out
    of the others (owner, 2026-12-04). A store-less login, or one with
    no open store at all, gets its own store back; the disabled-store
    rule (``store_access``) then refuses it."""
    from api.Modules.Auth.Services.store_access import store_id_is_disabled
    own = _int_or_none(getattr(user, "store_id", None))
    role = str(getattr(user, "role", "") or "")
    if own is None or not store_id_is_disabled(db, own):
        return own, role
    if can_be_member(user):
        from api.Modules.Tenancy.Models import StoreMember
        rows = (
            db.query(StoreMember)
            .filter(StoreMember.user_id == int(user.id))
            .order_by(StoreMember.store_id)
            .all()
        )
        for row in rows:
            if not store_id_is_disabled(db, int(row.store_id)):
                return int(row.store_id), str(row.role)
    return own, role


def store_admin_ids(db: Session, store_id: int) -> set[int]:
    """The active Admins of a store: its own admin logins plus the
    people who are Admin there from another store."""
    from api.Modules.Tenancy.Models import StoreMember, User
    own = {
        int(r[0]) for r in db.query(User.id).filter(
            User.store_id == int(store_id), User.role == "admin",
            User.is_active.isnot(False),
        ).all()
    }
    members = {
        int(r[0]) for r in db.query(StoreMember.user_id)
        .join(User, User.id == StoreMember.user_id)
        .filter(
            StoreMember.store_id == int(store_id),
            StoreMember.role == "admin",
            User.is_active.isnot(False),
        ).all()
    }
    return own | members


def is_last_admin(db: Session, store_id: int, user_id: int) -> bool:
    """True when ``user_id`` is the only active Admin of the store.
    Only the platform may remove that person (owner, 2026-12-04)."""
    return store_admin_ids(db, store_id) == {int(user_id)}


def add_member(
    db: Session, user: Any, store_id: int, role: str, *,
    added_by: int | None,
) -> Any:
    """Add ``user`` to ``store_id`` with ``role``. Flushes, does not
    commit. Refuses (``MemberError``) a login that cannot be a
    member, the person's own store, a store they are already in, an
    unknown store or role."""
    from api.Modules.Tenancy.Models import Store, StoreMember
    if role not in MEMBER_ROLES:
        raise MemberError(422, "Role must be 'admin' or 'employee'.")
    if not can_be_member(user):
        raise MemberError(
            422,
            "Only an active admin or employee login of a store can "
            "work at another store.",
        )
    if db.get(Store, int(store_id)) is None:
        raise MemberError(404, "Store not found")
    if int(user.store_id) == int(store_id):
        raise MemberError(409, "This is the person's own store.")
    if member_row(db, int(user.id), int(store_id)) is not None:
        raise MemberError(409, "This person already works at this store.")
    row = StoreMember(
        user_id=int(user.id), store_id=int(store_id), role=role,
        added_by=added_by,
    )
    db.add(row)
    db.flush()
    return row


def set_member_role(db: Session, row: Any, role: str) -> None:
    """Change the role on an existing member row. Flushes. Made an
    Admin there, the person's saved role and grid at that store go
    (the Admin follows the store's modules)."""
    if role not in MEMBER_ROLES:
        raise MemberError(422, "Role must be 'admin' or 'employee'.")
    row.role = role
    if role == "admin":
        _clear_member_access(db, row)
    db.flush()


def _clear_member_access(db: Session, row: Any) -> None:
    from api.Core.Permissions import clear_user_permissions
    row.store_role_id = None
    clear_user_permissions(
        int(row.store_id), int(row.user_id), session=db,
    )


def give_member_role(
    db: Session, row: Any, *, role: str, saved_role: Any,
) -> None:
    """Set what the person holds at the member row's store: Admin
    (no saved role, no grid), or an employee holding ``saved_role``,
    whose boxes become their overlay in that store's domain only.
    Their own store is untouched. Flushes; a change for someone
    already signed in there is a security write, so the caller
    revokes their sessions."""
    if role not in MEMBER_ROLES:
        raise MemberError(422, "Role must be 'admin' or 'employee'.")
    row.role = role
    if role == "admin":
        _clear_member_access(db, row)
    else:
        if saved_role is None:
            raise MemberError(422, "Choose a role.")
        from api.Modules.Admin.Services.roles import role_matrix
        from api.Core.Permissions import set_user_permissions
        row.store_role_id = int(saved_role.id)
        set_user_permissions(
            int(row.store_id), int(row.user_id), role_matrix(saved_role),
            session=db,
        )
    db.flush()


def store_member_rows(db: Session, store_id: int) -> list[Any]:
    """The people from other stores who work at ``store_id``, as
    ``(StoreMember, User)`` pairs, by name."""
    from api.Modules.Tenancy.Models import StoreMember, User
    return [
        (m, u) for m, u in
        db.query(StoreMember, User)
        .join(User, User.id == StoreMember.user_id)
        .filter(StoreMember.store_id == int(store_id),
                User.deleted_at.is_(None))
        .order_by(User.full_name.asc(), User.id.asc())
        .all()
    ]


def remove_member(db: Session, row: Any) -> None:
    """Delete a member row and the person's grid at that store.
    Flushes, does not commit. The person's sessions at that store end
    on their next call (live principal); their own store is
    untouched."""
    from api.Core.Permissions import clear_user_permissions
    clear_user_permissions(int(row.store_id), int(row.user_id), session=db)
    db.delete(row)
    db.flush()


__all__ = [
    "MEMBER_ROLES", "MemberError", "add_member", "can_be_member",
    "is_last_admin", "member_row", "member_store_ids", "remove_member",
    "role_at_store", "set_member_role", "sign_in_store",
    "store_admin_ids", "user_store_ids", "give_member_role", "store_member_rows",
]
