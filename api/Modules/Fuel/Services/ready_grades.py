"""Fuel — the grades every store starts with (owner, 2026-12-29: ready
in every store like the payment types, each store edits them, and
deletes them with the Delete box).

A store's list is one of three things:

* **nothing stored**: the ready-made ones, read here and never written.
  Their ids are below zero (``-1`` is the first of ``READY_MADE``);
* **rows of its own**: exactly those. ``make_own`` writes the
  ready-made ones, all together, with the first thing the store saves
  on Fuel, so a figure or an invoice has a row to point at. An id below
  zero from a page opened before that still finds its grade while that
  has its number and name (``stored_id``). A store that had its own
  grades gets none beside them: a blend it never set up would change
  its past days;
* **one row of kind** ``REMOVED``: it deleted them all. It keeps the
  ready-made ones from coming back and never leaves this file.

"The store has rows" is also what tells the Retail P&L that somebody
uses the Fuel page (``own_grades``, read by ``cost.fuel_costs``).

The numbers are what the registers we have files of send (counted
2026-12-29); every other number is a person's to set up.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from api.Core.Database import lock_store
from api.Modules.Fuel.Models import BLEND, TANK, FuelBlendPart, FuelGrade

# The ``kind`` of the one row a store keeps when it deleted every grade.
REMOVED = "removed"

# An id below zero of a grade that has another number or name by now.
GRADES_CHANGED = "The fuel grades changed. Open the page again."


@dataclass(frozen=True)
class ReadyGrade:
    code: str
    name: str
    kind: str = TANK
    # (grade number, percent) for a blend.
    mix: tuple[tuple[str, float], ...] = ()


# Plus at 66 / 34 is the mix the owner gave (2026-12-17).
READY_MADE: tuple[ReadyGrade, ...] = (
    ReadyGrade("001", "Regular"),
    ReadyGrade("002", "Plus", BLEND, (("001", 66.0), ("003", 34.0))),
    ReadyGrade("003", "Super"),
)
_IDS = {g.code: -n for n, g in enumerate(READY_MADE, 1)}
_BY_ID = {_IDS[g.code]: g for g in READY_MADE}
# The lowest id a page can send for a grade.
LOWEST_ID = min(_BY_ID)


def _rows(db: Session, store_id: int) -> list[FuelGrade]:
    return list(
        db.query(FuelGrade)
        .filter(FuelGrade.store_id == store_id)
        .order_by(FuelGrade.code, FuelGrade.id)
        .all()
    )


def _ready(store_id: int) -> list[FuelGrade]:
    """The ready-made ones as grades that are in no session."""
    return [
        FuelGrade(
            id=_IDS[g.code], store_id=store_id, code=g.code, name=g.name,
            kind=g.kind,
            blend_parts=[
                FuelBlendPart(
                    store_id=store_id, source_grade_id=_IDS[source],
                    percent=percent,
                )
                for source, percent in g.mix
            ],
        )
        for g in READY_MADE
    ]


def own_grades(db: Session, store_id: int) -> list[FuelGrade]:
    """The grades the store has rows of: none until it saved something
    on Fuel."""
    return [g for g in _rows(db, store_id) if g.kind != REMOVED]


def store_grades(db: Session, store_id: int) -> list[FuelGrade]:
    """The store's list, in number order: its own rows, else the
    ready-made ones."""
    rows = _rows(db, store_id)
    if not rows:
        return _ready(store_id)
    return [g for g in rows if g.kind != REMOVED]


def make_own(db: Session, store_id: int, user_id: int | None) -> None:
    """Write the ready-made grades as the store's own, once, before
    something is saved on one. The caller commits."""
    if _rows(db, store_id):
        return
    lock_store(db, store_id)
    if _rows(db, store_id):
        # Somebody else's first save, a moment earlier.
        return
    made = {
        g.code: FuelGrade(
            store_id=store_id, code=g.code, name=g.name, kind=g.kind,
            updated_by=user_id,
        )
        for g in READY_MADE
    }
    db.add_all(made.values())
    db.flush()
    for g in READY_MADE:
        for source, percent in g.mix:
            made[g.code].blend_parts.append(FuelBlendPart(
                store_id=store_id, source_grade_id=made[source].id,
                percent=percent,
            ))
    db.flush()


def stored_id(db: Session, store_id: int, grade_id: int) -> int:
    """The store's own row for an id a page sent: itself, or for a
    ready-made one the row that still has its number and its name (0 =
    there is none). The number alone could be another grade's by now:
    Super moved to 004 and Diesel added as 003."""
    if grade_id > 0:
        return grade_id
    ready = _BY_ID.get(grade_id)
    return next(
        (
            int(g.id) for g in own_grades(db, store_id)
            if ready and (g.code, g.name) == (ready.code, ready.name)
        ), 0,
    )


def forget_removed(db: Session, store_id: int) -> None:
    """The store adds a grade again after it had deleted them all."""
    for row in _rows(db, store_id):
        if row.kind == REMOVED:
            db.delete(row)
    db.flush()


def remove_grade(db: Session, grade: FuelGrade) -> None:
    """Delete a grade nothing holds; after the store's last one goes in
    the row that says there is none here. The store's row is locked.

    A new row, never the grade's own marked: a figure saved on it at the
    same moment must stop the delete (the foreign key does), not end up
    on a row no page shows."""
    store_id = int(grade.store_id)
    db.delete(grade)
    db.flush()
    if not _rows(db, store_id):
        db.add(FuelGrade(
            store_id=store_id, code=REMOVED, name=REMOVED, kind=REMOVED,
        ))
        db.flush()


__all__ = [
    "GRADES_CHANGED", "LOWEST_ID", "READY_MADE", "ReadyGrade",
    "forget_removed", "make_own", "own_grades", "remove_grade",
    "store_grades", "stored_id",
]
