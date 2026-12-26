"""Signing in to the Check Desk Windows app, which is check cashing and
nothing else (owner, 2026-12-26: "if check cashing module is off for a
store login should not go through").

The app says who it is with ``app: "check_desk"`` in the sign-in. After
the password checked out, and before any token is made, the person must
have an open store with check cashing on where they hold
``check_cashing.read``; that store is the one they land in, their own
first. Anybody else hears why (``CheckDeskRefused``). It keeps people
from a window with nothing in it; it is no lock: what check cashing
answers is decided on every request, as before
(``CheckCashing/INVARIANTS.md``).
"""
from __future__ import annotations

from typing import Any, Literal

from sqlalchemy.orm import Session

DeskApp = Literal["check_desk"]

NOT_ON = (
    "Check cashing is not available for this store. "
    "Contact DineroBook to add it."
)
NO_ACCESS = (
    "Your login cannot use check cashing. "
    "Ask your store's Admin to give you access."
)
NO_STORE = "Check Desk is for stores. Sign in with a store login."


class CheckDeskRefused(Exception):
    """The password is right, but this person has no check cashing to
    open. Controllers answer 403 with the message."""


def may_open_checks(
    db: Session, *, store_id: int, role: str, user_id: int,
) -> bool:
    """Whether this person can use check cashing at this store."""
    from api.Core.Permissions import permissions_for
    from api.Modules.CheckCashing.Services import module_enabled
    return module_enabled(db, store_id) and "check_cashing.read" in (
        permissions_for(role, store_id=store_id, user_id=user_id)
    )


def desk_store(db: Session, user: Any) -> tuple[int, str]:
    """``(store_id, role)`` a sign-in on Check Desk lands on."""
    from api.Modules.Auth.Services.members import role_at_store, user_store_ids
    from api.Modules.Auth.Services.store_access import store_id_is_disabled
    from api.Modules.CheckCashing.Services import module_enabled

    stores = user_store_ids(db, user)
    if not stores:
        raise CheckDeskRefused(NO_STORE)
    turned_on = False
    for store_id in stores:
        role = role_at_store(db, user, store_id)
        if not role or store_id_is_disabled(db, store_id):
            continue
        if may_open_checks(db, store_id=store_id, role=role, user_id=user.id):
            return store_id, role
        turned_on = turned_on or module_enabled(db, store_id)
    raise CheckDeskRefused(NO_ACCESS if turned_on else NOT_ON)


def desk_logins(db: Session, users: list[Any]) -> list[Any]:
    """The logins one password opened that have check cashing. The
    refusal is the clearest one: "ask your Admin" before "not on"."""
    good, refusals = [], []
    for user in users:
        try:
            desk_store(db, user)
            good.append(user)
        except CheckDeskRefused as exc:
            refusals.append(exc)
    if not good:
        raise next(
            (r for r in refusals if str(r) == NO_ACCESS), refusals[0],
        )
    return good
