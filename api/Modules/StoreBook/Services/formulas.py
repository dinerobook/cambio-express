"""StoreBook — the chart of accounts' worked-out lines.

Phase 3 of the owner's retail accounting engine (2026-12-10). Every
Daily book line is an account with a CODE (a built-in line's key in
capitals, ``TAXABLE_SALES``; a store's own line its own,
``LOTTERY_SALES``). A store's own line takes its figure from one of
three places (``StoreBookLine.source``):

* ``entry``: typed, or the departments put on it (the register);
* ``formula``: worked out from other lines;
* ``carry``: another line's figure on the store's previous day (an
  opening check that is yesterday's closing check).

**A formula** is ``+ - * / ( )`` (``×`` and ``÷`` read the same) over:

* account codes: ``TAXABLE_SALES + NON_TAXABLE_SALES``;
* ``SUM_SECTION(IN)`` / ``SUM_SECTION(OUT)`` / ``SUM_SECTION(DEPOSIT)``:
  the column's lines that count in its total (Sales, Tenders, Deposit &
  Balance), the line itself never included;
* settings, never typed rates (owner, 2026-12-10): ``SALES_TAX_RATE``
  (the store's sales tax rate, Store info) and ``COMMISSION(<type>)``
  (the percent on the store's own departments of the type). Both
  are fractions: ``TAXABLE_SALES * SALES_TAX_RATE``;
* plain numbers, for what no setting holds (``* 100`` for a percent).

A formula reads figures in dollars (``Cash Purchases / Taxable * 100`` is
a percent); its result is rounded half up to the cent and stored as
cents like every figure. A division by zero is 0. Formulas are worked out in the order they need
each other; a loop (A uses B, B uses A, or a line in a column's total
that adds up that column) is refused when the line is saved.

**Worked-out figures are never stored.** They are worked out each time
a day is read (``worked_day``): what the page shows, the column totals
and the month page all come from the same call, and nothing a person
typed is touched. A worked line cannot be typed in, and the register
never fills one.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import cast

from sqlalchemy import or_
from sqlalchemy.orm import Session

from api.Modules.StoreBook.Models import (
    BUILTIN_CATEGORY, BUILTIN_CODES, FIELD_COLUMN,
    NOT_IN_TOTAL_FIELDS, WORKED_SOURCES,
    StoreBookLine, StoreDailyEntry, line_key,
)
from api.Modules.StoreBook.Services import StoreBookError, get_cents
from api.Modules.StoreBook.Services.cash_purchases import made_by_invoices

CODE_MAX = 30
CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,29}$")
FORMULA_MAX = 500
# Words a formula keeps for itself: never an account's code.
RESERVED: frozenset[str] = frozenset({
    "SUM_SECTION", "COMMISSION", "SALES_TAX_RATE",
    "IN", "OUT", "DEPOSIT", "HIDDEN",
})
# ``SUM_SECTION(...)`` → the Daily book column.
SECTION_COLUMNS: dict[str, str] = {
    "IN": "sales", "OUT": "tenders", "DEPOSIT": "deposit",
}


class FormulaError(StoreBookError):
    """A formula that cannot be worked out: says why, in words."""


# ── Codes ──────────────────────────────────────────────────────


def code_from(name: str) -> str:
    """A code made from a line's name: ``Lotto payout`` →
    ``LOTTO_PAYOUT``."""
    code = re.sub(r"[^A-Z0-9]+", "_", str(name or "").upper()).strip("_")
    if not code:
        code = "LINE"
    if not code[0].isalpha():
        code = f"L_{code}"
    return code[:CODE_MAX]


def clean_code(raw: str) -> str:
    """What a person typed as a code, in the form codes take: capitals,
    spaces as ``_``. Raises when it still is not one."""
    code = re.sub(r"\s+", "_", str(raw or "").strip()).upper()
    if not CODE_PATTERN.match(code):
        raise FormulaError(
            "A code starts with a letter and has only letters, digits and _ "
            f"(at most {CODE_MAX}).",
        )
    if code in RESERVED:
        raise FormulaError(f"{code} is a word formulas use; pick another code.")
    if code in BUILTIN_CODES.values():
        raise FormulaError(f"{code} is a built-in line's code.")
    return code


def free_code(taken: set[str], name: str) -> str:
    """A code made from ``name`` that nothing in ``taken`` has."""
    base = code_from(name)
    candidate, n = base, 2
    while (
        candidate in taken or candidate in RESERVED
        or candidate in BUILTIN_CODES.values()
    ):
        suffix = f"_{n}"
        candidate = base[: CODE_MAX - len(suffix)] + suffix
        n += 1
    return candidate


# ── Parsing ────────────────────────────────────────────────────

# A parsed formula: nested tuples.
#   ("num", Decimal) ("acct", CODE) ("sum", column) ("comm", type_key)
#   ("rate",) ("neg", node) ("bin", op, left, right)
Node = tuple


_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?|\.\d+)|([A-Za-z_][A-Za-z0-9_]*)|(.))")
_OPS = {"+": "+", "-": "-", "*": "*", "/": "/", "×": "*", "÷": "/",
        "(": "(", ")": ")", "−": "-", "x": "*"}


def _tokens(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    pos = 0
    text = str(text or "")
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if m is None or m.end() == pos:
            break
        pos = m.end()
        number, name, other = m.groups()
        if number is not None:
            out.append(("num", number))
        elif name is not None:
            out.append(("name", name))
        elif other is not None and other.strip():
            if other not in _OPS:
                raise FormulaError(f"A formula cannot use {other!r}.")
            out.append(("op", _OPS[other]))
    return out


class _Parser:
    def __init__(self, text: str) -> None:
        self.toks = _tokens(text)
        self.i = 0

    def peek(self) -> tuple[str, str] | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise FormulaError("The formula ends too early.")
        self.i += 1
        return tok

    def expect(self, op: str) -> None:
        tok = self.take()
        if tok != ("op", op):
            raise FormulaError(f"Expected {op!r} in the formula.")

    def parse(self) -> Node:
        if not self.toks:
            raise FormulaError("A formula line needs a formula.")
        node = self.expr()
        if self.peek() is not None:
            raise FormulaError(f"Unexpected {self.toks[self.i][1]!r} in the formula.")
        return node

    def expr(self) -> Node:
        node = self.term()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            node = ("bin", op, node, self.term())
        return node

    def term(self) -> Node:
        node = self.factor()
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            node = ("bin", op, node, self.factor())
        return node

    def factor(self) -> Node:
        kind, text = self.take()
        if kind == "num":
            return ("num", Decimal(text))
        if kind == "op" and text == "-":
            return ("neg", self.factor())
        if kind == "op" and text == "(":
            node = self.expr()
            self.expect(")")
            return node
        if kind == "name":
            word = text.upper()
            if word == "SUM_SECTION":
                self.expect("(")
                arg = self.take()
                section = arg[1].upper() if arg[0] == "name" else ""
                if section not in SECTION_COLUMNS:
                    raise FormulaError("SUM_SECTION takes IN, OUT or DEPOSIT.")
                self.expect(")")
                return ("sum", SECTION_COLUMNS[section])
            if word == "COMMISSION":
                self.expect("(")
                # A type's key may start with a digit (3rd_party_cards),
                # which reads as a number and a name.
                word, named = "", False
                while (tok := self.peek()) and tok[0] in ("name", "num"):
                    named = named or tok[0] == "name"
                    word += self.take()[1]
                if not named:
                    raise FormulaError("COMMISSION takes a department type.")
                self.expect(")")
                return ("comm", word.lower())
            if word == "SALES_TAX_RATE":
                return ("rate",)
            if word in RESERVED:
                raise FormulaError(f"{word} cannot stand on its own.")
            return ("acct", word)
        raise FormulaError(f"Unexpected {text!r} in the formula.")


def parse(text: str) -> Node:
    if len(str(text or "")) > FORMULA_MAX:
        raise FormulaError(f"A formula is at most {FORMULA_MAX} characters.")
    try:
        return _Parser(text).parse()
    except RecursionError:
        raise FormulaError("The formula has too many brackets.") from None


def _walk(node: Node, kind: str) -> set[str]:
    if node[0] == kind:
        return {node[1]}
    found: set[str] = set()
    for part in node[1:]:
        if isinstance(part, tuple):
            found |= _walk(part, kind)
    return found


def codes_in(node: Node) -> set[str]:
    return _walk(node, "acct")


def sections_in(node: Node) -> set[str]:
    return _walk(node, "sum")


def types_in(node: Node) -> set[str]:
    return _walk(node, "comm")


def mentions(text: str | None) -> set[str]:
    """The codes a stored formula names; none when it no longer reads."""
    try:
        return codes_in(parse(text or ""))
    except FormulaError:
        return set()


# ── A store's chart ────────────────────────────────────────────


@dataclass
class Account:
    key: str
    code: str
    name: str
    column: str
    in_total: bool
    source: str = "entry"
    formula: str | None = None
    carry_from: str | None = None
    tree: Node | None = None
    # What kind of money it holds, for the Retail P&L.
    category: str = ""
    # A worked-out line the store switched off: other formulas may still
    # name it, but it counts nowhere itself.
    off: bool = False


@dataclass
class Chart:
    accounts: list[Account]
    by_code: dict[str, Account] = field(default_factory=dict)
    # Formula accounts, in the order they are worked out.
    order: list[Account] = field(default_factory=list)

    @property
    def worked(self) -> list[Account]:
        return [a for a in self.accounts if a.source in WORKED_SOURCES]


def builtin_accounts() -> list[Account]:
    from api.Modules.StoreBook.Models import FIELD_GROUPS
    return [
        Account(
            key=f["key"], code=BUILTIN_CODES[f["key"]], name=f["label"],
            column=FIELD_COLUMN[f["key"]],
            in_total=f["key"] not in NOT_IN_TOTAL_FIELDS,
            category=BUILTIN_CATEGORY.get(f["key"], ""),
        )
        for column in FIELD_GROUPS
        for section in column["sections"]
        for f in section["fields"]
    ]


def account_of(
    line: StoreBookLine, by_type: dict[str, str] | None = None,
) -> Account:
    from api.Modules.StoreBook.Services.type_lines import line_category
    return Account(
        key=line_key(int(line.id)), code=str(line.code or ""),
        name=str(line.name or ""), column=str(line.column or ""),
        in_total=bool(line.in_total if line.in_total is not None else True),
        source=str(line.source or "entry"), formula=line.formula,
        carry_from=line.carry_from,
        category=line_category(line, by_type or {}),
        off=bool(line.hidden) and str(line.source or "entry") in WORKED_SOURCES,
    )


def store_accounts(db: Session, store_id: int) -> list[Account]:
    own = (
        db.query(StoreBookLine)
        .filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
        )
        .order_by(StoreBookLine.sort_order, StoreBookLine.id)
        .all()
    )
    from api.Modules.StoreBook.Services.type_lines import type_categories
    by_type = type_categories(db) if own else {}
    return [*builtin_accounts(), *(account_of(line, by_type) for line in own)]


def build_chart(
    accounts: list[Account], *, type_keys: set[str] | None = None,
    strict: bool = True, only: str | None = None,
) -> Chart:
    """Read every formula, check what it names and put them in the
    order they are worked out. ``strict`` raises on the first problem
    (saving a line); otherwise a formula that no longer reads is left
    out and works out to nothing (reading a day). ``only`` keeps the
    raising to the line being saved: another line that stopped reading
    must not block it."""
    def raises(*found: Account) -> bool:
        return strict and (only is None or any(a.key == only for a in found))

    chart = Chart(accounts=accounts)
    chart.by_code = {a.code: a for a in accounts if a.code}
    formulas: list[Account] = []
    for account in accounts:
        try:
            if account.source == "formula":
                account.tree = parse(account.formula or "")
                unknown = sorted(codes_in(account.tree) - set(chart.by_code))
                if unknown:
                    raise FormulaError(
                        f"{account.name}: no line has the code {unknown[0]}.",
                    )
                if account.code in codes_in(account.tree):
                    raise FormulaError(f"{account.name} cannot use itself.")
                if type_keys is not None:
                    missing = sorted(types_in(account.tree) - type_keys)
                    if missing:
                        raise FormulaError(
                            f"{account.name}: there is no department type "
                            f"{missing[0]!r}.",
                        )
                formulas.append(account)
            elif account.source == "carry":
                source = chart.by_code.get(str(account.carry_from or ""))
                if source is None:
                    raise FormulaError(
                        f"{account.name}: pick the line it carries forward.",
                    )
                if source.source != "entry":
                    raise FormulaError(
                        f"{account.name}: a line can only carry forward a "
                        "typed or register line.",
                    )
        except FormulaError:
            if raises(account):
                raise
            account.tree = None
    formulas = [a for a in formulas if a.tree is not None]
    chart.order = _in_order(chart, formulas, raises=raises)
    return chart


def _needs(chart: Chart, account: Account) -> set[str]:
    """The formula lines ``account`` needs worked out first (codes)."""
    assert account.tree is not None
    needs = {
        code for code in codes_in(account.tree)
        if chart.by_code[code].source == "formula"
    }
    for column in sections_in(account.tree):
        if account.column == column and account.in_total:
            raise FormulaError(
                f"{account.name} counts in the column it adds up. Untick "
                "\"Count in the column total\" or move it to another column.",
            )
        needs |= {
            a.code for a in chart.accounts
            if a.source == "formula" and a.column == column and a.in_total
            and a.code != account.code
        }
    return needs


def _in_order(
    chart: Chart, formulas: list[Account], *, raises: Callable[..., bool],
) -> list[Account]:
    needs: dict[str, set[str]] = {}
    for account in formulas:
        try:
            needs[account.code] = _needs(chart, account)
        except FormulaError:
            if raises(account):
                raise
            account.tree = None
    live = {a.code: a for a in formulas if a.tree is not None}
    order: list[Account] = []
    done: set[str] = set()
    pending = dict(live)
    while pending:
        ready = [
            code for code in pending
            if needs.get(code, set()) & set(live) <= done
        ]
        if not ready:
            names = ", ".join(sorted(pending[c].name for c in pending))
            if raises(*pending.values()):
                raise FormulaError(f"These formulas use each other: {names}.")
            for code in pending:
                pending[code].tree = None
            break
        for code in ready:
            order.append(pending.pop(code))
            done.add(code)
    return order


# ── Working a day out ──────────────────────────────────────────


@dataclass
class WorkedDay:
    """A day's worked-out lines: their figures (cents, by key) and what
    they add to each column's total."""
    values: dict[str, int] = field(default_factory=dict)
    totals: dict[str, int] = field(default_factory=dict)


