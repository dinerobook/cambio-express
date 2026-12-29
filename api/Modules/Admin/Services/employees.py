"""Employees: every person at a store, once — Service.

The rule (owner, 2026-12-28: "banda ek hi bar banega, admin bhi ek
terha ka employee hi ha"). A person at a store is ONE ``StoreEmployee``
row; their login, when they have one, hangs on it (``user_id``). Every
case, with its test: ``../SCENARIOS.md``.

  * Every login a store has, an Admin's too, has its row from the
    moment it is made (``ensure_record_for_login``: sign-up, Add store,
    ``POST /admin/users``, an accepted invite). It takes over the row
    of the one person with the same email who had no login, unless the
    names are two people's; else a new row, with payroll off. Logins
    from before get theirs at boot (``give_every_login_a_record``), on
    a row that was there only when it is surely theirs.
  * A person from another store (``StoreMember``) has a row here as
    well: one login, one row per store it works at (DB-unique).
  * No second row for one email: Add and Edit ask ``person_with_email``
    first. An email in use at somebody else's store is never told.
  * Two rows that turn out to be one person are joined by linking the
    login (``link_employee_user``); the row the login had goes, and only
    when nothing is on it (``has_nothing_on_it``). Unlinking makes two
    people again. A row with history is never deleted, by anything here.

One person, one set of fields (owner, 2026-12-09: "User aur employee
dono ek hi ha toh dono ki field same hi kardo merge kardo"). A
person's name, email, phone and address are the same on the row and on
the login of this store:
  * the row's edit pushes them onto the login
    (``sync_login_identity`` for email / phone, ``sync_login_profile``
    for name / address);
  * the login's own edits (Settings → Profile, the login form) push
    them onto the row (``sync_employee_from_login``);
  * linking gives the row the login's email and phone (how the person
    signs in never changes by linking) and fills its empty address from
    the login; the row's open invites end (``fill_from_login``).
Only an OWN-store login is ever written: a person from another store
keeps their own profile. Their email is shown from their login and
cannot be changed here; their phone and address are not copied here.

Editing the email or phone of a person with a login moves how they
sign in, on purpose: the two ARE the login identifier (L-2).
``sync_login_identity`` validates and checks for collisions BEFORE
writing either row, so a refused edit leaves both untouched. A
username from before the email sign-in stays as it is. It changes the
string someone types, not who they are or what they can do, so it
audits but does not revoke sessions.
"""
import logging
import unicodedata
from datetime import date

from typing import TYPE_CHECKING

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from api.Modules.Tenancy.Models import StoreEmployee, StoreMember, User

if TYPE_CHECKING:
    from api.Core.Address import UsAddress

PAYROLL_SCHEDULES = ("", "weekly", "biweekly", "semimonthly", "monthly")
_LINKABLE_ROLES = ("admin", "employee")


class EmployeeLinkError(ValueError):
    """Raised when a login link would violate an invariant."""


class LoginSyncError(ValueError):
    """The HR edit would break how the linked person signs in."""


class PersonExistsError(ValueError):
    """The email is somebody's here already: ``person`` is who."""

    def __init__(self, person: StoreEmployee) -> None:
        self.person = person
        super().__init__(
            f"{person.name} already uses this email at this store.",
        )


def _login_email(user: User) -> str:
    """The email that signs this login in; "" for an old login with a
    username or a phone only."""
    from api.Modules.Auth.Services.identity import is_email
    for mine in (user.email, user.username):
        if is_email(mine):
            return str(mine).strip()
    return ""


def person_email(employee: StoreEmployee, login: User | None) -> str:
    """The email the person signs in with, else the row's own."""
    theirs = _login_email(login) if login is not None else ""
    return theirs or (employee.email or "").strip()


def email_changes(
    employee: StoreEmployee, login: User | None, email: str,
) -> bool:
    """Would saving ``email`` change how the person signs in, or, with
    no login, what their row says?"""
    now = _login_email(login) if login is not None else (employee.email or "")
    return email.strip().lower() != now.strip().lower()


