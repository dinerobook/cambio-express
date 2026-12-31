"""StoreBook — the days a deleted field stands in for a built-in line.

A store typed its safe drops on a field of its own called "Safe drop",
then deleted that field, and the built-in line of that name came on. The
days it typed them on keep the money where it was typed (owner,
2026-12-30: a delete takes no figure off a day), and the register sends
the same money for the built-in line: it would be in the day twice.

So one rule: **on a day that has money on the deleted field and nothing on
the built-in line, the deleted field is that line.** (A 0 a person typed
on the built-in one is something.) The built-in line is not on that day;
what the register or a vendor's cash invoice says for it is shown under
the field's box, with Use, and is never put in it. The money taken off the
field, the day has the built-in line again: a person takes it off, or a
take does, where the register had put it there itself (a department was on
the field) and says it of another line now.

It is worked out on read; nothing is stored about it, and it asks nothing
of today's switches: a day reads the same with the register's feed on and
off. What fills the day page's boxes and the Retail P&L's cash purchases
asks here where a figure goes. "Called the same" is the same name on the
same side, counted in the total alike: House account in In, or one that is
only shown, is other money. So are two the register has a figure for each
on the same day (``register_day``).
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import and_
from sqlalchemy.orm import Session, selectinload

from api.Modules.PosImport.Services.ingest import IMPORT_SOURCE
from api.Modules.StoreBook.Models import (
    FIELD_COLUMN, LINE_LABELS, NOT_IN_TOTAL_FIELDS, StoreDailyEntry,
    StoreDailyLineValue, line_id_of, line_key,
)
from api.Modules.StoreBook.Services import (
    apply_import, get_cents, note_typed, set_cents, typed_boxes,
)


def _namesakes(db: Session, store_id: int) -> dict[str, str]:
    """Built-in line -> the store's deleted field called the same, also
    one something is still put on (``lines.deleted_lines`` leaves that one
    out while the feed is on)."""
    from api.Modules.StoreBook.Services.lines import own_lines
    called = {
        (side, LINE_LABELS[key].lower(), key not in NOT_IN_TOTAL_FIELDS): key
        for key, side in FIELD_COLUMN.items()
    }
    found: dict[str, str] = {}
    for line in own_lines(db, store_id):
        key = called.get((
            str(line.column), str(line.name or "").lower(),
            line.in_total is not False,
        ))
        if key and line.hidden:
            found[key] = line_key(int(line.id))
    return found


def _on(entry: StoreDailyEntry, namesakes: dict[str, str]) -> dict[str, str]:
    """The rule."""
    said = typed_boxes(entry)
    return {
        line: mine for line, mine in namesakes.items()
        if get_cents(entry, mine)
        and not get_cents(entry, line) and line not in said
    }


def stand_ins(
    db: Session, entry: StoreDailyEntry | None,
) -> dict[str, str]:
    """Built-in line -> the deleted field that is that line on this day."""
    if entry is None:
        return {}
    return _on(entry, _namesakes(db, int(entry.store_id)))


def stand_ins_by_day(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, dict[str, str]]:
    """``stand_ins`` of every day that has one."""
    namesakes = _namesakes(db, store_id)
    if not namesakes:
        return {}
    entries = db.query(StoreDailyEntry).filter(
        StoreDailyEntry.store_id == store_id,
        StoreDailyEntry.entry_date >= start, StoreDailyEntry.entry_date <= end,
        StoreDailyEntry.line_values.any(and_(
            StoreDailyLineValue.line_id.in_(
                [line_id_of(mine) for mine in namesakes.values()],
            ),
            StoreDailyLineValue.amount_cents != 0,
        )),
    ).options(selectinload(StoreDailyEntry.line_values))
    out: dict[date, dict[str, str]] = {}
    for entry in entries:
        found = _on(entry, namesakes)
        if found:
            day: date = entry.entry_date  # type: ignore[assignment]
            out[day] = found
    return out


def give_back(db: Session, entry: StoreDailyEntry, key: str) -> str:
    """A person takes the money off the box ``key`` (or says 0). Returns
    the box they speak of: the built-in line a deleted field stood in
    for, which has the day again as a take would have left it, else
    ``key`` itself, also where the register has a figure of its own for
    it: that is what its empty box takes."""
    from api.Modules.StoreBook.Services.lines import off_lines
    from api.Modules.StoreBook.Services.register_day import figures_shown
    line = next((
        line for line, mine in stand_ins(db, entry).items() if mine == key
    ), None)
    if line is None or line in off_lines(db, int(entry.store_id)):
        return key
    figures = figures_shown(db, entry)
    if figures is not None and figures.values.get(key):
        return key
    if figures is not None and key in figures.beside:
        apply_import(
            db, entry, {line: figures.beside[key]}, source=IMPORT_SOURCE)
    set_cents(entry, key, 0)
    note_typed(entry, key, False)
    return line


def left_to_deleted(db: Session, entry: StoreDailyEntry, line: str) -> bool:
    """A person empties the box ``line``: whether the day has its money
    on a deleted field too, which is the line from now on."""
    set_cents(entry, line, 0)
    note_typed(entry, line, False)
    if line not in stand_ins(db, entry):
        return False
    for row in [r for r in entry.originals if r.field_key == line]:
        entry.originals.remove(row)
    return True


__all__ = ["give_back", "left_to_deleted", "stand_ins", "stand_ins_by_day"]