_CENT = Decimal("0.01")
_HUNDRED = Decimal(100)
_MOST = Decimal(10) ** 12


def _commissions(
    db: Session, store_id: int, codes: set[str],
) -> Callable[[date], dict[str, Decimal]]:
    """What ``COMMISSION(<type>)`` stands for on a day: the percent on
    the store's own departments that were of the type then (the lowest
    when they differ; 0 where a person said none is kept). Never the
    type's: that is only what a new department starts with. A department
    that joins, leaves or is deleted later moves no day before
    (``DepartmentPastLine``); a day before everybody goes by the first
    ones, one after the last by those who left last."""
    from api.Modules.DayClose.Models import Department
    from api.Modules.DayClose.Services.commission_dates import (
        commission_periods, rate_on,
    )
    from api.Modules.StoreBook.Models import DepartmentPastLine
    from api.Modules.StoreBook.Services.accounts import arrival
    if not codes:
        return lambda _day: {}
    # type → who was of it: the department, the percent on it, from
    # which day to which.
    held: dict[str, list[_Held]] = {}
    last: dict[int, DepartmentPastLine] = {}
    for row in db.query(DepartmentPastLine).filter_by(
        store_id=store_id,
    ).order_by(DepartmentPastLine.until, DepartmentPastLine.id):
        last[int(row.department_id)] = row
        if row.commission_rate is not None and row.department_type in codes:
            held.setdefault(str(row.department_type), []).append(_Held(
                int(row.department_id), float(row.commission_rate),
                cast("date | None", row.since), cast(date, row.until),
            ))
    # Deleted before its days were written down: speaks only for a type
    # nobody else says anything of.
    gone: dict[str, list[_Held]] = {}
    for d in db.query(Department).filter(
        Department.store_id == store_id, Department.department_type.in_(codes),
        or_(
            Department.commission_rate.isnot(None),
            Department.kind_answered.is_(True),
        ),
    ):
        was = last.get(int(d.id))
        if d.is_active or was is None:
            (held if d.is_active else gone).setdefault(
                str(d.department_type), [],
            ).append(_Held(
                int(d.id), float(d.commission_rate or 0),
                arrival(d, was) if d.is_active else None, None,
            ))
    periods = commission_periods(db, store_id)

    def on(day: date) -> dict[str, Decimal]:
        out: dict[str, Decimal] = {}
        for kind, them in {**gone, **held}.items():
            out[kind] = Decimal(str(min(
                rate_on(periods[x.dept_id], day) if x.dept_id in periods else x.rate
                for x in _there(them, day)
            )))
        return out

    return on


