"""A store's invites: email + role, accepted by the person.

The owner (2026-12-04, roles-permissions.md Answers 5-9): people
join a store by invite, by email, never by username; "agar already
existing user ha toh bell AUR link dono jaye". Adding people from
the store side is an invite (owner, 2026-12-08); the person makes or
uses their own login.

* Every invite email carries the link ``/join?token=…``; the token
  is the proof that whoever uses it reads that mailbox.
* An email with no login: the person types their name, phone and a
  password there; the login is made in the inviting store with the
  role and signed in.
* An email with a login: the person signs in and accepts there
  (``accept_invite_link``: the token, and the signed-in login's email
  is the invite's). Accepting adds a ``StoreMember`` row with the role
  (``members.give_member_role``).
* The bell and ``/invites`` (``my_invites``, ``accept_invite``) need no
  token, so they show an invite only to the ONE login the email
  belonged to when the invite was made (``invited_user_id``), while
  its email still is that address. A login's email is not verified
  (anyone can type any address on their profile), so matching by
  email alone would let a login that typed someone else's address
  pick up their invite. When no login, or more than one, had the
  address, only the link accepts.

The inviting side never learns which of the two the email was: the
answer to "Invite" is the same either way.

The token is stored as its sha256 only (like a password reset), an
invite is single use and lasts ``INVITE_DAYS``. A new invite to the
same email at the same store cancels the one before it, so "invite
again" is how a lost or expired link is replaced.

Every function flushes and never commits: the caller audits and
commits.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy.orm import Session

INVITE_DAYS = 3  # owner, 2026-12-09: "invitation 3 din bad expire ho jaye"

InviteStatus = Literal["pending", "expired", "accepted", "declined", "cancelled"]

ROLE_DELETED = (
    "The role in this invite was deleted. Ask the store for a new invite."
)


class InviteError(Exception):
    """A refused invite action: ``status`` is the HTTP code, ``field``
    the form box it belongs to (when one does)."""

    def __init__(
        self, status: int, message: str, field: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.field = field


@dataclass(frozen=True)
class SentInvite:
    invite: Any
    # The link's token. Only ever in the email; never stored.
    raw_token: str
    # The login the email belongs to, when it has one.
    existing_user_id: int | None


def _now() -> datetime:
    from api.Core.Clock import utc_now
    return utc_now()


# Platform logins: an invite they send says it is from DineroBook.
_PLATFORM_ROLES = ("superadmin", "staff")


def inviter_label(user: Any) -> str:
    """Who an invite says it is from, on the store's list, the
    person's Invites page and the email: the inviter's name, or
    "DineroBook" when the superadmin or platform staff sent it from
    the store's page (their own names mean nothing to a store's
    people). Empty when the inviter's login is gone."""
    if user is None:
        return ""
    if str(user.role or "") in _PLATFORM_ROLES:
        return "DineroBook"
    return str(user.full_name or user.username or f"#{user.id}")[:80]


def status_of(invite: Any, now: datetime | None = None) -> InviteStatus:
    if invite.accepted_at is not None:
        return "accepted"
    if invite.declined_at is not None:
        return "declined"
    if invite.cancelled_at is not None:
        return "cancelled"
    if invite.expires_at <= (now or _now()):
        return "expired"
    return "pending"


_ENDED: dict[InviteStatus, str] = {
    "expired": "This invite has expired. Ask the store for a new one.",
    "accepted": "This invite was already used.",
    "declined": "This invite was declined.",
    "cancelled": "The store cancelled this invite.",
}


def _require_pending(invite: Any) -> None:
    state = status_of(invite)
    if state != "pending":
        raise InviteError(410, _ENDED[state])


def logins_for_email(db: Session, email: str) -> list[Any]:
    """Every login (not deleted) whose email or sign-in name is
    ``email``, oldest first."""
    from sqlalchemy import func, or_
    from api.Modules.Tenancy.Models import User
    clean = (email or "").strip().lower()
    if not clean:
        return []
    return list(
        db.query(User)
        .filter(
            User.deleted_at.is_(None),
            or_(func.lower(User.email) == clean,
                func.lower(User.username) == clean),
        )
        .order_by(User.id.asc())
        .all()
    )


def live_login_for_email(db: Session, email: str) -> Any:
    """The login (not deleted) this email signs in, or None."""
    found = logins_for_email(db, email)
    return found[0] if found else None


def _email_of(user: Any) -> str:
    from api.Modules.Auth.Services.identity import normalize_email
    return normalize_email(getattr(user, "email", "") or "")


