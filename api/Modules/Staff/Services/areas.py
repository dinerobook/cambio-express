"""Every superadmin feature as a permission a staff role can hold.

Owner, 2026-11-30: "super admin per jitne bhi feature ha sub ki
permission bana do". One row per area: its key and the actions it
has. An area with the four actions is a page (View / Create / Edit /
Delete); an area with only ``update`` is a single switch, a power of
its own (impersonate, freeze, reset 2FA ...), drawn as one box the
way the store grid draws "Lock / unlock days".

Keys start with ``sa_`` so they never meet a store area in a
person's permission list (the SPA reads both through one
``hasPermission``). A new superadmin feature adds its area here, its
gate on the route (``require_platform``), its label in the SPA's
``STAFF_AREA_LABELS`` and its words in English and Spanish.
"""
from __future__ import annotations

READ, CREATE, UPDATE, DELETE = "read", "create", "update", "delete"
PAGE = (READ, CREATE, UPDATE, DELETE)
SWITCH = (UPDATE,)

# (group, [(area, actions)]) in the order the role editor shows them.
STAFF_AREA_GROUPS: tuple[tuple[str, tuple[tuple[str, tuple[str, ...]], ...]], ...] = (
    ("stores", (
        ("sa_dashboard", (READ,)),
        ("sa_stores", (READ, CREATE, UPDATE)),
        ("sa_store_trial", SWITCH),
        ("sa_store_bulk", SWITCH),
        ("sa_store_plan", SWITCH),
        ("sa_store_credit", SWITCH),
        ("sa_store_freeze", SWITCH),
        ("sa_store_active", SWITCH),
        ("sa_store_retention", SWITCH),
        ("sa_store_email", SWITCH),
        ("sa_owner_links", (READ, CREATE, DELETE)),
        ("sa_store_permissions", (READ, UPDATE)),
        # A store's module / add-on / flag switches on its page. The
        # Feature flags page (and with it view, create, delete) was
        # removed (owner, 2026-12-04); the key stays so roles that
        # held the switch keep it.
        ("sa_feature_flags", SWITCH),
        ("sa_setup_progress", (READ,)),
    )),
    ("people", (
        ("sa_users", (READ, UPDATE)),
        ("sa_user_active", SWITCH),
        ("sa_user_2fa", SWITCH),
        ("sa_user_password", SWITCH),
        ("sa_user_sessions", SWITCH),
        ("sa_staff", PAGE),
        ("sa_staff_roles", PAGE),
    )),
    ("platform", (
        ("sa_permissions", (READ, UPDATE)),
        ("sa_discounts", (READ, UPDATE)),
        ("sa_announcements", PAGE),
        ("sa_announce_email", SWITCH),
        ("sa_maintenance", (READ, UPDATE)),
        ("sa_bank_templates", PAGE),
    )),
    ("insight", (
        ("sa_billing", (READ,)),
        ("sa_reports", (READ,)),
        ("sa_reports_export", SWITCH),
        ("sa_audit_log", (READ,)),
        ("sa_email_log", (READ,)),
        ("sa_health", (READ,)),
    )),
    ("tickets", (
        ("sa_tickets", (READ, UPDATE)),
        ("sa_ticket_takeover", SWITCH),
    )),
    # "Sign in as a store user" is ONE switch and the grid's very last
    # box (owner, 2026-12-02: "impersonate ki permission wala box sub
    # se end mein"). There is no view-only sign-in. The Developer tab
    # opens only inside such a session, so it sits just before it.
    ("sign_in_as", (
        ("sa_developer", (READ,)),
        ("sa_impersonate", SWITCH),
    )),
)

STAFF_AREAS: dict[str, tuple[str, ...]] = {
    area: actions
    for _group, areas in STAFF_AREA_GROUPS
    for area, actions in areas
}

ALL_STAFF_GRANTS: frozenset[tuple[str, str]] = frozenset(
    (area, action) for area, actions in STAFF_AREAS.items() for action in actions
)


def is_grant(area: str, action: str) -> bool:
    return (area, action) in ALL_STAFF_GRANTS


def with_implied_read(grants: set[tuple[str, str]]) -> set[tuple[str, str]]:
    """Any write on a page implies seeing it, the same rule the store
    grid keeps (Auth INVARIANTS "Any write implies read"). A switch
    has no read of its own, so nothing is added for it."""
    out = set(grants)
    for area, action in grants:
        if action != READ and READ in STAFF_AREAS.get(area, ()):
            out.add((area, READ))
    return out


# ── The Store tab ─────────────────────────────────────────────
#
# A staff role has two tabs (owner, 2026-12-02): Platform (the areas
# above) and Store (every store permission, the same grid a store's
# own roles use). The Store tab is what the staff user may do while
# signed in as a store login: they get only what that login may do
# AND what this tab allows ("common"), never more than the tab.
#
# Store boxes live in the same grant table with this prefix on the
# area ("store:daily_book" / "read"), so they can never meet a
# platform area or a session's permission list.
STORE_PREFIX = "store:"


def store_actions(resource: str) -> tuple[str, ...]:
    """The actions a store permission has; empty for an unknown one."""
    from api.Core.Permissions import RBAC_RESOURCES, actions_for
    if resource not in RBAC_RESOURCES:
        return ()
    return tuple(actions_for(resource))


def store_areas() -> list[tuple[str, tuple[str, ...]]]:
    """Every store permission, in the store grid's order."""
    from api.Core.Permissions import RBAC_RESOURCES
    return [(r, store_actions(r)) for r in RBAC_RESOURCES]


def is_store_grant(resource: str, action: str) -> bool:
    return action in store_actions(resource)


def with_implied_store_read(
    grants: set[tuple[str, str]],
) -> set[tuple[str, str]]:
    """The store grid's rule: any write implies View, except on a
    single switch, which has no View."""
    return grants | {
        (r, READ) for r, _a in grants if READ in store_actions(r)
    }


def grant_strings(grants: set[tuple[str, str]]) -> list[str]:
    """``area.action`` strings, the form a session's permission list
    carries (``sa_stores.read``)."""
    return sorted(f"{area}.{action}" for area, action in grants)


__all__ = [
    "ALL_STAFF_GRANTS", "CREATE", "DELETE", "PAGE", "READ", "STAFF_AREAS",
    "STAFF_AREA_GROUPS", "STORE_PREFIX", "SWITCH", "UPDATE", "grant_strings",
    "is_grant", "is_store_grant", "store_actions", "store_areas",
    "with_implied_read", "with_implied_store_read",
]