@dataclass(frozen=True)
class _Held:
    """A department that was of a type, ``since`` to ``until``."""
    dept_id: int
    rate: float
    since: date | None
    until: date | None


def _there(them: list[_Held], day: date) -> list[_Held]:
    """Who was there that day; in a gap the last who left, before
    everybody the first ones."""
    found = [
        x for x in them
        if (x.since is None or x.since <= day)
        and (x.until is None or day <= x.until)
    ]
    if found:
        return found
    left = [x.until for x in them if x.until and x.until < day]
    if left:
        return [x for x in them if x.until == max(left)]
    first = min(x.since for x in them if x.since)
    return [x for x in them if x.since == first]


def _tax_rate(db: Session, store_id: int) -> Decimal:
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    return Decimal(str(getattr(store, "sales_tax_rate", 0) or 0))


def previous_entry(
    db: Session, entry: StoreDailyEntry,
) -> StoreDailyEntry | None:
    """The store's sheet before this one (the latest earlier day with
    one), or None. Not one that only a vendor's invoice made: nobody
    kept that day."""
    return (
        db.query(StoreDailyEntry)
        .filter(
            StoreDailyEntry.store_id == entry.store_id,
            StoreDailyEntry.entry_date < entry.entry_date,
            ~made_by_invoices(),
        )
        .order_by(StoreDailyEntry.entry_date.desc())
        .first()
    )


