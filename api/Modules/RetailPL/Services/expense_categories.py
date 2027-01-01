"""RetailPL — a store's own names for its Retail expenses and other
income ("Rent", "ATM commission").

Setup → Chart of accounts → Expense categories. They are what a person
picks when they add an expense on the Daily book, and what a bank row or
a bank rule is sorted on, by the slug ``rec_<id>``. The money services'
P&L has its own list (Monthly ``custom_categories.py``); neither reads
the other (owner, 2026-12-30: "dono alag module ha toh share nahi honi
chiya").

* **Four kinds are built in**, because the statement gives each its own
  place: goods bought for the store, fuel bought, the lottery's
  commission and bank charges. No name of the store's may mean one.
* **Never two of one name**, across both halves, whatever the capitals
  and spaces. Every way in asks it here: added, renamed, named where an
  expense is typed, ticked from the starting list.
* **A deleted one leaves the pickers and keeps its past amounts.** The
  same name added again is that one, back.
* Nothing is put into a store by itself: the starting names are ticked
  by a person.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Core.Clock import utc_now
from api.Core.Database import lock_store
from api.Core.Names import capital_words
from api.Modules.RetailPL.Models import RetailExpenseCategory, RetailPLEntry
from api.Modules.RetailPL.Services.commission import is_lottery_commission
from api.Modules.RetailPL.Services.shapes import RetailPLError

PREFIX = "rec_"
EXPENSE, INCOME = "expense", "income"
SECTIONS = (EXPENSE, INCOME)
MAX_NAME = 60

GOODS = "goods"
FUEL = "fuel"
LOTTERY = "lottery"
BANK_CHARGES = "bank_charges"
# Every built-in kind, the half it is typed in, and what the page calls
# it in both languages (a test holds them to the page's own words). The
# last ones: what the starting lists used to call it.
BUILT_IN: dict[str, tuple[str, tuple[str, ...]]] = {
    GOODS: (EXPENSE, (
        "Goods Bought For The Store", "Mercancía comprada para la tienda",
    )),
    FUEL: (EXPENSE, (
        "Fuel Bought", "Combustible comprado", "Fuel purchases",
    )),
    LOTTERY: (INCOME, ("Lottery Commission", "Comisión de lotería")),
    BANK_CHARGES: (EXPENSE, ("Bank Charges", "Cargos bancarios")),
}
# The ones a bank row can be sorted on beside the store's own names.
# Bank charges have their tags already (``bank_charge_<last4>``).
BANK_SLUGS = {f"{PREFIX}{FUEL}": FUEL, f"{PREFIX}{LOTTERY}": LOTTERY}


def name_key(name: str) -> str:
    """What makes two names one."""
    return " ".join((name or "").split()).casefold()


_BUILT_IN_NAMES = {
    name_key(word): kind
    for kind, (_section, words) in BUILT_IN.items() for word in words
}


def built_in(name: str, section: str) -> str | None:
    """The built-in kind a name means, or None."""
    key = name_key(name)
    if key in _BUILT_IN_NAMES:
        return _BUILT_IN_NAMES[key]
    return LOTTERY if section == INCOME and is_lottery_commission(key) else None


def money_services_on(db: Session, store_id: int) -> bool:
    from api.Modules.Billing.Services.feature_flags import module_on
    return module_on(db, store_id, "module_money_services")


def built_in_kinds(
    db: Session, store_id: int,
) -> dict[str, tuple[str, tuple[str, ...]]]:
    """The built-in kinds this store types: bank charges only without
    money services, whose Monthly P&L has the shared account's."""
    if not money_services_on(db, store_id):
        return BUILT_IN
    return {kind: v for kind, v in BUILT_IN.items() if kind != BANK_CHARGES}


def category_id(slug: str | None) -> int | None:
    """The id a ``rec_<id>`` slug names, else None."""
    if not slug or not slug.startswith(PREFIX):
        return None
    tail = slug[len(PREFIX):]
    return int(tail) if tail.isdigit() else None


def store_names(
    db: Session, store_id: int, *, deleted: bool = True,
) -> list[RetailExpenseCategory]:
    """The store's names, expenses first, by name; ``deleted`` ones too
    unless told otherwise."""
    q = db.query(RetailExpenseCategory).filter(
        RetailExpenseCategory.store_id == store_id,
    )
    if not deleted:
        q = q.filter(RetailExpenseCategory.deleted_at.is_(None))
    return sorted(
        q, key=lambda c: (c.section != EXPENSE, c.name.casefold(), c.id),
    )


