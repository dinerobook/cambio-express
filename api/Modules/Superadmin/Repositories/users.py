"""User SQL helpers for superadmin endpoints.

The superadmin has cross-store visibility — these helpers cover
the patterns where simple ``db.get(User, id)`` isn't enough
(joins with Store for display, filters by role, bulk searches).
"""
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.Auth.Models import User


def list_users_in_store(
    db: Session, store_id: int,
) -> list[User]:
    """Every live User row pinned to a store, oldest first (matches
    the superadmin store-drill team column ordering). A deleted login
    is left out."""
    return (
        db.query(User)
          .filter(User.store_id == store_id, User.deleted_at.is_(None))
          .order_by(User.created_at)
          .all()
    )


def list_active_admins_for_store(
    db: Session, store_id: int,
) -> list[User]:
    """Active store admins — the recipients of an "email admin"
    superadmin action. Filters to ``role == 'admin'`` and
    ``is_active``; does NOT filter for email-non-empty (caller
    handles that since the empty case requires a 422 response)."""
    return (
        db.query(User)
          .filter(
              User.store_id == store_id,
              User.role == "admin",
              User.is_active == True,  # noqa: E712 — SQLAlchemy needs == True
          )
          .all()
    )


def user_search_filter(needle: str) -> Any:
    """What the superadmin's Users search matches (owner, 2026-12-08:
    "search mein jab search karu toh sari field se search ho"),
    case-insensitively, anywhere in the login's name, sign-in name,
    email, phone (also by digits), role, every address part and ZIP,
    and its store's name or slug; a number alone is also the login's
    number. Used with ``list_users_with_store_query`` (Store joined)."""
    from sqlalchemy import or_
    from api.Modules.Superadmin.Repositories.stores import (
        id_needle, phone_digits, phone_needle,
    )
    from api.Modules.Tenancy.Models import Store
    like = f"%{needle}%"
    cols = (
        User.full_name, User.username, User.email, User.phone, User.role,
        User.address, User.address_line2, User.city, User.state,
        User.zip_code, Store.name, Store.slug,
    )
    clauses: list[Any] = [c.ilike(like) for c in cols]
    digits = phone_needle(needle)
    if digits:
        clauses.append(User.login_phone.like(f"%{digits}%"))
        clauses.append(phone_digits(User.phone).like(f"%{digits}%"))
    number = id_needle(needle)
    if number is not None:
        clauses.append(User.id == number)
    return or_(*clauses)


def list_users_with_store_query(db: Session) -> Any:
    """Base Query for the cross-store user list — joins User to
    Store (outer, since superadmin/owners have no store_id) so
    the caller can ``.filter()`` + paginate as needed.

    Returns rows of ``(User, store_name)`` tuples — superadmin
    table displays both. Caller is responsible for filtering by
    search term + role + status and applying pagination via
    ``api.Core.Pagination.paginate``.

    Returns ``Any`` because the SQLAlchemy 1.x ``Query[Tuple[...]]``
    generics don't compose cleanly with the bound type expected by
    ``paginate()`` — the caller treats the result as a plain Query
    at runtime."""
    from api.Modules.Tenancy.Models import Store
    return (
        db.query(User, Store.name)
          .outerjoin(Store, User.store_id == Store.id)
          # Newest first; the id breaks a tie, so logins made in the
          # same second never swap pages (audit 2026-12-17 S9).
          .order_by(User.created_at.desc(), User.id.desc())
    )


def other_store_names(db: Session, user_ids: list[int]) -> dict[int, list[str]]:
    """The further stores each login works at (``StoreMember``), by
    name, for the Users list's Store column: a many-store login is
    listed under its own store, with these beside it."""
    if not user_ids:
        return {}
    from api.Modules.Tenancy.Models import Store, StoreMember
    out: dict[int, list[str]] = {}
    rows = (
        db.query(StoreMember.user_id, Store.name)
          .join(Store, Store.id == StoreMember.store_id)
          .filter(StoreMember.user_id.in_(user_ids))
          .order_by(Store.name, Store.id)
          .all()
    )
    for uid, name in rows:
        out.setdefault(int(uid), []).append(str(name or ""))
    return out
