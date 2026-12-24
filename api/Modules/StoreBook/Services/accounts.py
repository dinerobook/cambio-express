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
store's own line for it (``type_lines``), or on none while the store has
no such line. The table (``StoreBookAccount``) holds what a store
changed, and the departments that wait for a person's In or Out.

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

from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, Iterable, cast

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import (
    DEFAULT_BOOK_LINES, TAX_SPLIT_LINE, Department, DepartmentType,
)
from api.Modules.DayClose.Services import pos_codes_by_department
from api.Modules.PosImport.Models import (
    PosMerchandiseCodeMovement, PosMiscSummaryMovement,
)
from api.Modules.PosImport.Services.movement_ingest import (
    day_report_rows, is_day_report,
)
from api.Modules.StoreBook.Models import (
    ALWAYS_ON_FIELDS, FIELD_COLUMN, MONEY_FIELDS, NOT_IN_TOTAL_FIELDS,
    DepartmentPastLine, StoreBookAccount, StoreBookLine, StoreDailyLineValue,
    line_id_of, line_key,
)
from api.Modules.StoreBook.Services import StoreBookError
from api.Modules.StoreBook.Services.type_lines import (
    payout_key, type_line_targets,
)

MERCHANDISE = "merchandise"
NONE = "none"
# Stored in ``StoreBookAccount.line`` when a store only took a
# department's discounts or refunds apart: the department itself keeps
# following its type.
FOLLOW_TYPE = "type"
# Stored in ``StoreBookAccount.line`` for a new department whose type has
# a line of the store's own: it goes on no line until a person says In or
# Out (owner, 2026-12-23), whatever the type's other departments do.
WAITING = "waiting"
ADD = 1
SUBTRACT = -1

TAXABLE_LINE = "taxable_sales"
NON_TAXABLE_LINE = "non_taxable_sales"
FUEL_LINE = "fuel_amount"

MERCHANDISE_TYPE = "merchandise"

# Department type → built-in line, for the types that have one. Every
# other type goes on the store's own line for it (``type_lines``).
# Where each type's sales go on the sheet is the type's ``book_line``.
# This is the starting list, used when no list from the database is passed.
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
            # Out of the column total, a department's money would be in
            # no total at all.
            StoreBookLine.in_total.is_(True),
        ).order_by(StoreBookLine.sort_order, StoreBookLine.id)
    ]
    return [*TARGET_LINES, *own]


class AccountDepartmentNotFound(StoreBookError):
    """A change names a department that is not this store's."""


def target_columns(db: Session, store_id: int) -> dict[str, str]:
    """``{line key: column}`` for every line a department may be put
    on (``store_targets``)."""
    own = {
        line_key(int(i)): str(column)
        for i, column in db.query(StoreBookLine.id, StoreBookLine.column)
        .filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
        )
    }
    return {
        key: FIELD_COLUMN.get(key) or own.get(key, "")
        for key in store_targets(db, store_id)
    }


def apart_effect(line: str, columns: dict[str, str]) -> int:
    """How a department's discounts or refunds go on their own line.
    They arrive as minus amounts: on a Sales line they are added (the
    In column then holds the net sale), on a Tenders line subtracted
    (Out holds what was given back as a plus figure, beside the gross
    on the sales line). Either way the department leaves In minus Out
    exactly as its net sale did."""
    return SUBTRACT if columns.get(line) == "tenders" else ADD


