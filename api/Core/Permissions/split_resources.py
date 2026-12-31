"""Every store capability its own box: the one-time copy.

The owner (2026-12-02, list confirmed 2026-12-04): "store owner ki
sari permission ya missing permission banao". Nine things a store
did rode on a broader permission area or on the login's role. Each
is now its own area (``RBAC_RESOURCES``). An area that came out of an
older one (``SPLITS``) starts with exactly the access the older one
gave, for every role, store override, login and saved store role,
so the day the boxes arrive nobody can do more or less than the day
before:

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

A later wave (``LATER_WAVES``) runs the same copy with its own marker:

- Purchase invoices (2026-12-08) came from the Price book. Whoever
  could add or change invoices (Price book Add / Edit) keeps that
  through Purchases; View alone does NOT carry over, on purpose:
  vendor costs were readable by every cashier who looks items up,
  and the owner chose to close that (Admin keeps it).
- Money services settings (2026-12-14) came from Store settings
  (View -> View, Edit -> Edit): the company roster, money order
  charges, transfer tax and receipt were editable by whoever could
  edit the store's name and hours.
- Fuel (2026-12-28) came from the Daily book: View -> View and Edit ->
  Edit of the Fuel page; Edit -> Add and Edit of the fuel invoices and
  payments. The Daily book's View alone does not carry the invoices
  over, as for Purchases: they are what the fuel cost.
- Cashed checks (2026-12-30) came from Check cashing: any of its boxes
  -> View (the list opened with it). Correcting and deleting a cashed
  check are new, so nobody but the Admin starts with them.
- The Retail P&L, the Daily book's Expenses tab and their names
  (2026-12-30) came from the Monthly P&L: View -> View of the first two,
  Edit -> the rest of what a person could do there but Delete.

An area can also gain an action (``ACTION_WAVES``), each once with
its own marker:

- Departments (2026-12-10) got Add and Delete beside Edit. Whoever
  could edit departments (the old single box, which also added and
  imported) keeps adding through the new Add box. Delete is given to
  nobody: the owner turns it on store by store.
- Fuel invoices (2026-12-28) had only Delete, so a set saved since
  2026-12-25 already names the area and the copy above leaves it: who
  holds the Daily book's Edit gets View, Add and Edit here, and who
  could delete one gets to see it (View comes with every other box).
- The Retail P&L (2026-12-30) had only Delete, the same way; and that
  Delete was a typed amount's, which is an expense now.

What the platform changed on one store's Admin (``Store.admin_boxes``)
is copied with a wave too: a Daily book it closed to that Admin keeps
the boxes that come out of it closed, and a box that moved to another
area (``MOVED_ADMIN_BOXES``) moves there too, on or off.

An area whose Delete box went away and came back (``CLEARED_ACTIONS``)
loses the old ticks once: the Price book, Lottery and Purchases had
all four boxes until 2026-12-24, so a grid saved then may still hold a
Delete that did nothing since. The owner (2026-12-25): the box starts
unticked for every store.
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


Splits = dict[str, tuple[str, dict[str, tuple[str, ...]]]]

# Later waves: (marker, splits), each run once like the first.
LATER_WAVES: tuple[tuple[str, Splits], ...] = (
    ("casbin_split:purchases", {
        "purchases": ("catalog", {
            "create": ("create",), "update": ("update",),
        }),
    }),
    # Money services settings (2026-12-14) came from Store settings,
    # the way the TV display did: View -> View, Edit -> Edit.
    ("casbin_split:money_services", {
        "money_services": ("settings", {
            "read": ("read",), "update": ("update",),
        }),
    }),
    # The Fuel page and its invoices (2026-12-28) came from the Daily
    # book; its View alone does not carry the invoices over (a cost).
    ("casbin_split:fuel", {
        "fuel": ("day_close", {
            "read": ("read",), "update": ("update",),
        }),
        "fuel_invoices": ("day_close", {
            "update": ("create", "update"),
        }),
    }),
    # The checks list (2026-12-30) opened with Check cashing's View.
    ("casbin_split:check_cashing_checks", {
        "check_cashing_checks": ("check_cashing", {
            "read": ("read",), "create": ("read",), "update": ("read",),
        }),
    }),
    # The Retail side leaves the Monthly P&L's box (2026-12-30).
    ("casbin_split:expenses", {
        "retail_pl": ("monthly", {
            "read": ("read",), "update": ("update",),
        }),
        "expenses": ("monthly", {
            "read": ("read",), "update": ("create", "update"),
        }),
        "expense_categories": ("monthly", {"update": ("update",)}),
    }),
)


def split_grants(
    grants: set[tuple[str, str]], splits: Splits = SPLITS,
) -> dict[str, set[str]]:
    """The new areas' actions a grant set implies (View with any
    write, as everywhere), for every new area whose old area the set
    holds any action of."""
    from api.Core.Permissions import actions_for
    out: dict[str, set[str]] = {}
    for new, (old, mapping) in splits.items():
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


def split_rows(
    rows: list[tuple[str, str]], splits: Splits = SPLITS,
) -> list[tuple[str, str]]:
    """One Casbin subject's rows in one domain, with the new areas
    added where the old area is mentioned and the new one is not.
    A new area with nothing granted is written as ``__none__``."""
    from api.Core.Permissions import _RESOURCE_NONE
    mentioned = {resource for resource, _ in rows}
    grants = {(r, a) for r, a in rows if a != _RESOURCE_NONE}
    implied = split_grants(grants, splits)
    added: list[tuple[str, str]] = []
    for new, (old, _mapping) in splits.items():
        if old not in mentioned or new in mentioned:
            continue
        actions = implied.get(new, set())
        if actions:
            added.extend((new, a) for a in sorted(actions))
        else:
            added.append((new, _RESOURCE_NONE))
    return rows + added


def _split_casbin(session: Session, splits: Splits) -> int:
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
        new_rows = split_rows(rows, splits)
        if len(new_rows) == len(rows):
            continue
        _replace_subject_rows(domain, {subject: new_rows}, session=session)
        changed += 1
    return changed


def _added(
    have: set[tuple[str, str]], splits: Splits,
) -> set[tuple[str, str]]:
    """Grant pairs to add to a grants-only set (a saved store role):
    only grants are stored there, so a missing area is already off."""
    mentioned = {resource for resource, _ in have}
    return {
        (new, action)
        for new, actions in split_grants(have, splits).items()
        if new not in mentioned
        for action in actions
    }


def _split_store_roles(session: Session, splits: Splits) -> int:
    from api.Modules.Tenancy.Models import StoreRole, StoreRolePermission
    changed = 0
    for role in session.query(StoreRole).order_by(StoreRole.id).all():
        have = {(str(p.resource), str(p.action)) for p in role.permissions}
        add = _added(have, splits)
        for resource, action in sorted(add):
            session.add(StoreRolePermission(
                store_id=role.store_id, role_id=role.id,
                resource=resource, action=action,
            ))
        changed += bool(add)
    session.flush()
    return changed


def split_admin_boxes(
    boxes: dict[str, bool], splits: Splits,
) -> dict[str, bool]:
    """What the platform turned off on a store's Admin, carried into
    the new areas: the old View off = all of the new area off, another
    old box off = the boxes it became off. What is on needs nothing:
    the Admin holds the new boxes by itself."""
    from api.Core.Permissions import actions_for
    off: list[str] = []
    for new, (old, mapping) in splits.items():
        if boxes.get(f"{old}.read") is False:
            off += [f"{new}.{action}" for action in actions_for(new)]
        for old_action, news in mapping.items():
            if boxes.get(f"{old}.{old_action}") is False:
                off += [f"{new}.{action}" for action in news]
    return {**{key: False for key in off if key not in boxes}, **boxes}


def _split_admins(session: Session, splits: Splits) -> int:
    from api.Core.Permissions.admin_modules import (
        clean_admin_boxes, forget_store_modules,
    )
    from api.Modules.Tenancy.Models import Store
    changed = 0
    for store in session.query(Store).filter(Store.admin_boxes.isnot(None)):
        boxes = clean_admin_boxes(store.admin_boxes)
        new = split_admin_boxes(boxes, splits)
        if new != boxes:
            store.admin_boxes = new  # type: ignore[assignment]
            changed += 1
    session.flush()
    forget_store_modules()
    return changed


def _run_wave(
    session: Session, marker: str, splits: Splits,
    log: logging.Logger | None,
) -> bool:
    from api.Core.Permissions import reload_policy
    from api.Modules.Superadmin.Models import get_setting, set_setting
    if get_setting(session, marker) == "1":
        return False
    try:
        rows = _split_casbin(session, splits)
        roles = _split_store_roles(session, splits)
        admins = _split_admins(session, splits)
        set_setting(session, marker, "1")  # commits it all together
    except Exception:
        session.rollback()
        raise
    reload_policy()
    (log or logging.getLogger("dinerobook")).info(
        "Store permission boxes (%s): copied into %d permission sets, "
        "%d store roles, %d store Admins", marker, rows, roles, admins,
    )
    return True


# An area gains an action: (marker, {box held: boxes added}).
ActionWave = dict[tuple[str, str], tuple[tuple[str, str], ...]]
ACTION_WAVES: tuple[tuple[str, ActionWave], ...] = (
    ("casbin_actions:departments_create", {
        ("departments", "update"): (("departments", "create"),),
    }),
    ("casbin_actions:fuel_invoices", {
        ("day_close", "update"): (
            ("fuel_invoices", "read"), ("fuel_invoices", "create"),
            ("fuel_invoices", "update"),
        ),
        ("fuel_invoices", "delete"): (("fuel_invoices", "read"),),
    }),
    ("casbin_actions:retail_pl", {
        ("monthly", "read"): (("retail_pl", "read"),),
        ("monthly", "update"): (
            ("retail_pl", "read"), ("retail_pl", "update"),
        ),
        ("retail_pl", "delete"): (
            ("expenses", "read"), ("expenses", "delete"),
        ),
    }),
)


def added_actions(
    rows: list[tuple[str, str]], wave: ActionWave,
) -> list[tuple[str, str]]:
    """The rows one subject gains: each new box whose held box the
    rows grant, unless the rows already grant it."""
    have = set(rows)
    return list(dict.fromkeys(
        box for held, news in wave.items() if held in have
        for box in news if box not in have
    ))


def _run_action_wave(
    session: Session, marker: str, wave: ActionWave,
    log: logging.Logger | None,
) -> bool:
    from casbin_sqlalchemy_adapter import CasbinRule

    from api.Core.Permissions import _OVERRIDE_SENTINEL, _replace_subject_rows, reload_policy
    from api.Modules.Superadmin.Models import get_setting, set_setting
    from api.Modules.Tenancy.Models import StoreRole, StoreRolePermission
    if get_setting(session, marker) == "1":
        return False
    try:
        by_subject: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        for rule in session.query(CasbinRule).filter(CasbinRule.ptype == "p"):
            by_subject[(str(rule.v0), str(rule.v1))].append(
                (str(rule.v2), str(rule.v3)),
            )
        rows_changed = 0
        for (subject, domain), rows in sorted(by_subject.items()):
            if any(r == _OVERRIDE_SENTINEL for r, _ in rows):
                continue
            add = added_actions(rows, wave)
            if add:
                _replace_subject_rows(
                    domain, {subject: rows + add}, session=session,
                )
                rows_changed += 1
        roles_changed = 0
        for role in session.query(StoreRole).order_by(StoreRole.id).all():
            have = [(str(p.resource), str(p.action)) for p in role.permissions]
            add = added_actions(have, wave)
            for resource, action in add:
                session.add(StoreRolePermission(
                    store_id=role.store_id, role_id=role.id,
                    resource=resource, action=action,
                ))
            roles_changed += bool(add)
        session.flush()
        set_setting(session, marker, "1")  # commits it all together
    except Exception:
        session.rollback()
        raise
    reload_policy()
    (log or logging.getLogger("dinerobook")).info(
        "Store permission actions (%s): added to %d permission sets, "
        "%d store roles", marker, rows_changed, roles_changed,
    )
    return True


# (marker, boxes nobody holds from that day until ticked again).
CLEARED_ACTIONS: tuple[tuple[str, frozenset[tuple[str, str]]], ...] = (
    ("casbin_cleared:retail_delete", frozenset({
        ("catalog", "delete"), ("purchases", "delete"),
    })),
    # It is ``expenses.delete`` now.
    ("casbin_cleared:retail_pl_delete", frozenset({("retail_pl", "delete")})),
)

# (marker, {box the platform had set on a store's Admin: the box it is
# now}).
MOVED_ADMIN_BOXES: tuple[tuple[str, dict[str, str]], ...] = (
    ("admin_boxes_moved:expenses", {"retail_pl.delete": "expenses.delete"}),
)


def without_boxes(
    rows: list[tuple[str, str]], boxes: frozenset[tuple[str, str]],
) -> list[tuple[str, str]]:
    """One subject's rows less ``boxes``. An area left with no row is
    written off (``__none__``), never left to the layer below."""
    from api.Core.Permissions import _RESOURCE_NONE
    kept = [row for row in rows if row not in boxes]
    left = {resource for resource, _ in kept}
    for resource in dict.fromkeys(r for r, _ in rows):
        if resource not in left:
            kept.append((resource, _RESOURCE_NONE))
    return kept


def _run_clear(
    session: Session, marker: str, boxes: frozenset[tuple[str, str]],
    log: logging.Logger | None,
) -> bool:
    from casbin_sqlalchemy_adapter import CasbinRule

    from api.Core.Permissions import _replace_subject_rows, reload_policy
    from api.Modules.Superadmin.Models import get_setting, set_setting
    from api.Modules.Tenancy.Models import StoreRolePermission
    if get_setting(session, marker) == "1":
        return False
    try:
        by_subject: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        for rule in session.query(CasbinRule).filter(CasbinRule.ptype == "p"):
            by_subject[(str(rule.v0), str(rule.v1))].append(
                (str(rule.v2), str(rule.v3)),
            )
        changed = 0
        for (subject, domain), rows in sorted(by_subject.items()):
            # The Admin's come from the store's modules, not from rows.
            if subject == "admin" or not boxes.intersection(rows):
                continue
            _replace_subject_rows(
                domain, {subject: without_boxes(rows, boxes)}, session=session,
            )
            changed += 1
        for resource, action in sorted(boxes):
            session.query(StoreRolePermission).filter_by(
                resource=resource, action=action,
            ).delete(synchronize_session=False)
        set_setting(session, marker, "1")  # commits it all together
    except Exception:
        session.rollback()
        raise
    reload_policy()
    (log or logging.getLogger("dinerobook")).info(
        "Store permission boxes (%s): old ticks taken off %d permission "
        "sets", marker, changed,
    )
    return True


def _run_admin_move(
    session: Session, marker: str, moved: dict[str, str],
    log: logging.Logger | None,
) -> bool:
    from api.Core.Permissions.admin_modules import (
        clean_admin_boxes, forget_store_modules,
    )
    from api.Modules.Superadmin.Models import get_setting, set_setting
    from api.Modules.Tenancy.Models import Store
    if get_setting(session, marker) == "1":
        return False
    changed = 0
    try:
        for store in session.query(Store).filter(Store.admin_boxes.isnot(None)):
            boxes = clean_admin_boxes(store.admin_boxes)
            new = {k: on for k, on in boxes.items() if k not in moved}
            for old, now in moved.items():
                if old in boxes:
                    new.setdefault(now, boxes[old])
            if new != boxes:
                store.admin_boxes = new  # type: ignore[assignment]
                changed += 1
        session.flush()
        set_setting(session, marker, "1")  # commits it all together
    except Exception:
        session.rollback()
        raise
    forget_store_modules()
    (log or logging.getLogger("dinerobook")).info(
        "Store Admin boxes (%s): moved for %d stores", marker, changed,
    )
    return True


def split_store_boxes(
    session: Session, log: logging.Logger | None = None,
) -> bool:
    """Copy the old areas' access into the new boxes, once per wave.
    Returns True when any wave ran on this call."""
    ran = _run_wave(session, MARKER, SPLITS, log)
    for marker, splits in LATER_WAVES:
        ran = _run_wave(session, marker, splits, log) or ran
    for marker, wave in ACTION_WAVES:
        ran = _run_action_wave(session, marker, wave, log) or ran
    for marker, boxes in CLEARED_ACTIONS:
        ran = _run_clear(session, marker, boxes, log) or ran
    for marker, moved in MOVED_ADMIN_BOXES:
        ran = _run_admin_move(session, marker, moved, log) or ran
    return ran


__all__ = [
    "CLEARED_ACTIONS", "LATER_WAVES", "MARKER", "MOVED_ADMIN_BOXES",
    "SPLITS",
    "split_admin_boxes", "split_grants",
    "split_rows", "split_store_boxes", "without_boxes",
]