def works_at(db: Session, user: Any, store_id: int) -> bool:
    """Is ``user`` already at ``store_id`` (own store or member)?"""
    from api.Modules.Auth.Services.members import member_row
    if user is None:
        return False
    if getattr(user, "store_id", None) is not None and int(user.store_id) == int(store_id):
        return True
    return member_row(db, int(user.id), int(store_id)) is not None


def _saved_role(db: Session, store_id: int, role: str, store_role_id: int | None) -> Any:
    """The saved role an employee invite names, or None for Admin.
    Raises ``RoleNotFoundError`` for a role that is not the store's."""
    if role == "admin":
        return None
    from api.Modules.Admin.Services.roles import get_role
    if store_role_id is None:
        raise InviteError(422, "Choose a role.", field="role")
    return get_role(db, int(store_id), int(store_role_id))


def _invite_record(db: Session, store_id: int, employee_id: int | None) -> Any:
    """The employee record an invite is for: this store's, with no
    login yet. ``None`` when the invite names nobody."""
    if employee_id is None:
        return None
    from api.Modules.Tenancy.Models import StoreEmployee
    emp = db.get(StoreEmployee, int(employee_id))
    if emp is None or int(emp.store_id) != int(store_id):
        raise InviteError(404, "Employee not found.")
    if emp.user_id is not None:
        raise InviteError(
            409, "This person already has a sign-in.", field="email",
        )
    return emp


def create_invite(
    db: Session, *, store_id: int, email: str, role: str,
    store_role_id: int | None, invited_by: int | None,
    store_employee_id: int | None = None,
) -> SentInvite:
    """Make (or remake) the invite. The caller has already checked
    the inviter may give this role (rank and box ceiling). With
    ``store_employee_id`` the invite is for that person's record:
    the login its link makes becomes that record's login."""
    from api.Modules.Admin.Services.roles import RoleNotFoundError
    from api.Modules.Auth.Services.identity import is_email, normalize_email
    from api.Modules.Auth.Services.members import MEMBER_ROLES
    from api.Modules.Auth.Services.password_reset import hash_token
    from api.Modules.Tenancy.Models import StoreInvite

    clean = normalize_email(email)
    if not clean or not is_email(clean) or len(clean) > 255:
        raise InviteError(422, "Enter a real email address.", field="email")
    if role not in MEMBER_ROLES:
        raise InviteError(422, "Choose a role.", field="role")
    try:
        saved = _saved_role(db, store_id, role, store_role_id)
    except RoleNotFoundError:
        raise InviteError(404, "Role not found", field="role")
    # Nobody named, but the email is that of a person at the store who
    # has no login: the invite is theirs (one person, one line).
    from api.Modules.Admin.Services.employees import person_with_email
    record = _invite_record(db, store_id, store_employee_id) or (
        person_with_email(db, store_id, clean, without_login=True)
    )
    holders = logins_for_email(db, clean)
    if any(works_at(db, u, store_id) for u in holders):
        raise InviteError(
            409, "This person already works at this store.", field="email",
        )
    existing = holders[0] if holders else None
    # The bell's login: only when exactly one login has the address.
    bound = holders[0] if len(holders) == 1 else None
    now = _now()
    for old in pending_store_invites(db, store_id, email=clean):
        old.cancelled_at = now
    raw = secrets.token_urlsafe(32)
    invite = StoreInvite(
        store_id=int(store_id), email=clean, role=role,
        store_role_id=(int(saved.id) if saved is not None else None),
        token_hash=hash_token(raw), invited_by=invited_by,
        invited_user_id=(int(bound.id) if bound is not None else None),
        store_employee_id=(int(record.id) if record is not None else None),
        created_at=now, expires_at=now + timedelta(days=INVITE_DAYS),
    )
    db.add(invite)
    db.flush()
    return SentInvite(
        invite=invite, raw_token=raw,
        existing_user_id=(int(existing.id) if existing is not None else None),
    )


def pending_store_invites(
    db: Session, store_id: int, *, email: str | None = None,
) -> list[Any]:
    """The store's open invites (expired ones too: the store sees them
    and invites again), newest first."""
    from api.Modules.Tenancy.Models import StoreInvite
    q = db.query(StoreInvite).filter(
        StoreInvite.store_id == int(store_id),
        StoreInvite.accepted_at.is_(None),
        StoreInvite.declined_at.is_(None),
        StoreInvite.cancelled_at.is_(None),
    )
    if email is not None:
        q = q.filter(StoreInvite.email == email)
    return list(q.order_by(StoreInvite.created_at.desc(), StoreInvite.id.desc()).all())


