"""StoreBook — the register's payment type numbers (owner, 2026-12-14).

Passport's day close (MSM) gives each way of paying as a NUMBER only:
``sales / MOP / <n>``. The number is the store's own Method-of-Payment
setup in Passport (NAXML: "the Method-of-Payment (MOP) Table"; Petrosoft:
"MOP name as configured in the system"), so 3 can be a card in one store
and a check in the next. Only the tender NAMES in the journal (cash,
creditCards, debitCards …) are fixed by the standard.

A store says what each number is, on the Chart of accounts page:

* ``cash``: the drawer; on no line (Closing cash is what a person
  counted);
* ``card``: inside cards, added to the Cards line;
* ``pump``: cards paid at the pump, added to the Gas POS cards line
  (owner, 2026-12-25: "number se hi pharo"; until then the register's
  ``outsideFuelSales`` total filled it, which is fuel only);
* ``none``: the store has seen it and leaves it off the sheet;
* ``ebt``: EBT / food stamps, its own line in Out (owner, 2026-12-16,
  P9: "haan EBT ki alag line hogi");
* ``loyalty``: the store's own loyalty reward paid as a tender
  (Cartzie's ``loyaltyOffer``, P7): the store funds it, so it goes on
  its own Out line, Loyalty rewards, or the day looks short by it;
* ``house``: a house / local account, the House account line;
* ``own``: a line of its own in Out, called what the payment type is
  called (owner, 2026-12-24): a gift card, a coupon, a delivery app, a
  drive off. Every one of them paid for a sale that is in In, so on no
  line the day looks short by it.

EBT, Loyalty rewards and House account are built-in lines that are on
while a number is on them and off without one (``lines.off_lines``),
unless the store said otherwise. A number newly put on one switches it
on again (``save_payment_types``).

A store may add a number itself, before the register ever sent it
(owner, 2026-12-24: "agar new store hua toh us mein toh dalna
pharega"): Passport prints them all in its Tender Code Report
(Reference Manual MDE-5025A, p. 20-46). A day close names only the
tenders used that day, so waiting for it would leave the first days
short. One added by mistake can be deleted while the register has not
sent it (``delete_payment_type``).

**Every store starts with the six usual Passport numbers set up**
(``READY_MADE``; owner, 2026-12-28: "haar store k liya uper wala hi
kardo but agar usko edit karna ho toh kar sake aur delete ki permission
ho toh delete bhi kar sake"; until then nothing was filled in). They
are worked out here, never written into a store: the store's own row
for a number takes the place of the ready-made one, and one it deleted
is a row too (``REMOVED``), or it would come back. Only where the
register fills the Daily book (``register_day_book``): without it there
is no Chart of accounts to change one on. Every case:
``SCENARIOS.md`` beside the module's ``CLAUDE.md``.

Any other number is never guessed (owner, 2026-12-15: "har store ka MOP
alag hota, map karna parega; jo missing hoga woh apne ko bata de k bhai
yeh set karo"): it is not placed, goes on no line, and the bell says so
(``payment_types.unplaced``) once the register has used it in the last
``LOOK_BACK_DAYS`` store days.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Query, Session

from api.Modules.PosImport.Models import PosMiscSummaryMovement
from api.Modules.PosImport.Services.movement_ingest import is_day_report
from api.Modules.StoreBook.Models import (
    FIELD_COLUMN, LINE_LABELS, PAYMENT_PLACES, StoreBookLine,
    StorePaymentType, line_key,
)
from api.Modules.StoreBook.Services import StoreBookError

CASH, CARD, PUMP, NONE, EBT, LOYALTY, HOUSE, OWN = PAYMENT_PLACES
# The Daily book line each line-bound place adds its numbers to.
PLACE_LINES: dict[str, str] = {
    CARD: "cards", PUMP: "gas_pos_cards", EBT: "ebt",
    LOYALTY: "loyalty_rewards", HOUSE: "house_account",
}
NAME_MAX = 40
# What every store starts with: (number, name, kind). The numbers in
# the day closes of the real registers seen, named from what their
# receipts say was paid with (2026-12-25).
READY_MADE: tuple[tuple[str, str, str], ...] = (
    ("1", "Cash", CASH),
    ("3", "Credit card", CARD),
    ("4", "Debit card", CARD),
    ("8", "EBT Food", EBT),
    ("202", "Pump credit", PUMP),
    ("203", "Pump debit", PUMP),
)
READY_MADE_CODES = frozenset(code for code, _, _ in READY_MADE)
# The ``place`` of a ready-made number the store deleted. Kept inside
# this file: to everything else such a number is simply not there.
REMOVED = "removed"
# How far back a number the register used still counts for the bell
# (the same window as an unset department number).
LOOK_BACK_DAYS = 30


class PaymentTypeNotFound(StoreBookError):
    """The store has no payment type of that number."""


def _rows(db: Session, store_id: int) -> dict[str, StorePaymentType]:
    """The store's own answers, a deleted ready-made number too."""
    return {
        str(r.code): r
        for r in db.query(StorePaymentType).filter_by(store_id=store_id)
    }