@dataclass(frozen=True)
class Target:
    """Where a department's sales go, and the lines its discounts
    (with promotions) and its refunds go to when taken apart (None =
    left in its sales)."""
    line: str
    effect: int = ADD
    discount_line: str | None = None
    refund_line: str | None = None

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
    sheet no longer has or ``FOLLOW_TYPE`` (the department then follows
    its type). Only the main line: the discount and refund lines are
    ``_stored_apart``."""
    line = str(row.line or "")
    if line in (MERCHANDISE, NONE):
        return Target(line)
    if line == WAITING:
        return Target(NONE)
    if line == FOLLOW_TYPE or line not in targets:
        return None
    return Target(line, SUBTRACT if int(row.effect or ADD) < 0 else ADD)


def _own_place(
    row: StoreBookAccount, targets: frozenset[str], default: Target,
) -> Target:
    """Where the store put a department, else ``default`` (its type's
    place). Store goods are never on no line: "Don't show" for beer
    means no line of its own, and its sale stays counted in Taxable /
    Non tax (owner, 2026-12-24)."""
    stored = _stored_target(row, targets)
    if stored is None or (
        stored.line == NONE and default.line == MERCHANDISE
    ):
        return default
    return stored


def targets_for(
    db: Session, store_id: int, departments: Iterable[Department],
) -> dict[int, Target]:
    """``{department id: where it goes}`` for these departments: the
    store's own choice, else what the department's type says."""
    targets = frozenset(store_targets(db, store_id))
    by_type = type_line_targets(db, store_id)
    places = type_places(db)
    rows = {
        int(row.department_id): row
        for row in db.query(StoreBookAccount).filter_by(store_id=store_id)
    }
    out: dict[int, Target] = {}
    for d in departments:
        target = default_target(
            d.department_type, by_type, negative=bool(d.is_negative_sales),
            places=places,
        )
        row = rows.get(int(d.id))
        if row is not None:
            discount, refund = _stored_apart(row, targets)
            target = replace(
                _own_place(row, targets, target),
                discount_line=discount, refund_line=refund,
            )
        out[int(d.id)] = target
    return out


def _chose_none(db: Session, store_id: int) -> set[int]:
    """The departments a person put on "No line": theirs even where the
    type has none, so nobody is asked about them again."""
    return {
        int(i) for (i,) in db.query(StoreBookAccount.department_id).filter_by(
            store_id=store_id, line=NONE,
        )
    }


def department_places(
    db: Session, store_id: int, departments: Iterable[Department],
) -> dict[int, tuple[str, bool]]:
    """``{department id: (where its sales go, whether it waits for a
    person to say In, Out or neither)}`` for the department list."""
    rows = list(departments)
    chose_none = _chose_none(db, store_id)
    return {
        dept_id: (
            target.line, target.line == NONE and dept_id not in chose_none,
        )
        for dept_id, target in targets_for(db, store_id, rows).items()
    }


def wait_for_person(db: Session, dept: Department) -> None:
    """A new department, or one of another kind now, takes no line of
    the store's own by itself. What the register has a place for
    (merchandise, fuel) shows by itself, and what a person chose stays."""
    store_id = int(dept.store_id)
    row = db.query(StoreBookAccount).filter_by(
        store_id=store_id, department_id=int(dept.id),
    ).first()
    if row is not None and row.line not in (FOLLOW_TYPE, WAITING):
        return
    target = default_target(
        str(dept.department_type), type_line_targets(db, store_id),
        negative=bool(dept.is_negative_sales), places=type_places(db),
    )
    if target.line == MERCHANDISE or target.line in FIELD_COLUMN:
        if row is not None and row.line == WAITING:
            _follow_type(db, row)
        return
    if row is None and not target.is_line and (
        not dept.is_negative_sales
        or _side(db, str(dept.department_type)) == "out"
    ):
        # No line it could go on by itself yet, and the one its type may
        # get later goes the way its money does.
        return
    if row is None:
        row = StoreBookAccount(
            store_id=store_id, department_id=int(dept.id), effect=ADD,
        )
        db.add(row)
    row.line = WAITING
    db.flush()


def _side(db: Session, department_type: str) -> str:
    """In or Out: where the type's money goes."""
    return str(db.query(DepartmentType.book_side).filter_by(
        key=department_type,
    ).scalar() or "in")


def _follow_type(db: Session, row: StoreBookAccount) -> None:
    """A waiting department goes where its type goes; the lines a person
    took its discounts or refunds to stay."""
    if row.discount_line or row.refund_line:
        row.line = FOLLOW_TYPE
    else:
        db.delete(row)
    db.flush()


