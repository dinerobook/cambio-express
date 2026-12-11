"""Who gets a store's emails: the one audience query.

The daily summary, the missed-shift digest, the locked-day digest and
the trial reminders all mail the same people: the store's admins
(its own and those who are Admin here from another store), active,
with an email address, not
hard-bounced (Resend told us the address is dead), and with that
email's own switch on. Each switch is independent, so turning one
email off never stops another. This was four hand copies of the same
query; each sender now names only its switch.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session


def store_email_allowed(db: Session, store: Any, email_flag: str) -> bool:
    """Whether ``store`` gets this kind of email at all: its own
    switch on the superadmin store page (Modules tab, Emails; owner,
    2026-12-11). On unless switched off for the store."""
    if store is None:
        return True
    from api.Modules.Billing.Services.feature_flags import store_feature_enabled
    return store_feature_enabled(db, store, email_flag)


def store_email_recipients(
    db: Session, store: Any, toggle: str,
    boxes: tuple[tuple[str, str], ...], *, email_flag: str,
) -> list[Any]:
    """The Admins of ``store`` whose ``User.<toggle>`` is on and who
    hold every one of ``boxes`` there: its own admin logins plus the
    people who are Admin here from another store (Auth INVARIANTS
    "Store members"). Each person appears once.

    The boxes are the alert's (owner, 2026-12-08: a box decides). For
    now an alert still reaches only Admins: the toggles start ON for
    every login, so sending to every holder would start mail nobody
    chose (an accountant's daily summary, an employee's missed
    shifts). Who else receives them is the owner's call.

    ``email_flag`` is the store's switch for this email
    (``store_email_allowed``): off, nobody gets it."""
    if not store_email_allowed(db, store, email_flag):
        return []
    from api.Core.Permissions import resolve_user_grants
    from api.Modules.Tenancy.Models import StoreMember, User

    member_roles = {
        int(row.user_id): str(row.role or "")
        for row in db.query(StoreMember).filter_by(store_id=store.id).all()
    }
    conds = [User.store_id == store.id]
    if member_roles:
        conds.append(User.id.in_(list(member_roles)))
    candidates = (
        db.query(User)
          .filter(
              User.is_active == True,  # noqa: E712 — SQLAlchemy boolean
              User.deleted_at.is_(None),
              User.email != "",
              getattr(User, toggle) == True,  # noqa: E712
              User.email_bounced_at.is_(None),
              or_(*conds),
          )
          .all()
    )
    out: dict[int, Any] = {}
    for u in candidates:
        role = str(
            (u.role if u.store_id == store.id
             else member_roles.get(int(u.id), "")) or ""
        )
        if role != "admin":
            continue
        held = resolve_user_grants(int(u.id), role, int(store.id))
        if all(b in held for b in boxes):
            out[int(u.id)] = u
    return list(out.values())