def payment_places(db: Session, store_id: int) -> dict[str, StorePaymentType]:
    """{number: what it is in this store}: the store's own answer, else
    the ready-made one. A ready-made one is not a row of the table: it
    is read here, never saved (``_rows`` is what a save works on)."""
    # Imported here: ``register_day`` reads this file.
    from api.Modules.StoreBook.Services.register_day import (
        register_day_enabled,
    )
    places = {
        code: StorePaymentType(code=code, name=name, place=place)
        for code, name, place in READY_MADE
    } if register_day_enabled(db, store_id) else {}
    places.update(_rows(db, store_id))
    return {c: r for c, r in places.items() if str(r.place) != REMOVED}


def kinds(db: Session, store_id: int) -> dict[str, tuple[str, bool]]:
    """{number: (its kind, whether the store itself chose that kind)}.
    One it only gave another name still has the ready-made kind."""
    rows = _rows(db, store_id)
    start = {code: place for code, _, place in READY_MADE}
    return {
        code: (str(r.place), code in rows and str(r.place) != start.get(code))
        for code, r in payment_places(db, store_id).items()
    }


def first_answers(
    db: Session, store_id: int, before: dict[str, tuple[str, bool]],
) -> set[str]:
    """The numbers whose kind the store said for the first time since
    ``before`` (``kinds``): one nobody had set, one it had deleted, or a
    ready-made one that is something else here. A later change of mind
    is not among them."""
    return {
        code for code, (place, _) in kinds(db, store_id).items()
        if (was := before.get(code, ("", False)))[0] != place and not was[1]
    }


def place_of(code: str, saved: dict[str, StorePaymentType]) -> str | None:
    """Where a number goes; None = not placed."""
    row = saved.get(code)
    return str(row.place) if row is not None else None


def line_of(code: str, saved: dict[str, StorePaymentType]) -> str | None:
    """The Daily book line a number's money goes on; None = no line."""
    row = saved.get(code)
    if row is None:
        return None
    if str(row.place) == OWN:
        return str(row.line) if row.line else None
    return PLACE_LINES.get(str(row.place))


def _sort_key(code: str) -> tuple[int, int, str]:
    return (0, int(code), code) if code.isdigit() else (1, 0, code)


def _mop_rows(db: Session, store_id: int) -> "Query[PosMiscSummaryMovement]":
    """The register's business-day payment rows (``sales / MOP / n``)."""
    return db.query(PosMiscSummaryMovement).filter(
        PosMiscSummaryMovement.store_id == store_id,
        is_day_report(PosMiscSummaryMovement),
        PosMiscSummaryMovement.summary_code == "sales",
        PosMiscSummaryMovement.summary_sub_code == "MOP",
    )


def _seen(db: Session, store_id: int) -> dict[str, tuple[date, int]]:
    """{number: (latest business day it was on, its amount that day)}
    from the register's business-day reports."""
    q = (
        _mop_rows(db, store_id)
        .with_entities(
            PosMiscSummaryMovement.summary_sub_code_modifier,
            PosMiscSummaryMovement.book_date,
            func.sum(PosMiscSummaryMovement.summary_amount_cents),
        )
        .group_by(
            PosMiscSummaryMovement.summary_sub_code_modifier,
            PosMiscSummaryMovement.book_date,
        )
    )
    out: dict[str, tuple[date, int]] = {}
    for code, day, cents in q:
        key = str(code or "").strip()
        if not key:
            continue
        if key not in out or day > out[key][0]:
            out[key] = (day, int(cents or 0))
    return out


