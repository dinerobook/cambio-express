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
  - role: must be 'admin' or 'employee'. What an employee login may
    do comes from its store role (Employee, Accountant, any other)
    or its own grid; Accountant is no longer an account type.
  - full_name: optional, ≤120 chars (trimmed).
  - is_active: PATCH-only; flipping False on yourself is blocked
    by the controller (`require_not_self`) — see the self-edit
    guard there. The Service also defends so any caller
    (programmatic, future tests) gets the same protection.
"""
from typing import Optional

from sqlalchemy.orm import Session

from api.Core.Address import set_address
from api.Modules.Admin.Models import User


# Accountant is a store role an employee login holds, no longer an
# account type (owner, 2026-12-08: Admin Services/starter_roles.py).
VALID_ROLES = ("admin", "employee")

class SelfDemotionError(ValueError):
    """Admin tried to demote / deactivate their own account.

    Mirrors the legacy form's intent: a single-admin store could
    lock itself out by flipping its own role to employee or
    is_active=False. The Service refuses; the controller maps
    this to a 422 with `field_errors` so the React form renders
    the inline message.
    """


def phone_signs_in_somebody(
    db: Session, store_id: int, phone: str, *, but: int | None = None,
) -> bool:
    """Does the phone sign somebody in at this store (``but`` is the
    login being changed)? Two people never share one."""
    from api.Modules.Auth.Services.identity import normalize_phone
    clean = normalize_phone(phone)
    if not clean:
        return False
    q = db.query(User.id).filter(
        User.store_id == int(store_id),
        User.deleted_at.is_(None),
        User.login_phone == clean,
    )
    if but is not None:
        q = q.filter(User.id != int(but))
    return q.first() is not None


def create_store_user(
    db: Session, *, store_id: int,
    password: str,
    email: str = "", phone: str = "",
    full_name: str = "", role: str = "employee",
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
        raise ValueError("Role must be 'admin' or 'employee'.")

    full_name = who.full_name

    # The email is checked platform-wide by clean_new_login. A phone
    # also signs a store login in, so two people at one store never
    # share one (the email-only username stopped catching this).
    if phone_raw:
        from api.Modules.Auth.Services.new_login import NewLoginError
        if phone_signs_in_somebody(db, store_id, phone_raw):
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
            raise ValueError("Role must be 'admin' or 'employee'.")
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

    db.flush()
    return user


class LastAdminError(ValueError):
    """The store would be left without an Admin."""


def delete_store_login(db: Session, store_id: int, user: User) -> str:
    """Delete one of a store's logins (owner, 2026-12-08: "agar direct
    user delete kare toh unassign ho jaye khud aur phir user delete ho
    jaye"). First its saved role and its own grid are taken off, its
    sessions end and the stores it was a member of drop it; then it is
    marked deleted and switched off, with its sign-in name, email and
    phone freed so they can be used again. The row stays, so the
    audit log and its old work keep its name. Never the store's last
    Admin (``LastAdminError``). Returns the old sign-in name. Caller
    commits."""
    import secrets
    from api.Core.Clock import utc_now
    from api.Core.Permissions import clear_user_permissions
    from api.Modules.Auth.Models import PasswordResetToken
    from api.Modules.Admin.Services.employees import let_login_go
    from api.Modules.Auth.Services.members import store_admin_ids
    from api.Modules.Auth.Services.principal import revoke_refresh_tokens
    from api.Modules.Tenancy.Models import Store, StoreMember
    uid = int(user.id)
    if (user.role or "") == "admin" and store_admin_ids(db, store_id) <= {uid}:
        raise LastAdminError(
            "This is the store's only Admin. Make someone else Admin first.",
        )
    memberships = db.query(StoreMember).filter(StoreMember.user_id == uid).all()
    # Never leave another store, where they are Admin as a member,
    # without one.
    for m in memberships:
        if (m.role or "") == "admin" and store_admin_ids(db, int(m.store_id)) <= {uid}:
            other = db.get(Store, int(m.store_id))
            raise LastAdminError(
                "This person is the only Admin of "
                f"{(other.name if other else 'another store')!r}. "
                "Make someone else Admin there first.",
            )
    old = str(user.username or "")
    # Unassign first: the role and the person's own grid go, here and
    # at every store they were a member of.
    setattr(user, "store_role_id", None)
    clear_user_permissions(int(store_id), uid, session=db)
    for m in memberships:
        clear_user_permissions(int(m.store_id), uid, session=db)
    db.query(StoreMember).filter(StoreMember.user_id == uid).delete(
        synchronize_session=False,
    )
    # Their row on Employees goes when nothing is on it; one with
    # history stays, without a login, so a new login can be linked to it.
    for sid in (int(store_id), *(int(m.store_id) for m in memberships)):
        let_login_go(db, user, sid)
    # Every way back in closes: sessions, unused reset links, and the
    # old password (a random one nobody knows).
    revoke_refresh_tokens(db, user_id=uid)
    now = utc_now()
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == uid, PasswordResetToken.used_at.is_(None),
    ).update({PasswordResetToken.used_at: now}, synchronize_session=False)
    user.set_password(secrets.token_urlsafe(32))
    # setattr dodges the SQLAlchemy 1.x Column[...] typing trap.
    setattr(user, "is_active", False)
    setattr(user, "deleted_at", now)
    setattr(user, "email", "")
    user.set_login_phone("")
    setattr(user, "username", f"{old}~deleted~{uid}"[:80])
    db.flush()
    return old

