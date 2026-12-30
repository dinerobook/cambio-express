"""StoreBook — a store's own daily book lines, "custom fields" on
screen (Chart of accounts, Custom fields; owner, 2026-12-29).

The owner (2026-11-28): each store has its own daily book fields, the
way their current back office lets a store add fields (two of their
stores show different sets). So, per store:

* **Add a line**: a name and a column (Sales, Tenders, Deposit &
  balance). Its key is ``line:<id>``; it is a box on the day like any
  other, counts in its column, and a department can be put on it on
  the Chart of accounts page (Sales and Tenders lines only, like the
  built-in ones).
* **Switch a line off** it does not use, built-in or its own. A day
  that holds money or a register figure on it still shows it: hiding
  clears an empty box off the page, it never hides money. A
  worked-out line that is off stops counting on every open day; a day
  that was locked keeps it (``formulas._kept``). The
  register never fills a built-in line that is off (the store's
  choice, like a report unticked on the register); a line of the
  store's own still takes the departments put on it.
* Built-in lines (``FIELD_GROUPS``): Opening balance and Closing cash
  are always on, the register's extra day close lines start off
  (``DEFAULT_OFF_FIELDS``), every other line starts on. EBT, House
  account and Loyalty rewards are on while a payment type number is on
  them (``_starts_off``).
* **Rename** its own line, and **delete** one that nothing uses yet
  (no money on any day, no register figure, no department on it).
  Anything else is hidden instead, so no figure loses its line.

No row = a built-in line's default. Rows live in ``StoreBookLine``
(``Models``); a line made for a department type is ``type_lines``.

**Every line is an account** (phase 3, owner 2026-12-10): a code a
formula names it by, a category, whether it counts in its column's
total, and where its figure comes from (typed / departments, a formula,
or another line carried from the day before; ``Services.formulas``).
A store's own line may sit in a fourth column, ``hidden``: on no column
of the cash count, for the P&L. A built-in line keeps its code and
category. A line another line's formula names cannot be deleted or
have its code changed.
"""
from __future__ import annotations

import copy
from typing import Any

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import Department
from api.Modules.StoreBook.Models import (
    ACCOUNT_CATEGORIES, ALWAYS_ON_FIELDS, BUILTIN_CATEGORY, BUILTIN_CODES,
    COLUMN_CATEGORY, DEFAULT_OFF_FIELDS, FIELD_COLUMN, FIELD_GROUPS,
    LINE_LABELS, LINE_SOURCES, NOT_IN_TOTAL_FIELDS, WORKED_SOURCES,
    StoreBookLine, StoreDailyEntry, StoreDailyEntryOriginal,
    StoreDailyLineValue, StorePaymentType, line_id_of, line_key,
)
from api.Modules.StoreBook.Services import (
    StoreBookError, cash_purchases, get_cents,
)
from api.Modules.StoreBook.Services.formulas import (
    Account, FormulaError, account_of, check_chart, clean_code, free_code,
    mentions, store_accounts,
)
from api.Modules.StoreBook.Services.type_lines import (
    line_category, split_type_key, store_codes, type_categories,
)

COLUMNS: tuple[str, ...] = ("sales", "tenders", "deposit", "hidden")
# The fourth column: on no column of the cash count (the P&L reads it).
HIDDEN_COLUMN = "hidden"
HIDDEN_COLUMN_LABEL = "Hidden (P&L only)"
NAME_MAX = 40
# The section a store's own lines sit in, at the end of their column.
OWN_SECTION_KEY = "store_lines"
OWN_SECTION_LABEL = "Your lines"


class LineNotFound(StoreBookError):
    """The key names no line of this store."""


def own_lines(db: Session, store_id: int) -> list[StoreBookLine]:
    """The lines this store added, in the order it added them."""
    return (
        db.query(StoreBookLine)
        .filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
        )
        .order_by(StoreBookLine.sort_order, StoreBookLine.id)
        .all()
    )


def own_names(db: Session, store_id: int, column: str) -> set[str]:
    """What the store's own lines on at one side are called, in small
    letters."""
    return {
        str(line.name or "").lower() for line in own_lines(db, store_id)
        if line.column == column and not line.hidden
    }


