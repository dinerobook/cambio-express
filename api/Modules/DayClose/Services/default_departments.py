"""DayClose — the ready-made departments a store can make with one button.

The owner (2026-12-31): "ek button banao import default department k
Naam se us ko press Karne per sub ban jaye", and "in 11 department mein
"Check cash" bhi dalo". Every register sells these, and one number
without a department keeps a whole day off the Daily book. The cases:
``DayClose/SCENARIOS.md``.

* **Nothing is made in any store until a person presses the button.**
* **A number is never made up.** 1024 is fuel in every Passport; every
  other number is the store's own (4 is money orders in one store and
  taxable goods in the next). So the register's own name for a number it
  sold under (``missing_numbers``) fills the box, when it says one of
  these and no second number says the same. The person sees it first and
  may change it.
* **The register's "CHECK CASH" can be either.** One store rings the
  check it paid out (a minus), another the fee it took (a plus), so that
  name goes by its amount.
* **One the store has already is not made again**: by its name, by 1024,
  or as the same kind of money under another name ("Scratch Off"), since
  two would split it. Goods go by the name alone: beer is taxable too.
* A number that comes later is offered to the department it fits
  (``fitting_department``), so "Set up" does not make a second one.

They are made by ``create_department`` like any other, and are changed,
renamed and deleted like any other.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import (
    OUT_MONEY_TYPE, OUT_SIDE_TYPES, Department,
)
from api.Modules.DayClose.Services import (
    DayCloseStateError, create_department, list_departments,
    pos_codes_by_department,
)
from api.Modules.DayClose.Services.department_guess import guess_kind
from api.Modules.DayClose.Services.missing_numbers import (
    MissingNumber, missing_numbers,
)

GOODS = "merchandise"
CHECK_FEE = "check_cash_fee"


@dataclass(frozen=True)
class DefaultDepartment:
    """One ready-made department. ``kind``: its rule row
    (``DEFAULT_DEPARTMENT_TYPES``), ``codes``: numbers that are the same
    in every store, ``names``: what goods are also called."""
    key: str
    name: str
    kind: str
    taxable: bool = False
    codes: tuple[str, ...] = ()
    names: frozenset[str] = field(default_factory=frozenset)

    @property
    def side(self) -> str:
        return "out" if self.kind in OUT_SIDE_TYPES else "in"


DEFAULT_DEPARTMENTS: tuple[DefaultDepartment, ...] = (
    DefaultDepartment("fuel", "Fuel", "fuel", codes=("1024",)),
    DefaultDepartment(
        "taxable", "Taxable Items", GOODS, taxable=True,
        names=frozenset((
            "taxable", "taxableitem", "taxablesales", "taxed", "taxeditems",
        )),
    ),
    DefaultDepartment(
        "non_taxable", "Non-Taxable", GOODS,
        names=frozenset((
            "nontaxableitem", "nontaxableitems", "nontaxablesales", "nontax",
            "nontaxitems", "nontaxed", "notax", "untaxed",
        )),
    ),
    DefaultDepartment("lottery_sales", "Lottery Sales", "lottery_sell"),
    DefaultDepartment("lottery_paid_out", "Lottery Paid Out", "lottery_cash"),
    DefaultDepartment("lotto_sales", "Lotto Sales", "lotto_sell"),
    DefaultDepartment("lotto_paid_out", "Lotto Paid Out", "lotto_cash"),
    DefaultDepartment("money_order", "Money Order", "money_order"),
    DefaultDepartment("money_order_fee", "Money Order Fee", "money_order_fee"),
    DefaultDepartment("money_transfer", "Money Transfer", "money_transfer"),
    DefaultDepartment(
        "money_transfer_fee", "Money Transfer Fee", "money_transfer_fee",
    ),
    DefaultDepartment("check_cash", "Check Cash", OUT_MONEY_TYPE),
    DefaultDepartment("check_cash_fee", "Check Cash Fee", CHECK_FEE),
)
BY_KEY = {d.key: d for d in DEFAULT_DEPARTMENTS}
_BY_KIND = {d.kind: d for d in DEFAULT_DEPARTMENTS if d.kind != GOODS}


def _plain(name: object) -> str:
    """A name without its capitals, blanks and dashes."""
    return "".join(c for c in str(name or "").casefold() if c.isalnum())


def _called(default: DefaultDepartment, name: object) -> bool:
    said = _plain(name)
    return said == _plain(default.name) or said in default.names


def default_for(
    code: str, name: str, amount_cents: int,
) -> DefaultDepartment | None:
    """The ready-made department a register number is, from the number
    when that is the same everywhere, else from the register's own name
    for it. ``amount_cents`` tells a check from its fee, and money paid
    out under a name that does not say so ("MONEY TRANS PAID OUT") from
    money that comes in: that number is none of them. A fee says it
    itself."""
    for d in DEFAULT_DEPARTMENTS:
        if code in d.codes:
            return d
    kind = guess_kind(name)
    if kind == OUT_MONEY_TYPE:
        if not amount_cents:
            return None
        return _BY_KIND[OUT_MONEY_TYPE if amount_cents < 0 else CHECK_FEE]
    if kind == GOODS:
        return next(
            (d for d in DEFAULT_DEPARTMENTS if d.kind == GOODS and _called(d, name)),
            None,
        )
    found = _BY_KIND.get(kind or "")
    if (
        found is not None and amount_cents < 0
        and found.side == "in" and not found.kind.endswith("_fee")
    ):
        return None
    return found


# Every money service that is paid out has the check's rule row.
_CHECK_WORDS = ("check", "cheque")


def _same_money(dept: Department, default: DefaultDepartment) -> bool:
    """Whether a department holds the kind of money this ready-made one
    is for. Goods: only the name says it. A "Check Cash" that comes in
    is the fee, whatever rule row its answers gave it. A payout is the
    check only when its name says check, and a department of the type
    Fuel is no pump when its name says it is sold off the shelf
    ("Diesel Exhaust Fluid")."""
    if default.kind == GOODS:
        return _called(default, dept.name)
    kind = str(dept.department_type)
    if default.kind == CHECK_FEE and kind not in OUT_SIDE_TYPES:
        return kind == CHECK_FEE or _called(BY_KEY["check_cash"], dept.name)
    if kind != default.kind:
        return False
    if kind == OUT_MONEY_TYPE:
        return any(w in _plain(dept.name) for w in _CHECK_WORDS)
    return kind != "fuel" or guess_kind(str(dept.name)) is not None


def _is(
    dept: Department, codes: Sequence[str], default: DefaultDepartment,
) -> bool:
    """Whether the store's department is this ready-made one."""
    return (
        _called(default, dept.name)
        or any(c in default.codes for c in codes)
        or _same_money(dept, default)
    )


