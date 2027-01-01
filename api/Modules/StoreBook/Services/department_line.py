"""StoreBook — a person says In or Out for a department.

The owner (2026-12-23): which departments show on the Daily book, and
whether their money is In or Out, is the store's choice and is made on
the Chart of accounts, never on the department's own form. What the
register has a place for (merchandise in the tax report's split, gas)
shows by itself; every other department waits until somebody says:

* ``in`` / ``out``: a line of the store's own with the department's
  name in Sales or Tenders, made now. One it is on, or had before, is
  used, so a second press adds nothing and a change of mind leaves no
  trail (``_side_line``);
* a line's key, ``merchandise`` or ``none``: as before.

On a line in Out the department subtracts, because the register reports
money paid out as a minus amount: the line then holds a plus figure, and
In less Out stays what the register rang.
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import Department, DepartmentType
from api.Modules.StoreBook.Models import (
    DepartmentPastLine, StoreBookAccount, StoreBookLine, line_id_of, line_key,
)
from api.Modules.StoreBook.Services.accounts import (
    ADD, SUBTRACT, WAITING, AccountDepartmentNotFound, Target, remember_line,
    save_changes, targets_for, wait_for_person,
)
from api.Modules.StoreBook.Services.lines import (
    LineNotFound, add_line, delete_unused_made_line, deleted_lines, only_on_it,
    others_on, own_lines, payments_on,
)
from api.Modules.StoreBook.Services.payment_types import shown_built_in
from api.Modules.StoreBook.Services.type_lines import (
    TYPE_CATEGORY, fit_category, line_category, line_type_key, type_categories,
    type_lines,
)

NAME_MAX = 40
# What a person says → the column its line sits in.
SIDES = {"in": "sales", "out": "tenders"}


def _type_of(db: Session, dept: Department) -> DepartmentType | None:
    return db.query(DepartmentType).filter_by(
        key=str(dept.department_type),
    ).first()


def _side_line(
    db: Session, store_id: int, dept: Department, side: str, *,
    user_id: int | None,
) -> tuple[StoreBookLine, str | None]:
    """The store's line for ``dept`` on ``side``, and what was done for
    it, in words (None: nothing). In order: the line it is on when that
    is the side already and no other department shares it; one of its
    name there, also a deleted one (``_back_in_use``); the empty one it
    is leaving, moved across; a new one."""
    column = SIDES[side]
    name = _line_name(dept.name)
    lines = own_lines(db, store_id)
    here = targets_for(db, store_id, [dept])[int(dept.id)].line
    earned = _earned_before(db, dept)
    category = _category_of(db, dept)
    kinds = type_categories(db)
    takes = [x for x in lines if x.source == "entry" and x.in_total]
    names = {
        str(n).lower() for (n,) in db.query(Department.name).filter(
            Department.store_id == store_id, Department.is_active.is_(True),
        )
    }

    def its(x: StoreBookLine) -> bool:
        """"Scratch 2" is its own when it was there, or when nobody and
        no money ever was: else it may be another department's."""
        said = str(x.name or "").lower()
        return said == name.lower() or _is_named(said, name) and (
            line_key(int(x.id)) in {here, *earned}
            or said not in names and only_on_it(db, store_id, x, dept)
        )

    # A deleted one stays deleted beside a built-in line of its name.
    built_in = set(shown_built_in(db, store_id, column))
    mine = [
        x for x in takes if its(x)
        and not (x.hidden and str(x.name or "").lower() in built_in)
        and category in (
            earned.get(line_key(int(x.id)), category), line_category(x, kinds),
        )
    ]
    alone = [
        x for x in takes if line_key(int(x.id)) == here
        and not others_on(db, store_id, x, dept)
    ]
    for line in [*alone, *mine]:
        if line.column == column:
            return line, None
    for line in mine:
        if line_key(int(line.id)) == here and not line.type_key and (
            only_on_it(db, store_id, line, dept)
        ):
            line.column = column
            line.updated_by = user_id
            db.flush()
            return line, f"daily book line {line.name!r} moved to {column}"
    line = add_line(
        db, store_id, name=_free_name(lines, name, column, built_in),
        column=column, user_id=user_id, typed=False,
        # What the money is: tickets sold are not the store's sales.
        category=category,
    )
    return line, f"new daily book line {line.name!r} ({line.column})"


def _line_name(name: object) -> str:
    """What a line for a department called ``name`` is called."""
    return " ".join(str(name or "").split())[:NAME_MAX]


def _free_name(
    lines: list[StoreBookLine], name: str, column: str, built_in: set[str],
) -> str:
    """``name``, or "Coupons 2" when a line has it already (a deleted
    one: only on that side), or one of the built-in ones shown there."""
    taken = {
        str(x.name or "").lower() for x in lines
        if not x.hidden or x.column == column
    } | built_in
    free, n = name, 2
    while free.lower() in taken:
        free = f"{name[:NAME_MAX - len(f' {n}')]} {n}"
        n += 1
    return free


