"""Store invites item: another store invited this person (owner,
2026-12-04: "agar already existing user ha toh bell AUR link dono
jaye"). One item for all of them; the link opens ``/invites``."""
from __future__ import annotations

from api.Modules.Notifications.Services.bell.types import (
    BellContext, BellItem, PersonalSource,
)


def collect_pending(ctx: BellContext) -> list[BellItem]:
    from api.Modules.Auth.Services.invites import my_invites
    from api.Modules.Tenancy.Models import User
    user = ctx.db.get(User, ctx.user_id)
    if user is None:
        return []
    count = len(my_invites(ctx.db, user))
    if not count:
        return []
    return [BellItem(
        key="store_invite.pending", kind="store_invite.pending",
        urgency="due", count=count,
    )]


PENDING = PersonalSource(kind="store_invite.pending", collect=collect_pending)
