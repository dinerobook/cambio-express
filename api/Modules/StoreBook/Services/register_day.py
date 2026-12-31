"""StoreBook — the register's day close on the daily book.

The register closes a business day by writing day reports (PosImport's
movement tables: TLM tax levels, MCM departments, FGM fuel, MSM
payment types and payouts). ``register_day`` reads them and says what
each line of the daily book should hold, or why the day cannot be
filled yet. It writes nothing. Two writers, both through
``apply_import``, so the register's figure is kept as each line's
original and a number a person typed is never replaced:
``take_register_days`` as the reports arrive, ``pull_register_day`` when
a person opens the day.

Opt-in per store (``REGISTER_DAY_FLAG``, off by default): nothing
changes for a store until it is switched on.

The rules, checked to the cent on three real days (5-7 Dec 2025):

* **Each department goes where the chart of accounts says**
  (``accounts.targets_for``): the store's own choice, else what the
  department's TYPE says. Never a department number: number 4 is
  money orders in one store and something else in the next. A line
  is the sum of the departments put on it, each added or subtracted.
* **Taxable and non taxable come from TLM** for every department left
  as ``merchandise``, never from MCM: one department sells taxed and
  untaxed items. A tax level that collected tax is taxed. The other
  levels hold the non-taxed merchandise AND everything that is not
  merchandise (fuel, lottery, money orders), so::

      taxable     = taxed levels   − departments put on Taxable by
                    hand, and merchandise departments set up as
                    taxable that were put on another line
      non taxable = untaxed levels − every other department that is
                    not ``merchandise``

  and the departments put on a line by hand are then added to it like
  any other. This keeps the Sales column equal to what the register
  sold wherever a department is put: a wrong choice moves money
  between two lines, it never adds or loses any. A store with no
  ``merchandise`` department left and one on Taxable or Non tax gets
  plain sums on both (``accounts.splits_by_tax_report``).
* **A department's figure is its net sale**, after discounts,
  promotions and refunds (``accounts.department_amounts``), the figure
  TLM agrees with. MCM ``SalesAmount`` is gross at Brew (Passport's
  "Calculate Net Sales" off) and net where a store has it on: the day's
  MSM totalizer tells the two apart (``accounts.mcm_reports_net``), so
  nothing is taken off twice.
* **A department's discounts and refunds may go to lines of their
  own** (owner, 2026-12-16): its sales line then gets the net less
  what was taken apart (``DepartmentAmounts.sales_line_cents``: both
  apart = gross), and its lines always add up to its net sale. A
  discount or refund line in Tenders is subtracted
  (``accounts.apart_effect``). For a ``merchandise`` department the
  amount taken apart is added back to its Taxable / Non tax side (by
  its ``is_taxable``), so the day's total stays the same. A department
  on no line, or a discount / refund line switched off, keeps them in
  its sales.
* **MCM lists only the departments that sold that day.** A line the
  store has a department on that sold nothing is a register line of
  $0.00; a line no department is on is not a register line at all.
* **All or nothing.** A department number the store has not set up
  could be lottery, fuel or merchandise, so the day stays unfilled
  until it is (``problem="departments"``).
* **MSM**: take ``payouts/total`` (the subtotal), never subtotal plus
  parts. The file gives payment types as numbers with no names, and
  the numbers are each store's own Passport setup: the store says what
  each is (``payment_types``, the Chart of accounts page). A card
  number is added to Cards, one paid at the pump to Gas POS cards;
  cash and "none" go on no line. Every store starts with the six usual
  numbers set up (owner, 2026-12-28); any other one nobody set is
  reported in ``unplaced`` and put on no line (never guessed, owner
  2026-12-15; the bell asks for it).
* **Payment lines are filled from the payment numbers and nothing
  else** (owner, 2026-12-25: "number se hi pharo"), as other back
  offices do. The register's own ``outsideFuelSales`` total is not
  read: it is fuel only, so a car wash paid at the pump left the day
  short by it, and a pump number put on Cards was counted twice. Its
  ``methodOfPaymentTotals / houseAccount`` rows are not read either:
  the same money again. All the numbers together are the sales plus the
  tax (three real days, to the cent).
* The register's expected cash is NOT written to Closing cash: that
  box is what a person counted.
* **The other day close figures** (``REGISTER_EXTRAS``: pay-ins, safe
  loan, safe drop, refunds, discounts, store coupons)
  fill their line only while the store has it switched on, as a plus
  figure whatever sign the register gives it. Refunds, discounts and
  coupons are already taken off Taxable / Non tax, so their lines are
  shown and never added into a total. Only safe loan, refunds and
  discounts had a figure on the three days checked.
* **A line the store switched off** (``lines.off_lines``) is never
  filled.
* **EBT, Loyalty rewards and House account** (owner, 2026-12-16, P9 /
  P7) take the payment numbers that are there, like Cards; each is a
  register line only once a number is placed on it.
* **Days before the switch** (owner, 2026-12-16, P16 part 2): a day
  before the store day the flag was first switched on
  (``StoreRegisterBookStart``) is treated as a store without the feed:
  no register figure, no red, no Use, never pulled
  (``register_day_open``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable, Literal

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.Billing.Services.feature_flags import opt_in_flag_enabled
from api.Modules.DayClose.Models import TAX_SPLIT_LINE, Department
from api.Modules.PosImport.Models import (
    PosFuelGradeMovement,
    PosJournalFile,
    PosMerchandiseCodeMovement,
    PosMerchandiseMap,
    PosMiscSummaryMovement,
    PosTaxLevelMovement,
)
from api.Modules.PosImport.Services.ingest import IMPORT_SOURCE
from api.Modules.PosImport.Services.movement import MOVEMENT_KIND
from api.Modules.PosImport.Services.movement_ingest import (
    day_report_rows,
    is_day_report,
    is_shift_report,
    msm_roles,
)
from api.Modules.StoreBook.Models import (
    LINE_LABELS, StoreDailyEntry, StoreDailyEntryOriginal,
    StoreRegisterBookStart,
)
from api.Modules.StoreBook.Services import (
    DayLockedError, StoreBookError, apply_import, entry_for_reading,
    entry_to_change, get_cents, get_or_create_entry, is_locked,
    money_originals, originals_for, typed_zeros,
)
from api.Modules.StoreBook.Services.accounts import (
    MERCHANDISE, MERCHANDISE_TYPE, NON_TAXABLE_LINE,
    NONE, TAXABLE_LINE, Target, apart_effect,
    department_amounts, mcm_reports_net, splits_by_tax_report,
    target_columns, targets_for, totalizer_sales_cents, type_places,
)
from api.Modules.StoreBook.Services.lines import off_lines
from api.Modules.StoreBook.Services.stand_ins import stand_ins_by_day
from api.Modules.StoreBook.Services.payment_types import (
    line_of, payment_places, place_of, placed_lines,
)

REGISTER_DAY_FLAG = "register_day_book"


# Why a day that has register data cannot be filled.
PROBLEM_WAITING = "waiting"          # a day report has not arrived yet
PROBLEM_SHIFTS = "shifts"            # only Shift Closes, no Store Close
PROBLEM_DEPARTMENTS = "departments"  # a department number is not set up
PROBLEM_TAX_SPLIT = "tax_split"      # non-merchandise sales were taxed


# Daily book line → the MSM rows that make it: (summary code, sub
# code, modifier). The first row found in a report is read; the figure
# goes on the line as a plus amount.
REGISTER_EXTRAS: dict[str, tuple[str, str, str | None]] = {
    "pay_ins": ("payins", "total", None),
    "safe_loan": ("safeLoan", "loan", None),
    "safe_drop": ("safeDrop", "total", None),
    "refunds": ("refunds", "total", None),
    "discounts": ("statistics", "discounts", None),
    "store_coupons": ("discount", "storeCoupons", None),
}


class RegisterDayNotReady(StoreBookError):
    """The register's figures for the day cannot be used (yet)."""


