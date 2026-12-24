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
from datetime import date, timedelta
from typing import Any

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
    return q.order_by(Department.name).all()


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


def _check_department_type(db: Session, department_type: str) -> DepartmentType:
    """The type's row, or a refusal."""
    from api.Modules.DayClose.Services.department_types import require_type
    return require_type(db, str(department_type or ""))


# The ticks of Passport's Department Maintenance. None leaves one as it
# is. Only Gilbarco's own fields are kept (owner, 2026-12-23: "sirf
# gilbarco wali field rakho").
EXTRA_FIELDS: tuple[str, ...] = (
    "is_negative_sales", "is_ebt", "is_discountable", "is_department_key",
    "is_coupon_key", "on_till_report",
)


def _set_extras(dept: Department, extras: dict[str, object]) -> None:
    for key in EXTRA_FIELDS:
        value = extras.get(key)
        if value is not None:
            setattr(dept, key, bool(value))


def _kind(
    db: Session, department_type: str, type_group: str | None, name: str, *,
    negative: bool, kept: float | None, current: str | None = None,
) -> DepartmentType:
    """The rule row a department gets: the one behind the type a person
    picked (``type_group``), else the one named (``department_type``)."""
    from api.Modules.DayClose.Services.department_guess import kind_for
    from api.Modules.DayClose.Services.department_types import (
        DepartmentTypeError, list_types,
    )
    if type_group is None:
        return _check_department_type(db, department_type)
    key = kind_for(
        list_types(db), type_group, name, negative=negative, kept=kept,
        current=current,
    )
    if key is None:
        raise DepartmentTypeError(f"Unknown department type {type_group!r}.", 422)
    return _check_department_type(db, key)


def _kept(typ: DepartmentType | None, rate: Any) -> float | None:
    """The share a saved department keeps: all of a fee, else its own.
    None when its type is gone."""
    if typ is None:
        return None
    if typ.revenue_mode == "full_sale":
        return 1.0
    return float(rate) if rate is not None else 0.0