def _starts_off(db: Session, store_id: int) -> set[str]:
    """The built-in lines that are off in this store until it says
    otherwise: ``DEFAULT_OFF_FIELDS``, but a payment line (EBT, House
    account, Loyalty rewards) is on while a payment type number is on
    it. Never by what the register sent: a line that comes and goes with
    the money leaves its money behind on a day sent again.

    One the store already has a line of its own for ("EBT", typed by
    hand before the register filled the book) stays off until that one
    is off or has another name, or the same money would be typed there and
    filled here; until then the day names it."""
    from api.Modules.StoreBook.Services.payment_types import (
        payment_places, placed_lines,
    )
    named = own_names(db, store_id, "tenders")
    return set(DEFAULT_OFF_FIELDS) - {
        key for key in placed_lines(payment_places(db, store_id))
        if LINE_LABELS.get(key, "").lower() not in named
    }


def off_lines(db: Session, store_id: int) -> set[str]:
    """The built-in lines this store has off: its own choice, else
    the line's default (``_starts_off``)."""
    chosen = {
        str(k): bool(h) for k, h in db.query(
            StoreBookLine.builtin_key, StoreBookLine.hidden,
        ).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.isnot(None),
        )
        if str(k) in FIELD_COLUMN
    }
    starts_off = _starts_off(db, store_id)
    return {
        key for key in FIELD_COLUMN
        if key not in ALWAYS_ON_FIELDS and chosen.get(key, key in starts_off)
    }


def _holds_something(entry: StoreDailyEntry | None, key: str) -> bool:
    """True when this day has money on ``key``, its own or a register
    figure; 0.00 is an empty box."""
    if entry is None:
        return False
    if get_cents(entry, key):
        return True
    return any(o.field_key == key and o.amount_cents for o in entry.originals)


def layout_for(
    db: Session, store_id: int, entry: StoreDailyEntry | None = None, *,
    include_hidden: bool = False,
) -> list[dict[str, Any]]:
    """The sheet's layout for this store: the built-in lines it has
    not hidden, then its own lines at the end of their column. A
    hidden line is kept for a day that holds something on it, and
    always with ``include_hidden`` (the setup page names every line).
    """
    hidden = off_lines(db, store_id)
    own = own_lines(db, store_id)
    layout: list[dict[str, Any]] = []
    for column in FIELD_GROUPS:
        sections: list[dict[str, Any]] = []
        for section in column["sections"]:
            fields = [
                copy.deepcopy(f) for f in section["fields"]
                if include_hidden or f["key"] not in hidden
                or _holds_something(entry, f["key"])
            ]
            if fields:
                sections.append({**section, "fields": fields})
        mine = _own_fields(own, column["column"], entry, include_hidden)
        if mine:
            sections.append({
                "key": OWN_SECTION_KEY, "label": OWN_SECTION_LABEL,
                "fields": mine,
            })
        # Deposit & balance has no built-in line: it shows only with a
        # line of the store's own in it.
        if sections or column["column"] != "deposit":
            layout.append({**column, "sections": sections})
    hidden_lines = _own_fields(own, HIDDEN_COLUMN, entry, include_hidden)
    if hidden_lines:
        layout.append({
            "column": HIDDEN_COLUMN, "label": HIDDEN_COLUMN_LABEL,
            "sections": [{
                "key": OWN_SECTION_KEY, "label": OWN_SECTION_LABEL,
                "fields": hidden_lines,
            }],
        })
    return layout


def _own_fields(
    own: list[StoreBookLine], column: str, entry: StoreDailyEntry | None,
    include_hidden: bool,
) -> list[dict[str, Any]]:
    return [
        {
            "key": line_key(int(line.id)), "label": str(line.name or ""),
            "in_total": line.in_total is not False,
            "worked": str(line.source or "entry") in WORKED_SOURCES,
        }
        for line in own
        if line.column == column
        and (include_hidden or not line.hidden
             or _holds_something(entry, line_key(int(line.id))))
    ]


def own_values(
    db: Session, store_id: int, entry: StoreDailyEntry,
) -> dict[str, int]:
    """``{line:<id>: cents}`` for every line this store added."""
    return {
        line_key(int(line.id)): get_cents(entry, line_key(int(line.id)))
        for line in own_lines(db, store_id)
    }


