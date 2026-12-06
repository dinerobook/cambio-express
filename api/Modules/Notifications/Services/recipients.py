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


def store_email_recipients(db: Session, store: Any, toggle: str) -> list[Any]:
    """The Admins of ``store`` whose ``User.<toggle>`` is on: its own
    admin logins plus the people who are Admin here from another store
    (Auth INVARIANTS "Store members"). Each person appears once."""
    from api.Modules.Tenancy.Models import StoreMember, User

    member_admin_ids = [
        row.user_id for row in
        db.query(StoreMember).filter_by(store_id=store.id, role="admin").all()
    ]
    own_admin = (User.store_id == store.id) & (User.role == "admin")
    conds = [own_admin]
    if member_admin_ids:
        conds.append(User.id.in_(member_admin_ids))
    candidates = (
        db.query(User)
          .filter(
              User.is_active == True,  # noqa: E712 — SQLAlchemy boolean
              User.email != "",
              getattr(User, toggle) == True,  # noqa: E712
              User.email_bounced_at.is_(None),
              or_(*conds),
          )
          .all()
    )
    return list({u.id: u for u in candidates}.values())