def stop_waiting(db: Session, store_id: int, department_type: str) -> None:
    """A person took the ready-made line of a type: its departments
    that were waiting go on it. Not one whose money goes the other way
    (a coupon under Misc): that one still waits for its Out."""
    out = _side(db, department_type) == "out"
    ids = [
        int(i) for (i, negative) in db.query(
            Department.id, Department.is_negative_sales,
        ).filter_by(store_id=store_id, department_type=department_type)
        if out or not negative
    ]
    rows = {
        int(r.department_id): r for r in db.query(StoreBookAccount).filter(
            StoreBookAccount.store_id == store_id,
            StoreBookAccount.department_id.in_(ids),
        )
    }
    for dept_id in ids:
        row = rows.get(dept_id)
        if row is not None and row.line not in (WAITING, FOLLOW_TYPE):
            continue
        dept = db.get(Department, dept_id)
        if dept is not None and dept.is_active:
            remember_line(db, dept, Target(NONE))
        if row is not None and row.line == WAITING:
            _follow_type(db, row)
    # The ones left out were on no line; they do not go on this one.
    into = type_line_targets(db, store_id).get(department_type)
    for dept in db.query(Department).filter(
        Department.store_id == store_id, Department.is_active.is_(True),
        Department.department_type == department_type,
        Department.id.notin_(ids),
    ).all():
        now = targets_for(db, store_id, [dept])[int(dept.id)]
        if into is not None and now.line == into[0]:
            wait_for_person(db, dept)


def _stored_apart(
    row: StoreBookAccount, targets: frozenset[str],
) -> tuple[str | None, str | None]:
    """The row's discount and refund lines; one the sheet no longer
    offers is left in the sales (None)."""
    def known(value: Any) -> str | None:
        line = str(value or "")
        return line if line in targets else None
    return known(row.discount_line), known(row.refund_line)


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


# ── A department's figures on the day report (MCM) ─────────────
#
# The one place a department's sale is worked out from the register's
# department report. MCM gives each department its ``SalesAmount`` and,
# beside it, its discounts, promotions and refunds as minus amounts.
# Whether ``SalesAmount`` already has those taken off depends on the
# store's Passport ("Calculate Net Sales for MCM and ISM"): off at Brew
# (gross), and a store may have it on (net). ``mcm_reports_net`` tells
# the two apart per day; ``department_amounts`` then gives the gross,
# the discounts and the refunds, which always add up to the net sale.


@dataclass(frozen=True)
class DepartmentAmounts:
    """One department's day, pre-tax, signed as the register signs
    them: ``discount_cents`` (DiscountAmount + PromotionAmount) and
    ``refund_cents`` are minus amounts, and gross + discounts +
    refunds is the net sale, the figure the tax report agrees with."""
    gross_cents: int
    discount_cents: int
    refund_cents: int

    @property
    def net_cents(self) -> int:
        return self.gross_cents + self.discount_cents + self.refund_cents

    def sales_line_cents(
        self, *, discount_apart: bool, refund_apart: bool,
    ) -> int:
        """What the department's sales line gets (owner, 2026-12-16):
        its net sale, less whatever goes to a line of its own. Both
        apart: the gross. Only discounts apart: gross less refunds.
        Only refunds apart: gross less discounts. Neither: the net, as
        before. The sales line plus the lines taken apart is always
        the net sale, so a negative department (a payout) keeps its
        sign."""
        cents = self.net_cents
        if discount_apart:
            cents -= self.discount_cents
        if refund_apart:
            cents -= self.refund_cents
        return cents


def department_amounts(row: Any, *, net_mcm: bool) -> DepartmentAmounts:
    """One MCM row's figures. ``net_mcm`` is the day's
    ``mcm_reports_net``: when True ``SalesAmount`` already has the
    discounts and refunds taken off, so they are added back for the
    gross instead of taken off a second time."""
    sales = int(row.sales_amount_cents or 0)
    discount = (
        int(row.discount_amount_cents or 0)
        + int(row.promotion_amount_cents or 0)
    )
    refund = int(row.refund_amount_cents or 0)
    gross = sales - discount - refund if net_mcm else sales
    return DepartmentAmounts(gross, discount, refund)


def department_net_cents(row: Any, *, net_mcm: bool) -> int:
    """What a department sold on the day report, after discounts,
    promotions and refunds: the figure the register's tax report
    agrees with."""
    return department_amounts(row, net_mcm=net_mcm).net_cents


def totalizer_sales_cents(msm: list[Any]) -> int | None:
    """The day's ``totalizer / sales / sales`` (every sale the register
    rang, pre-tax), added over the day's reports; None when no report
    has it. The register repeats some totalizer rows, so each report's
    first one is read."""
    seen: set[tuple[Any, Any]] = set()
    total: int | None = None
    for r in msm:
        report = (r.begin_date, r.begin_time)
        if report in seen:
            continue
        if (
            r.summary_code == "totalizer" and r.summary_sub_code == "sales"
            and r.summary_sub_code_modifier == "sales"
        ):
            seen.add(report)
            total = (total or 0) + int(r.summary_amount_cents or 0)
    return total