def follow_name(db: Session, dept: Department, was: str) -> None:
    """``dept`` was called ``was`` until now: its line on the Daily book
    takes the new name with it, also one it was on before (its older days
    show there). Not a line somebody gave another name, nor one that
    another department, a payment type or a whole type is on, nor one it
    left that was deleted since: that one is known by its name. A number
    after the name is ours ("Coupons 2") only beside the line that has
    the plain name; else it is a person's ("Scratch 20")."""
    store_id = int(dept.store_id)
    old = _line_name(was)
    here = targets_for(db, store_id, [dept])[int(dept.id)].line
    its = {here, *_earned_before(db, dept)}
    lines = own_lines(db, store_id)
    plain = {str(x.name or "").lower() for x in lines}
    for line in sorted(lines, key=lambda x: line_key(int(x.id)) != here):
        called = str(line.name or "")
        if (
            line_key(int(line.id)) in its and not line.type_key
            and not (line.hidden and line_key(int(line.id)) != here)
            and _is_named(called, old)
            and (called.lower() == old.lower() or old.lower() in plain)
            and not others_on(db, store_id, line, dept)
            and not payments_on(db, store_id, line)
        ):
            line.name = _free_name(
                [x for x in lines if x is not line], _line_name(dept.name),
                str(line.column),
                set(shown_built_in(db, store_id, str(line.column))),
            )
    db.flush()


def _is_named(line: str, name: str) -> bool:
    """A line called what the department is, or the "Coupons 2" made
    when that name was taken."""
    base, said = line.lower(), name.lower()
    if base == said:
        return True
    end = re.search(r" \d+$", base)
    return end is not None and (
        base[:end.start()] == said[:NAME_MAX - len(end.group())].rstrip()
    )


def _category_of(db: Session, dept: Department) -> str | None:
    """The category of a line for what ``dept`` earns now."""
    dtype = _type_of(db, dept)
    return None if dtype is None else TYPE_CATEGORY.get(str(dtype.revenue_mode or ""))


def _earned_before(db: Session, dept: Department) -> dict[str, str | None]:
    """Line → the category of what ``dept`` was while it was there. A
    line whose days it earned another way on is not used again: a line
    has one category for all its days."""
    kinds = type_categories(db)
    return {
        str(row.line): kinds.get(str(row.department_type))
        for row in db.query(DepartmentPastLine).filter_by(
            store_id=int(dept.store_id), department_id=int(dept.id),
        ).order_by(DepartmentPastLine.until, DepartmentPastLine.id)
    }


def kind_changed(
    db: Session, dept: Department, before: Target,
    was: DepartmentType | None, now: DepartmentType, *, another: bool,
    turned: bool,
) -> None:
    """After ``dept`` got another rule row, ``before`` being where it
    was. ``another``: a person says it is something else now. What the
    register has a place for (goods, gas) then shows by itself, whatever
    was chosen for the other thing, and one that only followed its type
    waits to be asked. Else it stays on its line.

    A line of its own then takes what it earns now, while it is empty.
    One that holds figures, or others' money, keeps its category for the
    days it has; a built-in line is the store's own sales; and a tick
    turns the money round. In those the department waits for a new In or
    Out instead."""
    store_id = int(dept.store_id)
    row = db.query(StoreBookAccount).filter_by(
        store_id=store_id, department_id=int(dept.id),
    ).first()
    if another:
        if row is not None and now.book_line and (
            was is None or was.key != now.key
        ):
            row.line = WAITING      # nothing to ask: goes where it shows
        wait_for_person(db, dept)
    elif not before.is_line:
        # Only its percent or its share changed: it still waits for a
        # person, whatever line its new rule row has.
        wait_for_person(db, dept)
    elif targets_for(db, store_id, [dept])[
        int(dept.id)
    ].line != before.line:
        if row is None:
            row = StoreBookAccount(store_id=store_id, department_id=int(dept.id))
            db.add(row)
        row.line, row.effect = before.line, before.effect
        db.flush()
    place = targets_for(db, store_id, [dept])[int(dept.id)].line
    if now.book_line or not before.is_line or place != before.line:
        return
    line = db.query(StoreBookLine).filter_by(
        id=line_id_of(place), store_id=store_id,
    ).first()
    earned = TYPE_CATEGORY.get(str(was.revenue_mode or "")) if was else None
    earns = TYPE_CATEGORY.get(str(now.revenue_mode or ""))
    if not turned:
        if earned == earns or (
            line is not None
            and line_category(line, type_categories(db)) != earned
        ):
            return      # the same money, or a person picked the category
        if line is not None and not line.type_key and (
            only_on_it(db, store_id, line, dept)
        ):
            line.category = earns
            db.flush()
            return
    row = db.query(StoreBookAccount).filter_by(
        store_id=store_id, department_id=int(dept.id),
    ).first()
    if row is None:
        row = StoreBookAccount(
            store_id=store_id, department_id=int(dept.id), effect=ADD,
        )
        db.add(row)
    row.line = WAITING
    db.flush()


