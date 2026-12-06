"""Every old "support" login becomes a staff login with a Support role.

The owner, 2026-12-05: the superadmin's Users and Staff pages become
one Users page, and the team is made in one place ("staff aur user
alag alag q ha ? usko hum ek kar sakte hana ?", "Abhi banao"). The
tickets-only ``support`` role was an older way to add a team member;
a staff role does the same job, so the role goes and its logins move
over. This runs at every boot (``api.Core.Boot.init_db``) and is a
no-op once no ``role == "support"`` row is left.

- **The role.** The converted logins get a staff role holding exactly
  what support held: Tickets view and reply (``sa_tickets`` read +
  update). An existing role with exactly those grants is reused;
  otherwise one is made, named "Support" (or "Support tickets" when
  "Support" is taken by a role with other grants).
- **The login.** ``role`` becomes ``staff`` with that role. Name,
  email, password and the on / off switch stay as they were, and so
  does the 7-day password-only sign-in (staff has the same). Open
  sessions end, so the next sign-in carries the new role.
- One superadmin audit row per login (``convert_support_to_staff``),
  so a conversion can be undone by hand.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

AUDIT_ACTION = "convert_support_to_staff"

# What the support role allowed (``permissions_for("support")``).
SUPPORT_GRANTS: frozenset[tuple[str, str]] = frozenset({
    ("sa_tickets", "read"), ("sa_tickets", "update"),
})
_NAMES = ("Support", "Support tickets")


def _support_role(db: Session) -> int:
    """The id of a staff role holding exactly the support grants,
    made when there is none. Flushes, does not commit."""
    from api.Modules.Staff.Models import StaffRole, StaffRoleGrant

    for role in db.query(StaffRole).order_by(StaffRole.id).all():
        if {(g.area, g.action) for g in role.grants} == SUPPORT_GRANTS:
            return int(role.id)
    taken = {
        str(n).lower() for (n,) in db.query(func.lower(StaffRole.name)).all()
    }
    name = next((n for n in _NAMES if n.lower() not in taken), None)
    if name is None:  # pragma: no cover - both names held by other roles
        name = f"Support {len(taken) + 1}"
    role = StaffRole(name=name, created_by=None)
    for area, action in sorted(SUPPORT_GRANTS):
        role.grants.append(StaffRoleGrant(area=area, action=action))
    db.add(role)
    db.flush()
    return int(role.id)


def convert_support_to_staff(
    db: Session, log: logging.Logger | None = None,
) -> list[int]:
    """Convert every support login; returns the converted user ids.
    Each login commits on its own, so one bad row never blocks the
    rest (it is logged and tried again at the next boot)."""
    from api.Modules.Audit.Services.recorder import record_superadmin_action
    from api.Modules.Auth.Services.principal import revoke_refresh_tokens
    from api.Modules.Tenancy.Models import User

    log = log or logging.getLogger("dinerobook")
    ids = [
        int(r[0])
        for r in db.query(User.id).filter(User.role == "support").all()
    ]
    if not ids:
        return []
    done: list[int] = []
    for uid in ids:
        # ``Any``: User still declares its columns as ``Column``.
        user: Any = db.get(User, uid)
        if user is None or user.role != "support":
            continue
        try:
            role_id = _support_role(db)
            user.role = "staff"
            user.store_id = None
            user.staff_role_id = role_id
            db.flush()
            ended = int(revoke_refresh_tokens(db, user_id=uid) or 0)
            record_superadmin_action(
                db, admin_id=None, admin_name="System",
                action=AUDIT_ACTION, target_type="user",
                target_id=str(uid),
                details=(
                    f"{user.username}: role support -> staff with staff "
                    f"role {role_id} (tickets view and reply); "
                    f"{ended} sessions ended"
                ),
            )
            db.commit()
            done.append(uid)
        except Exception as exc:  # pragma: no cover - logged, retried
            db.rollback()
            log.warning("Support login %s not converted to staff: %s", uid, exc)
    if done:
        log.info("Converted support logins to staff: %s", done)
    return done


__all__ = ["AUDIT_ACTION", "SUPPORT_GRANTS", "convert_support_to_staff"]
