"""Every person once, for the logins from before 2026-12-28 — Service.

Runs at boot only (``api/Core/Boot.py``), after the conversions that
make the last Admins and members. A login with no row at a store gets
one: the row that was there when it is surely that person's
(``_surely_theirs``), else a new one. The rule for a person is
``employees.py``'s; every case, with its test: ``../SCENARIOS.md``.

Nobody is signed in here, so the log lines are written with the raw
recorder under the name "DineroBook": the helper every route uses
(``api.Core.Audit.audit_operator``) needs a caller's claims.
"""
import logging

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from api.Modules.Admin.Services.employees import (
    _LINKABLE_ROLES,
    _can_be_one_person,
    _login_email,
    _new_line,
    _record_of,
    _same_name,
    fill_from_login,
    let_login_go,
)
from api.Modules.Tenancy.Models import StoreEmployee, StoreMember, User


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
