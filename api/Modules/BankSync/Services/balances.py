"""Each bank account's balance, saved once a day.

The app kept only an account's latest balance; the month-end tally
(owner, 2026-12-23) needs the one of a given day. The rules
(BankSync INVARIANTS.md "Daily balances"):

* The day is the store's day of the bank's own ``as_of`` time, never
  the day we happened to read it. The last balance of a day wins.
* A balance the bank did not give is not saved. Never a zero.
* Stripe fetches a balance in the background: the sync first reads
  the one that is ready, then asks for the next, at most once a day
  per account (Stripe may charge for each). ``refreshed_balance``
  brings it the same minute; without that event the next sync does.
* A fault here never fails the bank sync.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable

import stripe
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Core.Clock import (
    local_day_of, local_today, utc_from_timestamp, utc_now,
)
from api.Core.Database import one_row
from api.Modules.BankSync.Models import BankDailyBalance, StripeBankAccount
from api.Modules.BankSync.Services.fc_accounts import _read, upsert_fc_account

logger = logging.getLogger(__name__)


def _moment(raw: Any) -> datetime | None:
    try:
        return utc_from_timestamp(int(raw)) if raw else None
    except (TypeError, ValueError):
        return None


def read_balance(api_obj: Any, currency: str) -> tuple[int, datetime] | None:
    """(cents, as of) of a Stripe account, or None when the bank gave
    no balance in the account's currency or no time for it."""
    bal = _read(api_obj, "balance")
    if not bal:
        return None
    current = _read(bal, "current")
    if isinstance(current, dict):
        current = current.get(currency)
    as_of = _moment(_read(bal, "as_of"))
    if as_of is None or current is None:
        return None
    try:
        return int(current), as_of
    except (TypeError, ValueError):
        return None


def save_daily_balance(db: Session, account: Any, api_obj: Any) -> None:
    """Save the balance in ``api_obj`` on its own day. An older
    balance never replaces a newer one of the same day. Caller
    commits."""
    from api.Modules.Tenancy.Models import Store

    found = read_balance(api_obj, account.currency or "usd")
    if found is None:
        return
    cents, as_of = found
    store = db.get(Store, account.store_id)
    row = one_row(
        db, BankDailyBalance,
        {"stripe_bank_account_id": account.id,
         "balance_date": local_day_of(as_of, store.timezone if store else None)},
        store_id=account.store_id, balance_cents=cents, as_of=as_of,
    )
    if as_of > row.as_of:
        row.balance_cents, row.as_of = cents, as_of
    db.flush()


def _may_ask(api_obj: Any, today: date, timezone: str | None) -> bool:
    """Whether to ask Stripe for a new balance now: not already asked
    today, none on its way, and Stripe allows one."""
    last = _read(api_obj, "balance_refresh")
    if not last:
        return True
    asked = _moment(_read(last, "last_attempted_at"))
    if asked is not None and local_day_of(asked, timezone) >= today:
        return False
    if _read(last, "status") == "pending":
        return False
    allowed = _moment(_read(last, "next_refresh_available_at"))
    return allowed is None or allowed <= utc_now()


def update_daily_balances(db: Session, store: Any, accounts: Iterable[Any]) -> None:
    """The bank sync's step: save the balance Stripe has ready for
    each account, then ask for today's. Commits per account; a fault
    is logged and never reaches the sync."""
    timezone = store.timezone
    today = local_today(timezone)
    for account_id, fc_id in [(a.id, a.stripe_account_id) for a in accounts]:
        try:
            api_obj = stripe.financial_connections.Account.retrieve(fc_id)
            save_refreshed_balance(db, api_obj)
            if _may_ask(api_obj, today, timezone):
                stripe.financial_connections.Account.refresh_account(
                    fc_id, features=["balance"],
                )
        except Exception:
            db.rollback()
            logger.warning(
                "Daily balance failed for bank account %s", account_id, exc_info=True,
            )


def save_refreshed_balance(db: Session, api_obj: Any) -> None:
    """Save the balance a Stripe account came with: from the sync, or
    from the ``refreshed_balance`` event that says the one it asked for
    is ready. An unknown or disconnected account is left alone, so a
    late answer never connects it again. Commits."""
    account = (
        db.query(StripeBankAccount)
          .filter_by(stripe_account_id=str(_read(api_obj, "id")), enabled=True)
          .first()
    )
    if account is not None:
        upsert_fc_account(db, account.store_id, api_obj)
        db.commit()


@dataclass(frozen=True)
class BalanceOnDay:
    account: Any
    # None: no balance was saved on or before the day.
    saved: BankDailyBalance | None


def balances_on(db: Session, store_id: int, day: date) -> list[BalanceOnDay]:
    """Each account's balance on ``day``: the one saved that day, else
    the last one before it (its own date says so). An account
    disconnected by then is left out. Reading only."""
    from api.Modules.BankSync.Repositories import list_accounts
    from api.Modules.Tenancy.Models import Store

    store = db.get(Store, store_id)
    timezone = store.timezone if store else None
    newest = (
        db.query(BankDailyBalance.stripe_bank_account_id.label("account"),
                 func.max(BankDailyBalance.balance_date).label("day"))
          .filter(BankDailyBalance.store_id == store_id,
                  BankDailyBalance.balance_date <= day)
          .group_by(BankDailyBalance.stripe_bank_account_id)
          .subquery()
    )
    saved = {
        int(b.stripe_bank_account_id): b
        for b in db.query(BankDailyBalance).join(
            newest,
            (BankDailyBalance.stripe_bank_account_id == newest.c.account)
            & (BankDailyBalance.balance_date == newest.c.day))
    }
    return [
        BalanceOnDay(a, saved.get(int(a.id)))
        for a in list_accounts(db, [store_id])
        if a.disconnected_at is None
        or local_day_of(a.disconnected_at, timezone) > day
    ]


__all__ = [
    "BalanceOnDay", "balances_on", "read_balance", "save_daily_balance",
    "save_refreshed_balance", "update_daily_balances",
]