def days_with(db: Session, store_id: int, codes: set[str]) -> set[date]:
    """The register days that have one of these numbers on them."""
    if not codes:
        return set()
    rows = _mop_rows(db, store_id).with_entities(
        PosMiscSummaryMovement.summary_sub_code_modifier,
        PosMiscSummaryMovement.book_date,
    ).distinct()
    return {day for code, day in rows if str(code or "").strip() in codes}


def payment_type_rows(db: Session, store_id: int) -> list[dict[str, Any]]:
    """Every number the register has reported, the store has set or
    every store starts with, in number order, with where it goes and
    what it took last."""
    saved = payment_places(db, store_id)
    seen = _seen(db, store_id)
    rows: list[dict[str, Any]] = []
    for code in sorted(set(saved) | set(seen), key=_sort_key):
        row = saved.get(code)
        last = seen.get(code)
        rows.append({
            "code": code,
            "name": str(row.name or "") if row is not None else "",
            "place": place_of(code, saved),
            "line": line_of(code, saved),
            "last_date": last[0].isoformat() if last else None,
            "last_amount_cents": last[1] if last else None,
        })
    return rows


def numbers_by_line(db: Session, store_id: int) -> dict[str, list[str]]:
    """{line: the numbers put on it, in order} (the page's read-only
    list of what the register fills)."""
    saved = payment_places(db, store_id)
    out: dict[str, list[str]] = {}
    for code in sorted(saved, key=_sort_key):
        line = line_of(code, saved)
        if line is not None:
            out.setdefault(line, []).append(code)
    return out


def placed_lines(saved: dict[str, StorePaymentType]) -> set[str]:
    """The lines at least one number is placed on; Cards and Gas POS
    cards always are, register lines for every store."""
    placed = (line_of(code, saved) for code in saved)
    return {
        PLACE_LINES[CARD], PLACE_LINES[PUMP],
        *(line for line in placed if line),
    }


def unplaced_summary(
    db: Session, store_id: int, today: date,
) -> tuple[int, date | None]:
    """(how many numbers, the oldest day one was used) — the bell's
    item: numbers the register used (a non-zero amount) in the last
    ``LOOK_BACK_DAYS`` store days that are not placed."""
    saved = set(payment_places(db, store_id))
    first: dict[str, date] = {}
    q = _mop_rows(db, store_id).filter(
        PosMiscSummaryMovement.book_date >= today - timedelta(days=LOOK_BACK_DAYS),
        PosMiscSummaryMovement.summary_amount_cents != 0,
    ).with_entities(
        PosMiscSummaryMovement.summary_sub_code_modifier,
        func.min(PosMiscSummaryMovement.book_date),
    ).group_by(PosMiscSummaryMovement.summary_sub_code_modifier)
    for code, day in q:
        key = str(code or "").strip()
        if key and key not in saved:
            first[key] = day
    if not first:
        return 0, None
    return len(first), min(first.values())


def _clean(name: Any) -> str:
    return " ".join(str(name or "").split())[:NAME_MAX]


def _line_name(name: str, *, taken: bool = False) -> str:
    """What a payment type's own line is called: its name, or "Gift
    card payments" where the store sells gift cards on a line of that
    name already."""
    tail = " payments" if taken else ""
    return name[:NAME_MAX - len(tail)].rstrip() + tail


def _named_after(line: StoreBookLine, name: str) -> bool:
    return bool(name) and str(line.name or "").lower() in {
        _line_name(name).lower(), _line_name(name, taken=True).lower(),
    }


def _check_name(code: str, name: str) -> None:
    """A line of its own called like one the page has a place for would
    be two lines of one name on the sheet."""
    built_in = {
        LINE_LABELS[line].lower(): LINE_LABELS[line]
        for line in PLACE_LINES.values()
    }
    label = built_in.get(name.lower())
    if label is not None:
        raise StoreBookError(
            f"The Daily book has a line {label!r} already. Choose that "
            f"kind of payment, or give payment type {code} another name.",
        )


