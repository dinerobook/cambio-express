"""Every store capability its own box: the one-time copy.

The owner (2026-12-02, list confirmed 2026-12-04): "store owner ki
sari permission ya missing permission banao". Nine things a store
did rode on a broader permission area or on the login's role. Each
is now its own area (``RBAC_RESOURCES``). An area that came out of an
older one (``SPLITS``) starts with exactly the access the older one
gave, for every role, store override, login, saved store role and
staff role's Store tab, so the day the boxes arrive nobody can do
more or less than the day before:

- Departments, Chart of accounts, Fuel setup, Register connection
  came from Day close Edit.
- Roles & access came from Users (View → View; Edit → Add, Edit and
  Delete).
- TV display came from Store settings (View → View, Edit → Edit).
- Payroll & shifts came from Time clock Edit.

Billing (Admin only before) and Support tickets (everyone before)
had no area; their shipped defaults say the same.

Where a row set mentions the old area without the action the new box
needs, the new box is written OFF (a ``__none__`` marker), never left
unmentioned: an unmentioned area falls back to the layer below, which
could hand it to someone whose own rows had turned the old area off.

Runs once per database (a ``platform_setting`` marker), at boot,
before the new areas' shipped defaults are seeded.
"""
from __future__ import annotations

import logging
from collections import defaultdict

from sqlalchemy.orm import Session

MARKER = "casbin_split:store_boxes"

# New area -> (old area, {old action: new actions}).
SPLITS: dict[str, tuple[str, dict[str, tuple[str, ...]]]] = {
    "departments": ("day_close", {"update": ("update",)}),
    "chart_of_accounts": ("day_close", {"update": ("update",)}),
    "fuel_setup": ("day_close", {"update": ("update",)}),
    "register_connection": ("day_close", {"update": ("update",)}),
    "roles": ("users", {
        "read": ("read",), "update": ("create", "update", "delete"),
    }),
    "tv_display": ("settings", {"read": ("read",), "update": ("update",)}),
    "payroll": ("time_clock", {"update": ("update",)}),
}


def split_grants(grants: set[tuple[str, str]]) -> dict[str, set[str]]:
    """The new areas' actions a grant set implies (View with any
    write, as everywhere), for every new area whose old area the set
    holds any action of."""
    from api.Core.Permissions import actions_for
    out: dict[str, set[str]] = {}
    for new, (old, mapping) in SPLITS.items():
        if not any(resource == old for resource, _ in grants):
            continue
        actions = {
            action
            for old_action, news in mapping.items()
            if (old, old_action) in grants
            for action in news
        }
        if actions and "read" in actions_for(new):
            actions.add("read")
        out[new] = actions
    return out


def split_rows(rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """One Casbin subject's rows in one domain, with the new areas
    added where the old area is mentioned and the new one is not.
    A new area with nothing granted is written as ``__none__``."""
    from api.Core.Permissions import _RESOURCE_NONE
    mentioned = {resource for resource, _ in rows}
    grants = {(r, a) for r, a in rows if a != _RESOURCE_NONE}
    implied = split_grants(grants)
    added: list[tuple[str, str]] = []
    for new, (old, _mapping) in SPLITS.items():
        if old not in mentioned or new in mentioned:
            continue
        actions = implied.get(new, set())
        if actions:
            added.extend((new, a) for a in sorted(actions))
        else:
            added.append((new, _RESOURCE_NONE))
    return rows + added


def _split_casbin(session: Session) -> int:
    from casbin_sqlalchemy_adapter import CasbinRule

    from api.Core.Permissions import _OVERRIDE_SENTINEL, _replace_subject_rows
    by_subject: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for rule in session.query(CasbinRule).filter(CasbinRule.ptype == "p"):
        by_subject[(str(rule.v0), str(rule.v1))].append(
            (str(rule.v2), str(rule.v3)),
        )
    changed = 0
    for (subject, domain), rows in sorted(by_subject.items()):
        if any(r == _OVERRIDE_SENTINEL for r, _ in rows):
            continue  # a legacy all-off save: nothing to copy
        new_rows = split_rows(rows)
        if len(new_rows) == len(rows):
            continue
        _replace_subject_rows(domain, {subject: new_rows}, session=session)
        changed += 1
    return changed


def _added(have: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """Grant pairs to add to a grants-only set (a saved store role,
    a staff role's Store tab): only grants are stored there, so a
    missing area is already off."""
    mentioned = {resource for resource, _ in have}
    return {
        (new, action)
        for new, actions in split_grants(have).items()
        if new not in mentioned
        for action in actions
    }


def _split_store_roles(session: Session) -> int:
    from api.Modules.Tenancy.Models import StoreRole, StoreRolePermission
    changed = 0
    for role in session.query(StoreRole).order_by(StoreRole.id).all():
        have = {(str(p.resource), str(p.action)) for p in role.permissions}
        add = _added(have)
        for resource, action in sorted(add):
            session.add(StoreRolePermission(
                store_id=role.store_id, role_id=role.id,
                resource=resource, action=action,
            ))
        changed += bool(add)
    session.flush()
    return changed


def _split_staff_roles(session: Session) -> int:
    """A staff role's Store tab (``store:<area>`` rows)."""
    from api.Modules.Staff.Models import StaffRole, StaffRoleGrant
    prefix = "store:"
    changed = 0
    for role in session.query(StaffRole).order_by(StaffRole.id).all():
        have = {
            (g.area[len(prefix):], g.action)
            for g in role.grants if g.area.startswith(prefix)
        }
        add = _added(have)
        for resource, action in sorted(add):
            role.grants.append(
                StaffRoleGrant(area=prefix + resource, action=action),
            )
        changed += bool(add)
    session.flush()
    return changed


def split_store_boxes(
    session: Session, log: logging.Logger | None = None,
) -> bool:
    """Copy the old areas' access into the new boxes, once. Returns
    True when it ran on this call."""
    from api.Core.Permissions import reload_policy
    from api.Modules.Superadmin.Models import get_setting, set_setting
    if get_setting(session, MARKER) == "1":
        return False
    try:
        rows = _split_casbin(session)
        roles = _split_store_roles(session)
        staff = _split_staff_roles(session)
        set_setting(session, MARKER, "1")  # commits it all together
    except Exception:
        session.rollback()
        raise
    reload_policy()
    (log or logging.getLogger("dinerobook")).info(
        "Store permission boxes: copied into %d permission sets, %d "
        "store roles, %d staff roles", rows, roles, staff,
    )
    return True


__all__ = ["MARKER", "SPLITS", "split_grants", "split_rows", "split_store_boxes"]