def only_on_it(
    db: Session, store_id: int, line: StoreBookLine, dept: Department,
) -> bool:
    """Whether an own line holds nothing yet but the place of ``dept``:
    no figure, no other department, no formula that names it."""
    return not _in_use(db, store_id, line, but=dept) and (
        str(line.code or "") not in _users_of_codes(db, store_id)
    )


def others_on(
    db: Session, store_id: int, line: StoreBookLine, dept: Department,
) -> bool:
    """Whether another department (or its discounts, refunds) is on an
    own line beside ``dept``."""
    return _placed(db, store_id, line_key(int(line.id)), but=dept)


def departments_on(db: Session, store_id: int, line: StoreBookLine) -> bool:
    """Whether any department (or its discounts, refunds) is on it."""
    return _placed(db, store_id, line_key(int(line.id)), but=None)


def _placed(
    db: Session, store_id: int, key: str, *, but: Department | None,
) -> bool:
    """A department on the line (by choice or by its type), or its
    discounts or refunds."""
    from api.Modules.StoreBook.Services.accounts import targets_for
    departments = db.query(Department).filter(
        Department.store_id == store_id, Department.is_active.is_(True),
        *([Department.id != but.id] if but is not None else []),
    ).all()
    return any(
        key in (t.line, t.discount_line, t.refund_line)
        for t in targets_for(db, store_id, departments).values()
    )


def _in_use(
    db: Session, store_id: int, line: StoreBookLine, *,
    but: Department | None = None,
) -> bool:
    key = line_key(int(line.id))
    money = (
        db.query(func.count(StoreDailyLineValue.id))
        .filter(
            StoreDailyLineValue.line_id == line.id,
            StoreDailyLineValue.amount_cents != 0,
        ).scalar()
    )
    figures = (
        db.query(func.count(StoreDailyEntryOriginal.id))
        .filter(
            StoreDailyEntryOriginal.store_id == store_id,
            StoreDailyEntryOriginal.field_key == key,
            # 0.00 is what the register sent for a line it had nothing for.
            StoreDailyEntryOriginal.amount_cents != 0,
        ).scalar()
    )
    return bool(
        money or figures or payments_on(db, store_id, line)
        or _placed(db, store_id, key, but=but)
    )


def payments_on(db: Session, store_id: int, line: StoreBookLine) -> bool:
    """Whether one of the register's payment types is on it."""
    return db.query(StorePaymentType.id).filter(
        StorePaymentType.store_id == store_id,
        StorePaymentType.line == line_key(int(line.id)),
    ).first() is not None


def lines_overview(db: Session, store_id: int) -> list[dict[str, Any]]:
    """Every line of the sheet for the setup page, in sheet order:
    built-in ones, then the store's own at the end of each column."""
    hidden = off_lines(db, store_id)
    own = own_lines(db, store_id)
    used = _users_of_codes(db, store_id)
    by_type = type_categories(db)
    out: list[dict[str, Any]] = []
    for column in FIELD_GROUPS:
        for section in column["sections"]:
            for field in section["fields"]:
                out.append({
                    "key": field["key"], "name": field["label"],
                    "section": section["key"], "column": column["column"],
                    "custom": False, "hidden": field["key"] in hidden,
                    "in_use": True,
                    "always_on": field["key"] in ALWAYS_ON_FIELDS,
                    "in_total": field["key"] not in NOT_IN_TOTAL_FIELDS,
                    "type_key": None, "type_payout": False,
                    "code": BUILTIN_CODES[field["key"]],
                    "category": BUILTIN_CATEGORY.get(field["key"], "revenue"),
                    "source": "entry", "formula": None, "carry_from": None,
                    "used_by": used.get(BUILTIN_CODES[field["key"]]),
                })
        for line in own:
            if line.column == column["column"]:
                out.append(_own_row(db, store_id, line, used, by_type))
    for line in own:
        if line.column == HIDDEN_COLUMN:
            out.append(_own_row(db, store_id, line, used, by_type))
    return out