def cancel_invite(db: Session, store_id: int, invite_id: int) -> Any:
    from api.Modules.Tenancy.Models import StoreInvite
    invite = db.get(StoreInvite, int(invite_id))
    if invite is None or int(invite.store_id) != int(store_id):
        raise InviteError(404, "Invite not found.")
    if status_of(invite) not in ("pending", "expired"):
        raise InviteError(410, _ENDED[status_of(invite)])
    invite.cancelled_at = _now()
    db.flush()
    return invite


def cancel_invites_for_record(db: Session, store_id: int, employee_id: int) -> int:
    """A record just got its login: its open invites end (accepting one
    would make a second login for the same person)."""
    from api.Modules.Tenancy.Models import StoreInvite
    rows = (
        db.query(StoreInvite)
        .filter(
            StoreInvite.store_id == int(store_id),
            StoreInvite.store_employee_id == int(employee_id),
            StoreInvite.accepted_at.is_(None),
            StoreInvite.declined_at.is_(None),
            StoreInvite.cancelled_at.is_(None),
        )
        .all()
    )
    now = _now()
    for row in rows:
        row.cancelled_at = now
    db.flush()
    return len(rows)


def cancel_invites_for_role(db: Session, store_id: int, role_id: int) -> int:
    """A saved role is being deleted: its open invites end with it
    (a link must never make someone a holder of a role that is gone)."""
    from api.Modules.Tenancy.Models import StoreInvite
    rows = (
        db.query(StoreInvite)
        .filter(
            StoreInvite.store_id == int(store_id),
            StoreInvite.store_role_id == int(role_id),
            StoreInvite.accepted_at.is_(None),
            StoreInvite.declined_at.is_(None),
            StoreInvite.cancelled_at.is_(None),
        )
        .all()
    )
    now = _now()
    for row in rows:
        row.cancelled_at = now
        row.store_role_id = None
    db.flush()
    return len(rows)


def my_invites(db: Session, user: Any) -> list[Any]:
    """Open, unexpired invites made to this login (it was the one
    login with the address then, and its email still is that
    address), from stores it is not in yet. Empty for a login that
    cannot join a store."""
    from api.Modules.Auth.Services.members import can_be_member
    from api.Modules.Tenancy.Models import StoreInvite
    email = _email_of(user)
    if not email or not can_be_member(user):
        return []
    rows = (
        db.query(StoreInvite)
        .filter(
            StoreInvite.invited_user_id == int(user.id),
            StoreInvite.email == email,
            StoreInvite.accepted_at.is_(None),
            StoreInvite.declined_at.is_(None),
            StoreInvite.cancelled_at.is_(None),
            StoreInvite.expires_at > _now(),
        )
        .order_by(StoreInvite.created_at.asc(), StoreInvite.id.asc())
        .all()
    )
    return [r for r in rows if not works_at(db, user, int(r.store_id))]


def _mine(db: Session, invite_id: int, user: Any) -> Any:
    """The invite, when it was made to this login (``my_invites``).
    Anyone else gets the same 404 as for an id that does not exist."""
    from api.Modules.Tenancy.Models import StoreInvite
    invite = db.get(StoreInvite, int(invite_id))
    email = _email_of(user)
    if (invite is None or not email or invite.email != email
            or invite.invited_user_id is None
            or int(invite.invited_user_id) != int(user.id)):
        raise InviteError(404, "Invite not found.")
    return invite


def accept_invite(db: Session, invite_id: int, user: Any) -> Any:
    """The signed-in person accepts from the bell / ``/invites``:
    they become a member of the store with the invite's role."""
    return _accept(db, _mine(db, invite_id, user), user)


def accept_invite_link(db: Session, raw_token: str, user: Any) -> Any:
    """The signed-in person accepts with the email's link. The token
    proves the mailbox; the login's email must be the invite's too, so
    an invite never lands on a login the store did not mean."""
    invite = invite_by_token(db, raw_token)
    if invite is None:
        raise InviteError(404, "This invite link is not valid.")
    if _email_of(user) != invite.email:
        raise InviteError(
            403,
            "This invite is for another email. Sign in with the login "
            "that uses it.",
        )
    return _accept(db, invite, user)