# Two of one name are never on together: which one goes off is the
# person's to say.
_ON_ALREADY = (
    "A field named {name!r} is on already. Switch that one off first: "
    "Chart of accounts, Custom fields."
)
# The store's own is the one in the way: it has no switch.
_OWN_THERE = (
    "Your store has added a field named {name!r}. Delete it first: Chart "
    "of accounts, Custom fields."
)


def shown_built_in(db: Session, store_id: int, column: str | None) -> dict[str, str]:
    """The built-in lines on at one side of this store's Daily book: the
    name in small letters to the name as written."""
    from api.Modules.StoreBook.Services.lines import off_lines
    off = off_lines(db, store_id)
    return {
        LINE_LABELS[key].lower(): LINE_LABELS[key]
        for key, side in FIELD_COLUMN.items() if side == column and key not in off
    }


def check_line_name(
    db: Session, store_id: int, name: str | None = None, *,
    column: str | None = None, key: str = "", switch_on: bool = False,
) -> None:
    """No side of the Daily book shows a built-in line and one of the
    store's own under one name ("EBT" in Out, "Fuel sales" in In): the
    money typed there would be counted again on the line the register
    fills. On the other side it is other money (a customer paying a house
    account). Asked when a person adds a line (``name``, ``column``) or
    changes the line ``key``: another name, another side, or
    a deleted one that comes back; or switches a built-in one on
    (``switch_on``). Two that were there before stay, until one of them is
    changed."""
    from api.Modules.StoreBook.Services.lines import (
        off_lines, own_lines, own_names,
    )
    if key in FIELD_COLUMN:
        if switch_on and key in off_lines(db, store_id) and (
            LINE_LABELS[key].lower() in own_names(db, store_id, FIELD_COLUMN[key])
        ):
            raise StoreBookError(_OWN_THERE.format(name=LINE_LABELS[key]))
        return
    line = next(
        (x for x in own_lines(db, store_id) if line_key(int(x.id)) == key), None,
    )
    was = str(line.name or "").lower() if line is not None else None
    wanted = _clean(name).lower() if name is not None else was
    side = column or (line.column if line is not None else None)
    same = line is not None and wanted == was and side == line.column
    if same and line is not None and not line.hidden:
        return
    label = shown_built_in(db, store_id, side).get(str(wanted or ""))
    if label is not None:
        raise StoreBookError(
            _ON_ALREADY.format(name=label) if same
            else f"There is already a field named {label!r}.",
        )


def _line_called(
    lines: list[StoreBookLine], name: str,
) -> StoreBookLine | None:
    """The store's Out line a payment type called ``name`` goes on."""
    for taken in (False, True):
        wanted = _line_name(name, taken=taken).lower()
        for line in lines:
            if (
                str(line.name or "").lower() == wanted
                and line.column == "tenders" and line.in_total is not False
                and str(line.source or "entry") == "entry"
            ):
                return line
    return None


def _free_name(
    db: Session, store_id: int, lines: list[StoreBookLine], name: str,
) -> str:
    names = {
        str(x.name or "").lower() for x in lines
        if not x.hidden or x.column == "tenders"
    }
    names |= set(shown_built_in(db, store_id, "tenders"))
    return _line_name(name, taken=_line_name(name).lower() in names)


def _own_line(
    db: Session, store_id: int, name: str, *, user_id: int | None,
) -> tuple[StoreBookLine, str | None]:
    """The store's Out line for a payment type called ``name``: one of
    that name there already (two gift card numbers share it), else a
    new one. And what was done, in words (None: nothing)."""
    from api.Modules.StoreBook.Services.lines import add_line, own_lines
    lines = own_lines(db, store_id)
    # A deleted one stays deleted beside a built-in line of its name.
    shown = shown_built_in(db, store_id, "tenders")
    line = _line_called(
        [x for x in lines if not (x.hidden and str(x.name or "").lower() in shown)],
        name,
    )
    if line is not None:
        if not line.hidden:
            return line, None
        line.hidden = False
        return line, f"daily book line {line.name!r}: brought back"
    line = add_line(
        db, store_id, name=_free_name(db, store_id, lines, name), column="tenders",
        user_id=user_id,
    )
    line.made_for_payment = True
    return line, f"new daily book line {line.name!r} (tenders)"