def _own_row(
    db: Session, store_id: int, line: StoreBookLine, used: dict[str, str],
    by_type: dict[str, str],
) -> dict[str, Any]:
    code = str(line.code or "")
    return {
        "key": line_key(int(line.id)),
        "name": str(line.name or ""), "section": OWN_SECTION_KEY,
        "column": str(line.column or "sales"), "custom": True,
        "hidden": bool(line.hidden),
        "in_use": _in_use(db, store_id, line),
        "always_on": False, "in_total": line.in_total is not False,
        "type_key": (
            split_type_key(str(line.type_key))[0] if line.type_key else None
        ),
        "type_payout": bool(
            line.type_key and split_type_key(str(line.type_key))[1]
        ),
        "code": code,
        "category": line_category(line, by_type),
        "source": str(line.source or "entry"),
        "formula": line.formula if line.source == "formula" else None,
        "carry_from": line.carry_from if line.source == "carry" else None,
        "used_by": used.get(code),
    }


def _users_of_codes(db: Session, store_id: int) -> dict[str, str]:
    """Code -> the name of a line whose formula (or carried figure)
    names it: such a line cannot be deleted or lose its code."""
    used: dict[str, str] = {}
    for line in own_lines(db, store_id):
        if line.source == "formula":
            names = mentions(line.formula)
        elif line.source == "carry" and line.carry_from:
            names = {str(line.carry_from)}
        else:
            continue
        for code in names:
            used.setdefault(code, str(line.name or ""))
    return used


def clean_name(name: str) -> str:
    cleaned = " ".join(str(name or "").split())
    if not cleaned:
        raise StoreBookError("Type a name.")
    if len(cleaned) > NAME_MAX:
        raise StoreBookError(f"A name is at most {NAME_MAX} characters.")
    return cleaned


def _assert_name_free(
    db: Session, store_id: int, name: str, *, except_id: int | None = None,
) -> None:
    for line in own_lines(db, store_id):
        if except_id is not None and int(line.id) == except_id:
            continue
        if str(line.name or "").lower() == name.lower():
            raise StoreBookError(f"There is already a field named {line.name!r}.")


def _own_line(db: Session, store_id: int, key: str) -> StoreBookLine:
    line_id = line_id_of(key)
    line = None if line_id is None else db.get(StoreBookLine, line_id)
    if (
        line is None or int(line.store_id) != store_id
        or line.builtin_key is not None
    ):
        raise LineNotFound("Line not found.")
    return line


def _account_fields(
    *, category: str | None, source: str, formula: str | None,
    carry_from: str | None,
) -> tuple[str | None, str, str | None, str | None]:
    if category is not None and category not in ACCOUNT_CATEGORIES:
        raise StoreBookError(f"Unknown category {category!r}.")
    if source not in LINE_SOURCES:
        raise StoreBookError(f"Unknown source {source!r}.")
    formula = " ".join(str(formula or "").split()) or None
    carry = str(carry_from or "").strip().upper() or None
    return (
        category, source,
        formula if source == "formula" else None,
        carry if source == "carry" else None,
    )


def _check(
    db: Session, store_id: int, account: Account, *,
    replacing: str | None = None,
) -> None:
    """The store's chart with ``account`` added (or put in place of
    ``replacing``) must work out: raises ``FormulaError`` (422)."""
    accounts = [
        a for a in store_accounts(db, store_id) if a.key != replacing
    ]
    check_chart(db, store_id, [*accounts, account], only=account.key)


def add_line(
    db: Session, store_id: int, *, name: str, column: str,
    user_id: int | None, code: str | None = None,
    category: str | None = None, in_total: bool = True,
    source: str = "entry", formula: str | None = None,
    carry_from: str | None = None,
) -> StoreBookLine:
    cleaned = clean_name(name)
    if column not in COLUMNS:
        raise StoreBookError(f"Unknown column {column!r}.")
    _assert_name_free(db, store_id, cleaned)
    taken = store_codes(db, store_id)
    code = clean_code(code) if code else free_code(taken, cleaned)
    if code in taken:
        raise FormulaError(f"There is already a line with the code {code}.")
    category, source, formula, carry_from = _account_fields(
        category=category, source=source, formula=formula,
        carry_from=carry_from,
    )
    _check(db, store_id, Account(
        key="line:new", code=code, name=cleaned, column=column,
        in_total=bool(in_total), source=source, formula=formula,
        carry_from=carry_from,
    ))
    last = (
        db.query(func.max(StoreBookLine.sort_order))
        .filter(StoreBookLine.store_id == store_id).scalar()
    )
    line = StoreBookLine(
        store_id=store_id, name=cleaned, column=column,
        sort_order=int(last or 0) + 1, updated_by=user_id,
        code=code, category=category or COLUMN_CATEGORY[column],
        in_total=bool(in_total), source=source, formula=formula,
        carry_from=carry_from,
    )
    db.add(line)
    db.flush()
    return line


