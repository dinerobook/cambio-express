"""RetailPL — money a person types on the statement."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from api.Core.Database import one_row
from api.Modules.RetailPL.Models import (
    RetailPLBankLine, RetailPLEntry, RetailPLFigure,
)
from api.Modules.RetailPL.Services.commission import is_lottery_commission
from api.Modules.RetailPL.Services.figures import FUEL_COST
from api.Modules.RetailPL.Services.money import (
    BANK_CHARGES, FUEL, GOODS, LOTTERY, MEANS, Held, categories,
    held_elsewhere, meaning, whole_months,
)
from api.Modules.RetailPL.Services.shapes import RetailPLError

# A name the store does not have yet ("Rent"), and its half.
NEW = {"new_expense": "expense", "new_income": "income"}
FUEL_CHANGED = (
    "You already changed this month's fuel cost. To use another figure, "
    "press “Change the fuel cost”."
)
# A slip of the finger, not a bill.
MAX_CENTS = 100_000_000_00
REFUSED = {
    "fuel_invoices": (
        "This month's fuel cost fills itself from Fuel → Invoices. "
        "To use your own figure, press “Change the fuel cost”."
    ),
    "lottery_sheet": (
        "This month's lottery commission fills itself from the Lottery "
        "page. To use your own figure, press Change on that line."
    ),
    "lottery_line": (
        "A Daily book line has the lottery commission. To use your "
        "own figure, press Change on that line."
    ),
}


@dataclass
class Option:
    slug: str
    # "" for the page's own three kinds: the page names them.
    name: str
    # cost | fuel | income | expense
    section: str


def entry_options(db: Session, store_id: int) -> list[Option]:
    """What a person can type: the page's own three, then the store's
    categories as its bank picker names them."""
    from api.Modules.BankSync.Services.categories import _pl_options
    out = [
        Option(GOODS, "", "cost"), Option(FUEL, "", "fuel"),
        Option(LOTTERY, "", "income"),
    ]
    known = categories(db, store_id)
    for slug, name in [
        *_pl_options(db, store_id),
        (BANK_CHARGES, known[BANK_CHARGES].name),
    ]:
        cat = known.get(slug)
        if cat is None or meaning(cat, slug) != slug:
            continue
        out.append(Option(slug, name, "income" if cat.income else "expense"))
    return out


def entries_between(
    db: Session, store_id: int, start: date, end: date,
) -> list[RetailPLEntry]:
    return (
        db.query(RetailPLEntry)
        .filter(
            RetailPLEntry.store_id == store_id,
            RetailPLEntry.day >= start, RetailPLEntry.day <= end,
        )
        .order_by(RetailPLEntry.day.desc(), RetailPLEntry.id.desc())
        .all()
    )


def _held(db: Session, store_id: int, day: date) -> Held:
    from api.Modules.RetailPL.Services.book import (
        commission_plan, line_months,
    )
    from api.Modules.StoreBook.Services.formulas import (
        build_chart, store_accounts,
    )
    chart = build_chart(store_accounts(db, store_id), strict=False)
    plan, _sold, _own = commission_plan(db, store_id, chart)
    months = line_months(
        db, store_id, chart, {LOTTERY: plan.commission},
        *whole_months(day, day),
    )
    return held_elsewhere(db, store_id, line_months=months[LOTTERY])


def _check(db: Session, store_id: int, slug: str, day: date, cents: int) -> str:
    """The category's name (or the kind), or why it is refused."""
    if cents <= 0:
        raise RetailPLError("Amount must be greater than zero.")
    if cents > MAX_CENTS:
        raise RetailPLError("That amount is too large.")
    cats = categories(db, store_id)
    if slug not in (GOODS, FUEL, LOTTERY) and slug not in cats:
        raise RetailPLError("Pick what the money was for.")
    kind = meaning(cats.get(slug), slug)
    if kind in (FUEL, LOTTERY):
        reason = _held(db, store_id, day).reason(kind, day)
        if reason is not None:
            raise RetailPLError(REFUSED[reason])
    if kind == FUEL and _fuel_changed(db, store_id, day):
        raise RetailPLError(FUEL_CHANGED)
    return cats[slug].name if slug in cats else slug


def _fuel_changed(db: Session, store_id: int, day: date) -> bool:
    """The person's own fuel cost counts that month; a bill typed beside
    it would change nothing, so it is not taken in silence."""
    return db.query(RetailPLFigure.id).filter_by(
        store_id=store_id, month=day.replace(day=1), key=FUEL_COST,
    ).first() is not None


def named_category(
    db: Session, store_id: int, slug: str, name: str,
) -> tuple[str, Any]:
    """The category a person means, and its row when it was made now:
    for "new_expense" / "new_income" the store's own of that name, made
    when it has none. A store starts with no Rent and no Payroll, and
    typing one must not send a person to another page."""
    if slug not in NEW:
        return slug, None
    section = NEW[slug]
    from api.Modules.Monthly.Services.custom_categories import (
        CategoryError, create_category,
    )
    wanted = " ".join(name.split()).casefold()
    if wanted in MEANS:
        return MEANS[wanted], None
    if section == "income" and is_lottery_commission(wanted):
        return LOTTERY, None
    for option in entry_options(db, store_id):
        # The page's own kinds have no name: an empty one is none of them.
        if (
            wanted and option.name.casefold() == wanted
            and option.section == section
        ):
            return option.slug, None
    try:
        made = create_category(db, store_id, name, section)
    except CategoryError as exc:
        raise RetailPLError(str(exc)) from exc
    return str(made.slug), made


def save_entry(
    db: Session, store_id: int, *, day: date, slug: str, cents: int,
    note: str, user_id: int | None, entry_id: int | None = None,
) -> tuple[RetailPLEntry, str]:
    """Add an entry, or change ``entry_id``. Returns it with the name
    for the audit log. The caller commits."""
    name = _check(db, store_id, slug, day, cents)
    row = (
        _find(db, store_id, entry_id) if entry_id is not None
        else RetailPLEntry(store_id=store_id, created_by=user_id)
    )
    row.day, row.slug, row.amount_cents = day, slug, cents
    row.note = " ".join(note.split())[:200]
    db.add(row)
    db.flush()
    return row, name


def _find(db: Session, store_id: int, entry_id: int) -> RetailPLEntry:
    row = db.query(RetailPLEntry).filter_by(
        id=entry_id, store_id=store_id,
    ).first()
    if row is None:
        raise LookupError("That entry was not found.")
    return row


def delete_entry(db: Session, store_id: int, entry_id: int) -> RetailPLEntry:
    row = _find(db, store_id, entry_id)
    db.delete(row)
    db.flush()
    return row


def set_bank_line(
    db: Session, store_id: int, slug: str, counted: bool, *,
    user_id: int | None,
) -> str:
    """Count a bank category on the statement, or not (the books hold
    that money already). Returns its name. The caller commits."""
    cat = categories(db, store_id).get(slug)
    # A bank category that means the lottery's commission shows as that.
    if cat is None and slug != LOTTERY:
        raise LookupError("That bank category was not found.")
    row = one_row(
        db, RetailPLBankLine, dict(store_id=store_id, slug=slug),
        counted=counted,
    )
    row.counted, row.updated_by = counted, user_id
    db.flush()
    return cat.name if cat is not None else slug


__all__ = [
    "Option", "delete_entry", "entries_between", "entry_options",
    "named_category", "save_entry", "set_bank_line",
]