class RegisterDayBeforeStart(StoreBookError):
    """The day is before the register Daily book was switched on for
    the store: it stays as it was."""


@dataclass
class RegisterItem:
    """One thing the register reported that sits on no line."""
    # "line": a line that is switched off (``code`` its key).
    kind: Literal["department", "payment_type", "line"]
    code: str
    name: str
    amount_cents: int


@dataclass
class RegisterDay:
    """What the register's day close says about one business day."""
    has_data: bool = False
    ready: bool = False
    problem: str = ""
    # The register's own wall clock, as written in the reports.
    period_start: datetime | None = None
    period_end: datetime | None = None
    received_at: datetime | None = None
    # Daily book line → cents.
    values: dict[str, int] = field(default_factory=dict)
    # Department numbers that sold but are not set up (blocks the day).
    unmapped: list[RegisterItem] = field(default_factory=list)
    # Reported, but on no line: an unknown payment type, a department
    # whose type has no line of its own.
    unplaced: list[RegisterItem] = field(default_factory=list)
    # Money for a line the store switched off, by line: never put on a
    # new day (it is in ``unplaced`` too), kept on a day that has it
    # while the register still says the same (``_kept``).
    switched_off: dict[str, int] = field(default_factory=dict)
    # Built-in line -> the deleted field that is that line on this day
    # (``stand_ins``), and the line's figure by the key of that field:
    # shown under its box, never put in it.
    stands_in: dict[str, str] = field(default_factory=dict)
    beside: dict[str, int] = field(default_factory=dict)
    # Shown, never used (owner, 2026-12-15): Taxable and Non tax as the
    # merchandise departments add up, by their setup's ``is_taxable``.
    # The sheet keeps the tax report's split; the day page shows these
    # beside it on a button.
    department_split: dict[str, int] = field(default_factory=dict)
    # How many register closes (day periods) are filed under this day;
    # more than one is added together and flagged on the page.
    period_count: int = 0


