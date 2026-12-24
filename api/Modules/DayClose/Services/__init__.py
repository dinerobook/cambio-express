"""DayClose — Services.

Business rules for the generalized retail day-close. All money in
integer cents (P0-3); all writes leave commit to the Controller so
the audit row lands in the same transaction (CLAUDE.md invariant #7
pattern).

Write semantics mirror the lottery day-count: submitting a close
for a (store, date, register, shift) key that already exists
REPLACES it — Z-report re-keys are corrections, not history. The
audit trail records every submission.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Core.Clock import utc_now
from api.Modules.DayClose.Models import (
    DepartmentType,
    Department,
    DepartmentSale,
    RegisterClose,
)


class DayCloseError(Exception):
    """Base for day-close domain errors — Controllers map to 4xx."""


class DayCloseNotFoundError(DayCloseError):
    pass


class DayCloseStateError(DayCloseError):
    """Invalid write (message is user-safe)."""


# ── Departments ────────────────────────────────────────────


# A department is never switched off and on any more (owner,
# 2026-12-10: "yeh active aur inactive wala chakkar nahi chiya"): it
# is deleted. ``is_active`` False now means deleted: the row stays so
# the days it sold on keep their numbers and its name, but it is in
# no list, picker or new day. Rows that were Inactive before read as
# deleted too.


def list_departments(
    db: Session, store_id: int, include_inactive: bool = False,
) -> list[Department]:
    q = db.query(Department).filter_by(store_id=store_id)
    if not include_inactive:
        q = q.filter(Department.is_active == True)  # noqa: E712
    return q.order_by(Department.sort_order, Department.name).all()


def _department_named(
    db: Session, store_id: int, name: str, exclude_id: int | None = None,
) -> Department | None:
    # Case-insensitive EQUALITY. ``ilike`` treated ``_`` / ``%`` in
    # the name as wildcards, so "A_B" was refused when "AXB" existed.
    q = db.query(Department).filter(
        Department.store_id == store_id,
        func.lower(Department.name) == name.lower(),
    )
    if exclude_id is not None:
        q = q.filter(Department.id != exclude_id)
    return q.first()


def _claim_name(
    db: Session, store_id: int, name: str, dept: Department,
) -> None:
    """Make sure ``dept`` may be called ``name``. A department in use
    keeps its name (409); a deleted one gives it up and says it is
    deleted, so nobody is told about a name they cannot see."""
    held = _department_named(db, store_id, name, exclude_id=int(dept.id))
    if held is None:
        return
    if held.is_active:
        raise DayCloseStateError(f"A department named {name!r} already exists.")
    held.name = f"{str(held.name)[:55]} (deleted {held.id})"
    db.flush()


def _resolve_parent(
    db: Session, store_id: int, parent_id: int, *,
    child_id: int | None = None,
) -> int:
    """Validate a sub-department link (P2-4). One level deep only:
    the parent must be a top-level department in the same store,
    and a department that already has children can't itself be
    nested. Self-parenting is a cycle by definition."""
    if child_id is not None and parent_id == child_id:
        raise DayCloseStateError(
            "A department can't be its own parent.",
        )
    parent = db.get(Department, parent_id)
    if parent is None or parent.store_id != store_id:
        raise DayCloseNotFoundError("Parent department not found")
    if parent.parent_id is not None:
        raise DayCloseStateError(
            "Sub-departments go one level deep — pick a top-level "
            "department as the parent.",
        )
    if child_id is not None:
        has_children = (
            db.query(Department.id)
              .filter_by(store_id=store_id, parent_id=child_id)
              .first()
        ) is not None
        if has_children:
            raise DayCloseStateError(
                "This department has sub-departments of its own — "
                "move those first.",
            )
    return parent.id


def _check_department_type(db: Session, department_type: str) -> DepartmentType:
    """The type, from the superadmin's list (owner, 2026-12-10)."""
    from api.Modules.DayClose.Services.department_types import require_type
    return require_type(db, str(department_type or ""))


# A department's own settings (owner, 2026-12-10). None leaves one as
# it is; for the margin and the ring limits 0 clears it.
EXTRA_FIELDS: tuple[str, ...] = (
    "track_inventory", "is_negative_sales", "is_ebt", "retail_margin",
    "min_ring_cents", "max_ring_cents", "age_time_restricted",
    "import_to_deli", "pos_icon",
)
_CLEAR_ON_ZERO = frozenset({"retail_margin", "min_ring_cents", "max_ring_cents"})