def find(db: Session, store_id: int, cat_id: int) -> RetailExpenseCategory:
    row = db.query(RetailExpenseCategory).filter_by(
        id=cat_id, store_id=store_id, deleted_at=None,
    ).first()
    if row is None:
        raise LookupError("That category was not found. Refresh the page.")
    return row


def _clean(name: str) -> str:
    text = " ".join((name or "").split())
    if not text:
        raise RetailPLError("Type a name.")
    if len(text) > MAX_NAME:
        raise RetailPLError(f"Keep the name to {MAX_NAME} characters.")
    return text


HALF = {EXPENSE: "Expenses", INCOME: "Other Income"}
CHARGES_ELSEWHERE = (
    "This store's bank charges are on the Monthly P&L, so they are not "
    "typed here."
)


def _refuse_taken(
    db: Session, store_id: int, name: str, section: str,
    but: int | None = None,
) -> None:
    kind = built_in(name, section)
    if kind == BANK_CHARGES and money_services_on(db, store_id):
        raise RetailPLError(CHARGES_ELSEWHERE)
    if kind is not None:
        raise RetailPLError(
            f"“{BUILT_IN[kind][1][0]}” is always in the list. "
            "Use that one.",
        )
    for c in store_names(db, store_id, deleted=False):
        if name_key(c.name) == name_key(name) and c.id != but:
            raise RetailPLError(
                f"“{c.name}” is already in {HALF[c.section]}.",
            )


def add_name(
    db: Session, store_id: int, name: str, section: str, *,
    user_id: int | None,
) -> RetailExpenseCategory:
    """A new name, or the deleted one of that name back. The caller
    commits."""
    text = capital_words(_clean(name))
    if section not in SECTIONS:
        raise RetailPLError("Pick Expenses or Other Income.")
    # Two people adding "Rent" at once: the second reads the first's.
    lock_store(db, store_id)
    _refuse_taken(db, store_id, text, section)
    before = [
        c for c in store_names(db, store_id)
        if c.deleted_at is not None and c.section == section
        and name_key(c.name) == name_key(text)
    ]
    if before:
        row = max(before, key=lambda c: (c.deleted_at, c.id))
        row.name, row.deleted_at = text, None
    else:
        row = RetailExpenseCategory(
            store_id=store_id, name=text, section=section, created_by=user_id,
        )
        db.add(row)
    db.flush()
    return row


def rename(
    db: Session, store_id: int, cat_id: int, name: str,
) -> tuple[RetailExpenseCategory, str]:
    """The row with its new name, and what it was called."""
    lock_store(db, store_id)
    row = find(db, store_id, cat_id)
    text = capital_words(_clean(name), was=str(row.name))
    _refuse_taken(db, store_id, text, row.section, but=row.id)
    was, row.name = row.name, text
    db.flush()
    return row, was


def delete(db: Session, store_id: int, cat_id: int) -> RetailExpenseCategory:
    """Off every picker; what is on it keeps its name. One a bank rule
    still puts rows on stays: its next row would land on a name nobody
    can pick."""
    from api.Modules.BankSync.Models import BankRule
    lock_store(db, store_id)
    row = find(db, store_id, cat_id)
    if db.query(BankRule.id).filter_by(
        store_id=store_id, target_kind=row.slug,
    ).first() is not None:
        raise RetailPLError(
            f"A bank rule puts transactions on “{row.name}”. "
            "Change that rule first (Money → Bank & rules).",
        )
    row.deleted_at = utc_now()
    db.flush()
    return row


def used(db: Session, store_id: int) -> dict[str, int]:
    """slug → how many typed amounts and bank rows are on it."""
    from api.Modules.BankSync.Models import BankTransaction
    out: dict[str, int] = {}
    for column, owner in (
        (RetailPLEntry.slug, RetailPLEntry.store_id),
        (BankTransaction.category_slug, BankTransaction.store_id),
    ):
        for slug, n in db.query(column, func.count()).filter(
            owner == store_id, column.like(f"{PREFIX[:-1]}#_%", escape="#"),
        ).group_by(column):
            out[str(slug)] = out.get(str(slug), 0) + int(n)
    return out


