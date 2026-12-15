"""StoreBook — the chart of accounts: which daily book line each
register department's sales land on, and whether they are added to it
or subtracted from it.

One rule, the page's promise to the person reading it::

    a line = the sum of everything put on it,
             each with its own plus or minus

Two departments on Taxable with a plus, one selling 500.00 and the
other 300.00, put 800.00 on Taxable.

**The default is the department's type.** A store that never opens
the page gets exactly what the type says: merchandise stays in the tax
report split, fuel goes on the fuel line, and every other type on the
store's own line for it (``type_lines``: made with the type's first
department). The table (``StoreBookAccount``) holds only what a store
changed.

A department goes to one of:

* a daily book line (``TARGET_LINES``), added or subtracted. A
  paid-out department (lottery cashed) arrives from the register as a
  minus amount; subtracting it leaves the positive figure its line
  holds.
* ``merchandise``: its sales stay in the register's tax report split
  (Taxable / Non tax). This is what a merchandise department does by
  default, because one department (Drinks, Grocery) sells taxed and
  untaxed items: on a real store's day no set of whole departments
  adds up to the tax report's non-taxable figure.
* ``none``: on no line. The day page lists it.

How the figures are worked out from these is in ``register_day``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import (
    DEFAULT_BOOK_LINES, TAX_SPLIT_LINE, Department, DepartmentType,
)
from api.Modules.DayClose.Services import pos_codes_by_department
from api.Modules.PosImport.Models import PosMerchandiseCodeMovement
from api.Modules.PosImport.Services.movement_ingest import day_report_rows
from api.Modules.StoreBook.Models import (
    ALWAYS_ON_FIELDS, FIELD_COLUMN, MONEY_FIELDS, NOT_IN_TOTAL_FIELDS,
    StoreBookAccount, StoreBookLine, line_key,
)
from api.Modules.StoreBook.Services import StoreBookError
from api.Modules.StoreBook.Services.type_lines import (
    payout_key, type_line_targets,
)

MERCHANDISE = "merchandise"
NONE = "none"
ADD = 1
SUBTRACT = -1

TAXABLE_LINE = "taxable_sales"
NON_TAXABLE_LINE = "non_taxable_sales"
FUEL_LINE = "fuel_amount"

MERCHANDISE_TYPE = "merchandise"

# Department type → built-in line, for the types that have one. Every
# other type goes on the store's own line for it (``type_lines``).
# Where each type's sales go on the sheet is the type's ``book_line``
# (superadmin, Department types; owner 2026-12-15). This is the
# starting list, used when no list from the database is passed.
TYPE_LINES: dict[str, str] = dict(DEFAULT_BOOK_LINES)


def type_places(db: Session) -> dict[str, str]:
    """``{type key: book_line}`` for every type with a place of its own
    on the sheet (the tax report's split, or a built-in line)."""
    return {
        str(key): str(line)
        for key, line in db.query(DepartmentType.key, DepartmentType.book_line)
        if line
    }

# A department may be put on any money line of the Sales and Tenders
# columns except these: the opening balance is carried over, closing
# cash is what a person counted, and the lines kept out of the total
# (refunds, discounts, coupons) only show what the register reported.
_NEVER_A_TARGET = ALWAYS_ON_FIELDS | NOT_IN_TOTAL_FIELDS
TARGET_LINES: tuple[str, ...] = tuple(
    key for key in MONEY_FIELDS
    if FIELD_COLUMN[key] in ("sales", "tenders") and key not in _NEVER_A_TARGET
)
_TARGET_COLUMNS = ("sales", "tenders")


def store_targets(db: Session, store_id: int) -> list[str]:
    """Every line a department may be put on at this store: the
    built-in ones (``TARGET_LINES``) and the Sales and Tenders lines it
    added itself (``line:<id>``)."""
    own = [
        line_key(int(i)) for (i,) in db.query(StoreBookLine.id).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
            StoreBookLine.column.in_(_TARGET_COLUMNS),
            # A worked-out line (formula, carried figure) takes nothing.
            StoreBookLine.source == "entry",
        ).order_by(StoreBookLine.sort_order, StoreBookLine.id)
    ]
    return [*TARGET_LINES, *own]


class AccountDepartmentNotFound(StoreBookError):
    """A change names a department that is not this store's."""


@dataclass(frozen=True)
class Target:
    """Where a department's sales go."""
    line: str
    effect: int = ADD

    @property
    def is_line(self) -> bool:
        return self.line not in (MERCHANDISE, NONE)


