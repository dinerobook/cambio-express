"""Tax-export year-picker helpers.

The year-picker dropdown on ``/app/admin/tax-export`` consumes
``list_year_choices`` + ``default_year`` to know what years to
offer. The actual ZIP build lives in ``tax_pack.py`` next door.
"""
from datetime import date
from typing import Any

from sqlalchemy import distinct, extract
from sqlalchemy.orm import Session

from api.Core.Clock import store_local_today


def list_year_choices(db: Session, store_id: int) -> list[int]:
    """Return every year that has at least one transfer or one
    daily report on this store, with Retail a Daily book day or an
    expense, plus this year and last year so a
    brand-new store still sees something to click. Sorted
    newest-first.

    "This year" is the store's calendar year (its saved timezone):
    on New Year's Eve evening the server's UTC day is already next
    year for a US store.

    Pure SQL — no commit.
    """
    from api.Modules.Billing.Services.feature_flags import module_on
    from api.Modules.DailyBook.Models import DailyReport
    from api.Modules.RetailPL.Models import RetailPLEntry
    from api.Modules.StoreBook.Models import StoreDailyEntry
    from api.Modules.Transfers.Models import Transfer

    today = store_local_today(db, store_id)
    years: set[int] = {today.year, today.year - 1}
    # ``model`` is a class; mypy reads ``type[Base]`` and can't see
    # the SQLAlchemy ``store_id`` Column at class-access position.
    # Loop variable typed ``Any`` keeps the filter call typed.
    pairs: list[tuple[Any, Any]] = [
        (Transfer.send_date,    Transfer),
        (DailyReport.report_date, DailyReport),
    ]
    if module_on(db, store_id, "module_day_close"):
        pairs += [
            (StoreDailyEntry.entry_date, StoreDailyEntry),
            (RetailPLEntry.day, RetailPLEntry),
        ]
    for col, model in pairs:
        rows = (
            db.query(distinct(extract("year", col)))
              .filter(model.store_id == store_id)
              .all()
        )
        for (y,) in rows:
            if y is not None:
                years.add(int(y))
    return sorted(years, reverse=True)


def default_year(years: list[int], *, today: date) -> int:
    """Default selection is last calendar year — that's almost
    always what an operator wants when running a tax pack. Fall
    back to the most-recent year on the list if for any reason
    last year isn't present (shouldn't happen because
    list_year_choices seeds it). ``today`` is the store's day
    (``store_local_today``), the same anchor ``list_year_choices``
    uses."""
    if (today.year - 1) in years:
        return today.year - 1
    return years[0] if years else today.year - 1