def update_line(
    db: Session, store_id: int, key: str, *, name: str | None = None,
    hidden: bool | None = None, user_id: int | None,
    code: str | None = None, category: str | None = None,
    in_total: bool | None = None, column: str | None = None,
    source: str | None = None, formula: str | None = None,
    carry_from: str | None = None,
) -> str:
    """Change the store's own line (name, account fields) and / or hide
    or show any line. Returns a short summary of what changed, for the
    audit log ("" when nothing did)."""
    account_change = any(v is not None for v in (
        code, category, in_total, column, source, formula, carry_from,
    ))
    if key in FIELD_COLUMN:
        if name is not None:
            raise StoreBookError("A built-in field keeps its name.")
        if account_change:
            raise StoreBookError(
                "A built-in line keeps its code, column and category.",
            )
        if hidden is None:
            return ""
        if hidden and key in ALWAYS_ON_FIELDS:
            raise StoreBookError("This field is always on.")
        row = (
            db.query(StoreBookLine)
            .filter_by(store_id=store_id, builtin_key=key).first()
        )
        default = key in _starts_off(db, store_id)
        before = bool(row.hidden) if row is not None else default
        if hidden == before:
            return ""
        if hidden == default:
            # The default is no row.
            if row is not None:
                db.delete(row)
        elif row is None:
            db.add(StoreBookLine(
                store_id=store_id, builtin_key=key, hidden=hidden,
                updated_by=user_id,
            ))
        else:
            row.hidden = hidden
            row.updated_by = user_id
        db.flush()
        said = f"{key}: {'off' if hidden else 'on'}"
        if key == cash_purchases.LINE and not hidden and (
            days := cash_purchases.line_is_back(db, store_id)
        ):
            said += f", {len(days)} day(s) took their cash invoices"
        return said

    line = _own_line(db, store_id, key)
    changes: list[str] = []
    if name is not None:
        cleaned = clean_name(name)
        if cleaned != line.name:
            _assert_name_free(db, store_id, cleaned, except_id=int(line.id))
            changes.append(f"renamed {line.name!r} to {cleaned!r}")
            line.name = cleaned
    if hidden is not None and bool(hidden) != bool(line.hidden):
        line.hidden = bool(hidden)
        changes.append("hidden" if hidden else "shown")
    if account_change:
        changes += _change_account(
            db, store_id, line, code=code, category=category,
            in_total=in_total, column=column, source=source,
            formula=formula, carry_from=carry_from,
        )
    if changes:
        line.updated_by = user_id
        db.flush()
    return f"{line.name}: " + ", ".join(changes) if changes else ""


def _change_account(
    db: Session, store_id: int, line: StoreBookLine, *,
    code: str | None, category: str | None, in_total: bool | None,
    column: str | None, source: str | None, formula: str | None,
    carry_from: str | None,
) -> list[str]:
    """Put new account fields on the store's own line, after checking
    the chart still works out with them. What changed, in words."""
    before = account_of(line)
    after = account_of(line)
    old_code = str(line.code or "")
    if code is not None:
        after.code = clean_code(code)
        if after.code != old_code:
            if after.code in store_codes(db, store_id):
                raise FormulaError(
                    f"There is already a line with the code {after.code}.",
                )
            user = _users_of_codes(db, store_id).get(old_code)
            if user:
                raise StoreBookError(
                    f"{user!r} uses the code {old_code}; change its formula "
                    "first.",
                )
    if column is not None and column != before.column:
        if column not in COLUMNS:
            raise StoreBookError(f"Unknown column {column!r}.")
        if _in_use(db, store_id, line):
            raise StoreBookError(
                f"{line.name!r} holds figures, departments or payments; it stays in "
                "its column.",
            )
        if line.type_key and column not in ("sales", "tenders"):
            raise StoreBookError(
                f"{line.name!r} takes a department type's sales; it stays in "
                "In or Out.",
            )
        after.column = column
    if in_total is not None and bool(in_total) != before.in_total:
        # Every day with money on it, locked ones too, would get
        # another total.
        if _in_use(db, store_id, line):
            raise StoreBookError(
                f"{line.name!r} holds figures, departments or payments; it stays as it "
                "is in the column total.",
            )
        after.in_total = bool(in_total)
    new_source = source if source is not None else before.source
    category, after.source, after.formula, after.carry_from = _account_fields(
        category=category, source=new_source,
        formula=formula if formula is not None else before.formula,
        carry_from=carry_from if carry_from is not None else before.carry_from,
    )
    if after.source != before.source and after.source in WORKED_SOURCES:
        if line.type_key or _in_use(db, store_id, line):
            raise StoreBookError(
                f"{line.name!r} takes figures (typed, the register or its "
                "departments); a worked-out line has to be a new one.",
            )
    _check(db, store_id, after, replacing=before.key)

    changes: list[str] = []
    if after.code != old_code:
        changes.append(f"code {old_code} to {after.code}")
        line.code = after.code
    if category is not None and category != line.category:
        changes.append(f"category {category}")
        line.category = category
    if after.column != before.column:
        changes.append(f"column {after.column}")
        line.column = after.column
    if after.in_total != before.in_total:
        changes.append("in the total" if after.in_total else "out of the total")
        line.in_total = after.in_total
    if (
        after.source != before.source or after.formula != before.formula
        or after.carry_from != before.carry_from
    ):
        what = {
            "entry": "typed / departments",
            "formula": f"formula {after.formula}",
            "carry": f"carried from {after.carry_from}",
        }[after.source]
        changes.append(what)
        line.source = after.source
        line.formula = after.formula
        line.carry_from = after.carry_from
    return changes