def _alone_on(
    db: Session, store_id: int, row: StorePaymentType, line: StoreBookLine,
    together: set[str],
) -> bool:
    """Whether a line holds this payment type and nobody else but the
    numbers that get the same new name in this save (``together``)."""
    from api.Modules.StoreBook.Services.lines import departments_on
    others = {
        str(r.code) for r in db.query(StorePaymentType).filter(
            StorePaymentType.store_id == store_id,
            StorePaymentType.line == row.line, StorePaymentType.id != row.id,
        )
    }
    return others <= together and not departments_on(db, store_id, line)


def _place_on_own_line(
    db: Session, store_id: int, row: StorePaymentType, was: str,
    name: str, together: set[str], *, user_id: int | None,
) -> str | None:
    """Put a number on its own line. One renamed takes its line's name
    with it while the line was only its; else it goes to the line of
    its new name. A line a person called something else stays its."""
    from api.Modules.StoreBook.Services.lines import own_lines, update_line
    lines = own_lines(db, store_id)
    here = next((x for x in lines if line_key(int(x.id)) == row.line), None)
    if here is not None:
        if was == name or not _named_after(here, was):
            return None
        others = [x for x in lines if x is not here]
        alone = _alone_on(db, store_id, row, here, together)
        if alone and _line_called(others, name) is None:
            changed = update_line(
                db, store_id, str(row.line), name=_free_name(db, store_id, others, name),
                user_id=user_id,
            )
            return f"daily book line: {changed}" if changed else None
        if _named_after(here, name):
            return None
    line, done = _own_line(db, store_id, name, user_id=user_id)
    row.line = line_key(int(line.id))
    return done


def _drop_empty_line(
    db: Session, store_id: int, key: str | None, name: str,
) -> str | None:
    """A payment type left its own line (deleted, or put elsewhere): a
    line made for it that nothing uses goes too, so a mistake leaves no
    empty box on the Daily book. One a person added or gave another
    name, or with money, a register figure, a department, another number
    or a formula on it, stays."""
    from api.Modules.StoreBook.Services.lines import delete_if_unused, own_lines
    line = next(
        (x for x in own_lines(db, store_id) if line_key(int(x.id)) == key), None,
    )
    if line is None or not line.made_for_payment or not _named_after(line, name):
        return None
    gone = delete_if_unused(db, store_id, line)
    return None if gone is None else f"daily book line {gone!r} deleted (empty)"