def person_with_email(
    db: Session, store_id: int, email: str | None,
    *, but: StoreEmployee | None = None, without_login: bool = False,
) -> StoreEmployee | None:
    """Who at this store has the email, on their row or as their sign-in
    (``but`` is the person being edited; ``without_login`` looks only at
    people who have none). People of other stores are not looked at: an
    email in use there is not this store's to know."""
    from api.Modules.Auth.Services.identity import normalize_email
    clean = normalize_email(email)
    if not clean:
        return None
    q = (
        db.query(StoreEmployee)
        .outerjoin(User, User.id == StoreEmployee.user_id)
        .filter(
            StoreEmployee.store_id == int(store_id),
            or_(
                func.lower(func.trim(StoreEmployee.email)) == clean,
                func.lower(User.email) == clean,
                func.lower(User.username) == clean,
            ),
        )
    )
    if but is not None:
        q = q.filter(StoreEmployee.id != but.id)
    if without_login:
        q = q.filter(StoreEmployee.user_id.is_(None))
    return q.order_by(StoreEmployee.id).first()


def _same_name(value: str | None) -> str:
    """The name as it is compared: any case, blanks and accents."""
    plain = unicodedata.normalize("NFKD", value or "")
    return " ".join(
        "".join(c for c in plain if not unicodedata.combining(c)).split(),
    ).lower()


def _can_be_one_person(a: str | None, b: str | None) -> bool:
    """Is every word of the shorter name in the longer one, an initial
    standing for its word? "Ana" and "Ana Ruiz", "Ali R." and "Ali
    Raza" can be; "Maria Khan" and "Omar Khan" are two. No name says
    nothing against it."""
    short, long = sorted(
        (_same_name(n).replace(".", " ").split() for n in (a, b)), key=len,
    )
    return all(
        any(w == v or (1 in (len(w), len(v)) and w[0] == v[0]) for v in long)
        for w in short
    )


def line_waiting_for(
    db: Session, store_id: int, email: str | None, full_name: str | None,
) -> StoreEmployee | None:
    """The row without a login that a new login with this email and name
    is for: the only one with the email, unless the names are two
    people's. A shop's or a family's email may be typed on several
    people, or on one of them and on the Admin's login."""
    first = person_with_email(db, store_id, email, without_login=True)
    if first is None or person_with_email(
        db, store_id, email, but=first, without_login=True,
    ) is not None:
        return None
    return first if _can_be_one_person(first.name, full_name) else None


def email_is_a_colleagues(db: Session, user: User, email: str | None) -> bool:
    """Would this email, new on the login, be somebody else's at a store
    the person works at? An email saved as it was is never asked about."""
    from api.Modules.Auth.Services.identity import normalize_email
    clean = normalize_email(email)
    if not clean or clean == normalize_email(user.email):
        return False
    mine = db.query(StoreEmployee).filter(StoreEmployee.user_id == user.id)
    return any(
        person_with_email(db, int(e.store_id), clean, but=e) is not None
        for e in mine.all()
    )