def _set_extras(dept: Department, extras: dict[str, object]) -> None:
    for key in EXTRA_FIELDS:
        value = extras.get(key)
        if value is None:
            continue
        if key in _CLEAR_ON_ZERO:
            setattr(dept, key, value or None)
        elif key == "pos_icon":
            setattr(dept, key, str(value).strip())
        else:
            setattr(dept, key, bool(value))
    if (
        dept.min_ring_cents is not None and dept.max_ring_cents is not None
        and int(dept.min_ring_cents) > int(dept.max_ring_cents)
    ):
        raise DayCloseStateError(
            "The smallest ring can't be more than the largest.",
        )


def _set_commission(
    dept: Department, typ: DepartmentType, rate: float | None,
) -> None:
    """The share of its sales the store keeps (a fraction). None leaves
    it, 0 clears it; a type that keeps none gets none. Only an answer
    changes it: a rename while the superadmin has the type's side wrong
    must not lose it."""
    from api.Modules.DayClose.Services.department_types import takes_commission
    if rate is not None:
        dept.commission_rate = (float(rate) or None) if takes_commission(typ) else None


def pos_codes_by_department(db: Session, store_id: int) -> dict[int, list[str]]:
    """``{department_id: [register numbers]}`` for the store, from the
    register-import mapping (``retail_pos_merchandise_map``) — the one
    place a register department number is tied to a department."""
    from api.Modules.PosImport.Models import PosMerchandiseMap

    out: dict[int, list[str]] = {}
    rows = (
        db.query(PosMerchandiseMap.department_id, PosMerchandiseMap.merchandise_code)
        .filter(PosMerchandiseMap.store_id == store_id)
        .all()
    )
    for dept_id, code in rows:
        out.setdefault(int(dept_id), []).append(str(code))
    for codes in out.values():
        # Numbers in numeric order ("2" before "10"), then any others.
        codes.sort(key=lambda c: (0, int(c), c) if c.isdigit() else (1, 0, c))
    return out


def _set_pos_codes(
    db: Session, store_id: int, dept: Department, codes: list[str],
) -> None:
    """Make ``codes`` exactly this department's register numbers.

    A number already tied to ANOTHER department is refused (409), never
    moved silently: the register import books that number's sales to
    whichever department holds it, so a quiet move would re-route money.
    A number still tied to a deleted department (one that was Inactive
    before deleting existed) is free: it moves here.
    """
    from api.Modules.PosImport.Models import PosMerchandiseMap

    wanted: list[str] = []
    for raw in codes:
        code = str(raw).strip()
        if code and code not in wanted:
            wanted.append(code)
    if wanted:
        taken = (
            db.query(PosMerchandiseMap.merchandise_code, Department.name)
            .join(Department, Department.id == PosMerchandiseMap.department_id)
            .filter(
                PosMerchandiseMap.store_id == store_id,
                PosMerchandiseMap.merchandise_code.in_(wanted),
                PosMerchandiseMap.department_id != dept.id,
                Department.is_active == True,  # noqa: E712
            )
            .first()
        )
        if taken is not None:
            raise DayCloseStateError(
                f"POS dept no {taken[0]} already belongs to {taken[1]!r}.",
            )
        for held in (
            db.query(PosMerchandiseMap)
            .filter(
                PosMerchandiseMap.store_id == store_id,
                PosMerchandiseMap.merchandise_code.in_(wanted),
                PosMerchandiseMap.department_id != dept.id,
            )
            .all()
        ):
            db.delete(held)
        db.flush()
    mine = (
        db.query(PosMerchandiseMap)
        .filter_by(store_id=store_id, department_id=dept.id)
        .all()
    )
    have = {m.merchandise_code for m in mine}
    if have - set(wanted):
        # The days sold on the old number keep their commission.
        from api.Modules.StoreBook.Services.accounts import (
            remember_line, targets_for,
        )
        remember_line(
            db, dept, targets_for(db, store_id, [dept])[int(dept.id)],
        )
    for m in mine:
        if m.merchandise_code not in wanted:
            db.delete(m)
    for code in wanted:
        if code not in have:
            db.add(PosMerchandiseMap(
                store_id=store_id, merchandise_code=code,
                department_id=dept.id,
            ))
    if set(wanted) - have:
        from api.Modules.PosImport.Services.agent import (
            book_late_after_mapping,
        )
        book_late_after_mapping(db, store_id)
    db.flush()