def register_day_enabled(db: Session, store_id: int) -> bool:
    return opt_in_flag_enabled(db, store_id, REGISTER_DAY_FLAG)


def register_from_date(db: Session, store_id: int) -> date | None:
    """The store day the register Daily book was first switched on;
    None = no limit (no recorded switch)."""
    day: date | None = (
        db.query(StoreRegisterBookStart.from_date)
        .filter(StoreRegisterBookStart.store_id == store_id)
        .scalar()
    )
    return day


def before_register_start(db: Session, store_id: int, day: date) -> bool:
    """True for a day before the register Daily book was switched on
    for the store (P16 part 2): it stays as it was."""
    start = register_from_date(db, store_id)
    return start is not None and day < start


def register_day_open(db: Session, store_id: int, day: date) -> bool:
    """Whether the register's day close takes part in this day: the
    feed is on for the store and the day is not before it was switched
    on. Everything that shows, compares or pulls register figures for
    a day asks this."""
    return (
        register_day_enabled(db, store_id)
        and not before_register_start(db, store_id, day)
    )


def record_register_start(
    db: Session, store_id: int, day: date, *, user_id: int | None,
) -> bool:
    """Note ``day`` (the store's today) as the day the register Daily
    book was switched on, when no date is held yet: switching it off
    and on again keeps the first. True when a row was written. The
    caller commits (the superadmin's switch, audited there)."""
    if register_from_date(db, store_id) is not None:
        return False
    db.add(StoreRegisterBookStart(
        store_id=store_id, from_date=day, created_by=user_id,
    ))
    db.flush()
    return True


def _departments_by_number(
    db: Session, store_id: int,
) -> dict[str, Department]:
    """Also one the store switched off while that was possible (before
    2026-12-10): it is deleted, and its number is asked for as "not set
    up" (DayClose ``missing_numbers``), but until somebody answers its
    sales stay on the line they were on, so no day stops filling."""
    rows = (
        db.query(PosMerchandiseMap.merchandise_code, Department)
        .join(Department, Department.id == PosMerchandiseMap.department_id)
        .filter(
            PosMerchandiseMap.store_id == store_id,
            Department.store_id == store_id,
        )
        .all()
    )
    return {str(code): dept for code, dept in rows}


def _period(rows: list[Any]) -> tuple[datetime | None, datetime | None]:
    starts = [datetime.combine(r.begin_date, r.begin_time) for r in rows]
    ends = [
        datetime.combine(r.end_date or r.begin_date, r.end_time or r.begin_time)
        for r in rows
    ]
    return (min(starts) if starts else None, max(ends) if ends else None)


