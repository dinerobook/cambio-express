"""RetailPL — the expenses and other income a person types on the Daily
book's Expenses tab."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from api.Core.Clock import iso_or_none, utc_now
from api.Core.Database import lock_store, one_row
from api.Modules.RetailPL.Models import (
    RetailExpenseCategory, RetailPLBankLine, RetailPLEntry, RetailPLFigure,
)
from api.Modules.RetailPL.Services import expense_categories as names
from api.Modules.RetailPL.Services.expense_categories import (
    BANK_CHARGES, BUILT_IN, CHARGES_ELSEWHERE, EXPENSE, FUEL, LOTTERY, Option,
)
from api.Modules.RetailPL.Services.figures import FUEL_COST
from api.Modules.RetailPL.Services.money import (
    CASH, Held, categories, held_elsewhere, month_of, whole_months,
)
from api.Modules.RetailPL.Services.shapes import ChangedMeanwhile, RetailPLError

# How an expense was paid, or income came in. The register's own cash is
# none of them: that is the day's Daily book.
PAID_BY = ("check", "bank", "card", CASH)
# A slip of the finger, not a bill.
MAX_CENTS = 100_000_000_00
MAX_NOTE = 200
FUEL_CHANGED = (
    "This month's fuel cost was changed by hand. To use another figure, "
    "press “Change the fuel cost” on the Retail P&L."
)
REFUSED = {
    "fuel_invoices": (
        "This month's fuel cost fills itself from Fuel → Invoices. To use "
        "your own figure, press “Change the fuel cost” on the Retail P&L."
    ),
    "lottery_line": (
        "A Daily book line has the lottery commission. To use your own "
        "figure, press Change on that line of the Retail P&L."
    ),
    "monthly_pl": CHARGES_ELSEWHERE,
}


@dataclass(frozen=True)
class Said:
    """An expense as the person's popup says it."""
    section: str
    day: date
    cents: int
    # A name's slug or a built-in kind; "" beside a new name.
    slug: str
    note: str
    paid_by: str | None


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
    return held_elsewhere(
        db, store_id, line_months=months[LOTTERY],
        money_services=names.money_services_on(db, store_id),
    )


def _refuse_held(db: Session, store_id: int, slug: str, day: date) -> None:
    """Money another page already counts that month is not typed beside
    it: it would change nothing, so it is never taken in silence."""
    if slug not in (FUEL, LOTTERY, BANK_CHARGES):
        return
    reason = _held(db, store_id, day).reason(slug, day)
    if reason is not None:
        raise RetailPLError(REFUSED[reason])
    if slug == FUEL and db.query(RetailPLFigure.id).filter_by(
        store_id=store_id, month=day.replace(day=1), key=FUEL_COST,
    ).first() is not None:
        raise RetailPLError(FUEL_CHANGED)


def _check_said(said: Said, was: RetailPLEntry | None) -> None:
    if said.section not in names.SECTIONS:
        raise RetailPLError("Pick Expenses or Other income.")
    if said.cents <= 0:
        raise RetailPLError("Type an amount above zero.")
    if said.cents > MAX_CENTS:
        raise RetailPLError("That amount is too large.")
    # One typed before the question was asked may stay without it.
    never_asked = was is not None and was.paid_by is None
    if said.paid_by not in PAID_BY and not (
        said.paid_by is None and never_asked
    ):
        raise RetailPLError("Pick how it was paid.")


def _pick(
    options: Iterable[Option], said: Said, was: RetailPLEntry | None,
) -> str:
    """The slug the money is on. A name deleted since stays on what it
    was on, but is not picked again."""
    if was is not None and said.slug == was.slug:
        return said.slug
    for option in options:
        if option.slug == said.slug and option.section == said.section:
            return option.slug
    raise RetailPLError(
        "Pick what the money was for." if said.section == EXPENSE
        else "Pick where the money came from.",
    )


