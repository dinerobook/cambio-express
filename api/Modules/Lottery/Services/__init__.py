"""Lottery — Services.

Business rules for the lottery workflow. All money in integer
cents (P0-3); all writes leave commit to the Controller so the
audit row lands in the same transaction (CLAUDE.md invariant #7
pattern).

The core arithmetic — the reason this module exists — is the
day-close sold-count:

    sold(pack, day) = closing_ticket(day) − previous_reference
    previous_reference = the most recent EARLIER count for the
                         pack, else pack.opening_ticket
    value_cents(pack, day) = sold × game.ticket_price_cents

Ascending sell-order v1 (see Models docstring). A sold-out pack
reads ``tickets_per_pack`` (the next-to-sell number past the last
ticket), so settling a pack on a day nobody counted it books that
day's count as every ticket sold (``settle_pack``).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from api.Modules.Lottery.Models import (
    LotteryDayCount,
    LotteryGame,
    LotteryPack,
    PACK_DELETED,
    PACK_STATUSES,
)


class LotteryError(Exception):
    """Base for lottery domain errors — Controllers map to 4xx."""


class LotteryNotFoundError(LotteryError):
    pass


class LotteryStateError(LotteryError):
    """Illegal lifecycle transition or count (message is user-safe)."""


# ── Games ──────────────────────────────────────────────────


def list_games(db: Session, store_id: int) -> list[LotteryGame]:
    return (
        db.query(LotteryGame)
        .filter_by(store_id=store_id, is_active=True)
        .order_by(LotteryGame.game_number)
        .all()
    )


def _load_game(db: Session, store_id: int, game_id: int) -> LotteryGame:
    game = db.get(LotteryGame, game_id)
    if game is None or game.store_id != store_id or not game.is_active:
        raise LotteryNotFoundError("Game not found")
    return game


def create_game(
    db: Session, store_id: int, *, game_number: str, name: str,
    ticket_price: float, tickets_per_pack: int,
) -> LotteryGame:
    """Add a game. A deleted one of that number comes back, with what
    was typed now; its price and pack size only when they are the ones
    its counted days were valued with."""
    game = (
        db.query(LotteryGame)
        .filter_by(store_id=store_id, game_number=game_number)
        .first()
    )
    if game is None:
        game = LotteryGame(
            store_id=store_id, game_number=game_number, name=name,
            ticket_price=ticket_price, tickets_per_pack=tickets_per_pack,
        )
        db.add(game)
    elif game.is_active:
        raise LotteryStateError(
            f"Game #{game_number} already exists for this store.",
        )
    else:
        _refuse_new_figures(db, game, ticket_price, tickets_per_pack)
        game.name = name
        game.ticket_price = ticket_price
        game.tickets_per_pack = tickets_per_pack
        game.is_active = True
    db.flush()
    return game


def counted_game_ids(db: Session, store_id: int) -> set[int]:
    """Games with at least one day-close count on any of their packs.
    Their price and pack size are fixed: past days' sales are worked
    out from them."""
    return {
        int(gid) for (gid,) in db.query(LotteryPack.game_id)
        .join(LotteryDayCount, LotteryDayCount.pack_id == LotteryPack.id)
        .filter(LotteryPack.store_id == store_id)
        .distinct()
    }


def counted_pack_ids(db: Session, store_id: int) -> set[int]:
    """Packs with at least one day-close count."""
    return {
        int(pid) for (pid,) in db.query(LotteryDayCount.pack_id)
        .filter(LotteryDayCount.store_id == store_id)
        .distinct()
    }


def _refuse_new_figures(
    db: Session, game: LotteryGame,
    ticket_price: float | None, tickets_per_pack: int | None,
) -> bool:
    """A mistyped price or pack size can be fixed only until a pack of
    the game is counted: every counted day is valued at the game's
    price, so a later change would quietly re-value days already
    closed. Returns whether the pack size changes."""
    price_changes = (
        ticket_price is not None
        and round(ticket_price * 100) != int(game.ticket_price_cents or 0)
    )
    size_changes = (
        tickets_per_pack is not None
        and int(tickets_per_pack) != int(game.tickets_per_pack or 0)
    )
    # A game saved without a price valued its days at nothing: putting the
    # price in is the fix, not a change.
    if price_changes and not int(game.ticket_price_cents or 0):
        price_changes = False
    if (price_changes or size_changes) and game.id in counted_game_ids(
        db, int(game.store_id),
    ):
        raise LotteryStateError(
            "This game's packs already have day-close counts, so its ticket "
            "price and tickets per pack can't change: the days already "
            "counted would change too.",
        )
    return size_changes


def update_game(
    db: Session, store_id: int, game_id: int, *, name: str | None = None,
    ticket_price: float | None = None, tickets_per_pack: int | None = None,
) -> LotteryGame:
    """Rename or re-price a game (``_refuse_new_figures``)."""
    game = _load_game(db, store_id, game_id)
    size_changes = _refuse_new_figures(
        db, game, ticket_price, tickets_per_pack,
    )
    if size_changes and tickets_per_pack is not None:
        highest = max(
            (int(p.opening_ticket or 0) for p in game.packs
             if p.status in ("received", "active")),
            default=0,
        )
        if highest and tickets_per_pack <= highest:
            raise LotteryStateError(
                f"A pack of this game opens at ticket {highest}, past the end "
                f"of a {tickets_per_pack}-ticket pack.",
            )
    if name is not None:
        game.name = name
    if ticket_price is not None:
        game.ticket_price = ticket_price
    if tickets_per_pack is not None:
        game.tickets_per_pack = tickets_per_pack
    db.flush()
    return game


def delete_game(db: Session, store_id: int, game_id: int) -> LotteryGame:
    """Take a game off the list. Its packs still in the store come
    first: a pack on sale has tickets to count."""
    game = _load_game(db, store_id, game_id)
    held = sum(1 for p in game.packs if p.status in ("received", "active"))
    if held:
        raise LotteryStateError(
            f"{held} pack{'s' if held > 1 else ''} of this game "
            f"{'are' if held > 1 else 'is'} still in the store. Settle, "
            "return or delete them on the Packs tab first.",
        )
    game.is_active = False
    db.flush()
    return game


# ── Packs ──────────────────────────────────────────────────


def list_packs(
    db: Session, store_id: int, status: str | list[str] | None = None,
) -> list[LotteryPack]:
    q = db.query(LotteryPack).filter_by(store_id=store_id)
    if isinstance(status, str):
        status = [status]
    if status:
        q = q.filter(LotteryPack.status.in_(status))
    else:
        q = q.filter(LotteryPack.status != PACK_DELETED)
    return q.order_by(LotteryPack.status, LotteryPack.created_at).all()


def receive_pack(
    db: Session, store_id: int, *, game_id: int, pack_number: str,
    received_on: date, created_by: int | None,
) -> LotteryPack:
    game = _load_game(db, store_id, game_id)
    dup = (
        db.query(LotteryPack)
        .filter_by(store_id=store_id, game_id=game_id, pack_number=pack_number)
        .first()
    )
    if dup is not None and dup.status == PACK_DELETED:
        # Counted, then deleted: the same pack is back in the store, its
        # days as they were.
        if dup.settled_on is not None:
            raise LotteryStateError(
                f"Pack {pack_number} of game #{game.game_number} was closed "
                f"on {dup.settled_on.isoformat()} and deleted. Its number "
                "can't be used again.",
            )
        dup.status = "active"
        db.flush()
        return dup
    if dup is not None:
        raise LotteryStateError(
            f"Pack {pack_number} of game #{game.game_number} is already logged.",
        )
    pack = LotteryPack(
        store_id=store_id, game_id=game_id, pack_number=pack_number,
        status="received", received_on=received_on, created_by=created_by,
    )
    db.add(pack)
    db.flush()
    return pack


def _load_pack(db: Session, store_id: int, pack_id: int) -> LotteryPack:
    pack = db.get(LotteryPack, pack_id)
    if (
        pack is None or pack.store_id != store_id
        or pack.status == PACK_DELETED
    ):
        raise LotteryNotFoundError("Pack not found")
    return pack


def activate_pack(
    db: Session, store_id: int, pack_id: int, *,
    activated_on: date, opening_ticket: int = 0, bin_number: str = "",
) -> LotteryPack:
    pack = _load_pack(db, store_id, pack_id)
    if pack.status not in ("received",):
        raise LotteryStateError(
            f"Only a received pack can be activated (this one is {pack.status}).",
        )
    if opening_ticket < 0:
        raise LotteryStateError("Opening ticket cannot be negative.")
    tickets_per_pack = int(pack.game.tickets_per_pack or 0)
    if tickets_per_pack and opening_ticket >= tickets_per_pack:
        raise LotteryStateError(
            "Opening ticket is past the end of the pack "
            f"({tickets_per_pack} tickets).",
        )
    pack.status = "active"
    pack.activated_on = activated_on
    pack.opening_ticket = int(opening_ticket)
    pack.bin_number = bin_number or ""
    db.flush()
    return pack


def update_pack(
    db: Session, store_id: int, pack_id: int, *,
    bin_number: str | None = None, opening_ticket: int | None = None,
) -> LotteryPack:
    """Fix a pack's display bin or opening ticket while it has no
    day-close count: the opening ticket is the first counted day's
    baseline, and the bin is what the count sheet is sorted by."""
    pack = _load_pack(db, store_id, pack_id)
    if pack.status not in ("received", "active"):
        raise LotteryStateError(f"A {pack.status} pack can't be changed.")
    new_opening = (
        opening_ticket is not None
        and opening_ticket != int(pack.opening_ticket or 0)
    )
    new_bin = bin_number is not None and bin_number != (pack.bin_number or "")
    if (new_opening or new_bin) and pack.counts:
        raise LotteryStateError(
            "This pack already has a day-close count, so its opening "
            "ticket and bin can't change.",
        )
    if new_opening and opening_ticket is not None:
        if pack.status != "active":
            raise LotteryStateError(
                "The opening ticket is set when the pack goes on sale.",
            )
        if opening_ticket < 0:
            raise LotteryStateError("Opening ticket cannot be negative.")
        tickets_per_pack = int(pack.game.tickets_per_pack or 0)
        if tickets_per_pack and opening_ticket >= tickets_per_pack:
            raise LotteryStateError(
                "Opening ticket is past the end of the pack "
                f"({tickets_per_pack} tickets).",
            )
        pack.opening_ticket = int(opening_ticket)
    if new_bin and bin_number is not None:
        pack.bin_number = bin_number
    db.flush()
    return pack


def settle_pack(
    db: Session, store_id: int, pack_id: int, *, settled_on: date,
    created_by: int | None = None,
) -> LotteryPack:
    """active → settled. A settled pack takes no more counts, so when
    nobody counted it on ``settled_on`` that day's count is booked as
    every ticket sold (``tickets_per_pack``, the next-to-sell number
    past the last ticket): settling a sold-out pack before the day
    close no longer drops its last tickets from the day's sales. A
    count already typed for that day is kept."""
    pack = _load_pack(db, store_id, pack_id)
    if pack.status != "active":
        raise LotteryStateError(
            f"Only an active pack can be settled (this one is {pack.status}).",
        )
    _refuse_out_of_order(db, pack, settled_on)
    tickets_per_pack = int(pack.game.tickets_per_pack or 0)
    counted = (
        db.query(LotteryDayCount)
        .filter_by(store_id=store_id, report_date=settled_on, pack_id=pack.id)
        .first()
    )
    if counted is None and tickets_per_pack:
        db.add(LotteryDayCount(
            store_id=store_id, report_date=settled_on, pack_id=pack.id,
            closing_ticket=tickets_per_pack, created_by=created_by,
        ))
    pack.status = "settled"
    pack.settled_on = settled_on
    db.flush()
    return pack


def _refuse_out_of_order(
    db: Session, pack: LotteryPack, day: date,
) -> None:
    """A pack ends its life on or after the day it went on sale and its
    last count."""
    if pack.activated_on is not None and day < pack.activated_on:
        raise LotteryStateError(
            f"This pack went on sale on {pack.activated_on.isoformat()} "
            "— pick that day or a later one.",
        )
    later = (
        db.query(LotteryDayCount)
        .filter(
            LotteryDayCount.pack_id == pack.id,
            LotteryDayCount.report_date > day,
        )
        .order_by(LotteryDayCount.report_date.desc())
        .first()
    )
    if later is not None:
        raise LotteryStateError(
            f"This pack was counted on {later.report_date.isoformat()} "
            "— pick that day or a later one.",
        )


def return_pack(
    db: Session, store_id: int, pack_id: int, *, returned_on: date,
    next_ticket: int | None = None, created_by: int | None = None,
) -> LotteryPack:
    """received | active → returned. A pack that was on sale books its
    last tickets first: ``next_ticket`` is the next number to sell, that
    day's count. Without it a pack is refused only when nobody counted
    it on the day it goes back."""
    pack = _load_pack(db, store_id, pack_id)
    if pack.status not in ("received", "active"):
        raise LotteryStateError(
            f"A {pack.status} pack cannot be returned to the state.",
        )
    if pack.status == "active":
        _refuse_out_of_order(db, pack, returned_on)
        if next_ticket is not None:
            record_day_count(
                db, store_id, pack_id=pack_id, day=returned_on,
                closing_ticket=next_ticket, created_by=created_by,
            )
        elif not db.query(LotteryDayCount.id).filter_by(
            pack_id=pack.id, report_date=returned_on,
        ).first():
            raise LotteryStateError(
                "Type the next ticket to sell, so the tickets sold since "
                "the last count are not lost.",
            )
    pack.status = "returned"
    pack.settled_on = returned_on
    db.flush()
    return pack


def reopen_pack(db: Session, store_id: int, pack_id: int) -> LotteryPack:
    """settled | returned → back to what it was: on sale, or received
    when it never went on sale (a wrong press, 2026-12-24). The count
    settling booked for that day (every ticket sold) comes off with it;
    a count of fewer tickets was typed by a person and stays."""
    pack = _load_pack(db, store_id, pack_id)
    if pack.status not in ("settled", "returned"):
        raise LotteryStateError("This pack is not closed.")
    tickets_per_pack = int(pack.game.tickets_per_pack or 0)
    if pack.status == "settled" and tickets_per_pack:
        db.query(LotteryDayCount).filter_by(
            store_id=store_id, pack_id=pack.id,
            report_date=pack.settled_on, closing_ticket=tickets_per_pack,
        ).delete()
    pack.status = "active" if pack.activated_on is not None else "received"
    pack.settled_on = None
    db.flush()
    return pack


def delete_pack(db: Session, store_id: int, pack_id: int) -> LotteryPack:
    """Take a pack off the list. One nobody counted (a wrong number) is
    removed; one that was counted keeps its days."""
    pack = _load_pack(db, store_id, pack_id)
    if pack.counts:
        pack.status = PACK_DELETED
    else:
        db.delete(pack)
    db.flush()
    return pack


# ── Day counts ─────────────────────────────────────────────


def previous_reference(
    db: Session, pack: LotteryPack, day: date,
) -> int:
    """The baseline the day's sold-count is measured against: the
    most recent count STRICTLY BEFORE ``day``, else the pack's
    opening ticket."""
    prev = (
        db.query(LotteryDayCount)
        .filter(
            LotteryDayCount.pack_id == pack.id,
            LotteryDayCount.report_date < day,
        )
        .order_by(LotteryDayCount.report_date.desc())
        .first()
    )
    if prev is not None:
        return int(prev.closing_ticket)
    return int(pack.opening_ticket or 0)


def record_day_count(
    db: Session, store_id: int, *, pack_id: int, day: date,
    closing_ticket: int, created_by: int | None,
) -> LotteryDayCount:
    """Upsert the (store, date, pack) count with validation:

    * pack must be active, and ``day`` not before its activation
      (a settled / returned pack takes no counts at all, so no day
      after ``settled_on`` can be counted either),
    * the count can't go backwards vs the previous reference,
    * the count can't exceed the pack size,
    * a LATER count for the pack must not become inconsistent
      (recording history out of order below an existing later
      count is rejected).
    """
    pack = _load_pack(db, store_id, pack_id)
    if pack.status != "active":
        raise LotteryStateError(
            f"Counts can only be recorded for active packs (this one is {pack.status}).",
        )
    if pack.activated_on is not None and day < pack.activated_on:
        # The opening ticket is the baseline from activation on — a
        # count dated earlier would sell tickets from a pack that
        # was still in the safe.
        raise LotteryStateError(
            f"This pack went on sale on {pack.activated_on.isoformat()} "
            "— pick that day or a later one.",
        )
    if closing_ticket < 0:
        raise LotteryStateError("Ticket count cannot be negative.")
    ref = previous_reference(db, pack, day)
    if closing_ticket < ref:
        raise LotteryStateError(
            f"Count {closing_ticket} is below the previous count ({ref}) — "
            "ticket numbers only move forward.",
        )
    tickets_per_pack = int(pack.game.tickets_per_pack or 0)
    if tickets_per_pack and closing_ticket > tickets_per_pack:
        raise LotteryStateError(
            f"Count {closing_ticket} is past the end of the pack "
            f"({tickets_per_pack} tickets).",
        )
    nxt = (
        db.query(LotteryDayCount)
        .filter(
            LotteryDayCount.pack_id == pack.id,
            LotteryDayCount.report_date > day,
        )
        .order_by(LotteryDayCount.report_date.asc())
        .first()
    )
    if nxt is not None and closing_ticket > int(nxt.closing_ticket):
        raise LotteryStateError(
            f"Count {closing_ticket} exceeds the later count already "
            f"recorded on {nxt.report_date.isoformat()} ({nxt.closing_ticket}).",
        )

    row = (
        db.query(LotteryDayCount)
        .filter_by(store_id=store_id, report_date=day, pack_id=pack.id)
        .first()
    )
    if row is None:
        row = LotteryDayCount(
            store_id=store_id, report_date=day, pack_id=pack.id,
            closing_ticket=int(closing_ticket), created_by=created_by,
        )
        db.add(row)
    else:
        row.closing_ticket = int(closing_ticket)
        row.created_by = created_by
    db.flush()
    return row


def _bin_order(pack: LotteryPack) -> tuple[int, int, str, int]:
    """Bin 2 before bin 10, then the bins with letters, as they stand
    on the counter."""
    text = str(pack.bin_number or "").strip()
    number = int(text) if text.isdecimal() else 0
    return (0 if text.isdecimal() else 1, number, text, int(pack.id))


@dataclass
class PackDaySummary:
    pack: LotteryPack
    counted: bool
    closing_ticket: int | None
    sold: int
    value_cents: int


@dataclass
class DaySummary:
    rows: list[PackDaySummary]
    total_sold: int
    total_value_cents: int
    uncounted_active_packs: int


def day_summary(db: Session, store_id: int, day: date) -> DaySummary:
    """Per-pack sold counts + dollar value for one day, across every
    pack that was active that day OR has a count recorded for it.
    Packs missing a count surface with ``counted=False`` so the UI
    can nag — an uncounted active pack is the #1 shrinkage blind
    spot in a c-store."""
    counts = {
        c.pack_id: c
        for c in db.query(LotteryDayCount)
        .filter_by(store_id=store_id, report_date=day)
        .all()
    }
    # A pack activated AFTER ``day`` was still in the safe that day —
    # listing it would nag for a count the server refuses to take.
    active = [
        p for p in db.query(LotteryPack)
        .filter_by(store_id=store_id, status="active")
        .all()
        if p.activated_on is None or p.activated_on <= day
    ]
    pack_ids = {p.id for p in active} | set(counts.keys())
    packs = (
        db.query(LotteryPack)
        .filter(LotteryPack.id.in_(pack_ids))
        .all()
        if pack_ids else []
    )

    rows: list[PackDaySummary] = []
    total_sold = 0
    total_value = 0
    uncounted = 0
    for pack in sorted(packs, key=_bin_order):
        count = counts.get(pack.id)
        if count is None:
            uncounted += 1
            rows.append(PackDaySummary(
                pack=pack, counted=False, closing_ticket=None,
                sold=0, value_cents=0,
            ))
            continue
        ref = previous_reference(db, pack, day)
        sold = max(0, int(count.closing_ticket) - ref)
        value = sold * int(pack.game.ticket_price_cents or 0)
        total_sold += sold
        total_value += value
        rows.append(PackDaySummary(
            pack=pack, counted=True,
            closing_ticket=int(count.closing_ticket),
            sold=sold, value_cents=value,
        ))
    return DaySummary(
        rows=rows, total_sold=total_sold,
        total_value_cents=total_value,
        uncounted_active_packs=uncounted,
    )


__all__ = [
    "DaySummary", "LotteryError", "LotteryNotFoundError",
    "LotteryStateError", "PackDaySummary", "PACK_STATUSES",
    "activate_pack", "create_game", "day_summary", "delete_game",
    "delete_pack", "list_games",
    "counted_game_ids", "counted_pack_ids", "list_packs",
    "previous_reference", "receive_pack", "record_day_count",
    "return_pack", "settle_pack", "update_game", "update_pack",
]
