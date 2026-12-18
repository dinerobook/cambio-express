"""Store SQL helpers for superadmin platform-level endpoints.

The superadmin frequently looks up stores by id, slug, or in bulk.
These helpers wrap the most common patterns. Note: ``db.get(Store, id)``
is already a one-liner — we only re-export when the wrapper adds
context (e.g., ordering, plan-filtering, name-only fetch).
"""
import re
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Query, Session
from sqlalchemy.sql.elements import ColumnElement

from api.Core.Sorting import order_by_slug
from api.Modules.Tenancy.Models import Store, StoreMember, User

# Column slugs the stores list sorts by (``?sort=``); anything else =
# newest store first.
STORE_SORT_COLUMNS: dict[str, Any] = {
    "name":    Store.name,
    "plan":    Store.plan,
    "status":  Store.is_active,
    "created": Store.created_at,
}


def list_all_stores(db: Session) -> list[Store]:
    """Every store, no filter. Caller decides ordering as needed."""
    return db.query(Store).all()


def list_all_stores_newest_first(db: Session) -> list[Store]:
    """All stores sorted by ``created_at`` desc — the canonical
    superadmin ``/stores`` page order."""
    return db.query(Store).order_by(Store.created_at.desc()).all()


def phone_digits(col: Any) -> Any:
    """A phone column with its usual punctuation taken out, in SQL
    that SQLite and Postgres both run (a stored phone keeps whatever
    the person typed: "(555) 123-4567")."""
    for ch in ("(", ")", "-", " ", ".", "+"):
        col = func.replace(col, ch, "")
    return col


def phone_needle(needle: str) -> str | None:
    """The digits to look for when the search looks like (part of) a
    phone number, with a leading +1 dropped the way a login's phone is
    stored (``normalize_phone``); None when it does not, or has fewer
    than 3 digits."""
    if not re.fullmatch(r"[0-9\s().+-]+", needle):
        return None
    digits = re.sub(r"[^0-9]", "", needle)
    if needle.lstrip().startswith("+1") or (
        len(digits) == 11 and digits.startswith("1")
    ):
        digits = digits[1:]
    return digits if len(digits) >= 3 else None


def id_needle(needle: str) -> int | None:
    """A search of 1 to 9 plain digits is also a record's number."""
    return int(needle) if re.fullmatch(r"[0-9]{1,9}", needle) else None


def store_search_filter(needle: str) -> "ColumnElement[bool]":
    """What the superadmin's Stores search matches (owner, 2026-12-07:
    "address se bhi search honga ... zip ho k kuch bhi store email
    phone jo important ho aur support wala easily nikal le"),
    case-insensitively, anywhere in:

    * the store: its number (exact), name, slug, email, phone, every
      address part (line 1, line 2, city, state, ZIP), legal name,
      legal address and Stripe customer id;
    * any login of the store, its own or a member from another store
      (``StoreMember``): name, email, sign-in name, phone.

    A phone is matched on its digits, so "555-123" finds
    "(555) 123-4567", and a leading +1 is dropped the way a login's
    phone is stored (``normalize_phone``).
    """
    like = f"%{needle}%"
    text_cols = (
        Store.name, Store.slug, Store.email, Store.phone, Store.address,
        Store.address_line2, Store.city, Store.state, Store.zip_code,
        Store.legal_name, Store.business_address, Store.stripe_customer_id,
    )
    clauses: list[Any] = [c.ilike(like) for c in text_cols]
    login = or_(
        User.full_name.ilike(like), User.email.ilike(like),
        User.username.ilike(like), User.phone.ilike(like),
    )
    digits = phone_needle(needle)
    if digits:
        dlike = f"%{digits}%"
        clauses.append(phone_digits(Store.phone).like(dlike))
        login = or_(login, User.login_phone.like(dlike))
    number = id_needle(needle)
    if number is not None:
        clauses.append(Store.id == number)
    live = (login, User.deleted_at.is_(None))
    clauses.append(Store.id.in_(
        select(User.store_id).where(*live, User.store_id.isnot(None)),
    ))
    clauses.append(Store.id.in_(
        select(StoreMember.store_id)
        .join(User, User.id == StoreMember.user_id)
        .where(*live),
    ))
    return or_(*clauses)


# A plan filter's word → the plans it means (the dashboard's tiles).
PLAN_FILTERS: dict[str, tuple[str, ...]] = {
    "trial": ("trial",),
    "paid": ("basic", "pro"),
    "inactive": ("inactive",),
}


def store_turned_on() -> "ColumnElement[bool]":
    """A store that is turned on, in SQL: only ``is_active = False``
    is off, an empty value counts as on (``store_access``)."""
    return or_(Store.is_active.is_(None), Store.is_active.is_(True))


def stores_query(
    db: Session, *, q: str = "", sort: str = "", direction: str = "desc",
    plan: str = "", status: str = "",
) -> "Query[Store]":
    """Every store as a sorted query, optionally narrowed by the
    search (``store_search_filter``), a plan group (``PLAN_FILTERS``)
    and on / off, for paging."""
    query = db.query(Store)
    needle = q.strip()
    if needle:
        query = query.filter(store_search_filter(needle))
    if plan in PLAN_FILTERS:
        query = query.filter(Store.plan.in_(PLAN_FILTERS[plan]))
    if status == "on":
        query = query.filter(store_turned_on())
    elif status == "off":
        query = query.filter(Store.is_active.is_(False))
    return order_by_slug(
        query, STORE_SORT_COLUMNS, sort, direction,
        default=(Store.created_at.desc(), Store.id.desc()),
        tiebreak=(Store.id.desc(),),
    )


def list_stores_by_ids(
    db: Session, store_ids: list[int],
) -> list[Store]:
    """Bulk fetch by id list. Returns ``[]`` for empty input."""
    if not store_ids:
        return []
    return db.query(Store).filter(Store.id.in_(store_ids)).all()


def get_store_by_slug(
    db: Session, slug: str,
) -> Store | None:
    """One store by slug (unique). Used by the create-store flow
    to check slug uniqueness and the slug-based admin login
    fallback."""
    return (
        db.query(Store)
          .filter(Store.slug == slug)
          .one_or_none()
    )