def default_target(
    department_type: str | None,
    by_type: dict[str, tuple[str, int]] | None = None,
    *, negative: bool = False, places: dict[str, str] | None = None,
) -> Target:
    """Where a department goes when the store has not said: the tax
    report split, a built-in line, or the store's line for its type
    (``by_type``, from ``type_line_targets``). A negative department
    (``is_negative_sales``) pays money out: it goes on its type's
    payout line in Tenders when the type's own line is in Sales.
    ``none`` when there is no line yet. ``places`` is each type's
    ``book_line`` (``type_places``); the starting list when left out."""
    kind = str(department_type or MERCHANDISE_TYPE)
    lines = by_type or {}
    place = (TYPE_LINES if places is None else places).get(kind)
    if negative and not place and payout_key(kind) in lines:
        line, effect = lines[payout_key(kind)]
        return Target(line, effect)
    if place == TAX_SPLIT_LINE:
        return Target(MERCHANDISE)
    if place:
        return Target(place, ADD)
    found = lines.get(kind)
    if found is not None:
        line, effect = found
        return Target(line, effect)
    return Target(NONE)


def _stored_target(
    row: StoreBookAccount, targets: frozenset[str],
) -> Target | None:
    """The store's own choice, or None when the row names a line the
    sheet no longer has (the department then follows its type)."""
    line = str(row.line or "")
    if line in (MERCHANDISE, NONE):
        return Target(line)
    if line not in targets:
        return None
    return Target(line, SUBTRACT if int(row.effect or ADD) < 0 else ADD)


def targets_for(
    db: Session, store_id: int, departments: Iterable[Department],
) -> dict[int, Target]:
    """``{department id: where it goes}`` for these departments: the
    store's own choice, else what the department's type says."""
    chosen: dict[int, Target] = {}
    targets = frozenset(store_targets(db, store_id))
    by_type = type_line_targets(db, store_id)
    places = type_places(db)
    for row in db.query(StoreBookAccount).filter_by(store_id=store_id).all():
        target = _stored_target(row, targets)
        if target is not None:
            chosen[int(row.department_id)] = target
    return {
        int(d.id): (
            chosen.get(int(d.id)) or default_target(
                d.department_type, by_type, negative=bool(d.is_negative_sales),
                places=places,
            )
        )
        for d in departments
    }


def splits_by_tax_report(targets: Iterable[Target]) -> bool:
    """True when Taxable and Non tax take the register's tax report,
    which is the normal case: some department is ``merchandise``, or
    none was put on either line by hand. False only for a store that
    put every department on a line itself, at least one of them on
    Taxable or Non tax: the two lines are then plain sums of their
    departments and the tax report's split is not used."""
    seen = list(targets)
    if any(t.line == MERCHANDISE for t in seen):
        return True
    return not any(t.line in (TAXABLE_LINE, NON_TAXABLE_LINE) for t in seen)


def department_net_cents(row: Any) -> int:
    """What a department sold on the day report, after refunds and
    promotions. The register's ``SalesAmount`` leaves both in (they
    arrive as their own minus amounts), while its tax report has them
    taken off, so this is the figure the two reports agree on."""
    return (
        int(row.sales_amount_cents or 0)
        + int(row.refund_amount_cents or 0)
        + int(row.promotion_amount_cents or 0)
    )


# ── The page ───────────────────────────────────────────────────


def _last_close_day(db: Session, store_id: int) -> date | None:
    day: date | None = (
        db.query(func.max(PosMerchandiseCodeMovement.book_date))
        .filter(PosMerchandiseCodeMovement.store_id == store_id)
        .scalar()
    )
    return day


def _last_amounts(
    db: Session, store_id: int, day: date | None,
) -> dict[str, int]:
    """``{department number: net cents}`` on the latest day report."""
    if day is None:
        return {}
    out: dict[str, int] = {}
    for row in day_report_rows(db, PosMerchandiseCodeMovement, store_id, day):
        code = str(row.merchandise_code)
        out[code] = out.get(code, 0) + department_net_cents(row)
    return out


