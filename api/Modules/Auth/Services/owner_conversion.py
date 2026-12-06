"""Every "owner" login becomes an Admin of each store it owns.

The owner, 2026-12-04: there is no owner role and no Owner overview
any more; whoever owns a store is its Admin ("jo Malik honga uska
role admin honga owner word use nahi honga", "live user ko admin
bana do"). This runs at every boot (``api.Core.Boot.init_db``) and is
a no-op once no ``role == "owner"`` row is left.

For each owner login:

- **Own store.** ``User.store_id`` if set, else the lowest store id
  it is linked to (``tenancy_store_owner_link``). The login becomes
  ``role="admin"`` there. ``module_access`` and ``store_role_id`` are
  cleared: an owner was never limited by them, an admin is.
- **Every other linked store** gets a store member row with role
  ``admin`` (Auth INVARIANTS "Store members"), so the same login
  switches between its stores as before.
- **A per-user permission overlay** left in any of those stores is
  cleared, so the person resolves exactly like that store's Admin.
- **An owner linked to no store** has nothing to be Admin of: the
  login is switched off (``is_active=False``) and stays in the table.
- One superadmin audit row per login (``convert_owner_to_admin``)
  names the old role, the old and new own store and every store it
  was added to, so a conversion can be undone by hand.

The owner links themselves are KEPT: they still decide which stores
share customers and check-cashing records (Customers invariant 5,
CheckCashing INVARIANTS) and who gets a store's emails.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

AUDIT_ACTION = "convert_owner_to_admin"


def _linked_store_ids(db: Session, user_id: int) -> list[int]:
    from api.Modules.Tenancy.Models import Store, StoreOwnerLink
    rows = (
        db.query(StoreOwnerLink.store_id)
        .join(Store, Store.id == StoreOwnerLink.store_id)
        .filter(StoreOwnerLink.owner_id == user_id)
        .all()
    )
    return sorted({int(r[0]) for r in rows})


def _convert_one(db: Session, user: Any) -> str:
    """Convert one owner row. Flushes, does not commit. Returns the
    audit details."""
    from api.Core.Permissions import (
        clear_user_permissions, user_has_custom_permissions,
    )
    from api.Modules.Auth.Services.members import member_row
    from api.Modules.Tenancy.Models import StoreMember

    linked = _linked_store_ids(db, int(user.id))
    old_store = user.store_id
    home = int(old_store) if old_store is not None else (
        linked[0] if linked else None
    )
    user.role = "admin"
    user.module_access = None
    user.store_role_id = None
    if home is None:
        user.is_active = False
        db.flush()
        return (
            "role owner -> admin; linked to no store, so the login "
            "is switched off"
        )
    user.store_id = home
    db.flush()

    added: list[int] = []
    for sid in linked:
        if sid == home or member_row(db, int(user.id), sid) is not None:
            continue
        db.add(StoreMember(
            user_id=int(user.id), store_id=sid, role="admin",
            added_by=None,
        ))
        added.append(sid)
    db.flush()

    cleared: list[int] = []
    for sid in sorted({home, *linked}):
        if user_has_custom_permissions(int(user.id), sid):
            clear_user_permissions(sid, int(user.id), session=db)
            cleared.append(sid)
    return (
        f"role owner -> admin; own store {old_store} -> {home}; "
        f"added as admin to stores {added}; "
        f"permission overlay cleared in stores {cleared}"
    )


def convert_owners_to_admins(
    db: Session, log: logging.Logger | None = None,
) -> list[int]:
    """Convert every owner login; returns the converted user ids.
    Each login commits on its own, so one bad row never blocks the
    rest (it is logged and tried again at the next boot)."""
    from api.Modules.Audit.Services.recorder import record_superadmin_action
    from api.Modules.Tenancy.Models import User

    log = log or logging.getLogger("dinerobook")
    ids = [
        int(r[0])
        for r in db.query(User.id).filter(User.role == "owner").all()
    ]
    done: list[int] = []
    for uid in ids:
        user = db.get(User, uid)
        if user is None or user.role != "owner":
            continue
        try:
            details = _convert_one(db, user)
            record_superadmin_action(
                db, admin_id=None, admin_name="System",
                action=AUDIT_ACTION, target_type="user",
                target_id=str(uid),
                details=f"{user.username}: {details}",
            )
            db.commit()
            done.append(uid)
        except Exception as exc:  # pragma: no cover - logged, retried
            db.rollback()
            log.warning("Owner %s not converted to admin: %s", uid, exc)
    if done:
        log.info("Converted owner logins to admin: %s", done)
    return done