def _by_report(rows: list[Any]) -> list[list[Any]]:
    """Rows grouped by the report they came from, in report order."""
    groups: dict[tuple[Any, Any], list[Any]] = {}
    for r in rows:
        groups.setdefault((r.begin_date, r.begin_time), []).append(r)
    return list(groups.values())


def _payouts_cents(report: list[Any]) -> int:
    """The report's payouts, as the register signs them (negative).
    The subtotal row when there is one, else every row that is not a
    part of one: never a subtotal plus its parts."""
    rows = [r for r in report if r.summary_code == "payouts"]
    for r in rows:
        if r.summary_sub_code == "total" and r.summary_sub_code_modifier is None:
            return int(r.summary_amount_cents or 0)
    return sum(
        int(r.summary_amount_cents or 0)
        for r, role in zip(rows, msm_roles(rows))
        if role != "part"
    )


def _extra_cents(report: list[Any], code: tuple[str, str, str | None]) -> int:
    """One ``REGISTER_EXTRAS`` figure of a report, as a plus amount.
    The register repeats some rows, so the first one is read."""
    summary, sub, modifier = code
    for r in report:
        if (
            r.summary_code == summary and r.summary_sub_code == sub
            and r.summary_sub_code_modifier == modifier
        ):
            return abs(int(r.summary_amount_cents or 0))
    return 0