def sync_login_identity(
    db: Session, employee: StoreEmployee, *,
    email: str | None, phone: str | None,
) -> tuple[str, str] | None:
    """Push an employee's email/phone onto their LINKED login.

    Email and phone are the login identifier (L-2) and were being
    stored in two places: editing them on the Employees → Profile
    tab updated the HR row and left the login untouched, so the
    person kept signing in with the old address and nothing said
    so. This is the sync half of that fix.

    Returns ``(old_identifier, new_identifier)`` when the login
    actually moved, else ``None``. Raises before writing ANYTHING
    if the result would be invalid or collide — a half-applied
    identity change is worse than a refused one.

    No session revocation: the person and their permissions are
    unchanged, only the string they type. The caller audits it.
    """
    if employee.user_id is None:
        return None
    if email is None and phone is None:
        return None

    from api.Modules.Auth.Services.identity import (
        is_email, login_identifier, normalize_email, normalize_phone,
    )
    from api.Modules.Admin.Repositories.users import (
        find_store_user_by_username,
    )

    # Only this store's own login: a person from another store signs in
    # with what THEY chose.
    user = _own_login(db, employee)
    if user is None:
        return None

    # Unspecified fields keep whatever the login already has, so a
    # phone-only edit cannot wipe someone's email.
    new_email = (
        normalize_email(email) if email is not None
        else normalize_email(user.email or "")
    )
    new_phone = (
        (phone or "").strip() if phone is not None
        else (user.phone or "").strip()
    )

    if new_email and not is_email(new_email):
        raise LoginSyncError("Enter a valid email address.")
    if new_phone and not normalize_phone(new_phone):
        raise LoginSyncError("Enter a valid phone number.")

    old = user.username or ""
    # A username from before people signed in with an email or a phone
    # is theirs to keep: the email and phone sign them in beside it.
    if old and not is_email(old) and old != normalize_phone(user.phone):
        identifier = old
    else:
        identifier = login_identifier(new_email, new_phone)
    if not identifier:
        raise LoginSyncError(
            "This person signs in with their email or phone — "
            "clearing both would lock them out. Unlink their login "
            "first if that is what you want.",
        )

    from api.Modules.Admin.Services.users import phone_signs_in_somebody
    write_phone = phone is not None
    if (phone is not None and normalize_phone(new_phone) != user.login_phone
            and phone_signs_in_somebody(
                db, int(employee.store_id), new_phone, but=int(user.id))):
        shown = normalize_phone(person_phone(employee, user))
        if normalize_phone(new_phone) != shown:
            raise LoginSyncError(
                "Someone at this store already signs in with that "
                "email or phone number.",
            )
        # On their page from before, and saved as it was: it does not
        # sign them in, and does not stop the rest of the save.
        write_phone = False

    if identifier == old:
        # Still write the fields: the display values can differ from
        # the identifier (a reformatted phone, a changed email when
        # phone is the identifier).
        user.email = new_email
        if write_phone:
            user.set_login_phone(new_phone)
        db.flush()
        return None

    clash = find_store_user_by_username(db, employee.store_id, identifier)
    if clash is not None and clash.id != user.id:
        raise LoginSyncError(
            "Someone at this store already signs in with that "
            "email or phone number.",
        )

    user.username = identifier
    user.email = new_email
    if write_phone:
        user.set_login_phone(new_phone)
    db.flush()
    return old, identifier


def record_address(employee: StoreEmployee) -> "UsAddress":
    """The record's five-part US address (``address_line1`` is line 1)."""
    from api.Core.Address import UsAddress
    return UsAddress(
        address=employee.address_line1 or "",
        address_line2=employee.address_line2 or "",
        city=employee.city or "", state=employee.state or "",
        zip_code=employee.zip_code or "",
    )


def _set_record_address(employee: StoreEmployee, addr: "UsAddress") -> None:
    employee.address_line1 = addr.address
    employee.address_line2 = addr.address_line2
    employee.city = addr.city
    employee.state = addr.state
    employee.zip_code = addr.zip_code


def _has_address(addr: "UsAddress") -> bool:
    return any((addr.address, addr.address_line2, addr.city, addr.state,
                addr.zip_code))


def person_address(employee: StoreEmployee, login: User | None) -> "UsAddress":
    """The address the person form shows: the record's, else (a pair
    saved before the fields merged, with no address on the record) the
    whole of the login's. Never a mix of the two."""
    from api.Core.Address import address_of
    mine = record_address(employee)
    if _has_address(mine) or login is None:
        return mine
    return address_of(login)


def person_phone(employee: StoreEmployee, login: User | None) -> str:
    """The phone the person signs in with, else the row's own."""
    theirs = (login.phone or "").strip() if login is not None else ""
    return theirs or (employee.phone or "").strip()


