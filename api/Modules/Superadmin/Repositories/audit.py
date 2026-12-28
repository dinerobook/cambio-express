"""Superadmin audit-log SQL helpers.

The superadmin action history is read-only (writes happen via
``record_superadmin_action`` in the recorder Service). These
helpers build the filtered + paginated Query the activity page
needs, and say what each row's target really is.
"""
from typing import Any, Sequence

from sqlalchemy import or_
from sqlalchemy.orm import Query, Session

from api.Modules.Audit.Models import SuperadminAuditLog

# Actions the superadmin pages audit through the store helper
# (``_audit_store`` in Superadmin Controllers) whose target is not a
# store. Before 2026-12-17 every one of them was written with
# ``target_type="store"`` and the target's own id (a user's id for
# ``disable_user``), so the log read "store #4" for a login. New rows
# carry the right type; ``audit_target_type`` reads old rows right too.
NON_STORE_TARGETS: dict[str, str] = {
    "enable_user": "user",
    "disable_user": "user",
    "reset_2fa": "user",
    "force_password_reset": "user",
    "revoke_user_sessions": "user",
    "impersonate_user": "user",
    "impersonation_ended": "user",
    "maintenance_mode_toggle": "platform",
    "new_advanced_code": "platform",
    "create_department_type": "department_type",
    "update_department_type": "department_type",
    "delete_department_type": "department_type",
    "create_department_type_group": "department_type_group",
    "update_department_type_group": "department_type_group",
    "delete_department_type_group": "department_type_group",
    "order_department_type_groups": "department_type_group",
}


def audit_target_type(action: str, stored: str) -> str:
    """The row's real target type: ``stored``, except a ``store`` the
    store helper wrote for an action whose target is something else."""
    if (stored or "") in ("", "store"):
        return NON_STORE_TARGETS.get(action or "", stored or "")
    return stored


def superadmin_audit_query(
    db: Session, *, action: str = "", q: str = "",
    actions: Sequence[str] = (),
) -> "Query[SuperadminAuditLog]":
    """Base Query for the superadmin activity feed. Returns the
    Query — caller paginates via ``api.Core.Pagination.paginate``.

    ``action`` is the old case-insensitive substring filter on the
    action. ``q`` is the page's search box: it matches the action
    (a space counts as "_", so "disable user" finds ``disable_user``),
    who did it, the details, and the target's type and id.
    ``actions`` are the action slugs whose words (in the reader's
    language, worked out by the page) contain the search: a row with
    one of them matches too."""
    query = db.query(SuperadminAuditLog)
    if action:
        query = query.filter(SuperadminAuditLog.action.ilike(f"%{action}%"))
    needle = (q or "").strip()
    if needle:
        like = f"%{needle}%"
        slug = "%" + "_".join(needle.split()) + "%"
        matches = [
            SuperadminAuditLog.action.ilike(slug),
            SuperadminAuditLog.admin_name.ilike(like),
            SuperadminAuditLog.details.ilike(like),
            SuperadminAuditLog.target_type.ilike(slug),
            SuperadminAuditLog.target_id.ilike(like),
        ]
        named = [a for a in actions if a]
        if named:
            matches.append(SuperadminAuditLog.action.in_(named))
        query = query.filter(or_(*matches))
    # Newest first; two rows written in the same instant (one request
    # that audits twice) keep the order they were written in, instead
    # of whatever the database picks (QA, 2026-12-03).
    return query.order_by(
        SuperadminAuditLog.created_at.desc(), SuperadminAuditLog.id.desc(),
    )


def audit_target_names(
    db: Session, rows: list[Any],
) -> dict[tuple[str, str], tuple[str, int | None]]:
    """Name each row's target, for one page of rows: a store's name, a
    login's username (and the store it belongs to, so the page can
    link to it), a staff role's or a ticket's subject. Keyed by
    (target type, target id); a target that no longer exists is left
    out and shows by its number."""
    from api.Modules.Staff.Models import StaffRole
    from api.Modules.Support.Models import SupportTicket
    from api.Modules.Tenancy.Models import Store, User

    wanted: dict[str, set[int]] = {}
    for r in rows:
        kind = audit_target_type(r.action or "", r.target_type or "")
        tid = str(r.target_id or "")
        if tid.isdigit():
            wanted.setdefault(kind, set()).add(int(tid))
    out: dict[tuple[str, str], tuple[str, int | None]] = {}
    if wanted.get("store"):
        for sid, name in db.query(Store.id, Store.name).filter(
            Store.id.in_(wanted["store"]),
        ):
            out[("store", str(sid))] = (str(name or ""), int(sid))
    people = wanted.get("user", set()) | wanted.get("staff", set())
    if people:
        for uid, username, store_id in db.query(
            User.id, User.username, User.store_id,
        ).filter(User.id.in_(people)):
            # A deleted staff login's username carries "~deleted~id".
            name = str(username or "").split("~deleted~")[0]
            sid = int(store_id) if store_id is not None else None
            out[("user", str(uid))] = (name, sid)
            out[("staff", str(uid))] = (name, None)
    if wanted.get("staff_role"):
        for rid, name in db.query(StaffRole.id, StaffRole.name).filter(
            StaffRole.id.in_(wanted["staff_role"]),
        ):
            out[("staff_role", str(rid))] = (str(name or ""), None)
    # A store switch is "<flag key>:<store id>": its label and the
    # store's name, so the row reads "Fuel book · Store B", not
    # "#fuel_book:2" (browser pass 2, 2026-12-18).
    switches: dict[str, tuple[str, int]] = {}
    for r in rows:
        tid = str(r.target_id or "")
        if (r.target_type or "") == "feature_flag" and ":" in tid:
            key, _, sid_text = tid.rpartition(":")
            if key and sid_text.isdigit():
                switches[tid] = (key, int(sid_text))
    if switches:
        from api.Modules.Billing.Models import FeatureFlag
        labels = {
            str(k): str(label or "") for k, label in db.query(
                FeatureFlag.key, FeatureFlag.label,
            ).filter(FeatureFlag.key.in_({k for k, _ in switches.values()}))
        }
        store_names = {
            int(sid): str(name or "") for sid, name in db.query(
                Store.id, Store.name,
            ).filter(Store.id.in_({s for _, s in switches.values()}))
        }
        for tid, (key, sid) in switches.items():
            label = labels.get(key) or key
            name = store_names.get(sid)
            out[("feature_flag", tid)] = (
                f"{label} · {name}" if name else label, sid,
            )
    if wanted.get("support_ticket"):
        for tid, subject, sid in db.query(
            SupportTicket.id, SupportTicket.subject, SupportTicket.store_id,
        ).filter(SupportTicket.id.in_(wanted["support_ticket"])):
            out[("support_ticket", str(tid))] = (
                str(subject or ""), int(sid) if sid is not None else None,
            )
    return out