def _payment_types(report: list[Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in report:
        if r.summary_code == "sales" and r.summary_sub_code == "MOP":
            code = str(r.summary_sub_code_modifier or "").strip()
            out[code] = out.get(code, 0) + int(r.summary_amount_cents or 0)
    return out


def register_lines(db: Session, store_id: int) -> list[str]:
    """The lines the register fills for this store, filled or not on a
    given day: the day page shows the register's figure under each one
    (0.00 when nothing came) and nothing under the rest (Opening
    balance, Closing cash, a line of the store's own with no
    department on it). Mirrors what ``register_day`` writes."""
    departments = _departments_by_number(db, store_id)
    targets = list(targets_for(db, store_id, departments.values()).values())
    lines = {
        "sales_tax", "paid_out_purchases",
        *REGISTER_EXTRAS, *placed_lines(payment_places(db, store_id)),
    }
    if splits_by_tax_report(targets):
        lines |= {TAXABLE_LINE, NON_TAXABLE_LINE}
    lines |= {t.line for t in targets if t.is_line}
    lines |= {
        line for t in targets if t.line != NONE
        for line in (t.discount_line, t.refund_line) if line
    }
    return sorted(lines - off_lines(db, store_id))


def _apart_lines(
    target: Target, off: set[str],
) -> tuple[str | None, str | None]:
    """The discount and refund lines a department's figures go to on
    the day: none for a department on no line (all of it is unplaced),
    and a line the store switched off keeps them in the sales, so no
    money is lost."""
    if target.line == NONE:
        return None, None
    def usable(line: str | None) -> str | None:
        return line if line and line not in off else None
    return usable(target.discount_line), usable(target.refund_line)


def _only_shift_closes(db: Session, store_id: int, day: date) -> bool:
    """A day with no Store Close whose sales reports came as Shift
    Closes: the day is still open, or Passport was set to send the
    shifts alone (its Documents tab ticks the two separately). Shifts
    are never added up into a day; the page says what is missing."""
    return any(
        db.query(model.id).filter(
            model.store_id == store_id, model.book_date == day,
            is_shift_report(model),
        ).first() is not None
        for model in (
            PosMerchandiseCodeMovement, PosMiscSummaryMovement,
            PosTaxLevelMovement, PosFuelGradeMovement,
        )
    )


def register_day(db: Session, store_id: int, day: date) -> RegisterDay:
    """What the register's day reports say the daily book should hold
    for ``day``. A pure read."""
    tlm = day_report_rows(db, PosTaxLevelMovement, store_id, day)
    mcm = day_report_rows(db, PosMerchandiseCodeMovement, store_id, day)
    msm = day_report_rows(db, PosMiscSummaryMovement, store_id, day)
    fgm = day_report_rows(db, PosFuelGradeMovement, store_id, day)
    out = RegisterDay()
    if not (tlm or mcm or msm or fgm):
        if _only_shift_closes(db, store_id, day):
            out.problem = PROBLEM_SHIFTS
        return out
    out.has_data = True
    out.period_start, out.period_end = _period([*tlm, *mcm, *msm, *fgm])
    reports = [*tlm, *mcm, *msm, *fgm]
    # The files these rows came from (the day is the books' day, which
    # need not be the files' BusinessDate).
    out.received_at = (
        db.query(func.max(PosJournalFile.received_at))
        .filter(
            PosJournalFile.store_id == store_id,
            PosJournalFile.event_kind == MOVEMENT_KIND,
            PosJournalFile.filename.in_({str(r.source_file) for r in reports}),
        )
        .scalar()
    )
    # More than one register close filed under this day (a skipped
    # close, then two in one day): their figures are added together
    # and the page says so.
    out.period_count = len({(r.begin_date, r.begin_time) for r in reports})
    if not _every_close_whole(tlm, mcm, msm, fgm):
        out.problem = PROBLEM_WAITING
        return out

    departments = _departments_by_number(db, store_id)
    targets = targets_for(db, store_id, departments.values())
    places = type_places(db)
    store_targets = list(targets.values())
    off = off_lines(db, store_id)
    columns = target_columns(db, store_id)
    # Is the day's SalesAmount gross or net? (Passport's setting.)
    net_mcm = mcm_reports_net(mcm, msm)

    # ── Departments ─────────────────────────────────────────
    # What each line gets from the departments put on it, and what
    # those departments take out of the tax report's two totals.
    line_cents: dict[str, int] = {}
    # What the departments put on a line take out of the tax report's
    # two totals (see ``_out_of_taxed``).
    out_of_taxed = 0
    out_of_untaxed = 0
    split = {TAXABLE_LINE: 0, NON_TAXABLE_LINE: 0}
    # What merchandise departments took apart to lines of their own,
    # added back to their side of the tax report (which is net).
    added_back = {TAXABLE_LINE: 0, NON_TAXABLE_LINE: 0}
    for r in mcm:
        code = str(r.merchandise_code)
        dept = departments.get(code)
        if dept is None:
            cents = int(r.sales_amount_cents or 0)
            if cents:
                out.unmapped.append(RegisterItem(
                    kind="department", code=code,
                    name=str(r.description or ""), amount_cents=cents,
                ))
            continue
        target = targets[int(dept.id)]
        amounts = department_amounts(r, net_mcm=net_mcm)
        cents = amounts.net_cents
        discount_line, refund_line = _apart_lines(target, off)
        sales_cents = amounts.sales_line_cents(
            discount_apart=discount_line is not None,
            refund_apart=refund_line is not None,
        )
        for apart_line, apart_cents in (
            (discount_line, amounts.discount_cents),
            (refund_line, amounts.refund_cents),
        ):
            if apart_line is not None:
                line_cents[apart_line] = (
                    line_cents.get(apart_line, 0)
                    + apart_effect(apart_line, columns) * apart_cents
                )
        if target.line == MERCHANDISE:
            side = TAXABLE_LINE if dept.is_taxable else NON_TAXABLE_LINE
            split[side] += sales_cents
            added_back[side] += sales_cents - cents
            continue
        if _out_of_taxed(dept, target.line, places):
            out_of_taxed += cents
        else:
            out_of_untaxed += cents
        if target.line == NONE:
            if cents:
                out.unplaced.append(RegisterItem(
                    kind="department", code=code, name=str(dept.name or ""),
                    amount_cents=cents,
                ))
            continue
        line_cents[target.line] = (
            line_cents.get(target.line, 0) + target.effect * sales_cents
        )
    if out.unmapped:
        out.problem = PROBLEM_DEPARTMENTS
        return out

    # ── Taxable / non taxable / tax (TLM) ───────────────────
    values: dict[str, int] = {}
    if splits_by_tax_report(store_targets):
        taxed = sum(
            int(r.taxable_sales_amount_cents or 0) for r in tlm
            if int(r.tax_collected_amount_cents or 0) != 0
        )
        untaxed = sum(
            int(r.taxable_sales_amount_cents or 0) for r in tlm
            if int(r.tax_collected_amount_cents or 0) == 0
        )
        taxable = taxed - out_of_taxed + added_back[TAXABLE_LINE]
        non_taxable = untaxed - out_of_untaxed + added_back[NON_TAXABLE_LINE]
        if non_taxable < 0 or taxable < 0:
            # A department put on another line sits in a level the
            # split takes it out of: fuel, lottery or a service in a
            # taxed level, a department set up as taxable that was not
            # taxed, or more put on Taxable than was taxed. The split
            # does not hold for this store as it is set up.
            out.problem = PROBLEM_TAX_SPLIT
            return out
        values[TAXABLE_LINE] = taxable
        values[NON_TAXABLE_LINE] = non_taxable
        out.department_split = split
    values["sales_tax"] = sum(
        int(r.tax_collected_amount_cents or 0) for r in tlm
    )

    # ── Lines by department ─────────────────────────────────
    # A line is the register's when the store has a department on
    # it, whether or not it sold today.
    for target in store_targets:
        if target.is_line:
            values.setdefault(target.line, 0)
        for apart in _apart_lines(target, off):
            if apart is not None:
                values.setdefault(apart, 0)
    for line, cents in line_cents.items():
        values[line] = values.get(line, 0) + cents

    # ── Payouts and payment types (MSM) ─────────────────────
    payouts = 0
    payments: dict[str, int] = {}
    places = payment_places(db, store_id)
    by_number = placed_lines(places)
    extras = {line: 0 for line in REGISTER_EXTRAS if line not in off}
    for report in _by_report(msm):
        payouts += _payouts_cents(report)
        for line in extras:
            extras[line] += _extra_cents(report, REGISTER_EXTRAS[line])
        for code, cents in _payment_types(report).items():
            payments[code] = payments.get(code, 0) + cents
    # Added to the line, never put over it: a department may have
    # been put on one of these lines too.
    values["paid_out_purchases"] = values.get("paid_out_purchases", 0) - payouts
    # Cards, Gas POS cards, EBT, a line of its own...: the numbers
    # placed on each. The two card lines are always the register's; the
    # others once a number is on them.
    for line in by_number:
        values[line] = values.get(line, 0)
    for code, cents in payments.items():
        line = line_of(code, places)
        if line is not None:
            values[line] = values.get(line, 0) + cents
    for code in sorted(payments, key=lambda c: (len(c), c)):
        cents = payments[code]
        if cents and place_of(code, places) is None:
            out.unplaced.append(RegisterItem(
                kind="payment_type", code=code, name="", amount_cents=cents,
            ))

    for line, cents in extras.items():
        values[line] = values.get(line, 0) + cents

    # Nor one a deleted field is on this day: the figure is beside that,
    # where the register has none of its own for it (a department is still
    # on it). With a figure for each, it says itself that they are two.
    for line, mine in stand_ins_by_day(
        db, store_id, day, day,
    ).get(day, {}).items():
        its_own = values.get(mine)
        if its_own and values.get(line):
            continue
        out.stands_in[line] = mine
        cents = values.pop(line, None)
        if cents is not None and not its_own:
            out.beside[mine] = cents
    # A line the store switched off is never filled; its money is named.
    out.switched_off = {k: v for k, v in values.items() if k in off}
    out.unplaced += [
        RegisterItem(
            kind="line", code=line, name=LINE_LABELS[line],
            amount_cents=cents,
        )
        for line, cents in out.switched_off.items() if cents
    ]
    out.values = {
        k: v for k, v in values.items() if k not in out.switched_off
    }
    out.ready = True
    return out


def _every_close_whole(
    tlm: list[Any], mcm: list[Any], msm: list[Any], fgm: list[Any],
) -> bool:
    """Whether every close filed under the day has its tax, department
    and summary report (a close's files all carry its begin time). A
    second close that is half here would put half its money on the day.
    A close that sold nothing has only its summary: Passport names the
    departments that sold."""
    def closes(rows: list[Any]) -> dict[tuple[Any, Any], list[Any]]:
        out: dict[tuple[Any, Any], list[Any]] = {}
        for r in rows:
            out.setdefault((r.begin_date, r.begin_time), []).append(r)
        return out

    taxes, sold, summaries = closes(tlm), closes(mcm), closes(msm)
    if not sold:
        return False
    return all(
        key in summaries and (
            (key in taxes and key in sold)
            or totalizer_sales_cents(summaries[key]) == 0
        )
        for key in {*taxes, *sold, *summaries, *closes(fgm)}
    )


def _out_of_taxed(dept: Department, line: str, places: dict[str, str]) -> bool:
    """Whether a department put on ``line`` comes out of the tax
    report's TAXED total (else its untaxed total).

    Put on Taxable by hand: taxed, the store said so. A merchandise
    department put anywhere else (a line of the store's own, say):
    what its department setup says, ``is_taxable``. Everything else
    (fuel, lottery, money orders, fees) sits in the untaxed levels,
    as checked on three real days."""
    if line == TAXABLE_LINE:
        return True
    kind = str(dept.department_type or MERCHANDISE_TYPE)
    return places.get(kind) == TAX_SPLIT_LINE and bool(dept.is_taxable)


def is_pending(entry: StoreDailyEntry, figures: RegisterDay) -> bool:
    """True when the register has figures the sheet has not taken: a
    day never pulled, a line whose figure is not the one recorded (a
    report the register sent again, a department put on another line),
    a box left empty, or a line it filled and no longer does (``_kept``
    says which keep their money). On a day it filled, 0 is no news, on a
    line that came since or on one that is gone (a number or department
    put on it or taken off later): such a day, a locked one too, has
    nothing to take."""
    if not figures.ready:
        return False
    if not any(row.source == IMPORT_SOURCE for row in entry.originals):
        return bool(figures.values)
    recorded = originals_for(entry)
    if any(
        recorded.get(line, 0) != cents
        for line, cents in figures.values.items()
    ):
        return True
    zeros = typed_zeros(entry)
    if any(
        cents and line not in zeros and not get_cents(entry, line)
        for line, cents in figures.values.items()
    ):
        return True
    kept = _kept(entry, figures)
    return any(
        row.source == IMPORT_SOURCE
        and row.amount_cents and row.field_key not in figures.values
        and row.field_key not in kept
        and row.field_key not in figures.stands_in
        for row in money_originals(entry)
    )


def _kept(entry: StoreDailyEntry, figures: RegisterDay) -> set[str]:
    """The lines a filled day keeps only because the store switched them
    off since. Not one whose figure the register sent again changed: its
    money may be on another line now, and would be on both. Nor one of
    ``REGISTER_EXTRAS``: switched off, it is out of this store's count
    (a safe loan where drawer and safe are counted together), so the
    next take empties the box the register filled."""
    recorded = originals_for(entry)
    return {
        line for line, cents in figures.switched_off.items()
        if recorded.get(line) == cents
    }


def pull_register_day(db: Session, entry: StoreDailyEntry) -> None:
    """Take the register's figures onto the sheet.

    A person asked for this (opening the day, or the Refresh
    button), so a locked day refuses it like any other edit. Empty
    boxes are filled, a box somebody typed in keeps its number and
    shows the register's beside it. The caller commits.
    """
    if is_locked(entry):
        raise DayLockedError(
            "This day is locked. Unlock it before making changes.",
        )
    if before_register_start(db, int(entry.store_id), entry.entry_date):
        raise RegisterDayBeforeStart(
            "This day is before the register Daily book was switched on, "
            "so it stays as it was.",
        )
    figures = register_day(db, int(entry.store_id), entry.entry_date)
    if not figures.ready:
        raise RegisterDayNotReady(
            "The register's day close for this day is not ready to use.",
        )
    _take(db, entry, figures)


def _take(db: Session, entry: StoreDailyEntry, figures: RegisterDay) -> None:
    """A deleted field that held the register's own figure lets go of it
    here, and the day has the built-in line again: that one takes its
    figure at once."""
    apply_import(
        db, entry, figures.values, source=IMPORT_SOURCE,
        complete=True, keep=_kept(entry, figures),
    )
    if not all(get_cents(entry, mine) for mine in figures.stands_in.values()):
        _take(
            db, entry,
            register_day(db, int(entry.store_id), entry.entry_date))


def figures_shown(db: Session, entry: StoreDailyEntry) -> RegisterDay | None:
    """The register's day beside the sheet. None for a store without the
    register feed, and for a day before it was switched on: no register
    figure is shown (P16 part 2), whatever an earlier pull left."""
    store_id, day = int(entry.store_id), entry.entry_date
    if not register_day_open(db, store_id, day):
        return None
    return register_day(db, store_id, day)


# How far back an answer given today (a department number, In or Out, a
# payment type) fills the days that waited for it. Older ones fill when
# they are opened.
TAKE_DAYS = 31


def take_register_days(
    db: Session, store_id: int, days: Iterable[date] | None = None,
) -> list[date]:
    """Fill the empty boxes of these days from the register without
    anybody opening them, so the Dashboard and the Retail P&L never miss
    a day's sales because one box was typed or the page was not looked
    at (owner, 2026-12-24). ``days`` None = the newest ``TAKE_DAYS`` the
    register sent and the sheet never took. A typed number stays, a
    locked day and one not ready are left alone. Returns the days
    filled; the caller audits them and commits."""
    if not register_day_enabled(db, store_id):
        return []
    first = register_from_date(db, store_id)
    wanted = _days_not_taken(db, store_id) if days is None else days
    taken: list[date] = []
    for day in sorted(set(wanted)):
        if first is not None and day < first:
            continue
        stored = entry_to_change(db, store_id, day)
        if stored is not None and is_locked(stored):
            continue
        figures = register_day(db, store_id, day)
        if not figures.ready or not is_pending(
            stored or entry_for_reading(db, store_id, day), figures,
        ):
            continue
        _take(db, stored or get_or_create_entry(db, store_id, day), figures)
        taken.append(day)
    return taken


def filled_words(day: date) -> str:
    """What the audit log says of a day ``take_register_days`` filled."""
    return (
        "the register's day close filled the empty boxes of the daily "
        f"book for {day}"
    )


def fill_for_person(
    db: Session, claims: dict[str, Any], store_id: int,
    days: Iterable[date] | None = None,
) -> None:
    """``take_register_days`` because of an answer a person gave: the
    log names them on every day it filled. The caller commits."""
    from api.Core.Audit import audit_operator
    for day in take_register_days(db, store_id, days):
        audit_operator(
            db, claims, target_type="store_daily_entry", action="update",
            target_id=day.isoformat(), summary=filled_words(day),
        )


def register_report_days(
    db: Session, store_id: int, *, filename: str | None = None,
) -> list[date]:
    """The books' days the register sent a day close for, newest first:
    those of one file, or the newest ``TAKE_DAYS``."""
    if filename is not None:
        return sorted({
            day
            for model in (
                PosTaxLevelMovement, PosMerchandiseCodeMovement,
                PosMiscSummaryMovement, PosFuelGradeMovement,
            )
            for (day,) in db.query(model.book_date).filter(
                model.store_id == store_id, model.source_file == filename,
                is_day_report(model),
            ).distinct()
            if day is not None
        }, reverse=True)
    model = PosMiscSummaryMovement
    return [
        day for (day,) in db.query(model.book_date).filter(
            model.store_id == store_id, model.book_date.isnot(None),
            is_day_report(model),
        ).distinct().order_by(model.book_date.desc()).limit(TAKE_DAYS)
    ]


def _days_not_taken(db: Session, store_id: int) -> list[date]:
    days = register_report_days(db, store_id)
    if not days:
        return []
    done = {
        day for (day,) in db.query(StoreDailyEntry.entry_date)
        .join(StoreDailyEntryOriginal)
        .filter(
            StoreDailyEntry.store_id == store_id,
            StoreDailyEntry.entry_date.in_(days),
            StoreDailyEntryOriginal.source == IMPORT_SOURCE,
        ).distinct()
    }
    return [d for d in days if d not in done]


__all__ = [
    "PROBLEM_DEPARTMENTS", "PROBLEM_SHIFTS",
    "PROBLEM_TAX_SPLIT", "PROBLEM_WAITING", "REGISTER_DAY_FLAG",
    "REGISTER_EXTRAS",
    "RegisterDay", "RegisterDayBeforeStart", "RegisterDayNotReady",
    "RegisterItem", "register_report_days",
    "fill_for_person", "filled_words", "take_register_days",
    "before_register_start", "figures_shown", "is_pending",
    "pull_register_day", "record_register_start", "register_day",
    "register_day_enabled", "register_day_open", "register_from_date",
]