def named(
    db: Session, store_id: int, name: str, section: str, *,
    user_id: int | None,
) -> tuple[str, RetailExpenseCategory | None]:
    """The slug of a name typed in the popup, and its row when it was
    made now. One the store has already is that one."""
    kind = names.built_in(name, section)
    if kind is not None and BUILT_IN[kind][0] == section:
        return kind, None
    key = names.name_key(name)
    for c in names.store_names(db, store_id, deleted=False):
        if c.section == section and names.name_key(c.name) == key:
            return c.slug, None
    made = names.add_name(db, store_id, name, section, user_id=user_id)
    return made.slug, made


def save_entry(
    db: Session, store_id: int, said: Said, *, user_id: int | None,
    entry_id: int | None = None, seen_at: str | None = None,
    new_name: str = "",
) -> tuple[RetailPLEntry, RetailExpenseCategory | None]:
    """Add an expense, or change ``entry_id``. Returns it, and the name
    made with it. ``seen_at``: the version the person's popup was opened
    on; one changed since is refused. The caller commits."""
    # Two people on one expense, or a name deleted this moment.
    lock_store(db, store_id)
    was = find_entry(db, store_id, entry_id) if entry_id is not None else None
    if was is not None and seen_at != version(was):
        raise ChangedMeanwhile(
            "This one was changed meanwhile. Open it again to see it as it "
            "is now.",
        )
    _check_said(said, was)
    made = None
    if new_name.strip():
        slug, made = named(
            db, store_id, new_name, said.section, user_id=user_id,
        )
    else:
        slug = _pick(names.expense_options(db, store_id), said, was)
    if was is None or (slug, month_of(said.day)) != (was.slug, month_of(was.day)):
        _refuse_held(db, store_id, slug, said.day)
    row = was or RetailPLEntry(store_id=store_id, created_by=user_id)
    row.day, row.slug, row.amount_cents = said.day, slug, said.cents
    row.paid_by = said.paid_by
    row.note = " ".join(said.note.split())[:MAX_NOTE]
    # A save that changes nothing is still a new version.
    row.updated_at = utc_now()
    db.add(row)
    db.flush()
    return row, made


def version(row: RetailPLEntry) -> str:
    """What a popup sends back to say which version it was opened on."""
    return iso_or_none(row.updated_at) or ""


def find_entry(db: Session, store_id: int, entry_id: int) -> RetailPLEntry:
    row = db.query(RetailPLEntry).filter_by(
        id=entry_id, store_id=store_id,
    ).first()
    if row is None:
        raise LookupError("That one was not found. Refresh the page.")
    return row


def delete_entry(db: Session, store_id: int, entry_id: int) -> RetailPLEntry:
    # Two people on one expense: the second finds it gone.
    lock_store(db, store_id)
    row = find_entry(db, store_id, entry_id)
    db.delete(row)
    db.flush()
    return row


def said_name(db: Session, slug: str) -> str:
    """What the audit log calls what an expense is for."""
    if slug in BUILT_IN:
        return BUILT_IN[slug][1][0]
    return names.names_of(db, [slug]).get(slug, slug)


def set_bank_line(
    db: Session, store_id: int, slug: str, counted: bool, *,
    user_id: int | None,
) -> str:
    """Count a bank category on the statement, or not (the books hold
    that money already). Returns its name. The caller commits."""
    # A bank row on "Lottery commission" shows as the lottery's line.
    if slug != LOTTERY and slug not in categories(db, store_id):
        raise LookupError("That bank category was not found.")
    row = one_row(
        db, RetailPLBankLine, dict(store_id=store_id, slug=slug),
        counted=counted,
    )
    row.counted, row.updated_by = counted, user_id
    db.flush()
    return said_name(db, slug)


__all__ = [
    "MAX_CENTS", "MAX_NOTE", "PAID_BY", "Said", "delete_entry",
    "entries_between", "find_entry", "named", "said_name", "save_entry",
    "set_bank_line", "version",
]