def create_department(
    db: Session, store_id: int, *, name: str, sort_order: int = 0,
    parent_id: int | None = None,
    department_type: str = "merchandise",
    is_taxable: bool = True,
    tax_rate: float | None = None,
    min_age: int | None = None,
    nacs_code: str = "",
    pos_codes: list[str] | None = None,
    commission_rate: float | None = None,
    answered: bool = False,
    **extras: object,
) -> Department:
    """Add a department. ``answered``: a person said what it is. With
    no ``commission_rate`` it starts with its type's."""
    from api.Modules.DayClose.Services.department_types import apply_type_rules
    same = _department_named(db, store_id, name)
    if same is not None and same.is_active:
        raise DayCloseStateError(
            f"A department named {name!r} already exists.",
        )
    resolved_parent = (
        _resolve_parent(db, store_id, parent_id)
        if parent_id is not None else None
    )
    typ = _check_department_type(db, department_type)
    fields = dict(
        name=name, sort_order=sort_order,
        parent_id=resolved_parent,
        department_type=typ.key,
        is_taxable=bool(is_taxable),
        tax_rate=float(tax_rate) if is_taxable and tax_rate else None,
        min_age=min_age or None,
        nacs_code=(nacs_code or "").strip(),
        kind_answered=bool(answered),
    )
    if same is not None:
        # A deleted department of this name comes back as this one:
        # its old days are the same department's (one name, one row).
        # Its settings are the new one's: an age or ring limit of the
        # old one would come back unseen.
        dept = same
        # Its new places start now; the old ones are written down.
        dept.created_at = utc_now()
        for key in EXTRA_FIELDS:
            default = Department.__table__.c[key].default
            setattr(dept, key, default.arg if default is not None else None)
        for key, value in fields.items():
            setattr(dept, key, value)
        dept.is_active = True
    else:
        dept = Department(store_id=store_id, **fields)
        db.add(dept)
    if extras.get("track_inventory") is None:
        # A new department starts with its type's default.
        dept.track_inventory = bool(typ.default_track_inventory)
    _set_extras(dept, extras)
    apply_type_rules(dept, typ)
    _set_commission(
        dept, typ,
        typ.commission_rate or 0 if commission_rate is None else commission_rate,
    )
    db.flush()
    if pos_codes:
        _set_pos_codes(db, store_id, dept, pos_codes)
    return dept


def update_department(
    db: Session, store_id: int, department_id: int, *,
    name: str | None = None, sort_order: int | None = None,
    parent_id: int | None = None,
    department_type: str | None = None,
    is_taxable: bool | None = None,
    tax_rate: float | None = None,
    min_age: int | None = None,
    nacs_code: str | None = None,
    pos_codes: list[str] | None = None,
    book_line: str | None = None,
    commission_rate: float | None = None,
    answered: bool = False,
    **extras: object,
) -> Department:
    """Change a department. ``book_line`` is the Daily book line the
    person picked with it (put on it by the route, ``department_line``):
    never cleaned up as a line nobody uses."""
    from api.Modules.DayClose.Services.department_types import apply_type_rules
    dept = db.get(Department, department_id)
    if dept is None or dept.store_id != store_id or not dept.is_active:
        raise DayCloseNotFoundError("Department not found")
    was = (str(dept.department_type), bool(dept.is_negative_sales))
    if name is not None:
        _claim_name(db, store_id, name, dept)
        dept.name = name
    if sort_order is not None:
        dept.sort_order = int(sort_order)
    # parent_id: None = leave unchanged, 0 = clear, else re-link.
    if parent_id is not None:
        dept.parent_id = (
            None if int(parent_id) == 0
            else _resolve_parent(
                db, store_id, int(parent_id), child_id=dept.id,
            )
        )
    typ = _check_department_type(
        db, department_type if department_type is not None else dept.department_type,
    )
    negative = extras.get("is_negative_sales")
    if typ.key != was[0] or (negative is not None and bool(negative) != was[1]):
        # Another kind from today: the days it sold on keep the kind and
        # the percent they were booked with. Written down before anything
        # changes, so a new line or number in this save finds it done.
        from api.Modules.StoreBook.Services.accounts import (
            remember_line, targets_for,
        )
        remember_line(
            db, dept, targets_for(db, store_id, [dept])[int(dept.id)],
        )
    if commission_rate is None and typ.key != was[0]:
        # Another kind now: it starts with that kind's percent.
        commission_rate = typ.commission_rate or 0
    dept.department_type = typ.key
    if answered:
        dept.kind_answered = True
    if is_taxable is not None:
        dept.is_taxable = bool(is_taxable)
    # tax_rate: None = leave unchanged, 0 = clear. A department that is
    # not taxable has no rate, whatever was sent.
    if tax_rate is not None:
        dept.tax_rate = float(tax_rate) or None
    if not dept.is_taxable:
        dept.tax_rate = None
    # min_age: None = leave unchanged, 0 = clear.
    if min_age is not None:
        dept.min_age = int(min_age) or None
    if nacs_code is not None:
        dept.nacs_code = nacs_code.strip()
    _set_extras(dept, extras)
    apply_type_rules(dept, typ)
    _set_commission(dept, typ, commission_rate)
    if pos_codes is not None:
        _set_pos_codes(db, store_id, dept, pos_codes)
    db.flush()
    if (str(dept.department_type), bool(dept.is_negative_sales)) != was:
        _leave_type_line(db, store_id, *was, keep=book_line)
    return dept