def _set_commission(
    db: Session, dept: Department, typ: DepartmentType, rate: float | None,
    *, since: date | None = None, dated: bool = False,
) -> None:
    """The share of its sales the store keeps (a fraction). None leaves
    it, 0 clears it; a type that keeps none, or all of it, holds none.
    Only an answer changes it: a rename must not lose it. ``dated``: the days before
    ``since`` (today) keep the percent they had."""
    from api.Core.Clock import store_local_today
    from api.Modules.DayClose.Services.commission_dates import set_commission
    from api.Modules.DayClose.Services.department_types import (
        DepartmentTypeError, takes_commission,
    )
    if rate is None:
        return
    today = store_local_today(db, int(dept.store_id))
    if since is not None and since > today:
        raise DepartmentTypeError("The commission can't start after today.", 422)
    if not takes_commission(typ):
        # From tomorrow: what it sold today was still the other type's.
        rate, since = None, today + timedelta(days=1) if dated else None
    set_commission(db, dept, rate, since=since, today=today, dated=dated)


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
    db: Session, store_id: int, *, name: str,
    department_type: str = "merchandise",
    type_group: str | None = None,
    is_taxable: bool = True,
    tax_rate: float | None = None,
    min_age: int | None = None,
    nacs_code: str = "",
    pos_codes: list[str] | None = None,
    commission_rate: float | None = None,
    answered: bool = False,
    **extras: object,
) -> Department:
    """Add a department of the type a person picked (``type_group``; its
    rule row follows). ``answered``: a person said what it is. With no
    ``commission_rate`` it starts with its type's."""
    from api.Core.Database import lock_store
    from api.Modules.DayClose.Services.department_types import apply_type_rules
    # Two saves at once wait for each other: one name, one number.
    lock_store(db, store_id)
    same = _department_named(db, store_id, name)
    if same is not None and same.is_active:
        raise DayCloseStateError(
            f"A department named {name!r} already exists.",
        )
    typ = _kind(
        db, department_type, type_group, name,
        negative=bool(extras.get("is_negative_sales")), kept=commission_rate,
    )
    fields = dict(
        name=name,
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
        # Its settings are the new one's: a tick of the old one would
        # come back unseen.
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
    _set_extras(dept, extras)
    apply_type_rules(dept, typ)
    db.flush()
    _set_commission(
        db, dept, typ,
        float(typ.commission_rate or 0) if commission_rate is None
        else commission_rate,
        # One that comes back: its old days keep the old percent.
        dated=same is not None,
    )
    db.flush()
    _wait(db, dept)
    if pos_codes:
        _set_pos_codes(db, store_id, dept, pos_codes)
    return dept


def update_department(
    db: Session, store_id: int, department_id: int, *,
    name: str | None = None,
    department_type: str | None = None,
    type_group: str | None = None,
    is_taxable: bool | None = None,
    tax_rate: float | None = None,
    min_age: int | None = None,
    nacs_code: str | None = None,
    pos_codes: list[str] | None = None,
    commission_rate: float | None = None,
    commission_since: date | None = None,
    answered: bool = False,
    **extras: object,
) -> Department:
    """Change a department. ``commission_since``: the first day a new
    percent counts (today when left out)."""
    from api.Core.Database import lock_store
    from api.Modules.DayClose.Services.department_types import (
        apply_type_rules, type_by_key,
    )
    lock_store(db, store_id)
    dept = db.get(Department, department_id, populate_existing=True)
    if dept is None or dept.store_id != store_id or not dept.is_active:
        raise DayCloseNotFoundError("Department not found")
    was = (str(dept.department_type), bool(dept.is_negative_sales))
    from api.Modules.DayClose.Services.commission_dates import (
        has_history, has_percents, made_today,
    )
    # A guess nobody looked at was no answer: the first one counts for
    # all the department's days. One that was deleted and came back
    # today has days from before.
    fresh = made_today(db, dept)
    dated = has_percents(db, dept) or (
        bool(dept.kind_answered) and (not fresh or has_history(db, dept))
    )
    if name is not None:
        _claim_name(db, store_id, name, dept)
        dept.name = name
    negative = extras.get("is_negative_sales")
    now = type_by_key(db, was[0])
    typ = _kind(
        db, department_type if department_type is not None else was[0],
        type_group, str(dept.name),
        negative=was[1] if negative is None else bool(negative),
        # The share it keeps says something only inside its own type: all
        # of the groceries are the store's, not all of a money order.
        kept=commission_rate if commission_rate is not None
        else None if now is None or type_group not in (None, now.group_key)
        else _kept(now, dept.commission_rate),
        current=was[0],
    )
    # What a person says it is: one of the five types and the negative
    # tick. The rule row behind them may move alone (a fee that is only
    # a percent now), which is no reason to take it off its line.
    another = (negative is not None and bool(negative) != was[1]) or (
        now is None or typ.group_key != now.group_key
        or (type_group is None and typ.key != was[0])
    )
    from api.Modules.StoreBook.Services.accounts import Target
    before: Target | None = None
    if typ.key != was[0] or another:
        # Another kind from today: the days it sold on keep the kind and
        # the percent they were booked with. Written down before anything
        # changes, so a new line or number in this save finds it done.
        from api.Modules.StoreBook.Services.accounts import (
            remember_line, targets_for,
        )
        before = targets_for(db, store_id, [dept])[int(dept.id)]
        remember_line(db, dept, before)
    if typ.key != was[0] and dept.commission_rate and not fresh:
        # Something else now, asked or not: what it earned stays.
        dated = True
    if commission_rate is None and typ.key != was[0]:
        # Another kind now: it starts with that kind's percent.
        commission_rate = float(typ.commission_rate or 0)
    dept.department_type = typ.key
    if answered:
        dept.kind_answered = True
    if another and typ.group_key == "merchandise" and (
        now is None or now.group_key != "merchandise"
    ):
        # Goods now, like a new one of them: taxable, unless this save
        # says otherwise.
        if is_taxable is None:
            is_taxable = True
    if is_taxable is not None:
        dept.is_taxable = bool(is_taxable)
    # tax_rate: None = leave unchanged, 0 = clear. One that is not
    # taxable has none, whatever was sent.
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
    _set_commission(
        db, dept, typ, commission_rate, since=commission_since, dated=dated,
    )
    db.flush()
    if before is not None:
        from api.Modules.StoreBook.Services.department_line import kind_changed
        kind_changed(
            db, dept, before, now, typ, another=another,
            turned=bool(dept.is_negative_sales) != was[1],
        )
        _leave_type_line(db, store_id, *was)
    if pos_codes is not None:
        # Last: the old number's days belong to the place it had, and a
        # late file books on the new one.
        _set_pos_codes(db, store_id, dept, pos_codes)
        db.flush()
    return dept


def _wait(db: Session, dept: Department) -> None:
    """A department never takes a Daily book line by itself: a person
    says In or Out on the Chart of accounts (owner, 2026-12-23)."""
    from api.Modules.StoreBook.Services.accounts import wait_for_person
    wait_for_person(db, dept)


def _leave_type_line(
    db: Session, store_id: int, department_type: str, negative: bool,
) -> None:
    """A type line the app made by itself goes with the last department
    on it (StoreBook ``department_line``)."""
    from api.Modules.StoreBook.Services.department_line import leave_type_line
    leave_type_line(db, store_id, department_type, negative)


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
    - price-book items in it have no department.
    """
    from api.Core.Database import lock_store
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.PosImport.Models import PosMerchandiseMap
    from api.Modules.StoreBook.Models import StoreBookAccount
    from api.Modules.StoreBook.Services.accounts import remember_line, targets_for

    lock_store(db, store_id)
    dept = db.get(Department, department_id, populate_existing=True)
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
    db.query(PriceBookItem).filter_by(
        store_id=store_id, department_id=dept.id,
    ).update({PriceBookItem.department_id: None}, synchronize_session=False)
    dept.is_active = False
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
        key=lambda t: t.department.name or "",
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