@dataclass(frozen=True)
class OfferedDefault:
    """A ready-made department as the popup shows it. ``existing``: what
    the store calls the one it has. ``deleted``: it had this one and
    deleted it. ``register_name``: the register's name for the number in
    ``codes``."""
    default: DefaultDepartment
    codes: tuple[str, ...] = ()
    register_name: str | None = None
    existing: str | None = None
    deleted: bool = False


def _numbers(
    db: Session, store_id: int, today: date,
) -> dict[str, MissingNumber]:
    """``{default key: the one number that fits it}``. Of several, the
    one called just like it; else none, and the person types it."""
    fits: dict[str, list[MissingNumber]] = {}
    for m in missing_numbers(db, store_id, today):
        found = default_for(m.code, m.name, m.last_amount_cents)
        if found is not None and not found.codes:
            fits.setdefault(found.key, []).append(m)
    out: dict[str, MissingNumber] = {}
    for key, numbers in fits.items():
        just = [
            m for m in numbers if _plain(m.name) == _plain(BY_KEY[key].name)
        ]
        if len(just or numbers) == 1:
            out[key] = (just or numbers)[0]
    return out


def _existing(
    db: Session, store_id: int,
) -> dict[str, str]:
    """``{default key: the name of the department the store has for it}``."""
    rows = list_departments(db, store_id)
    codes = pos_codes_by_department(db, store_id)
    out: dict[str, str] = {}
    for d in DEFAULT_DEPARTMENTS:
        mine = [r for r in rows if _is(r, codes.get(int(r.id), []), d)]
        # The one of its name first, when several are this.
        mine.sort(key=lambda r: not _called(d, r.name))
        if mine:
            out[d.key] = str(mine[0].name)
    return out


def offered(db: Session, store_id: int, today: date) -> list[OfferedDefault]:
    """Every ready-made department, as this store may take it. Writes
    nothing."""
    existing = _existing(db, store_id)
    numbers = _numbers(db, store_id, today)
    gone = [
        name for (name,) in db.query(Department.name).filter(
            Department.store_id == store_id, Department.is_active.is_(False),
        )
    ]
    out: list[OfferedDefault] = []
    for d in DEFAULT_DEPARTMENTS:
        if d.key in existing:
            out.append(OfferedDefault(d, existing=existing[d.key]))
            continue
        number = numbers.get(d.key)
        out.append(OfferedDefault(
            d, codes=d.codes or ((number.code,) if number else ()),
            register_name=number.name if number else None,
            deleted=any(_called(d, name) for name in gone),
        ))
    return out


def add_defaults(
    db: Session, store_id: int, wanted: Iterable[tuple[str, list[str]]],
) -> list[tuple[DefaultDepartment, Department]]:
    """Make the ones picked, each with its register numbers. All or
    nothing: one that is there by now, or a number that is somebody's,
    raises ``DayCloseStateError`` and the caller rolls back."""
    from api.Core.Database import lock_store
    # Two people pressing at once: the second finds the first's.
    lock_store(db, store_id)
    picked = [(BY_KEY[key], codes) for key, codes in wanted]
    existing = _existing(db, store_id)
    for default, _codes in picked:
        if default.key in existing:
            raise DayCloseStateError(
                f"You have {existing[default.key]!r} already.",
            )
    return [
        (default, create_department(
            db, store_id, name=default.name, department_type=default.kind,
            is_taxable=default.taxable, pos_codes=codes, answered=True,
        ))
        for default, codes in picked
    ]


def fitting_department(
    number: MissingNumber, departments: Sequence[Department],
    codes: dict[int, list[str]],
) -> Department | None:
    """The store's department without a number that ``number`` belongs
    to: the one of the register's own name, else the one that is the same
    ready-made department. None when it could be two, or none is."""
    free = [d for d in departments if not codes.get(int(d.id))]
    default = default_for(number.code, number.name, number.last_amount_cents)
    # "CHECK CASH" is a check or its fee: its amount says, not its name.
    if guess_kind(number.name) != OUT_MONEY_TYPE and _plain(number.name):
        same = [d for d in free if _plain(d.name) == _plain(number.name)]
        if len(same) == 1:
            return same[0]
    if default is None:
        return None
    fits = [d for d in free if _same_money(d, default)]
    return fits[0] if len(fits) == 1 else None


__all__ = [
    "BY_KEY", "DEFAULT_DEPARTMENTS", "DefaultDepartment", "OfferedDefault",
    "add_defaults", "default_for", "fitting_department", "offered",
]