def _own_login(db: Session, employee: StoreEmployee) -> User | None:
    """The record's linked login when it signs in at THIS store."""
    if employee.user_id is None:
        return None
    user = db.get(User, int(employee.user_id))
    if user is None or user.store_id != employee.store_id:
        return None
    return user


def sync_login_profile(
    db: Session, employee: StoreEmployee, *,
    name: str | None = None,
    address: bool = False,
) -> None:
    """Push the record's name and (``address``) its whole US address
    onto its linked login; the email / phone half is
    ``sync_login_identity``. An empty name never blanks the login's.
    Caller commits."""
    from api.Core.Address import set_address
    user = _own_login(db, employee)
    if user is None:
        return
    if name is not None and name.strip():
        user.full_name = name.strip()[:120]
    if address:
        set_address(user, record_address(employee))
    db.flush()


def sync_employee_from_login(db: Session, user: User) -> None:
    """The login changed its own name, email, phone or address: the
    person's row at their own store follows, and their email at every
    store they work at. Caller commits."""
    from api.Core.Address import address_of
    rows = (
        db.query(StoreEmployee).filter(StoreEmployee.user_id == user.id).all()
    )
    for e in rows:
        if e.store_id != user.store_id:
            e.email = _login_email(user)[:255]
            continue
        if (user.full_name or "").strip():
            e.name = str(user.full_name).strip()[:120]
        e.email = (user.email or "").strip()[:255]
        e.phone = (user.phone or "").strip()[:40]
        _set_record_address(e, address_of(user))
    if rows:
        db.flush()


def fill_from_login(
    db: Session, employee: StoreEmployee, *, write_login: bool = True,
) -> None:
    """Just linked: the record takes the login's email and phone (how
    the person signs in never changes by linking, and a later save of
    the record must not move it either), its empty address takes the
    login's, and (``write_login``) the login takes the record's name and
    address. Any invite still open for the record ends: it has its login
    now. Caller commits."""
    from api.Modules.Auth.Services.invites import cancel_invites_for_record
    cancel_invites_for_record(db, int(employee.store_id), int(employee.id))
    user = _own_login(db, employee)
    if user is None:
        # From another store: their email is shown, nothing else of
        # their profile is copied here.
        theirs = db.get(User, int(employee.user_id or 0))
        employee.email = person_email(employee, theirs)[:255]
        db.flush()
        return
    employee.email = person_email(employee, user)[:255]
    employee.phone = person_phone(employee, user)[:40]
    # No address on the record: it takes the login's whole address;
    # otherwise the login takes the record's.
    _set_record_address(employee, person_address(employee, user))
    if write_login:
        sync_login_profile(db, employee, name=employee.name, address=True)
    db.flush()


def _record_of(db: Session, store_id: int, user_id: int) -> StoreEmployee | None:
    return (
        db.query(StoreEmployee)
        .filter(StoreEmployee.store_id == int(store_id),
                StoreEmployee.user_id == int(user_id))
        .first()
    )


def _login_name(user: User) -> str:
    return ((user.full_name or "").strip() or str(user.username or ""))[:120]


def _new_line(db: Session, user: User, store_id: int) -> StoreEmployee:
    """A row of the login's own, payroll off. Flushes."""
    record = StoreEmployee(
        store_id=store_id, user_id=user.id, name=_login_name(user),
        is_active=bool(user.is_active), payroll_enabled=False,
    )
    db.add(record)
    db.flush()
    fill_from_login(db, record, write_login=False)
    return record