# ── What the pickers show ──────────────────────────────────────


@dataclass(frozen=True)
class Option:
    slug: str
    # "" for a built-in kind: the page names it in the person's language.
    name: str
    section: str


def expense_options(db: Session, store_id: int) -> list[Option]:
    """What an expense or other income can be for: the store's names,
    then the built-in kinds."""
    return [
        *(Option(c.slug, c.name, c.section)
          for c in store_names(db, store_id, deleted=False)),
        *(Option(kind, "", section)
          for kind, (section, _words) in built_in_kinds(db, store_id).items()),
    ]


def bank_options(db: Session, store_id: int) -> dict[str, list[tuple[str, str]]]:
    """What a bank row can be sorted on, by half: ``(slug, name)``."""
    out: dict[str, list[tuple[str, str]]] = {half: [] for half in SECTIONS}
    for c in store_names(db, store_id, deleted=False):
        out[c.section].append((c.slug, c.name))
    for slug, kind in BANK_SLUGS.items():
        section, words = BUILT_IN[kind]
        out[section].append((slug, words[0]))
    return out


def names_of(db: Session, slugs: Iterable[str]) -> dict[str, str]:
    """``rec_`` slug → what it is called, a deleted name's too. An id is
    one store's, so the slugs of that store's rows need no store."""
    out: dict[str, str] = {}
    ids: dict[int, str] = {}
    for slug in slugs:
        cat_id = category_id(slug)
        if slug in BANK_SLUGS:
            out[slug] = BUILT_IN[BANK_SLUGS[slug]][1][0]
        elif cat_id is not None:
            ids[cat_id] = slug
    if ids:
        for found, name in db.query(
            RetailExpenseCategory.id, RetailExpenseCategory.name,
        ).filter(RetailExpenseCategory.id.in_(sorted(ids))):
            out[ids[int(found)]] = str(name)
    return out


# ── The superadmin's starting names ────────────────────────────

# A store with money services first and Retail beside it is, for its
# Retail side, a convenience store.
SHOP_KINDS = ("cstore", "gas_station", "grocery")


@dataclass(frozen=True)
class Starting:
    name: str
    section: str
    # The store has it already.
    have: bool


def starting_names(db: Session, store: Any) -> list[Starting]:
    """The superadmin's list for the store's kind of shop (System →
    Starting categories), flat: a heading whose own names are listed is
    left out, and so is what is built in."""
    from api.Modules.Monthly.Services.starter_categories import list_templates
    kind = str(store.business_type or "")
    rows = list_templates(db, kind if kind in SHOP_KINDS else SHOP_KINDS[0])
    headings = {name_key(t.parent) for t in rows if t.parent}
    have = {
        name_key(c.name) for c in store_names(db, int(store.id), deleted=False)
    }
    out: dict[str, Starting] = {}
    for t in rows:
        name = capital_words(" ".join(str(t.name).split()))
        key = name_key(name)
        if key in headings or key in out or built_in(name, str(t.section)):
            continue
        out[key] = Starting(name, str(t.section), key in have)
    return list(out.values())


def add_starting(
    db: Session, store: Any, wanted: Iterable[str], *, user_id: int | None,
) -> list[RetailExpenseCategory]:
    """The ticked names the store does not have yet. The caller
    commits."""
    lock_store(db, int(store.id))
    picked = {name_key(name) for name in wanted}
    offered = {name_key(s.name): s for s in starting_names(db, store)}
    if picked - offered.keys():
        raise RetailPLError(
            "The starting list changed. Refresh the page and pick again.",
        )
    return [
        add_name(db, int(store.id), s.name, s.section, user_id=user_id)
        for key, s in offered.items() if key in picked and not s.have
    ]


__all__ = [
    "BANK_CHARGES", "BANK_SLUGS", "BUILT_IN", "CHARGES_ELSEWHERE",
    "EXPENSE", "FUEL", "GOODS",
    "INCOME", "LOTTERY", "MAX_NAME", "PREFIX", "SECTIONS", "Option",
    "HALF", "Starting", "add_name", "add_starting", "bank_options",
    "built_in", "category_id", "delete", "expense_options", "find",
    "name_key", "names_of", "rename", "starting_names", "store_names", "used",
]
