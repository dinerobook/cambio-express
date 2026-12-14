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
        store_company_services, store_money_order_charges,
        store_mt_company_money_orders, store_mt_company_roster,
    )
    money_orders = store_mt_company_money_orders(store)
    charges = store_money_order_charges(store)
    services = store_company_services(store)
    return [
        MTCompanyEntry(
            name=name, enabled=enabled,
            money_orders=money_orders.get(name, True),
            money_order_charge=charges.get(name.lower(), 0.0),
            services=CompanyServices(**services.get(name, {})),
        )
        for name, enabled in store_mt_company_roster(store)
    ]


def money_services_settings(db: Session, store: Any) -> MoneyServicesSettings:
    from api.Modules.Billing.Services.feature_flags import opt_in_flag_enabled
    from api.Modules.Transfers.Services import store_transfer_countries
    return MoneyServicesSettings(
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
