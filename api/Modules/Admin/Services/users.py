"""Per-store user-management Service.

Mirrors the legacy admin_new_user / admin_edit_user Flask handlers.
Caller commits — the Service flushes so generated IDs are visible
but never commits the transaction itself. That keeps audit-log
rows + user mutation in a single rolled-back-on-error txn.

Validation rules (kept in sync with the legacy form):

  - username: 1..80 chars, unique within the store. Whitespace is
    trimmed; a taken email or phone raises NewLoginError.
  - password (on create): required, ≥1 char. Hashed via
    `User.set_password` — never stored raw.
  - password (on update): omit / blank to keep the current hash.
  - role: must be 'admin', 'employee' or 'accountant' (view-only
    bookkeeper with fixed access). Other values rejected.
  - full_name: optional, ≤120 chars (trimmed).
  - is_active: PATCH-only; flipping False on yourself is blocked
    by the controller (`require_not_self`) — see the self-edit
    guard there. The Service also defends so any caller
    (programmatic, future tests) gets the same protection.
"""
from typing import Final, Optional

from sqlalchemy.orm import Session

from api.Core.Address import set_address
from api.Modules.Admin.Models import User
from api.Modules.Billing.Services.feature_flags import MODULE_FLAG_KEYS


VALID_ROLES = ("admin", "employee", "accountant")

# PATCH sentinel for update_store_user's module_access: "caller
# didn't send the field" is distinct from "caller sent null"
# (null = clear the restriction → all store modules).
_UNSET: Final = object()


class UnknownModuleError(ValueError):
    """module_access contained a key that isn't a module flag."""


def normalize_module_access(keys: Optional[list[str]]) -> Optional[str]:
    """Validate + serialize per-user module grants (U-3).

    None → None (no restriction: every module the store has).
    A list → CSV of known module-flag keys, deduped, in
    MODULE_FLAG_KEYS order; [] → "" (none of the optional
    modules). Unknown keys raise UnknownModuleError so the
    controller can 422 with the offending key named.
    """
    if keys is None:
        return None
    requested = {(key or "").strip() for key in keys}
    requested.discard("")
    unknown = requested - set(MODULE_FLAG_KEYS)
    if unknown:
        raise UnknownModuleError(
            "Unknown module key(s): " + ", ".join(sorted(unknown)),
        )
    return ",".join(key for key in MODULE_FLAG_KEYS if key in requested)



class SelfDemotionError(ValueError):
    """Admin tried to demote / deactivate their own account.

    Mirrors the legacy form's intent: a single-admin store could
    lock itself out by flipping its own role to employee or
    is_active=False. The Service refuses; the controller maps
    this to a 422 with `field_errors` so the React form renders
    the inline message.
    """