def ensure_record_for_login(
    db: Session, user: User, *, store_id: int | None = None,
    record: StoreEmployee | None = None, write_login: bool = True,
) -> StoreEmployee | None:
    """The person's one row at a store (their own, or ``store_id``, a
    further one they work at). ``record`` is the row an invite was made
    for; else the row that waits for this login (``line_waiting_for``);
    else a new one, payroll off. Somebody who comes back to a row that
    was switched off is on again. A row that was there gives the login
    its name and address, unless ``write_login`` is off. Flushes;
    caller commits."""
    sid = int(store_id if store_id is not None else user.store_id or 0)
    if (not sid or user.deleted_at is not None
            or (user.role or "") not in _LINKABLE_ROLES):
        return None
    mine = _record_of(db, sid, int(user.id))
    if mine is None:
        if (record is None or record.user_id is not None
                or record.store_id != sid):
            record = line_waiting_for(
                db, sid, _login_email(user), user.full_name,
            )
        if record is None:
            return _new_line(db, user, sid)
        record.user_id = user.id
        db.flush()
        fill_from_login(db, record, write_login=write_login)
        mine = record
    if user.is_active and not mine.is_active:
        mine.is_active = True
        db.flush()
    return mine


def has_nothing_on_it(db: Session, employee: StoreEmployee) -> bool:
    """Nothing of the person would be lost with this row: payroll off,
    no pay details or birthday typed, no hours, shifts, passkey or
    transfers. The only rows anything here deletes."""
    from api.Modules.Audit.Models import TransferAudit
    from api.Modules.TimeClock.Models import (
        StoreEmployeePasskey, TimeClockEntry, TimeClockShift,
    )
    from api.Modules.Transfers.Models import Transfer
    if (employee.payroll_enabled or employee.hourly_rate or employee.hired_on
            or employee.date_of_birth or employee.payroll_schedule):
        return False
    sid, eid = int(employee.store_id), int(employee.id)
    return not any(
        db.query(model.id)
        .filter(model.store_id == sid, column == eid)
        .first()
        for model, column in (
            (TimeClockEntry, TimeClockEntry.store_employee_id),
            (TimeClockShift, TimeClockShift.store_employee_id),
            (StoreEmployeePasskey, StoreEmployeePasskey.store_employee_id),
            (Transfer, Transfer.employee_id),
            (TransferAudit, TransferAudit.employee_id),
        )
    )


def let_login_go(db: Session, user: User, store_id: int) -> None:
    """The login no longer works at ``store_id`` (deleted, or a person
    of another store taken off): their row goes when nothing is on it;
    else the person stays, without a login, and somebody from another
    store is switched off. Caller commits."""
    record = _record_of(db, store_id, int(user.id))
    if record is None:
        return
    if has_nothing_on_it(db, record):
        db.delete(record)
    else:
        record.user_id = None
        if record.store_id != user.store_id:
            record.is_active = False
    db.flush()


def update_employee_hr(
    db: Session, employee: StoreEmployee,
    *,
    hired_on: date | None = None,
    date_of_birth: date | None = None,
    email: str | None = None,
    phone: str | None = None,
    address_line1: str | None = None,
    address_line2: str | None = None,
    city: str | None = None,
    state: str | None = None,
    zip_code: str | None = None,
    payroll_schedule: str | None = None,
    payroll_enabled: bool | None = None,
    clear_hired_on: bool = False,
    clear_date_of_birth: bool = False,
) -> StoreEmployee:
    """PATCH-style HR-field update. ``None`` = unchanged; the two
    ``clear_*`` flags reset the nullable dates (a date field can't
    use None as its clear sentinel). Caller commits."""
    if clear_hired_on:
        employee.hired_on = None
    elif hired_on is not None:
        employee.hired_on = hired_on
    if clear_date_of_birth:
        employee.date_of_birth = None
    elif date_of_birth is not None:
        employee.date_of_birth = date_of_birth
    if email is not None:
        employee.email = email.strip()[:255]
    if phone is not None:
        employee.phone = phone.strip()[:40]
    given = (address_line1, address_line2, city, state, zip_code)
    if any(v is not None for v in given):
        # The US standard (api/Core/Address.py): a refused part raises
        # ``AddressError`` (a ValueError naming the field) before any
        # part is written.
        from api.Core.Address import clean_address
        now = record_address(employee)
        _set_record_address(employee, clean_address(
            address=address_line1 if address_line1 is not None else now.address,
            address_line2=(
                address_line2 if address_line2 is not None else now.address_line2
            ),
            city=city if city is not None else now.city,
            state=state if state is not None else now.state,
            zip_code=zip_code if zip_code is not None else now.zip_code,
        ))
    if payroll_schedule is not None:
        schedule = payroll_schedule.strip().lower()
        if schedule not in PAYROLL_SCHEDULES:
            raise ValueError(
                "Payroll schedule must be one of: "
                + ", ".join(s for s in PAYROLL_SCHEDULES if s)
                + " (or empty).",
            )
        employee.payroll_schedule = schedule
    if payroll_enabled is not None:
        # Only the switch moves: what was typed under it stays.
        employee.payroll_enabled = bool(payroll_enabled)
    db.flush()
    return employee


