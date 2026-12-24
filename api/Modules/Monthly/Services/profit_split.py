"""Who shares the store's profit — Monthly INVARIANTS "Profit split".

Owner, 2026-12-23: each store sets up its own owners and percentages
once, and every month shows each one's share. Shares are whole
hundredths of a percent, so "adds up to 100%" is exact.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from api.Modules.Monthly.Models import ProfitOwner

WHOLE_BP = 10_000
MAX_NAME = 60
MAX_OWNERS = 20


class SplitError(ValueError):
    """Why the owners were not saved."""


@dataclass(frozen=True)
class Share:
    name: str
    share_bp: int


def owners(db: Session, store_id: int) -> list[Share]:
    return [
        Share(str(o.name), int(o.share_bp))
        for o in db.query(ProfitOwner).filter_by(store_id=store_id)
        .order_by(ProfitOwner.position, ProfitOwner.id)
    ]


def save_owners(
    db: Session, store_id: int, wanted: list[tuple[str, float]],
) -> list[Share]:
    """Put these owners in place of the store's. None at all takes the
    split away. The caller commits."""
    shares: list[Share] = []
    for name, percent in wanted:
        text = " ".join(name.split())
        if not text:
            raise SplitError("Give every owner a name.")
        if len(text) > MAX_NAME:
            raise SplitError("An owner's name is too long.")
        bp = round(percent * 100)
        if abs(percent * 100 - bp) > 1e-6:
            raise SplitError("Use at most two decimals in a percentage.")
        if not 0 < bp <= WHOLE_BP:
            raise SplitError("Every owner needs a share above 0%.")
        shares.append(Share(text, bp))
    if len(shares) > MAX_OWNERS:
        raise SplitError("That is too many owners.")
    if len({s.name.casefold() for s in shares}) != len(shares):
        raise SplitError("Two owners have the same name.")
    if shares and sum(s.share_bp for s in shares) != WHOLE_BP:
        raise SplitError("The shares must add up to 100%.")
    db.query(ProfitOwner).filter_by(store_id=store_id).delete(synchronize_session="fetch")
    db.add_all(
        ProfitOwner(store_id=store_id, name=s.name, share_bp=s.share_bp, position=n)
        for n, s in enumerate(shares)
    )
    db.flush()
    return shares


__all__ = ["Share", "SplitError", "owners", "save_owners"]
