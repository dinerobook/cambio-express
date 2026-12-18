"""Store settings → Money services: the read shape and the one rule
about which store-info fields belong to it.

The fields themselves stay where they always were (``Store`` columns,
written by ``update_store_info``); this module only says which of them
are Money services settings, so the ``money_services`` box guards them
on both routes that can write them.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from api.Core.Money import to_cents, to_dollars

from api.Modules.Admin.Requests.money_services import MoneyServicesSettings
from api.Modules.Admin.Requests.store_info import (
    CompanyServices, MTCompanyEntry,
)

# Store-info fields that are Money services settings. A write to any
# of them needs ``money_services.update`` (the General tab's
# ``settings.update`` is not enough).
MONEY_SERVICES_FIELDS: frozenset[str] = frozenset({
    "mt_companies", "transfer_countries", "federal_tax_rate",
    "receipt_logo_url", "receipt_footer", "receipt_tax_id",
})

# Of those, the plain values a stale General tab (one opened before
# they moved to Money services) still sends with every save. Sending
# the value already stored changes nothing, so it needs no box.
_SCALAR_FIELDS = (
    "federal_tax_rate", "receipt_logo_url", "receipt_footer",
    "receipt_tax_id",
)


def changes_money_services(store: Any, fields: dict[str, Any]) -> bool:
    """True when a store-info write would change a Money services
    setting. A roster or country list counts whenever it is sent; a
    plain value only when it differs from what is stored."""
    if "mt_companies" in fields and fields["mt_companies"] is not None:
        return True
    if ("transfer_countries" in fields
            and fields["transfer_countries"] is not None):
        return True
    for key in _SCALAR_FIELDS:
        if key not in fields or fields[key] is None:
            continue
        stored = getattr(store, key, None)
        if key == "federal_tax_rate":
            if abs(float(fields[key]) - float(stored or 0)) > 1e-9:
                return True
        elif str(fields[key]) != str(stored or ""):
            return True
    return False


def mt_company_rows(store: Any) -> list[MTCompanyEntry]:
    """The full roster (enabled and hidden) with every per-company
    setting, in roster order."""
    from api.Modules.Transfers.Services import (
        store_company_agent_numbers, store_company_services,
        store_money_order_charges,
        store_mt_company_money_orders, store_mt_company_roster,
    )
    agents = store_company_agent_numbers(store)
    money_orders = store_mt_company_money_orders(store)
    charges = store_money_order_charges(store)
    services = store_company_services(store)
    return [
        MTCompanyEntry(
            name=name, enabled=enabled,
            money_orders=money_orders.get(name, True),
            money_order_charge=charges.get(name.lower(), 0.0),
            services=CompanyServices(**services.get(name, {})),
            agent_number=agents.get(name.lower(), ""),
        )
        for name, enabled in store_mt_company_roster(store)
    ]


# Fields the Money services route writes itself (they are not
# store-info fields, and the General tab never sends them).
BANK_FIELDS: frozenset[str] = frozenset({
    "msb_bank", "msb_bank_account_id", "return_check_fee_default",
    "ach_small_difference", "msb_bank_since",
})


def _connected_accounts(db: Session, store_id: int) -> list[Any]:
    from api.Modules.BankSync.Models import StripeBankAccount
    return (
        db.query(StripeBankAccount)
          .filter(
              StripeBankAccount.store_id == store_id,
              StripeBankAccount.disconnected_at.is_(None),
          )
          .order_by(StripeBankAccount.id)
          .all()
    )


def apply_bank_settings(
    db: Session, store: Any, fields: dict[str, Any], *, can_see_bank: bool,
) -> None:
    """Write the bank and returned check fields of a Money services
    save. Raises ValueError (a 422) for an unknown bank, an account
    that is not this store's, or an account picked by a caller who
    may not see the store's bank; PermissionError for the last."""
    from api.Modules.BankSync.Services.msb_banks import (
        effective_msb_bank, msb_bank_for_key,
    )
    if "msb_bank" in fields:
        key = str(fields["msb_bank"] or "").strip().lower()
        if key and msb_bank_for_key(key, db) is None:
            raise ValueError("Pick a bank from the list.")
        before = effective_msb_bank(store).key
        store.msb_bank = key or None
        if effective_msb_bank(store).key != before:
            # A new bank (owner, Q25-Q27): its rules apply from the day
            # picked (today unless one is sent) and all start on; rows
            # before that day keep the answers they have.
            since = fields.get("msb_bank_since")
            if since is None:
                from api.Core.Clock import store_local_today
                since = store_local_today(db, int(store.id))
            store.msb_bank_since = since
            store.msb_bank_rules_off = None
    if "msb_bank_account_id" in fields:
        account_id = int(fields["msb_bank_account_id"] or 0)
        if account_id:
            if not can_see_bank:
                raise PermissionError("bank_sync.read")
            if account_id not in {
                int(a.id) for a in _connected_accounts(db, int(store.id))
            }:
                raise ValueError("Pick one of the store's connected accounts.")
        store.msb_bank_account_id = account_id or None
    if "return_check_fee_default" in fields:
        fee = round(float(fields["return_check_fee_default"] or 0), 2)
        store.return_check_fee_default = fee or None
    if "ach_small_difference" in fields:
        # None in the body = untouched; a number is the new amount
        # ($0 = always ask).
        store.ach_small_difference_cents = to_cents(float(fields["ach_small_difference"] or 0))


def money_services_settings(
    db: Session, store: Any, *, can_see_bank: bool = False,
) -> MoneyServicesSettings:
    from api.Modules.Admin.Requests.money_services import (
        MsbBankAccountOption, MsbBankOption,
    )
    from api.Modules.BankSync.Services.msb_banks import (
        catalog, store_msb_bank,
    )
    from api.Modules.Batches.Services.ach_auto import small_difference_cents
    from api.Modules.Billing.Services.feature_flags import opt_in_flag_enabled
    from api.Modules.Transfers.Services import store_transfer_countries
    accounts = _connected_accounts(db, int(store.id))
    picked = store_msb_bank(store)
    return MoneyServicesSettings(
        msb_bank=picked.key if picked else None,
        msb_bank_account_id=(
            int(store.msb_bank_account_id)
            if store.msb_bank_account_id else None
        ),
        banks=[
            MsbBankOption(
                key=b.key, name=b.name, accounts=list(b.accounts),
                rules=[r.substring for r in b.rules],
            )
            for b in catalog(db).values()
        ],
        msb_bank_since=(
            store.msb_bank_since.isoformat() if store.msb_bank_since else ""
        ),
        bank_accounts_connected=len(accounts),
        bank_accounts=[
            MsbBankAccountOption(
                id=int(a.id), label=a.label, last4=a.last4 or "",
            )
            for a in accounts
        ] if can_see_bank else [],
        bank_accounts_visible=can_see_bank,
        return_check_fee_default=float(store.return_check_fee_default or 0),
        ach_small_difference=to_dollars(small_difference_cents(store)),
        mt_companies=mt_company_rows(store),
        transfer_countries=store_transfer_countries(store),
        federal_tax_rate=float(store.federal_tax_rate or 0),
        receipt_enabled=opt_in_flag_enabled(
            db, int(store.id), "transfer_receipt",
        ),
        receipt_logo_url=store.receipt_logo_url or "",
        receipt_footer=store.receipt_footer or "",
        receipt_tax_id=store.receipt_tax_id or "",
    )