def link_employee_user(
    db: Session, store_id: int, employee: StoreEmployee, user_id: int,
) -> StoreEmployee:
    """This person and that login are one: the login's own row goes and
    the login hangs on ``employee``. Refused when something is on the
    row that would go, and when the person has a login. Caller
    commits."""
    user = db.get(User, int(user_id))
    if (user is None or user.store_id != store_id
            or user.deleted_at is not None):
        # Opaque: cross-store ids look identical to unknown ids.
        raise EmployeeLinkError("User not found on this store.")
    if (user.role or "") not in _LINKABLE_ROLES:
        raise EmployeeLinkError(
            "Only store admin/employee logins can be linked.",
        )
    if employee.user_id is not None and employee.user_id != user.id:
        raise EmployeeLinkError(
            "This person already has a login. Unlink it first.",
        )
    own = _record_of(db, store_id, int(user.id))
    if own is not None and own.id != employee.id:
        if not has_nothing_on_it(db, own):
            raise EmployeeLinkError(
                f"{own.name} has payroll, hours or transfers of their own, "
                "so the two can't be joined.",
            )
        db.delete(own)
        db.flush()
    employee.user_id = user.id
    db.flush()
    return employee


def unlink_employee_user(
    db: Session, employee: StoreEmployee,
) -> StoreEmployee:
    """The login turned out to be somebody else's: two people from now
    on. The login keeps signing in, with a row of its own; this row
    keeps its history and loses the email and phone, which were the
    login's. A person from another store is removed, not unlinked."""
    if employee.user_id is None:
        return employee
    user = _own_login(db, employee)
    if user is None:
        raise EmployeeLinkError(
            "This person signs in at their own store. Use Remove from "
            "this store.",
        )
    employee.user_id = None
    employee.email = ""
    employee.phone = ""
    db.flush()
    _new_line(db, user, int(employee.store_id))
    return employee


def list_employees(
    db: Session, store_id: int,
) -> list[tuple[StoreEmployee, User | None, StoreMember | None]]:
    """Everybody at the store, once each, by name: the row, the login on
    it, and what a person from another store holds here."""
    return [
        (e, u, m) for e, u, m in
        db.query(StoreEmployee, User, StoreMember)
        .outerjoin(User, StoreEmployee.user_id == User.id)
        .outerjoin(StoreMember, and_(
            StoreMember.user_id == StoreEmployee.user_id,
            StoreMember.store_id == StoreEmployee.store_id,
        ))
        .filter(StoreEmployee.store_id == int(store_id))
        .order_by(func.lower(StoreEmployee.name), StoreEmployee.id)
        .all()
    ]


# ── Logins from before 2026-12-28 ───────────────────────────────