def _accept(db: Session, invite: Any, user: Any) -> Any:
    from api.Modules.Admin.Services.roles import RoleNotFoundError
    from api.Modules.Auth.Services.members import (
        MemberError, add_member, give_member_role,
    )
    _require_pending(invite)
    try:
        saved = _saved_role(db, int(invite.store_id), str(invite.role),
                            invite.store_role_id)
    except (RoleNotFoundError, InviteError):
        raise InviteError(410, ROLE_DELETED)
    try:
        row = add_member(
            db, user, int(invite.store_id), str(invite.role),
            added_by=invite.invited_by,
        )
    except MemberError as exc:
        raise InviteError(exc.status, exc.message)
    give_member_role(db, row, role=str(invite.role), saved_role=saved)
    invite.accepted_at = _now()
    invite.accepted_by = int(user.id)
    db.flush()
    from api.Modules.Admin.Services.employees import ensure_record_for_login
    ensure_record_for_login(
        db, user, store_id=int(invite.store_id),
        record=invite_record(db, invite),
    )
    return invite


def decline_invite(db: Session, invite_id: int, user: Any) -> Any:
    invite = _mine(db, invite_id, user)
    _require_pending(invite)
    invite.declined_at = _now()
    db.flush()
    return invite


def invite_by_token(db: Session, raw_token: str) -> Any:
    from api.Modules.Auth.Services.password_reset import hash_token
    from api.Modules.Tenancy.Models import StoreInvite
    raw = (raw_token or "").strip()
    if not raw or len(raw) > 200:
        return None
    return (
        db.query(StoreInvite)
        .filter(StoreInvite.token_hash == hash_token(raw))
        .first()
    )


def join_with_new_login(
    db: Session, raw_token: str, *, full_name: str, phone: str,
    password: str, address: str = "", address_line2: str = "",
    city: str = "", state: str = "", zip_code: str = "",
) -> tuple[Any, Any]:
    """The sign-up link: make the person's login in the inviting store
    with the invite's role. Returns ``(invite, user)``. The email is
    the invite's own; an email that has a login by now is refused
    (they sign in and accept instead)."""
    from api.Modules.Admin.Services.roles import RoleNotFoundError, assign_role
    from api.Modules.Admin.Services.users import create_store_user
    from api.Modules.Auth.Services.new_login import NewLoginError
    invite = invite_by_token(db, raw_token)
    if invite is None:
        raise InviteError(404, "This invite link is not valid.")
    _require_pending(invite)
    if live_login_for_email(db, str(invite.email)) is not None:
        raise InviteError(
            409,
            "This email already has a login. Sign in, then accept the "
            "invite.",
            field="email",
        )
    try:
        saved = _saved_role(db, int(invite.store_id), str(invite.role),
                            invite.store_role_id)
    except (RoleNotFoundError, InviteError):
        raise InviteError(410, ROLE_DELETED)
    try:
        user = create_store_user(
            db, store_id=int(invite.store_id), password=password,
            email=str(invite.email), phone=phone, full_name=full_name,
            role=str(invite.role), address=address,
            address_line2=address_line2, city=city, state=state,
            zip_code=zip_code,
        )
    except NewLoginError as exc:
        raise InviteError(exc.status, exc.message, field=exc.field)
    if saved is not None:
        assign_role(db, int(invite.store_id), user, int(saved.id))
    invite.accepted_at = _now()
    invite.accepted_by = int(user.id)
    db.flush()
    from api.Modules.Admin.Services.employees import (
        ensure_record_for_login, sync_employee_from_login,
    )
    record = invite_record(db, invite)
    ensure_record_for_login(
        db, user, record=record, write_login=record is None,
    )
    if record is not None:
        # Their own answers on the form, which started from the record,
        # become the record's.
        sync_employee_from_login(db, user)
    return invite, user


def invite_record(db: Session, invite: Any) -> Any:
    """The employee record an invite was made for, while it still has
    no login (the sign-up form starts from it). ``None`` otherwise."""
    if invite.store_employee_id is None:
        return None
    from api.Modules.Tenancy.Models import StoreEmployee
    emp = db.get(StoreEmployee, int(invite.store_employee_id))
    if emp is None or emp.user_id is not None:
        return None
    if int(emp.store_id) != int(invite.store_id):
        return None
    return emp


__all__ = [
    "INVITE_DAYS", "InviteError", "InviteStatus", "ROLE_DELETED",
    "inviter_label", "invite_record",
    "SentInvite", "accept_invite", "accept_invite_link", "cancel_invite",
    "cancel_invites_for_record", "cancel_invites_for_role", "create_invite",
    "decline_invite",
    "invite_by_token", "join_with_new_login", "live_login_for_email",
    "logins_for_email",
    "my_invites", "pending_store_invites", "status_of", "works_at",
]
