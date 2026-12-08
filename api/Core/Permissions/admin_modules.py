"""The Admin role follows the store's modules.

The owner (2026-12-04): "jese ek store ha us per msb ka module ha aur
retail ka nahi ha toh admin ko srif msb ki permission milegi aur baki
jo msb se link nahi jese users ya team jo bhi tha". A store's Admin
holds every action of every permission area whose module the store
has, plus every area that belongs to no module (people, settings,
reports, the Monthly P&L, locking days). Nothing is stored for it: no
store override, no global row and no editor changes it; turning a
module on or off for the store changes the Admin at once.

``RESOURCE_MODULE`` is the one map from a permission area to the
module switch it belongs to (the same parts the SPA draws in
``frontend/src/lib/storeModules.ts``). An area missing from it belongs
to no module and is always the Admin's.
"""
from __future__ import annotations

import os
import threading
import time

# Permission area → the store feature flag that opens it.
RESOURCE_MODULE: dict[str, str] = {
    # MSB: the money-transfer ledger, its customers, ACH batches and
    # the MSB daily book.
    "transfers": "module_money_services",
    "customers": "module_money_services",
    "batches": "module_money_services",
    "daily_book": "module_money_services",
    # Returned checks and the check-cashing entries of the daily book.
    "return_checks": "module_check_cashing",
    # The check cashing desk (opt-in while it is being built).
    "check_cashing": "check_desk",
    "check_cashing_manage": "check_desk",
    # Retail.
    "day_close": "module_day_close",
    "lottery": "module_lottery",
    "catalog": "module_price_book",
    "purchases": "module_price_book",
    # Bank accounts.
    "bank_sync": "bank_sync",
    "bank_dismiss": "bank_sync",
    # Retail setup.
    "departments": "module_day_close",
    "register_connection": "module_day_close",
    "chart_of_accounts": "register_day_book",
    "fuel_setup": "fuel_book",
    # TV display belongs to no switch here: the add-on a store pays
    # for is ``Store.addons``, which its routes check themselves
    # (``addon_tv_display`` only shows the add-on for sale).
}

# Switches that are off until someone turns them on (never fail open):
# the module still being built and the Retail pages a superadmin opens
# per store (``OPT_IN_NAV_FLAG_KEYS``).
_OPT_IN = frozenset({"check_desk", "register_day_book", "fuel_book"})

# A store's open switches, kept as briefly as Casbin keeps its policy
# copy (2 s), so a permission check does not read the flags on every
# call. The tests set 0.
_TTL = float(os.environ.get("ADMIN_MODULES_CACHE_SECONDS", "2"))
_cache: dict[int, tuple[float, frozenset[str]]] = {}
_lock = threading.Lock()


def forget_store_modules(store_id: int | None = None) -> None:
    """Drop the cached switches of one store, or of every store. Every
    path that changes a store's modules calls it, so the Admin
    follows at once rather than after the cache runs out."""
    with _lock:
        if store_id is None:
            _cache.clear()
        else:
            _cache.pop(int(store_id), None)


def _read_open_modules(store_id: int) -> frozenset[str]:
    from api.Core.Database import SessionLocal
    from api.Modules.Billing.Services.feature_flags import (
        opt_in_flag_enabled, store_feature_enabled,
    )
    from api.Modules.Tenancy.Models import Store
    with SessionLocal() as db:
        store = db.get(Store, int(store_id))
        if store is None:
            return frozenset()
        keys = set(RESOURCE_MODULE.values())
        return frozenset(
            key for key in keys
            if (
                opt_in_flag_enabled(db, int(store_id), key)
                if key in _OPT_IN
                else store_feature_enabled(db, store, key)
            )
        )


def store_open_modules(store_id: int) -> frozenset[str]:
    """The module switches that are on for the store."""
    now = time.monotonic()
    with _lock:
        hit = _cache.get(int(store_id))
        if hit is not None and now - hit[0] < _TTL:
            return hit[1]
    value = _read_open_modules(int(store_id))
    with _lock:
        _cache[int(store_id)] = (now, value)
    return value


def admin_grants(
    store_id: int, resources: list[str],
) -> set[tuple[str, str]]:
    """Every action of every area the store's modules open, plus the
    areas that belong to no module."""
    from api.Core.Permissions import actions_for
    open_modules = store_open_modules(int(store_id))
    return {
        (resource, action)
        for resource in resources
        if RESOURCE_MODULE.get(resource) is None
        or RESOURCE_MODULE[resource] in open_modules
        for action in actions_for(resource)
    }


__all__ = [
    "RESOURCE_MODULE", "admin_grants", "forget_store_modules",
    "store_open_modules",
]