def save_payment_types(
    db: Session, store_id: int, items: list[dict[str, Any]], *,
    user_id: int | None,
) -> list[str]:
    """Apply the page's choices: ``{code, place, name}`` each, with
    ``add`` true for one that must be new. Returns
    one short line per thing that changed, for the audit log; raises
    ``StoreBookError`` on a bad item (the caller rolls back)."""
    # Imported here: ``lines`` reads this file.
    from api.Modules.StoreBook.Services.lines import (
        off_lines, own_names, update_line,
    )
    saved, rows = payment_places(db, store_id), _rows(db, store_id)
    off = off_lines(db, store_id)
    seen: set[str] = set()
    changed: list[str] = []
    switched_on: set[str] = set()
    left: list[tuple[str | None, str]] = []
    new_names = {
        str(i.get("code") or "").strip(): _clean(i.get("name")).lower()
        for i in items if i.get("place") == OWN
    }
    for item in items:
        code = str(item.get("code") or "").strip()
        if not code:
            raise StoreBookError("A payment type needs its number.")
        if code in seen:
            raise StoreBookError(f"Payment type {code} is in the list twice.")
        seen.add(code)
        place = str(item.get("place") or "")
        if place not in PAYMENT_PLACES:
            raise StoreBookError(f"Unknown place {place!r} for payment type {code}.")
        name = _clean(item.get("name"))
        if place == OWN and not name:
            raise StoreBookError(
                f"Give payment type {code} a name: its line on the Daily "
                "book is called that.",
            )
        now = saved.get(code)
        if now is not None and item.get("add"):
            raise StoreBookError(
                f"Number {code} is in the list already. Close this and "
                "change it there.",
            )
        before = (place_of(code, saved), str(now.name or "") if now else "")
        row = rows.get(code)
        if row is None and before == (place, name):
            # Ready-made and left as it is: nothing to keep.
            continue
        line_before = str(row.line) if row is not None and row.line else None
        if place == OWN and before != (place, name):
            _check_name(code, name)
        if row is None:
            row = StorePaymentType(store_id=store_id, code=code)
            db.add(row)
        row.place, row.name, row.updated_by = place, name, user_id
        if before != (place, name):
            label = f"{code} ({name})" if name else code
            changed.append(f"payment type {label}: {before[0] or 'not placed'} -> {place}")
        if place == OWN:
            db.flush()
            done = _place_on_own_line(
                db, store_id, row, before[1], name,
                {c for c, n in new_names.items() if n == name.lower()},
                user_id=user_id,
            )
            if done:
                changed.append(done)
        else:
            row.line = None
        if line_before and row.line != line_before:
            left.append((line_before, before[1]))
        if place in PLACE_LINES and place != CARD and before[0] != place:
            switched_on.add(PLACE_LINES[place])
    db.flush()
    for key, name in left:
        gone = _drop_empty_line(db, store_id, key, name)
        if gone:
            changed.append(gone)
    # A number put on a line (any but Cards) switches it on, also one the
    # store had switched off: the register never fills a line that is
    # off, so its money would otherwise go on no line. Not beside one of
    # the store's own of that name (the same money typed there): then the
    # day names it, until the store's own is gone (``_starts_off``).
    typed = own_names(db, store_id, "tenders")
    for line in sorted(switched_on & off):
        if LINE_LABELS[line].lower() in typed:
            continue
        update_line(db, store_id, line, hidden=False, user_id=user_id)
        changed.append(f"daily book line {line}: on")
    return changed


def take_off_line(db: Session, store_id: int, line: str) -> list[str]:
    """Take every number off ``line``, which is deleted: it is as if
    nobody had said what it is. A usual one is what every store starts
    with again, the bell asks for any other. For the audit log."""
    gone = db.query(StorePaymentType).filter(
        StorePaymentType.store_id == store_id, StorePaymentType.line == line,
    ).order_by(StorePaymentType.code).all()
    for row in gone:
        db.delete(row)
    db.flush()
    return [f"payment type {row.code}: taken off it" for row in gone]


def delete_payment_type(
    db: Session, store_id: int, code: str, *, user_id: int | None = None,
) -> list[str]:
    """Take off a number this store does not have: one typed by mistake,
    or a ready-made one. What changed, in words. One the register has
    sent stays: it would only come back with no place, and the days it
    is on need one."""
    now = payment_places(db, store_id).get(code)
    if now is None:
        raise PaymentTypeNotFound("Payment type not found.")
    if code in _seen(db, store_id):
        raise StoreBookError(
            f"The register has sent payment type {code}, so it stays in the "
            "list. Change its kind instead.",
        )
    name, key = str(now.name or ""), now.line
    row = _rows(db, store_id).get(code)
    if code in READY_MADE_CODES:
        # Kept as deleted: with no row it would be ready-made again.
        if row is None:
            row = StorePaymentType(store_id=store_id, code=code)
            db.add(row)
        row.place, row.name, row.line = REMOVED, "", None
        row.updated_by = user_id
    else:
        db.delete(row)
    db.flush()
    gone = _drop_empty_line(db, store_id, str(key) if key else None, name)
    label = f"{code} ({name})" if name else code
    return [f"payment type {label} deleted", *([gone] if gone else [])]


__all__ = [
    "CARD", "CASH", "EBT", "HOUSE", "LOOK_BACK_DAYS", "LOYALTY", "NONE",
    "OWN", "PLACE_LINES", "PUMP", "PaymentTypeNotFound", "READY_MADE",
    "check_line_name", "days_with", "delete_payment_type",
    "first_answers", "kinds", "line_of",
    "numbers_by_line", "payment_places", "payment_type_rows", "place_of",
    "placed_lines", "save_payment_types", "take_off_line",
    "unplaced_summary",
]
