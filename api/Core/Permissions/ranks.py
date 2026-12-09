"""Who may manage whom: the rank rule for team and access edits.

Every route that changes another person's standing at a store
(their role, password, active flag, custom access, saved role)
goes through here. The rule is deliberately small so a reviewer
can hold all of it in their head:

* Ranks: ``employee`` < ``admin`` < ``superadmin``. A store's
  Admins are peers (a store can have several partners, the owner
  2026-12-04); there is no owner rank any more.
* You may manage people at or below your own rank, never above.
  So an admin can manage admins and employees; an employee who was
  given the Team permission can manage other employees only.
* You may assign roles at or below your own rank only.
* An employee-rank actor manages only people whose boxes are all
  boxes they hold themselves (``target_beyond_reach``). Otherwise an
  employee given the Users permission could reset the password of
  someone holding more (a bookkeeper's Reports) and sign in as
  them. This is the box form of the old accountant rule (an
  accountant was managed at ADMIN rank); since Employee and
  Accountant became ordinary store roles (owner, 2026-12-08) it
  covers every role, whatever it is called. A leftover
  ``accountant`` login is still managed at Admin rank, and as an
  actor ranks below everyone.
* You may not grant access you do not hold yourself. Admins hold
  everything at their store, so this bites only on
  employee-rank actors: the grid they write for a colleague, a
  saved role they create, or a role matrix they edit must stay
  inside their own effective grants.
* Nobody is given more than the store's Admin holds (owner,
  2026-12-06: "role banate waqt srif admin ke hi permission dikhen
  gay"). The Admin follows the store's modules, so a role, the
  Employee row or a person's own grid never gets a box of a module
  the store does not have. A box the role or person ALREADY had
  stays (a module switched off and on again loses nothing):
  ``grants_beyond_admin(..., kept=...)``.

Editing yourself is governed by the self-edit guards in the
routes (no self demotion, no self overlay), not by rank.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

ROLE_RANK: dict[str, int] = {
    "employee": 0,
    "admin": 1,
    "superadmin": 2,
}

# The rank a person must hold to manage (or assign) a role that is
# not on the ladder above. Looked up only for TARGETS: an accountant
# acting ranks as an unknown role (below employee).
MANAGED_AT_RANK: dict[str, int] = {
    "accountant": ROLE_RANK["admin"],
}

# Roles a store-level route may ever assign. Accountant is no longer
# one: it is a store role an employee login holds (owner, 2026-12-08).
ASSIGNABLE_ROLES: tuple[str, ...] = ("admin", "employee")


def rank_of(role: str | None) -> int:
    """Unknown or blank roles rank below employee, so a malformed
    row can never outrank anyone and can always be cleaned up.
    This is the rank of an ACTOR; an accountant ranks here as -1."""
    return ROLE_RANK.get((role or "").strip(), -1)


def target_rank(role: str | None) -> int:
    """The rank needed to manage or assign ``role``."""
    clean = (role or "").strip()
    if clean in MANAGED_AT_RANK:
        return MANAGED_AT_RANK[clean]
    return rank_of(clean)


def actor_rank_role(claims: Mapping[str, Any]) -> str:
    """The role the actor ranks as: the token's role."""
    return str(claims.get("role") or "")


def can_manage(claims: Mapping[str, Any], target_role: str | None) -> bool:
    """May this actor change a person holding ``target_role``?"""
    return rank_of(actor_rank_role(claims)) >= target_rank(target_role)


def target_beyond_reach(
    claims: Mapping[str, Any], store_id: int, target: Any,
) -> list[str]:
    """The ``resource.action`` boxes ``target`` holds at ``store_id``
    that the actor does not. Empty for an Admin-rank actor (they
    hold the whole store) and for a target within reach."""
    ceiling = grant_ceiling(claims, store_id)
    if ceiling is None:
        return []
    from api.Core.Permissions import resolve_user_grants
    held = resolve_user_grants(
        int(target.id), str(getattr(target, "role", "") or ""),
        int(store_id),
    )
    return sorted(f"{r}.{a}" for r, a in held if (r, a) not in ceiling)


def assignable_roles(claims: Mapping[str, Any]) -> list[str]:
    """Roles this actor may give to someone else."""
    ceiling = rank_of(actor_rank_role(claims))
    return [r for r in ASSIGNABLE_ROLES if target_rank(r) <= ceiling]


def can_assign_role(claims: Mapping[str, Any], role: str | None) -> bool:
    return (role or "").strip() in assignable_roles(claims)


def matrix_grants(matrix: Mapping[str, Any]) -> set[tuple[str, str]]:
    """The (resource, action) pairs a resource x action matrix
    switches on, with the implied-read rule applied so the check
    sees what would actually be enforced. An action the resource
    does not have is never written, so it is not a grant either."""
    from api.Core.Permissions import _with_implied_read, actions_for
    grants: set[tuple[str, str]] = set()
    for resource, actions in matrix.items():
        if not isinstance(actions, Mapping):
            continue
        for action, on in actions.items():
            if on and action in actions_for(str(resource)):
                grants.add((str(resource), str(action)))
    return _with_implied_read(grants)


def grant_ceiling(
    claims: Mapping[str, Any], store_id: int,
) -> set[tuple[str, str]] | None:
    """Everything the actor may hand to someone else. ``None`` means
    unbounded (admin rank and above hold the whole store)."""
    if rank_of(actor_rank_role(claims)) >= rank_of("admin"):
        return None
    from api.Core.Permissions import resolve_user_grants
    sub = claims.get("sub")
    if sub is None:
        return set()
    return resolve_user_grants(
        int(sub), str(claims.get("role") or ""), store_id,
    )


def grants_beyond_ceiling(
    claims: Mapping[str, Any], store_id: int,
    grants: Iterable[tuple[str, str]],
) -> list[str]:
    """The ``resource.action`` names in ``grants`` the actor does not
    hold. Empty when the write is within what they may give."""
    ceiling = grant_ceiling(claims, store_id)
    if ceiling is None:
        return []
    return sorted(
        f"{resource}.{action}"
        for resource, action in grants
        if (resource, action) not in ceiling
    )


def grants_beyond_admin(
    store_id: int, grants: Iterable[tuple[str, str]],
    *, kept: Iterable[tuple[str, str]] = (),
) -> list[str]:
    """The ``resource.action`` names in ``grants`` that the store's
    Admin does not hold and that are not in ``kept`` (what the role
    or person being edited already had). Empty when the write is
    within the Admin's boxes."""
    from api.Core.Permissions import RBAC_RESOURCES
    from api.Core.Permissions.admin_modules import admin_grants
    allowed = admin_grants(int(store_id), RBAC_RESOURCES) | set(kept)
    return sorted(
        f"{resource}.{action}"
        for resource, action in grants
        if (resource, action) not in allowed
    )


def matrix_beyond_ceiling(
    claims: Mapping[str, Any], store_id: int, matrix: Mapping[str, Any],
) -> list[str]:
    return grants_beyond_ceiling(claims, store_id, matrix_grants(matrix))


__all__ = [
    "ASSIGNABLE_ROLES", "ROLE_RANK", "actor_rank_role",
    "assignable_roles", "can_assign_role", "can_manage",
    "grant_ceiling", "grants_beyond_admin", "grants_beyond_ceiling",
    "matrix_beyond_ceiling",
    "matrix_grants", "rank_of",
]