def _evaluate(
    node: Node, values: dict[str, Decimal], sections: dict[str, Decimal],
    commissions: dict[str, Decimal], tax_rate: Decimal,
) -> Decimal:
    kind = node[0]
    if kind == "num":
        return node[1]
    if kind == "acct":
        return values.get(node[1], Decimal(0))
    if kind == "sum":
        return sections.get(node[1], Decimal(0))
    if kind == "comm":
        return commissions.get(node[1], Decimal(0))
    if kind == "rate":
        return tax_rate
    if kind == "neg":
        return -_evaluate(node[1], values, sections, commissions, tax_rate)
    _, op, left, right = node
    a = _evaluate(left, values, sections, commissions, tax_rate)
    b = _evaluate(right, values, sections, commissions, tax_rate)
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if b == 0:
        return Decimal(0)
    try:
        return a / b
    except InvalidOperation:  # pragma: no cover - Decimal guards
        return Decimal(0)


def work_out(
    chart: Chart, figures: dict[str, int], *,
    previous: dict[str, int] | None = None,
    commissions: dict[str, Decimal] | None = None,
    tax_rate: Decimal = Decimal(0),
) -> WorkedDay:
    """The worked lines of a day whose other lines hold ``figures``
    (cents by key). ``previous`` is the store's previous day, by key,
    for the carried lines. Pure: the examples are tested on it."""
    out = WorkedDay()
    by_code: dict[str, Decimal] = {}
    for account in chart.accounts:
        if account.source == "entry":
            by_code[account.code] = (
                Decimal(int(figures.get(account.key, 0))) / _HUNDRED
            )
    for account in chart.accounts:
        if account.source == "carry":
            source = chart.by_code.get(str(account.carry_from or ""))
            cents = int((previous or {}).get(source.key, 0)) if source else 0
            by_code[account.code] = Decimal(cents) / _HUNDRED
            out.values[account.key] = cents

    def section(column: str, *, skip: str) -> Decimal:
        return sum(
            (by_code.get(a.code, Decimal(0)) for a in chart.accounts
             if a.column == column and a.in_total and a.code != skip
             and not a.off),
            Decimal(0),
        )

    for account in chart.order:
        assert account.tree is not None
        sections = {
            column: section(column, skip=account.code)
            for column in sections_in(account.tree)
        }
        try:
            result = _evaluate(
                account.tree, by_code, sections, commissions or {}, tax_rate,
            ).quantize(_CENT, rounding=ROUND_HALF_UP)
        except InvalidOperation:
            result = Decimal(0)
        if abs(result) > _MOST:     # no store's day: a slip in the formula
            result = Decimal(0)
        by_code[account.code] = result
        out.values[account.key] = int(result * _HUNDRED)
    for account in chart.worked:
        if account.off or account.key not in out.values:
            out.values[account.key] = 0
        if account.in_total and account.column in ("sales", "tenders", "deposit"):
            out.totals[account.column] = (
                out.totals.get(account.column, 0) + out.values[account.key]
            )
    return out