def mcm_reports_net(mcm: list[Any], msm: list[Any]) -> bool:
    """True when the day's MCM ``SalesAmount`` already has discounts,
    promotions and refunds taken off (Passport's "Calculate Net Sales
    for MCM and ISM" on).

    The day's MSM totalizer is what the register sold, net. When the
    departments' SalesAmount alone adds up to it (to the cent), they
    are net; when SalesAmount plus the minus amounts does, they are
    gross. Checked on three Brew days (gross): 3389.84 − 3.84
    promotions = 3386.00, 3007.69 − 3.99 refunds = 3003.70. A day with
    no discounts or refunds, no MSM, or neither sum matching keeps the
    gross reading, which is what every day was read as before."""
    adjust = sum(
        int(r.discount_amount_cents or 0) + int(r.promotion_amount_cents or 0)
        + int(r.refund_amount_cents or 0)
        for r in mcm
    )
    if adjust == 0:
        return False
    total = totalizer_sales_cents(msm)
    if total is None:
        return False
    sales = sum(int(r.sales_amount_cents or 0) for r in mcm)
    return abs(sales - total) <= 1 and abs(sales + adjust - total) > 1


def day_mcm_is_net(
    db: Session, store_id: int, day: date, mcm: list[Any] | None = None,
) -> bool:
    """``mcm_reports_net`` for the store's register day ``day`` (its
    book date). ``mcm`` saves reading the department report twice."""
    if mcm is None:
        mcm = day_report_rows(db, PosMerchandiseCodeMovement, store_id, day)
    if not mcm:
        return False
    msm = day_report_rows(db, PosMiscSummaryMovement, store_id, day)
    return mcm_reports_net(mcm, msm)


# ── The page ───────────────────────────────────────────────────


def _last_close_day(db: Session, store_id: int) -> date | None:
    day: date | None = (
        db.query(func.max(PosMerchandiseCodeMovement.book_date))
        .filter(
            PosMerchandiseCodeMovement.store_id == store_id,
            is_day_report(PosMerchandiseCodeMovement),
        )
        .scalar()
    )
    return day


def _last_amounts(
    db: Session, store_id: int, day: date | None,
) -> dict[str, DepartmentAmounts]:
    """``{department number: its figures}`` on the latest day report."""
    if day is None:
        return {}
    rows = day_report_rows(db, PosMerchandiseCodeMovement, store_id, day)
    net_mcm = day_mcm_is_net(db, store_id, day, rows)
    out: dict[str, DepartmentAmounts] = {}
    for row in rows:
        code = str(row.merchandise_code)
        out[code] = _plus(
            out.get(code), department_amounts(row, net_mcm=net_mcm),
        )
    return out


def _plus(
    a: DepartmentAmounts | None, b: DepartmentAmounts,
) -> DepartmentAmounts:
    if a is None:
        return b
    return DepartmentAmounts(
        a.gross_cents + b.gross_cents,
        a.discount_cents + b.discount_cents,
        a.refund_cents + b.refund_cents,
    )