def place_departments(
    db: Session, store_id: int, changes: list[dict[str, Any]], *,
    user_id: int | None,
) -> list[str]:
    """``accounts.save_changes`` where a change's ``line`` may also be
    ``in`` or ``out``. What changed, in words, for the audit log. The
    caller rolls back on ``StoreBookError``."""
    made: list[str] = []
    ready: list[dict[str, Any]] = []
    deleted = deleted_lines(db, store_id)
    for change in changes:
        side = change.get("line")
        if side in SIDES:
            dept = db.get(Department, int(change["department_id"]))
            if dept is None or int(dept.store_id) != store_id:
                raise AccountDepartmentNotFound("Department not found.")
            line, done = _side_line(
                db, store_id, dept, str(side), user_id=user_id,
            )
            if done:
                made.append(done)
            change = {
                **change, "line": line_key(int(line.id)),
                "effect": SUBTRACT if side == "out" else ADD,
            }
        _fit(db, store_id, change)
        ready.append(change)
    changed = save_changes(db, store_id, ready, user_id=user_id)
    return made + _back_in_use(db, store_id, ready, deleted) + changed


def _back_in_use(
    db: Session, store_id: int, changes: list[dict[str, Any]],
    deleted: set[str],
) -> list[str]:
    """A deleted line that a department, its discounts or its refunds are
    on now (In or Out said again, a page open since before it was deleted,
    or the department follows its type again) is in use again. Not one of
    those ``deleted`` until now whose name a built-in line shows since: on
    the days that have its money it is that line (``stand_ins``), and back
    beside it the register would put the same money there once more."""
    moved = db.query(Department).filter(
        Department.store_id == store_id,
        Department.id.in_({int(change["department_id"]) for change in changes}),
    ).all()
    named = {
        line_id_of(key or "") for at in targets_for(db, store_id, moved).values()
        for key in (at.line, at.discount_line, at.refund_line)
    } - {None}
    back = db.query(StoreBookLine).filter(
        StoreBookLine.store_id == store_id, StoreBookLine.id.in_(named),
        StoreBookLine.builtin_key.is_(None), StoreBookLine.hidden.is_(True),
    ).all() if named else []
    for line in back:
        if line_key(int(line.id)) in deleted and (
            str(line.name or "").lower()
            in shown_built_in(db, store_id, str(line.column))
        ):
            raise LineNotFound("That field was not found. Refresh the page.")
        line.hidden = False
    return [f"daily book line {line.name!r}: brought back" for line in back]


def leave_deleted_lines(db: Session, dept: Department) -> None:
    """Before a deleted department comes back. One switched off before
    2026-12-10 kept its place, also on a field that was deleted since: it
    does not bring that field back with it, and waits like a new one."""
    store_id = int(dept.store_id)
    row = db.query(StoreBookAccount).filter_by(
        store_id=store_id, department_id=int(dept.id),
    ).first()
    if row is None:
        return
    deleted = deleted_lines(db, store_id)
    if not deleted & {row.line, row.discount_line, row.refund_line}:
        return
    remember_line(db, dept, targets_for(db, store_id, [dept])[int(dept.id)])
    if row.line in deleted:
        row.line = WAITING
    if row.discount_line in deleted:
        row.discount_line = None
    if row.refund_line in deleted:
        row.refund_line = None
    db.flush()


def _fit(db: Session, store_id: int, change: dict[str, Any]) -> None:
    """A line of the store's own takes what its department earns."""
    line_id = line_id_of(str(change.get("line") or ""))
    dept = db.get(Department, int(change["department_id"]))
    if line_id is None or dept is None or int(dept.store_id) != store_id:
        return
    line = db.query(StoreBookLine).filter_by(
        id=line_id, store_id=store_id,
    ).first()
    dtype = _type_of(db, dept)
    if line is not None and dtype is not None:
        fit_category(db, line, dtype)


def leave_type_line(
    db: Session, store_id: int, dept_type: str, negative: bool,
) -> str | None:
    """After a department left a type (deleted, or changed): the type's
    line goes with it when the app made that line itself and nothing
    uses it (``delete_unused_made_line``). Its name, else None."""
    dtype = db.query(DepartmentType).filter_by(key=dept_type).first()
    if dtype is None or dtype.book_line:
        return None
    side = "out" if dtype.book_side == "out" else "in"
    line = type_lines(db, store_id).get(
        line_type_key(dept_type, negative=negative, side=side),
    )
    return None if line is None else delete_unused_made_line(db, store_id, line)


__all__ = [
    "SIDES", "follow_name", "kind_changed", "leave_deleted_lines", "leave_type_line", "place_departments",
]
