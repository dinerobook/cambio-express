"""The search box over a store's audit feed.

The store's Audit log and a person's own Activity page read the same
two tables (``OperatorAuditLog`` + ``TransferAudit``), so what their
search finds is said here once.
"""
from typing import Any

from sqlalchemy import or_, select


def parse_actions(actions: str) -> list[str]:
    """The ``actions`` query string (comma-separated slugs) as a list."""
    return [a.strip() for a in actions.split(",")[:200] if a.strip()]


def search_feeds(
    op_q: Any, tx_q: Any, q: str, actions: str = "",
) -> tuple[Any, Any]:
    """Narrow both feeds to the rows that contain ``q``: what was
    done (a space counts as "_"), who did it, what it was done to and
    the details. ``actions`` are the action slugs whose words, in the
    reader's language, contain the search (the page works them out):
    their rows match too. An empty ``q`` narrows nothing."""
    from api.Modules.Audit.Models import OperatorAuditLog, TransferAudit
    from api.Modules.Tenancy.Models import User

    needle = (q or "").strip()
    if not needle:
        return op_q, tx_q
    like = f"%{needle}%"
    slug = "%" + "_".join(needle.split()) + "%"
    named = parse_actions(actions)
    people = select(User.id).where(
        or_(User.full_name.ilike(like), User.username.ilike(like)),
    )
    op_q = op_q.filter(or_(
        OperatorAuditLog.action.ilike(slug),
        OperatorAuditLog.action.in_(named),
        OperatorAuditLog.user_name.ilike(like),
        OperatorAuditLog.target_type.ilike(slug),
        OperatorAuditLog.target_id.ilike(like),
        OperatorAuditLog.target_label.ilike(like),
        OperatorAuditLog.summary.ilike(like),
    ))
    tx_q = tx_q.filter(or_(
        TransferAudit.action.ilike(slug),
        TransferAudit.action.in_(named),
        TransferAudit.employee_name.ilike(like),
        TransferAudit.user_id.in_(people),
        TransferAudit.summary.ilike(like),
    ))
    return op_q, tx_q