def overview(db: Session, store_id: int) -> dict[str, Any]:
    """Everything the Chart of accounts page shows: each department
    (a deleted one only while it holds a register number), where it
    goes now and by default, what it sold on the latest day close,
    and what that close puts on the sheet with the saved choices."""
    # Imported here: ``register_day`` reads this module's targets.
    from api.Modules.StoreBook.Services.lines import off_lines
    from api.Modules.StoreBook.Services.payment_types import (
        EBT, LOYALTY, PLACE_LINES, card_numbers, payment_type_rows,
    )
    from api.Modules.StoreBook.Services.register_day import (
        REGISTER_EXTRAS, register_day,
    )

    codes = pos_codes_by_department(db, store_id)
    departments = [
        d for d in db.query(Department)
        .filter(Department.store_id == store_id)
        .order_by(Department.name)
        .all()
        if d.is_active or codes.get(int(d.id))
    ]
    targets = targets_for(db, store_id, departments)
    by_type = type_line_targets(db, store_id)
    places = type_places(db)
    chose_none = _chose_none(db, store_id)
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
            # "No line" a person chose is an answer, not the default.
            "is_default": target == default and (
                target.line != NONE or int(d.id) not in chose_none
            ),
            "waiting": target.line == NONE and int(d.id) not in chose_none,
            "discount_line": target.discount_line,
            "refund_line": target.refund_line,
            "last_amount_cents": (
                sum(a.net_cents for a in sold) if sold else None
            ),
            "last_discount_cents": (
                sum(a.discount_cents for a in sold) if sold else None
            ),
            "last_refund_cents": (
                sum(a.refund_cents for a in sold) if sold else None
            ),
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
    # EBT and Loyalty rewards: the numbers placed on them, once any is.
    for place in (EBT, LOYALTY):
        numbers = card_numbers(db, store_id, place)
        if numbers:
            fixed.append({
                "line": PLACE_LINES[place], "source": "payment_types",
                "detail": ", ".join(numbers),
            })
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
    effect}`` and, when sent, ``discount_line`` / ``refund_line`` (a
    line key, or None to leave them in the sales; not sent = as
    stored). A ``line`` of None puts the department back on what its
    type says. A choice that equals the default (its type's line,
    nothing taken apart) is stored as no row, so the department keeps
    following its type afterwards (but for ``none``, which a person
    said: kept, so nobody asks again); with only discounts or refunds
    taken apart the row's ``line`` is ``FOLLOW_TYPE``.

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
        if line == NONE and default.line == MERCHANDISE:
            line = MERCHANDISE      # goods stay counted: ``_own_place``
        if line is None:
            main = default
        elif line in (MERCHANDISE, NONE):
            main = Target(str(line))
        elif line in targets:
            main = Target(
                str(line),
                SUBTRACT if int(change.get("effect") or ADD) < 0 else ADD,
            )
        else:
            raise StoreBookError(f"Unknown daily book line {line!r}.")

        row = stored.get(dept_id)
        stored_main = (
            default if row is None else _own_place(row, targets, default)
        )
        stored_apart = (
            _stored_apart(row, targets) if row is not None else (None, None)
        )
        before = replace(
            stored_main,
            discount_line=stored_apart[0], refund_line=stored_apart[1],
        )
        wanted = replace(
            main,
            discount_line=_apart_line(change, "discount_line", stored_apart[0], targets),
            refund_line=_apart_line(change, "refund_line", stored_apart[1], targets),
        )
        if wanted == default and line != NONE:
            if row is not None:
                db.delete(row)
                stored.pop(dept_id, None)
        else:
            line_value = (
                FOLLOW_TYPE if main == default and line != NONE else wanted.line
            )
            if row is None:
                row = StoreBookAccount(
                    store_id=store_id, department_id=dept_id,
                    line=line_value, effect=wanted.effect,
                    updated_by=user_id,
                )
                db.add(row)
                stored[dept_id] = row
            else:
                row.line = line_value
                row.effect = wanted.effect
                row.updated_by = user_id
            row.discount_line = wanted.discount_line
            row.refund_line = wanted.refund_line
        if wanted != before:
            remember_line(db, dept, before)
            changed.append(_change_words(str(dept.name), wanted, before))
    db.flush()
    return changed


def arrival(dept: Department, last: DepartmentPastLine | None) -> date | None:
    """The first day a department was where it is now: the day after its
    ``last`` place, else the day it was made (one earlier: the stamp is
    UTC, already tomorrow for a store's evening)."""
    made = dept.created_at.date() - timedelta(days=1) if dept.created_at else None
    if last is None:
        return made
    after = cast(date, last.until) + timedelta(days=1)
    return max(made, after) if made else after


def _only_ones_money(db: Session, dept: Department, line: str) -> bool:
    """Whether a line of the store's own has money on a day, and no
    other department is or was on it."""
    store_id, line_id = int(dept.store_id), line_id_of(line)
    if line_id is None or db.query(StoreDailyLineValue.id).filter(
        StoreDailyLineValue.line_id == line_id,
        StoreDailyLineValue.amount_cents != 0,
    ).first() is None:
        return False
    others = db.query(Department).filter(
        Department.store_id == store_id, Department.id != dept.id,
        Department.is_active == True,  # noqa: E712
    ).all()
    return not any(
        t.line == line for t in targets_for(db, store_id, others).values()
    ) and db.query(DepartmentPastLine.id).filter(
        DepartmentPastLine.store_id == store_id,
        DepartmentPastLine.line == line,
        DepartmentPastLine.department_id != dept.id,
    ).first() is None


