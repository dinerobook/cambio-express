"""Employee and Accountant are ordinary store roles (owner, 2026-12-08).

The owner: built-in roles are only the platform's Superadmin and the
store's Admin. Everything else at a store is a role the store (or the
superadmin, from the store page) made, edits and deletes when nobody
holds it: "superadmin aur admin ko chor k sare role CRUD ho sakte ha".
Access comes from the role's boxes, whatever it is called.

So every store starts with two saved roles, ``Employee`` and
``Accountant``, and the people who were an employee or an accountant
are moved into them ONCE, with exactly the access they had:

* ``Employee`` holds what the store's Employee row gives today
  (``_resolve_grants("employee", store)``: the store's own settings
  over the platform defaults). Every employee who followed that row
  (no saved role, no access of their own) is given it.
* ``Accountant`` holds the accountant's fixed set (Reports, each
  business's P&L and the Retail expenses, view only). Every accountant login becomes an
  ``employee`` login with that role; their route list is no longer
  needed because every store route asks a box (Auth INVARIANTS).
* Someone with access of their own ("Custom access") keeps it as it
  is; a store gives them a role when it likes.

Nobody is signed out. A role write here changes no one's boxes, so
no session is revoked; an accountant's next call with an old token
gets one 401 ("account type changed") and the app's silent refresh
mints a token with the new role.

A store that already has a role with the same name gets the
existing one only when its boxes are exactly the same; otherwise the
new role is called "Employee (standard)" / "Accountant (standard)",
so nobody is put into a role that gives them something else.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

MARKER = "store_roles:employee_accountant"

EMPLOYEE_NAME = "Employee"
ACCOUNTANT_NAME = "Accountant"


def _employee_grants(store_id: int) -> set[tuple[str, str]]:
    from api.Core.Permissions import _resolve_grants
    return set(_resolve_grants("employee", int(store_id)))


def _accountant_grants() -> set[tuple[str, str]]:
    from api.Core.Permissions import FIXED_ROLE_GRANTS
    return set(FIXED_ROLE_GRANTS["accountant"])


def _matrix(grants: set[tuple[str, str]]) -> dict[str, dict[str, bool]]:
    from api.Core.Permissions import RBAC_RESOURCES, actions_for
    return {
        resource: {
            action: (resource, action) in grants
            for action in actions_for(resource)
        }
        for resource in RBAC_RESOURCES
    }


def _role_grants(role: Any) -> set[tuple[str, str]]:
    return {(str(p.resource), str(p.action)) for p in role.permissions}


def _ensure_role(
    db: Session, store_id: int, name: str, grants: set[tuple[str, str]],
) -> Any:
    """The store's role called ``name`` when it gives exactly
    ``grants``; else a new role (``name``, or ``name (standard)`` when
    the name is taken by a role that gives something else)."""
    from api.Core.Permissions import actions_for
    from api.Modules.Admin.Services.roles import create_role
    from api.Modules.Tenancy.Models import StoreRole
    wanted = {
        (r, a) for r, a in grants if a in actions_for(r)
    }
    for candidate in (name, f"{name} (standard)"):
        existing = (
            db.query(StoreRole)
            .filter(
                StoreRole.store_id == store_id,
                func.lower(StoreRole.name) == candidate.lower(),
            )
            .first()
        )
        if existing is None:
            return create_role(
                db, store_id, name=candidate, matrix=_matrix(wanted),
                created_by=None,
            )
        if _role_grants(existing) == wanted:
            return existing
    # Both names taken by roles that give something else: a numbered
    # name, never a role that changes anyone's access.
    n = 2
    while True:
        candidate = f"{name} (standard {n})"
        clash = (
            db.query(StoreRole.id)
            .filter(
                StoreRole.store_id == store_id,
                func.lower(StoreRole.name) == candidate.lower(),
            )
            .first()
        )
        if clash is None:
            return create_role(
                db, store_id, name=candidate, matrix=_matrix(wanted),
                created_by=None,
            )
        n += 1


def seed_starter_roles(db: Session, store_id: int) -> tuple[Any, Any]:
    """Give a store its Employee and Accountant roles (a new store, or
    the one-time move below). Returns ``(employee, accountant)``."""
    employee = _ensure_role(
        db, int(store_id), EMPLOYEE_NAME, _employee_grants(int(store_id)),
    )
    accountant = _ensure_role(
        db, int(store_id), ACCOUNTANT_NAME, _accountant_grants(),
    )
    return employee, accountant


def default_employee_role(db: Session, store_id: int) -> Any:
    """The store's role called Employee, or None when it was renamed
    or deleted. A new login sent with no role gets it."""
    from api.Modules.Tenancy.Models import StoreRole
    return (
        db.query(StoreRole)
        .filter(
            StoreRole.store_id == int(store_id),
            func.lower(StoreRole.name) == EMPLOYEE_NAME.lower(),
        )
        .first()
    )


def _move_store(db: Session, store_id: int) -> tuple[int, int]:
    """Move one store's employees and accountants into the roles.
    Returns ``(employees moved, accountants moved)``."""
    from api.Core.Permissions import (
        set_user_permissions_bulk, user_has_custom_permissions,
    )
    from api.Modules.Admin.Services.roles import role_matrix
    from api.Modules.Tenancy.Models import User
    employee_role, accountant_role = seed_starter_roles(db, store_id)
    people = (
        db.query(User)
        .filter(
            User.store_id == store_id,
            User.deleted_at.is_(None),
            User.role.in_(("employee", "accountant")),
        )
        .order_by(User.id)
        .all()
    )
    overlays: dict[int, dict[str, dict[str, bool]]] = {}
    employees = accountants = 0
    for user in people:
        if user.role == "accountant":
            setattr(user, "role", "employee")
            setattr(user, "store_role_id", accountant_role.id)
            # A role is written as the person's own grid (Admin
            # Services/roles.py); the accountant's old rows, ignored
            # until now, are replaced by it.
            overlays[int(user.id)] = role_matrix(accountant_role)
            accountants += 1
        elif user.store_role_id is None and not user_has_custom_permissions(
            int(user.id), store_id,
        ):
            setattr(user, "store_role_id", employee_role.id)
            overlays[int(user.id)] = role_matrix(employee_role)
            employees += 1
    set_user_permissions_bulk(store_id, overlays, session=db)
    db.flush()
    return employees, accountants


def move_people_into_roles(
    session: Session, log: logging.Logger | None = None,
) -> bool:
    """Once per database: every store gets its Employee and
    Accountant roles and its people move into them. Returns True when
    it ran on this call."""
    from api.Core.Permissions import reload_policy
    from api.Modules.Superadmin.Models import get_setting, set_setting
    from api.Modules.Tenancy.Models import Store
    if get_setting(session, MARKER) == "1":
        return False
    reload_policy()
    employees = accountants = 0
    try:
        for (sid,) in session.query(Store.id).order_by(Store.id).all():
            e, a = _move_store(session, int(sid))
            employees += e
            accountants += a
        set_setting(session, MARKER, "1")  # commits it all together
    except Exception:
        session.rollback()
        raise
    reload_policy()
    (log or logging.getLogger("dinerobook")).info(
        "Store roles: %d employees moved into Employee, %d accountants "
        "into Accountant", employees, accountants,
    )
    return True


__all__ = [
    "ACCOUNTANT_NAME", "EMPLOYEE_NAME", "MARKER", "default_employee_role",
    "move_people_into_roles",
    "seed_starter_roles",
]