def overview(db: Session, store_id: int) -> dict[str, Any]:
    """Everything the Chart of accounts page shows: each department
    the register can report (one that has a register number), where
    it goes now and by default, what it sold on the latest day close,
    and what that close puts on the sheet with the saved choices."""
    # Imported here: ``register_day`` reads this module's targets.
    from api.Modules.StoreBook.Services.lines import off_lines
    from api.Modules.StoreBook.Services.payment_types import (
        card_numbers, payment_type_rows,
    )
    from api.Modules.StoreBook.Services.register_day import (
        REGISTER_EXTRAS, register_day,
    )

    codes = pos_codes_by_department(db, store_id)
    departments = [
        d for d in db.query(Department)
        .filter(Department.store_id == store_id)
        .order_by(Department.sort_order, Department.name)
        .all()
        if codes.get(int(d.id))
    ]
    targets = targets_for(db, store_id, departments)
    by_type = type_line_targets(db, store_id)
    places = type_places(db)
    day = _last_close_day(db, store_id)
    amounts = _last_amounts(db, store_id, day)

    rows: list[dict[str, Any]] = []
    for d in departments:
        dept_codes = codes.get(int(d.id), [])
        target = targets[int(d.id)]
        default = default_target(
            d.department_type, by_type, negative=bool(d.is_negative_sales),
            places=places,
        )
        sold = [amounts[c] for c in dept_codes if c in amounts]
        rows.append({
            "department_id": int(d.id),
            "name": d.name or "",
            "pos_codes": dept_codes,
            "department_type": d.department_type or MERCHANDISE_TYPE,
            "is_active": bool(d.is_active),
            "line": target.line,
            "effect": target.effect,
            "default_line": default.line,
            "default_effect": default.effect,
            "is_default": target == default,
            "last_amount_cents": sum(sold) if sold else None,
        })

    last_close: dict[str, Any] | None = None
    if day is not None:
        figures = register_day(db, store_id, day)
        last_close = {
            "date": day.isoformat(),
            "ready": figures.ready,
            "problem": figures.problem,
            "values": figures.values,
            "counts": figures.counts,
        }

    card_types = ", ".join(card_numbers(db, store_id))
    # What the register's own totals fill, whatever the departments
    # are put on. Read-only on the page.
    fixed: list[dict[str, str]] = []
    if splits_by_tax_report(targets.values()):
        fixed += [
            {"line": TAXABLE_LINE, "source": "tax_report_taxed", "detail": ""},
            {"line": NON_TAXABLE_LINE, "source": "tax_report_untaxed", "detail": ""},
        ]
    fixed += [
        {"line": "sales_tax", "source": "tax_collected", "detail": ""},
        {"line": "cards", "source": "payment_types", "detail": card_types},
        {"line": "gas_pos_cards", "source": "pay_at_pump", "detail": ""},
        {"line": "paid_out_purchases", "source": "payouts", "detail": ""},
    ]
    # The register's other day close figures, on the lines switched on.
    off = off_lines(db, store_id)
    fixed = [f for f in fixed if f["line"] not in off]
    fixed += [
        {"line": line, "source": "day_close", "detail": f"{code[0]} / {code[1]}"}
        for line, code in REGISTER_EXTRAS.items() if line not in off
    ]
    return {
        "targets": store_targets(db, store_id),
        "departments": rows,
        "fixed": fixed,
        "last_close": last_close,
        "payment_types": payment_type_rows(db, store_id),
    }


def save_changes(
    db: Session, store_id: int, changes: list[dict[str, Any]], *,
    user_id: int | None,
) -> list[str]:
    """Apply the page's changes. Each is ``{department_id, line,
    effect}``; a ``line`` of None puts the department back on what its
    type says. A choice that equals the default is stored as no row,
    so the department keeps following its type afterwards.

    Returns one short line per department that actually changed, for
    the audit log. Raises ``AccountDepartmentNotFound`` for a
    department that is not this store's and ``StoreBookError`` for a
    line the sheet does not offer; the caller rolls back, so a save
    lands whole or not at all."""
    departments = {
        int(d.id): d
        for d in db.query(Department).filter(Department.store_id == store_id)
    }
    stored = {
        int(r.department_id): r
        for r in db.query(StoreBookAccount).filter_by(store_id=store_id)
    }
    targets = frozenset(store_targets(db, store_id))
    by_type = type_line_targets(db, store_id)
    places = type_places(db)
    seen: set[int] = set()
    changed: list[str] = []
    for change in changes:
        dept_id = int(change["department_id"])
        dept = departments.get(dept_id)
        if dept is None:
            raise AccountDepartmentNotFound("Department not found.")
        if dept_id in seen:
            raise StoreBookError(
                f"{dept.name!r} is in the change list twice.",
            )
        seen.add(dept_id)

        default = default_target(
            dept.department_type, by_type,
            negative=bool(dept.is_negative_sales), places=places,
        )
        line = change.get("line")
        if line is None:
            wanted = default
        elif line in (MERCHANDISE, NONE):
            wanted = Target(str(line))
        elif line in targets:
            wanted = Target(
                str(line),
                SUBTRACT if int(change.get("effect") or ADD) < 0 else ADD,
            )
        else:
            raise StoreBookError(f"Unknown daily book line {line!r}.")

        row = stored.get(dept_id)
        before = (
            _stored_target(row, targets) if row is not None else None
        ) or default
        if wanted == default:
            if row is not None:
                db.delete(row)
                stored.pop(dept_id, None)
        elif row is None:
            row = StoreBookAccount(
                store_id=store_id, department_id=dept_id,
                line=wanted.line, effect=wanted.effect, updated_by=user_id,
            )
            db.add(row)
            stored[dept_id] = row
        else:
            row.line = wanted.line
            row.effect = wanted.effect
            row.updated_by = user_id
        if wanted != before:
            sign = "-" if wanted.effect == SUBTRACT and wanted.is_line else "+"
            changed.append(
                f"{dept.name}: {wanted.line}"
                + (f" ({sign})" if wanted.is_line else ""),
            )
    db.flush()
    return changed


__all__ = [
    "ADD", "AccountDepartmentNotFound", "FUEL_LINE",
    "MERCHANDISE", "MERCHANDISE_TYPE", "NONE", "NON_TAXABLE_LINE",
    "SUBTRACT", "TARGET_LINES", "TAXABLE_LINE", "TYPE_LINES", "Target",
    "type_places",
    "store_targets",
    "default_target", "department_net_cents", "overview", "save_changes",
    "splits_by_tax_report", "targets_for",
]
