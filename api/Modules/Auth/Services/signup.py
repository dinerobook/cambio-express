"""Self-service signup Service.

`/signup` creates a `(Store, Admin User)` pair: whoever signs a store
up is its Admin (owner, 2026-12-04: "jo Malik honga uska role admin
honga owner word use nahi honga"). There is no owner role, no owner
link and no store-less owner signup any more.
"""
from dataclasses import dataclass
from datetime import timedelta

from slugify import slugify
from sqlalchemy.orm import Session

from api.Core.Address import UsAddress, set_address, timezone_for_state
from api.Modules.Auth.Models import Store, User
from api.Core.Clock import utc_now


# Trial window. Fresh signups get 7 days of free trial + 4 grace
# days where the store remains accessible but with reduced features.
DEFAULT_TRIAL_DAYS = 7
DEFAULT_GRACE_DAYS = 4


class SignupConflictError(ValueError):
    """A User with this email already exists. The route surfaces this
    as the inline `errors["email"]` field; the Service raises so the
    caller can choose its UI."""


@dataclass
class SignupResult:
    store: Store
    admin: User


def _allocate_unique_slug(db: Session, store_name: str) -> str:
    """Pick a slug derived from `store_name` that no existing Store
    owns. If the base slug collides, append `-1`, `-2`, ... until
    unique."""
    base = slugify(store_name)
    slug = base
    counter = 1
    while db.query(Store).filter_by(slug=slug).first():
        slug = f"{base}-{counter}"
        counter += 1
    return slug


def create_store_and_admin(
    db: Session,
    *,
    store_name: str,
    email: str,
    password: str,
    phone: str = "",
    full_name: str = "",
    addr: UsAddress | None = None,
    referred_by_code_id: int | None = None,
    trial_days: int = DEFAULT_TRIAL_DAYS,
    grace_days: int = DEFAULT_GRACE_DAYS,
    business_type: str = "msb_hybrid",
) -> SignupResult:
    """Create a fresh Store + its first Admin.

    Caller is responsible for committing the surrounding
    transaction. We `flush()` so the Store gets an id before the
    User insert references it.

    `email` and `store_name` should already be normalised (stripped,
    `email.lower()`). The Service doesn't re-trim — that's a
    presentation concern the route handles before the call.

    Raises `SignupConflictError` when ANY existing user holds this
    username — per-store users AND store-less rows (superadmin,
    platform staff). The cross-store login lookup is first-match-by-
    username, so a duplicate would shadow an account.
    """
    existing = (
        db.query(User)
          .filter(User.username == email)
          .first()
    )
    if existing is not None:
        raise SignupConflictError(
            "An account with this email already exists.",
        )

    slug = _allocate_unique_slug(db, store_name)
    now = utc_now()
    trial_end = now + timedelta(days=trial_days)
    grace_end = trial_end + timedelta(days=grace_days)
    store = Store(
        name=store_name, slug=slug, email=email,
        phone=phone, plan="trial",
        business_type=business_type,
        # The form asks one address, the person's: a shop is in its
        # owner's state all but always, and Store settings changes it.
        timezone=timezone_for_state(addr.state if addr else ""),
        trial_ends_at=trial_end, grace_ends_at=grace_end,
    )
    if referred_by_code_id is not None:
        setattr(store, "referred_by_code_id", referred_by_code_id)
    db.add(store)
    db.flush()  # so store.id exists for the User FK

    admin = User(
        store_id=store.id, username=email, email=email,
        full_name=(full_name or "").strip() or store_name, role="admin",
    )
    set_address(admin, addr or UsAddress())
    admin.set_login_phone(phone)
    admin.set_password(password)
    db.add(admin)
    db.flush()
    from api.Modules.Admin.Services.employees import ensure_record_for_login
    ensure_record_for_login(db, admin)
    # Every store starts with its Employee and Accountant roles
    # (Admin Services/starter_roles.py).
    from api.Modules.Admin.Services.starter_roles import seed_starter_roles
    seed_starter_roles(db, int(store.id))
    from api.Modules.Monthly.Services.starter_categories import give_starting_lists
    give_starting_lists(db, int(store.id), business_type)
    return SignupResult(store=store, admin=admin)