def _logins_without_a_record(db: Session) -> dict[int, list[int]]:
    """By store: the ids of the live logins, own and from other stores,
    with no row there. Two cheap queries, empty once every login has
    one. Ids, not the logins: a session that holds every login of the
    platform goes through all of them again at each store's commit."""
    live = (User.deleted_at.is_(None), User.role.in_(_LINKABLE_ROLES),
            StoreEmployee.id.is_(None))
    own = (
        db.query(User.store_id, User.id)
        .outerjoin(StoreEmployee, and_(
            StoreEmployee.user_id == User.id,
            StoreEmployee.store_id == User.store_id,
        ))
        .filter(User.store_id.isnot(None), *live)
        .order_by(User.id).all()
    )
    from_others = (
        db.query(StoreMember.store_id, User.id)
        .join(User, User.id == StoreMember.user_id)
        .outerjoin(StoreEmployee, and_(
            StoreEmployee.user_id == StoreMember.user_id,
            StoreEmployee.store_id == StoreMember.store_id,
        ))
        .filter(*live)
        .order_by(User.id).all()
    )
    out: dict[int, list[int]] = {}
    for sid, uid in [*own, *from_others]:
        out.setdefault(int(sid), []).append(int(uid))
    return out


def _invited_record(
    db: Session, store_id: int, user: User,
) -> StoreEmployee | None:
    """The row the invite this login accepted was made for."""
    from api.Modules.Tenancy.Models import StoreInvite
    return (
        db.query(StoreEmployee)
        .join(StoreInvite, StoreInvite.store_employee_id == StoreEmployee.id)
        .filter(
            StoreInvite.store_id == store_id,
            StoreInvite.accepted_by == user.id,
            StoreEmployee.store_id == store_id,
            StoreEmployee.user_id.is_(None),
        )
        .order_by(StoreInvite.id.desc())
        .first()
    )


def _surely_theirs(
    db: Session, store_id: int, logins: list[User],
) -> dict[int, tuple[StoreEmployee, str]]:
    """``{user id: (row, why)}`` for the logins whose row is there
    already. Sure is the invite they accepted for it; else a full name,
    or an email with names that can be one person's, that ONE login and
    ONE row of the store have, counting everybody who works there. When
    two could be it, on either side, nobody is joined: the Admin does it
    with "Link an existing login"."""
    from collections import Counter, defaultdict
    from api.Modules.Auth.Services.identity import normalize_email
    out: dict[int, tuple[StoreEmployee, str]] = {}
    for user in logins:
        invited = _invited_record(db, store_id, user)
        if invited is not None and invited not in [e for e, _ in out.values()]:
            out[int(user.id)] = (
                invited, "the invite they accepted was for this person",
            )
    given = {int(e.id) for e, _ in out.values()}
    working = (
        db.query(User)
        .outerjoin(StoreMember, and_(
            StoreMember.user_id == User.id, StoreMember.store_id == store_id,
        ))
        .filter(User.deleted_at.is_(None),
                or_(User.store_id == store_id, StoreMember.id.isnot(None)))
        .all()
    )
    names = Counter(_same_name(u.full_name) for u in working)
    emails = Counter(normalize_email(_login_email(u)) for u in working)
    named: dict[str, list[StoreEmployee]] = defaultdict(list)
    mailed: dict[str, list[StoreEmployee]] = defaultdict(list)
    for e in db.query(StoreEmployee).filter_by(store_id=store_id):
        named[_same_name(e.name)].append(e)
        mailed[normalize_email(e.email or "")].append(e)
    claims: dict[int, list[tuple[int, StoreEmployee, str]]] = defaultdict(list)
    for user in logins:
        if int(user.id) in out:
            continue
        name = _same_name(user.full_name)
        email = normalize_email(_login_email(user))
        could: dict[int, tuple[StoreEmployee, str]] = {}
        if email and emails[email] == len(mailed[email]) == 1:
            row = mailed[email][0]
            if _can_be_one_person(row.name, user.full_name):
                could[int(row.id)] = (row, "the same email")
        if name and names[name] == len(named[name]) == 1:
            row = named[name][0]
            could.setdefault(int(row.id), (row, "the same name, once each"))
        if len(could) == 1:
            ((row, why),) = could.values()
            claims[int(row.id)].append((int(user.id), row, why))
    for row_id, claimed in claims.items():
        if len(claimed) == 1 and row_id not in given:
            uid, row, why = claimed[0]
            if row.user_id is None:
                out[uid] = (row, why)
    return out