def worked_day(
    db: Session, store_id: int, entry: StoreDailyEntry,
) -> WorkedDay:
    """The worked lines of one stored day. Reads only."""
    return worked_days(db, store_id, [entry])[0]


def worked_days(
    db: Session, store_id: int, entries: list[StoreDailyEntry],
    chart: Chart | None = None,
) -> list[WorkedDay]:
    """The worked lines of several stored days, in the order given (by
    date, with no sheet of the store's left out between them): the
    chart, the rates and the settings are read once for all of them.
    Reads only."""
    if chart is None:
        chart = build_chart(store_accounts(db, store_id), strict=False)
    if not chart.worked or not entries:
        return [WorkedDay() for _entry in entries]
    carried = [
        source for account in chart.worked if account.source == "carry"
        if (source := chart.by_code.get(str(account.carry_from or "")))
        is not None
    ]
    before = previous_entry(db, entries[0]) if carried else None
    passed_over = {
        int(i) for (i,) in db.query(StoreDailyEntry.id).filter(
            StoreDailyEntry.store_id == store_id,
            StoreDailyEntry.entry_date >= entries[0].entry_date,
            StoreDailyEntry.entry_date <= entries[-1].entry_date,
            made_by_invoices(),
        )
    } if carried else set()
    commissions = _commissions(
        db, store_id,
        set().union(*(types_in(a.tree) for a in chart.order if a.tree)),
    )
    tax_rate = _tax_rate(db, store_id)
    out: list[WorkedDay] = []
    for entry in entries:
        if entry.locked_at is not None and entry.worked_kept:
            out.append(_kept(chart, entry))
            before = entry
            continue
        figures = {
            a.key: get_cents(entry, a.key) for a in chart.accounts
            if a.source == "entry"
        }
        previous = {
            source.key: get_cents(before, source.key) for source in carried
        } if before is not None else {}
        out.append(work_out(
            chart, figures, previous=previous,
            commissions=commissions(cast(date, entry.entry_date)),
            tax_rate=tax_rate,
        ))
        if entry.id not in passed_over:
            before = entry
    return out


def _kept(chart: Chart, entry: StoreDailyEntry) -> WorkedDay:
    """A locked day's worked lines, as they were written down when it
    was locked (``set_lock``)."""
    day = WorkedDay(values={a.key: get_cents(entry, a.key) for a in chart.worked})
    for account in chart.worked:
        if account.in_total and account.column in ("sales", "tenders", "deposit"):
            day.totals[account.column] = (
                day.totals.get(account.column, 0) + day.values[account.key]
            )
    return day


def check_chart(
    db: Session, store_id: int, accounts: list[Account], *,
    only: str | None = None,
) -> Chart:
    """``accounts`` with a line changed (``only``), as it would be
    saved: raises ``FormulaError`` saying what is wrong with it."""
    from api.Modules.DayClose.Models import DepartmentType
    types = {str(k) for (k,) in db.query(DepartmentType.key)}
    return build_chart(accounts, type_keys=types, strict=True, only=only)


__all__ = [
    "Account", "Chart", "FormulaError", "RESERVED", "SECTION_COLUMNS",
    "WorkedDay", "build_chart", "builtin_accounts", "check_chart",
    "clean_code", "code_from", "free_code", "mentions", "parse",
    "previous_entry", "store_accounts", "work_out", "worked_day", "worked_days",
]