def waiting_departments(db: Session, store_id: int) -> set[int]:
    """The departments nobody has said In, Out or Don't show for. One
    whose type has no line yet has no row of its own either."""
    rows = db.query(Department).filter_by(store_id=store_id)
    return {
        dept_id for dept_id, (_line, waits)
        in department_places(db, store_id, rows).items() if waits
    }


def remember_line(db: Session, dept: Department, was: Target) -> None:
    """Write down where ``dept`` was, before its line, its register
    number or where its refunds go changes, or it is deleted: the days
    before keep their commission (``DepartmentPastLine``). Nothing on the
    day it was made (a store being set up tries a few places) unless the
    line already holds money that is only its, nor for a place it never
    was on for a day. The time on no line (or in the tax report's split)
    is written down too, up to yesterday: it says from which day the
    department is on the next line, so the older days of that line stay
    those of the ones who were there."""
    from api.Core.Clock import store_local_today
    from api.Modules.DayClose.Services.commission_dates import made_today
    if made_today(db, dept) and not _only_ones_money(db, dept, was.line):
        return
    store_id = int(dept.store_id)
    today = store_local_today(db, store_id)
    last = db.query(DepartmentPastLine).filter_by(
        store_id=store_id, department_id=int(dept.id),
    ).order_by(DepartmentPastLine.until.desc(), DepartmentPastLine.id.desc()).first()
    since = arrival(dept, last)
    until = today if was.is_line else today - timedelta(days=1)
    if since is not None and since > until:
        return
    codes = pos_codes_by_department(db, store_id).get(int(dept.id), [])
    db.add(DepartmentPastLine(
        store_id=store_id, department_id=int(dept.id),
        name=str(dept.name or ""), line=was.line, since=since, until=until,
        pos_codes=",".join(codes),
        department_type=str(dept.department_type or MERCHANDISE_TYPE),
        # 0: a person said none of it is kept (None: nobody said).
        commission_rate=dept.commission_rate if dept.commission_rate is not None
        else 0.0 if dept.kind_answered else None,
        is_negative_sales=bool(dept.is_negative_sales), effect=was.effect,
        discount_line=was.discount_line, refund_line=was.refund_line,
    ))
    db.flush()


def _apart_line(
    change: dict[str, Any], key: str, stored: str | None,
    targets: frozenset[str],
) -> str | None:
    """The discount or refund line a change asks for: not sent = as
    stored, None = left in the sales, else one of the store's lines."""
    if key not in change:
        return stored
    value = change[key]
    if value is None:
        return None
    if value not in targets:
        raise StoreBookError(f"Unknown daily book line {value!r}.")
    return str(value)


def _change_words(name: str, wanted: Target, before: Target) -> str:
    """One department's change, for the audit log."""
    parts: list[str] = []
    if (wanted.line, wanted.effect) != (before.line, before.effect):
        sign = "-" if wanted.effect == SUBTRACT and wanted.is_line else "+"
        parts.append(wanted.line + (f" ({sign})" if wanted.is_line else ""))
    if wanted.discount_line != before.discount_line:
        parts.append(f"discounts to {wanted.discount_line or 'sales'}")
    if wanted.refund_line != before.refund_line:
        parts.append(f"refunds to {wanted.refund_line or 'sales'}")
    return f"{name}: " + ", ".join(parts)


__all__ = [
    "ADD", "AccountDepartmentNotFound", "DepartmentAmounts", "FOLLOW_TYPE",
    "FUEL_LINE", "apart_effect", "day_mcm_is_net", "department_amounts",
    "mcm_reports_net", "target_columns",
    "MERCHANDISE", "MERCHANDISE_TYPE", "NONE", "NON_TAXABLE_LINE",
    "SUBTRACT", "TARGET_LINES", "TAXABLE_LINE", "TYPE_LINES", "Target",
    "WAITING", "stop_waiting", "waiting_departments", "wait_for_person",
    "type_places",
    "arrival", "remember_line", "store_targets",
    "default_target", "department_net_cents", "department_places", "overview", "save_changes",
    "splits_by_tax_report", "targets_for", "totalizer_sales_cents",
]