def _join_from_before(
    db: Session, user: User, record: StoreEmployee, why: str,
) -> None:
    """The start puts an old login on a row that was there: nothing is
    written on the login, nobody is switched on, and the store's log
    says so, for nobody asked for it and it can be undone. The email and
    phone that sign the person in are shown from now on, so others typed
    on the row are kept in the log."""
    from api.Modules.Audit.Services import record_operator_action
    from api.Modules.Auth.Services.identity import (
        normalize_email, normalize_phone,
    )
    email, phone = (record.email or "").strip(), (record.phone or "").strip()
    record.user_id = user.id
    db.flush()
    fill_from_login(db, record, write_login=False)
    before = [
        typed for typed, clean, now in (
            (email, normalize_email, record.email),
            (phone, normalize_phone, record.phone),
        ) if typed and clean(typed) != clean(now)
    ]
    record_operator_action(
        db, store_id=int(record.store_id), user_id=None,
        user_name="DineroBook", user_role="", action="link_employee_login",
        target_type="team_member", target_id=str(record.id),
        target_label=(record.name or "")[:160],
        summary=(
            f"joined with the login {user.username!r}: {why}. Unlink login "
            "on the person's page takes them apart"
            + (f". Here before: {', '.join(before)}" if before else "")
        ),
    )


def _give_records(db: Session, store_id: int, ids: list[int]) -> None:
    """One store's logins. The store is held: the other web worker
    starts at the same moment, and finds them done."""
    from api.Core.Database import lock_store
    lock_store(db, store_id)
    logins = [
        u for u in db.query(User).filter(User.id.in_(ids)).order_by(User.id)
        if _record_of(db, store_id, int(u.id)) is None
    ]
    theirs = _surely_theirs(db, store_id, logins)
    for user in logins:
        if int(user.id) in theirs:
            _join_from_before(db, user, *theirs[int(user.id)])
        else:
            _new_line(db, user, store_id)


def _let_go_of_people_gone(db: Session) -> None:
    """A row of somebody of another store who was taken off by the
    release that ran beside this one in a deploy: that one did not know
    of the row."""
    gone = (
        db.query(StoreEmployee.store_id, User)
        .join(User, User.id == StoreEmployee.user_id)
        .outerjoin(StoreMember, and_(
            StoreMember.user_id == StoreEmployee.user_id,
            StoreMember.store_id == StoreEmployee.store_id,
        ))
        .filter(StoreMember.id.is_(None),
                or_(User.store_id.is_(None),
                    User.store_id != StoreEmployee.store_id))
        .all()
    )
    for sid, user in gone:
        let_login_go(db, user, int(sid))


def give_every_login_a_record(
    db: Session, log: logging.Logger | None = None,
) -> None:
    """At boot: every login from before 2026-12-28 gets its row, and a
    row that held another email than its login shows the login's. One
    commit per store, so one bad store never blocks the others; nothing
    left to do is four empty queries."""
    log = log or logging.getLogger(__name__)
    stale = (
        db.query(StoreEmployee, User)
        .join(User, User.id == StoreEmployee.user_id)
        .filter(User.email.isnot(None), User.email != "",
                func.lower(func.trim(StoreEmployee.email))
                != func.lower(func.trim(User.email)))
        .all()
    )
    for record, user in stale:
        record.email = (user.email or "").strip()[:255]
    _let_go_of_people_gone(db)
    db.commit()
    for store_id, ids in _logins_without_a_record(db).items():
        try:
            _give_records(db, store_id, ids)
            db.commit()
        except Exception as exc:
            db.rollback()
            log.warning(
                "Store %s: logins %s got no employee row: %s",
                store_id, ids, exc,
            )