def _leave_type_line(
    db: Session, store_id: int, department_type: str, negative: bool, *,
    keep: str | None = None,
) -> None:
    """A type line the app made by itself goes with the last department
    on it (StoreBook ``department_line``)."""
    from api.Modules.StoreBook.Services.department_line import leave_type_line
    leave_type_line(db, store_id, department_type, negative, keep=keep)


def delete_department(
    db: Session, store_id: int, department_id: int,
) -> Department:
    """Delete a department (owner, 2026-12-10). The row stays, marked
    deleted, so the days it sold on keep their numbers and its name;
    nothing points at it from now on:

    - its register numbers are freed, so a sale on one shows as a
      department that is not set up (the bell says so);
    - its place on the Daily book (chart of accounts) goes, and with the
      last department of a type the line the app made for that type,
      when nothing else uses it; a line a person made stays;
    - its sub-departments become top-level;
    - price-book items in it have no department.
    """
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.PosImport.Models import PosMerchandiseMap
    from api.Modules.StoreBook.Models import StoreBookAccount
    from api.Modules.StoreBook.Services.accounts import remember_line, targets_for

    dept = db.get(Department, department_id)
    if dept is None or dept.store_id != store_id or not dept.is_active:
        raise DayCloseNotFoundError("Department not found")
    # The days it sold on keep its commission.
    remember_line(db, dept, targets_for(db, store_id, [dept])[int(dept.id)])
    db.query(PosMerchandiseMap).filter_by(
        store_id=store_id, department_id=dept.id,
    ).delete(synchronize_session=False)
    db.query(StoreBookAccount).filter_by(
        store_id=store_id, department_id=dept.id,
    ).delete(synchronize_session=False)
    db.query(Department).filter_by(
        store_id=store_id, parent_id=dept.id,
    ).update({Department.parent_id: None}, synchronize_session=False)
    db.query(PriceBookItem).filter_by(
        store_id=store_id, department_id=dept.id,
    ).update({PriceBookItem.department_id: None}, synchronize_session=False)
    dept.is_active = False
    dept.parent_id = None
    db.flush()
    _leave_type_line(
        db, store_id, str(dept.department_type), bool(dept.is_negative_sales),
    )
    return dept


# ── Register closes ────────────────────────────────────────