def delete_unused_made_line(
    db: Session, store_id: int, line: StoreBookLine,
) -> str | None:
    """Delete a department type's line the app once made by itself
    (until 2026-12-22 the first department of a type made one) when
    nothing uses it. A line a person made, renamed or switched
    (``updated_by`` set), one with money, a register figure or a
    department on it, or one a formula names stays: a person deletes
    that. Returns its name, None when it stays."""
    if not line.type_key or line.updated_by is not None:
        return None
    return delete_if_unused(db, store_id, line)


def delete_if_unused(
    db: Session, store_id: int, line: StoreBookLine,
) -> str | None:
    """Delete one of the store's own lines when nothing uses it. Its
    name, None when it stays."""
    if _users_of_codes(db, store_id).get(str(line.code or "")):
        return None
    if _in_use(db, store_id, line):
        return None
    try:
        return delete_line(db, store_id, line_key(int(line.id)))
    except StoreBookError:
        # Money typed on it this moment: it stays, and what the person
        # was saving is not refused for it.
        return None


def delete_line(db: Session, store_id: int, key: str) -> str:
    """Delete one of the store's own lines that nothing uses. Returns
    its name. A line with money, a register figure or a department on
    it is refused: hide it instead. So is a line another line's
    formula names."""
    line = _own_line(db, store_id, key)
    user = _users_of_codes(db, store_id).get(str(line.code or ""))
    if user:
        raise StoreBookError(
            f"{user!r} uses {line.name!r} in its formula; change that first.",
        )
    name = str(line.name or "")
    in_use = StoreBookError(
        f"{name!r} is in use (money on a day, a register figure, a "
        "department or a payment type). Switch it off instead.",
    )
    if _in_use(db, store_id, line):
        raise in_use
    try:
        with db.begin_nested():
            # Days that only ever held 0.00 on it. Never the money
            # somebody types there at this moment: that row stays, and
            # the database refuses the delete.
            db.query(StoreDailyLineValue).filter(
                StoreDailyLineValue.line_id == line.id,
                StoreDailyLineValue.amount_cents == 0,
            ).delete(synchronize_session=False)
            db.query(StoreDailyEntryOriginal).filter(
                StoreDailyEntryOriginal.store_id == store_id,
                StoreDailyEntryOriginal.field_key == key,
            ).delete(synchronize_session=False)
            db.delete(line)
    except IntegrityError:
        raise in_use from None
    return name


__all__ = [
    "COLUMNS", "HIDDEN_COLUMN", "only_on_it", "others_on", "LineNotFound", "OWN_SECTION_KEY", "add_line", "clean_name", "delete_line",
    "delete_if_unused", "delete_unused_made_line", "departments_on",
    "layout_for", "lines_overview", "off_lines", "own_lines",
    "own_values", "payments_on", "update_line",
]
