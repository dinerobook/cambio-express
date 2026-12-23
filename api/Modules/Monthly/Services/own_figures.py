"""The figure a person saved for a P&L line — Monthly INVARIANTS "The
person's own figure".

**An automatic figure fills its box; the box stays open** (owner,
2026-12-22). The bank, the daily books and the returned checks fill a
line by themselves; what the person changes and saves on the Monthly
P&L counts instead, for that line and that month, whatever arrives
later. The automatic figure stays readable beside it, and one press
goes back to it.

Any line can have one, and so can each of the store's own categories
(``plc_<id>``), so a store that connects no bank and keeps no daily book
types its whole P&L.

A month nobody touched has no row here and reads exactly as before.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from api.Core.Database import one_row
from api.Core.Money import to_cents, to_dollars
from api.Modules.Monthly.Models import MonthlyOwnFigure
from api.Modules.Monthly.Services.labels import UnknownMonthlyLineError

MAX_DOLLARS = 100_000_000.0


class FigureTooLarge(ValueError):
    """More money than a store's month can hold: a typing mistake."""


def own_figures(
    db: Session, store_id: int, year: int, month: int,
) -> dict[str, float]:
    """``{line: dollars}`` for the month. A figure on one of the
    store's own categories counts only while the store has them."""
    from api.Modules.Monthly.Services.custom_categories import PREFIX, enabled

    out = {
        str(r.line): to_dollars(int(r.amount_cents or 0))
        for r in db.query(MonthlyOwnFigure).filter_by(
            store_id=store_id, year=year, month=month,
        )
    }
    if any(k.startswith(PREFIX) for k in out) and not enabled(db, store_id):
        out = {k: v for k, v in out.items() if not k.startswith(PREFIX)}
    return out


def with_own(
    db: Session, store_id: int, custom: list[Any], own: dict[str, float],
) -> list[Any]:
    """The month's store-category lines with the person's figures on
    them; a category with nothing but a typed figure gets its line."""
    from api.Modules.Monthly.Services.custom_categories import (
        PREFIX, CustomLine, parent_names, store_categories,
    )

    for line in custom:
        line.auto = line.amount
    if not any(k.startswith(PREFIX) for k in own):
        return custom
    there = {c.slug: c for c in custom}
    cats = store_categories(db, store_id)
    names = parent_names(db, store_id, cats)
    out: list[Any] = []
    for cat in cats:
        found = there.get(cat.slug)
        if cat.slug in own:
            if found is None:
                found = CustomLine(
                    id=int(cat.id), slug=cat.slug, name=str(cat.name),
                    section=str(cat.section), amount=0.0,
                    parent=str(cat.parent or ""),
                    parent_name=names.get(cat.slug, ""),
                )
            found.amount, found.own = own[cat.slug], True
        if found is not None:
            out.append(found)
    return out


def _check(db: Session, store_id: int, line: str) -> None:
    from api.Modules.Monthly.Services.custom_categories import (
        category_id, enabled, find_category,
    )
    from api.Modules.Monthly.Services.monthly import (
        BELOW_NET_FIELDS, EXPENSE_FIELDS, INCOME_FIELDS,
    )

    if line in (
        *INCOME_FIELDS, *EXPENSE_FIELDS, *BELOW_NET_FIELDS, "cash_carry_forward",
    ):
        return
    cat = category_id(line)
    if (
        cat is None or line != f"plc_{cat}" or not enabled(db, store_id)
        or find_category(db, store_id, cat) is None
    ):
        raise UnknownMonthlyLineError(line)


def save_figures(
    db: Session, store_id: int, year: int, month: int,
    figures: dict[str, float | None], *, row: Any, user_id: int | None,
) -> None:
    """Save the lines a person changed. ``None`` takes their figure
    off: the line is automatic again, or empty when nothing fills it.
    So does a 0 on a line nothing fills: a cleared box says nothing. A 0
    over an automatic figure is a figure. ``row`` is the month's stored
    row; a line with a column of its own keeps what was typed there too.
    The caller commits."""
    from api.Modules.Monthly.Services.monthly import summarize_monthly
    from api.Modules.Monthly.Services.write import TYPED_COLUMNS

    if not figures:
        return
    for line, amount in figures.items():
        _check(db, store_id, line)
        if amount is not None and abs(amount) > MAX_DOLLARS:
            raise FigureTooLarge("That amount is too large.")
    now = summarize_monthly(db, store_id, year, month)
    filled = {f.line for f in now.auto_figures} if now is not None else set()
    if now is not None:
        # A line nobody could type before may hold a figure stored from
        # its source in a month the source no longer knows.
        now.own = {}
        filled |= {k for k in figures if k not in TYPED_COLUMNS
                   and not k.startswith("plc_") and now.value(k)}
    for line, amount in figures.items():
        which = dict(store_id=store_id, year=year, month=month, line=line)
        if amount is None or (to_cents(amount) == 0 and line not in filled):
            db.query(MonthlyOwnFigure).filter_by(**which).delete(
                synchronize_session="fetch",
            )
            typed = 0.0
        else:
            cents = to_cents(amount)
            own = one_row(db, MonthlyOwnFigure, which, amount_cents=cents)
            own.amount_cents, own.updated_by = cents, user_id
            typed = to_dollars(cents)
        if line in TYPED_COLUMNS:
            setattr(row, line, typed)
    db.flush()


__all__ = ["FigureTooLarge", "own_figures", "save_figures", "with_own"]