def create_store_user(
    db: Session, *, store_id: int,
    password: str,
    email: str = "", phone: str = "",
    full_name: str = "", role: str = "employee",
    module_access: Optional[list[str]] = None,
    address: str = "",
    address_line2: str = "", city: str = "", state: str = "",
    zip_code: str = "",
) -> User:
    """Insert a new active User row for the store. Caller commits.

    Every new login has the same five fields (owner, 2026-12-06;
    Auth/Services/new_login): the email is required and is the
    sign-in name (no username to invent); a phone, when given, also
    signs the person in. The 2026-08-31 phone-only login is gone for
    NEW logins; existing phone-only logins keep signing in.

    Accounts created before this keep their usernames and keep
    signing in with them; only new accounts go through here.

    Raises `NewLoginError` (a ValueError naming the field) for a
    refused field, a taken email or a phone already signing someone
    in at this store; `ValueError` on a bad role.
    """
    # The same five fields as every new login (owner, 2026-12-06):
    # email required and free, phone and address optional. Raises
    # ``NewLoginError`` (a ValueError) naming the field.
    from api.Modules.Auth.Services.new_login import clean_new_login
    who = clean_new_login(
        db, full_name=full_name, email=email, phone=phone, address=address,
        address_line2=address_line2, city=city, state=state,
        zip_code=zip_code,
    )
    email = who.email
    phone_raw = who.phone
    identifier = who.email

    if not (password or ""):
        raise ValueError("Password is required.")

    role = (role or "employee").strip()
    if role not in VALID_ROLES:
        raise ValueError("Role must be 'admin', 'employee' or 'accountant'.")

    full_name = who.full_name

    # The email is checked platform-wide by clean_new_login. A phone
    # also signs a store login in, so two people at one store never
    # share one (the email-only username stopped catching this).
    if phone_raw:
        from api.Modules.Auth.Services.identity import normalize_phone
        from api.Modules.Auth.Services.new_login import NewLoginError
        taken = db.query(User.id).filter(
            User.store_id == int(store_id),
            User.deleted_at.is_(None),
            User.login_phone == normalize_phone(phone_raw),
        ).first()
        if taken is not None:
            raise NewLoginError(
                409, "phone",
                "Someone at this store already signs in with this phone number.",
            )

    user = User(
        store_id=store_id,
        username=identifier,
        email=email,
        full_name=full_name,
        role=role,
        is_active=True,
        module_access=normalize_module_access(module_access),
    )
    # Keeps `phone` as typed and `login_phone` canonical — assigning
    # `phone` directly would leave phone sign-in silently broken.
    set_address(user, who.addr)
    user.set_login_phone(phone_raw)
    user.set_password(password)
    db.add(user)
    db.flush()
    return user


def update_store_user(
    db: Session, user: User, *,
    full_name: Optional[str] = None,
    role: Optional[str] = None,
    is_active: Optional[bool] = None,
    password: Optional[str] = None,
    actor_id: Optional[int] = None,
    module_access: object = _UNSET,
    address: Optional[str] = None,
    address_line2: Optional[str] = None,
    city: Optional[str] = None,
    state: Optional[str] = None,
    zip_code: Optional[str] = None,
) -> User:
    """Update editable fields. Each field is None → leave alone.

    `password` is only applied when caller passes a non-blank
    string. Empty / missing keeps the current hash, matching the
    legacy form's "leave blank to keep current" behavior.

    `actor_id` is the principal making the request. When the
    actor is the same User as the target, demoting role or
    flipping is_active=False raises SelfDemotionError so a
    single-admin store can't lock itself out via the Edit form."""
    if full_name is not None:
        setattr(user, "full_name", (full_name or "").strip()[:120])
    from api.Core.Address import AddressError, update_address
    try:
        update_address(
            user, address=address, address_line2=address_line2, city=city,
            state=state, zip_code=zip_code,
        )
    except AddressError as e:
        from api.Modules.Auth.Services.new_login import NewLoginError
        raise NewLoginError(422, e.field, e.message)

    if role is not None:
        role_clean = (role or "").strip()
        if role_clean not in VALID_ROLES:
            raise ValueError("Role must be 'admin', 'employee' or 'accountant'.")
        if (
            actor_id is not None
            and user.id == actor_id
            and role_clean != (user.role or "")
        ):
            raise SelfDemotionError(
                "You cannot change your own role. "
                "Ask another admin to do it.",
            )
        setattr(user, "role", role_clean)

    if is_active is not None:
        new_active = bool(is_active)
        if (
            actor_id is not None
            and user.id == actor_id
            and not new_active
        ):
            raise SelfDemotionError(
                "You cannot deactivate your own account. "
                "Ask another admin to do it.",
            )
        setattr(user, "is_active", new_active)

    if password is not None and password != "":
        user.set_password(password)

    # PATCH semantics (distinct from the None-means-skip fields
    # above): _UNSET = leave alone; None = clear the restriction
    # (all store modules); a list = restrict to those modules.
    if module_access is not _UNSET:
        keys = module_access if isinstance(module_access, list) else None
        setattr(user, "module_access", normalize_module_access(keys))

    db.flush()
    return user