def upsert_register_close(
    db: Session, store_id: int, day: date, *,
    register_label: str, shift_label: str = "",
    gross_sales: float, sales_tax: float, cash_total: float,
    card_total: float, other_total: float,
    cash_counted: float | None, notes: str = "",
    department_sales: dict[int, float] | None = None,
    created_by: int | None,
    source: str = "manual",
) -> RegisterClose:
    """Create or replace the close for one (register, shift) on one
    day. Department sales are replace-all: the submitted lines
    become the close's full breakdown."""
    if not register_label.strip():
        raise DayCloseStateError("Register label is required.")

    sales = department_sales or {}
    if sales:
        depts = {
            d.id: d
            for d in db.query(Department)
            .filter(
                Department.store_id == store_id,
                Department.id.in_(sales.keys()),
            )
            .all()
        }
        missing = set(sales.keys()) - set(depts.keys())
        if missing:
            raise DayCloseNotFoundError("Department not found")

    row = (
        db.query(RegisterClose)
        .filter_by(
            store_id=store_id, report_date=day,
            register_label=register_label.strip(),
            shift_label=shift_label.strip(),
        )
        .first()
    )
    if row is None:
        row = RegisterClose(
            store_id=store_id, report_date=day,
            register_label=register_label.strip(),
            shift_label=shift_label.strip(),
        )
        db.add(row)
    row.gross_sales = gross_sales
    row.sales_tax = sales_tax
    row.cash_total = cash_total
    row.card_total = card_total
    row.other_total = other_total
    row.cash_counted = cash_counted
    row.notes = notes.strip()
    row.source = source
    row.created_by = created_by
    # Replace-all in two flushes: delete the old lines BEFORE
    # inserting replacements, or a re-submit that keeps a
    # department trips the (close, department) unique constraint —
    # SQLAlchemy orders the INSERT ahead of the orphan DELETE
    # within a single flush.
    row.department_sales = []
    db.flush()
    row.department_sales = [
        DepartmentSale(
            store_id=store_id, department_id=dept_id, amount=amount,
        )
        for dept_id, amount in sales.items()
    ]
    db.flush()
    return row


def delete_register_close(
    db: Session, store_id: int, close_id: int,
) -> RegisterClose:
    row = db.get(RegisterClose, close_id)
    if row is None or row.store_id != store_id:
        raise DayCloseNotFoundError("Register close not found")
    db.delete(row)
    db.flush()
    return row


# ── Day summary ────────────────────────────────────────────


@dataclass
class DepartmentDayTotal:
    department: Department
    amount_cents: int


@dataclass
class DayCloseSummary:
    closes: list[RegisterClose]
    department_totals: list[DepartmentDayTotal]
    gross_sales_cents: int
    sales_tax_cents: int
    cash_total_cents: int
    card_total_cents: int
    other_total_cents: int
    over_short_cents: int | None       # None until any drawer counted
    tender_variance_cents: int
    uncounted_drawers: int


def day_summary(db: Session, store_id: int, day: date) -> DayCloseSummary:
    """Every register close for the day + the day-level rollup.
    Department totals aggregate across closes; ``uncounted_drawers``
    flags closes whose drawer was never counted — the day-close
    equivalent of the lottery shrinkage nag."""
    closes = (
        db.query(RegisterClose)
        .filter_by(store_id=store_id, report_date=day)
        .order_by(RegisterClose.register_label, RegisterClose.shift_label)
        .all()
    )

    dept_totals: dict[int, DepartmentDayTotal] = {}
    gross = tax = cash = card = other = variance = 0
    over_short: int | None = None
    uncounted = 0
    for c in closes:
        gross += int(c.gross_sales_cents or 0)
        tax += int(c.sales_tax_cents or 0)
        cash += int(c.cash_total_cents or 0)
        card += int(c.card_total_cents or 0)
        other += int(c.other_total_cents or 0)
        variance += c.tender_variance_cents
        if c.over_short_cents is None:
            uncounted += 1
        else:
            over_short = (over_short or 0) + c.over_short_cents
        for line in c.department_sales:
            entry = dept_totals.get(line.department_id)
            if entry is None:
                dept_totals[line.department_id] = DepartmentDayTotal(
                    department=line.department,
                    amount_cents=int(line.amount_cents or 0),
                )
            else:
                entry.amount_cents += int(line.amount_cents or 0)

    ordered = sorted(
        dept_totals.values(),
        key=lambda t: (t.department.sort_order, t.department.name or ""),
    )
    return DayCloseSummary(
        closes=closes,
        department_totals=ordered,
        gross_sales_cents=gross,
        sales_tax_cents=tax,
        cash_total_cents=cash,
        card_total_cents=card,
        other_total_cents=other,
        over_short_cents=over_short,
        tender_variance_cents=variance,
        uncounted_drawers=uncounted,
    )


__all__ = [
    "DayCloseError", "DayCloseNotFoundError", "DayCloseStateError",
    "DayCloseSummary", "DepartmentDayTotal", "create_department",
    "day_summary", "delete_register_close", "list_departments",
    "pos_codes_by_department", "update_department", "upsert_register_close",
]
