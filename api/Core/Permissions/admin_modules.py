"""The Admin role follows the store's modules.

The owner (2026-12-04): "jese ek store ha us per msb ka module ha aur
retail ka nahi ha toh admin ko srif msb ki permission milegi aur baki
jo msb se link nahi jese users ya team jo bhi tha". A store's Admin
holds every action of every permission area whose module the store
has, plus every area that belongs to no module (people, settings,
reports, locking days); turning a module on or off for the store
changes the Admin at once.

Two exceptions (owner, 2026-12-10: "admin ka bolo ya owner ka role
bolo toh woo super admin edit kar sake"; departments "add aur edit ki
permission dengay bs delete ki nahi"):

- a box in ``ADMIN_OFF_BY_DEFAULT`` is off for every store's Admin
  until the platform turns it on;
- the platform (store page, Roles tab, Admin) may turn any box of an
  open area on or off for one store: ``Store.admin_boxes``. No store
  login, Admin included, ever changes it. A module that is off still
  takes all its boxes away, whatever is saved.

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
    "money_services": "module_money_services",
    "return_checks": "module_money_services",
    # The Monthly P&L is the money services' one; Retail has its own.
    "monthly": "module_money_services",
    "month_close": "module_money_services",
    "profit_split": "module_money_services",
    # The check cashing desk (opt-in while it is being built).
    "check_cashing": "check_desk",
    "check_cashing_manage": "check_desk",
    "check_cashing_checks": "check_desk",
    # Retail.
    "day_close": "module_day_close",
    "catalog": "module_price_book",
    "purchases": "module_price_book",
    "purchases_verify": "module_price_book",
    # Bank accounts.
    "bank_sync": "bank_sync",
    "bank_dismiss": "bank_sync",
    # Retail setup.
    "departments": "module_day_close",
    "register_connection": "module_day_close",
    # The page's Departments and Payment types need the register feed
    # too; its Custom fields and Expense categories do not.
    "chart_of_accounts": "module_day_close",
    "custom_fields": "module_day_close",
    "fuel": "fuel_book",
    "fuel_setup": "fuel_book",
    "fuel_invoices": "fuel_book",
    "retail_pl": "module_day_close",
    "expenses": "module_day_close",
    "expense_categories": "module_day_close",
    # TV display belongs to no switch here: the add-on a store pays
    # for is ``Store.addons``, which its routes check themselves
    # (``addon_tv_display`` only shows the add-on for sale).
}

MONEY_SERVICES = "module_money_services"

# Boxes a store's Admin does NOT hold until the platform turns them
# on for that store: every delete in Retail (owner, 2026-12-10 for
# departments, 2026-12-25 for the rest), and the Daily book's custom
# fields altogether (owner, 2026-12-29: he sets a store up himself and
# the store asks him for a new one). Undoing a fuel payment is a
# correction, not a delete: it stays with Edit.
ADMIN_OFF_BY_DEFAULT: frozenset[tuple[str, str]] = frozenset({
    ("departments", "delete"),
    ("chart_of_accounts", "delete"),
    ("fuel_setup", "delete"),
    ("fuel_invoices", "delete"),
    ("expenses", "delete"),
    ("expense_categories", "delete"),
    ("catalog", "delete"),
    ("purchases", "delete"),
    ("custom_fields", "update"),
    ("custom_fields", "delete"),
})

# Switches that never fail open: the module still being built and the
# Retail pages a superadmin opens per store, plus the fuel book, which
# is on with Day close unless switched off (``FOLLOWS_MODULE``).
_OPT_IN = frozenset({"check_desk", "register_day_book", "fuel_book"})

# A store's open switches, kept as briefly as Casbin keeps its policy
# copy (2 s), so a permission check does not read the flags on every
# call. The tests set 0.
_TTL = float(os.environ.get("ADMIN_MODULES_CACHE_SECONDS", "2"))
_cache: dict[
    int, tuple[float, frozenset[str] | None, dict[str, bool]]
] = {}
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


def clean_admin_boxes(raw: object) -> dict[str, bool]:
    """``Store.admin_boxes`` as {"resource.action": bool}; anything
    else in the column is ignored."""
    if not isinstance(raw, dict):
        return {}
    return {
        str(k): bool(v) for k, v in raw.items()
        if isinstance(k, str) and "." in k and isinstance(v, bool)
    }


def _read_store(
    store_id: int,
) -> tuple[frozenset[str] | None, dict[str, bool]]:
    """The store's open switches (None: there is no such store) and
    the Admin boxes the platform changed."""
    from api.Core.Database import SessionLocal
    from api.Modules.Billing.Services.feature_flags import (
        opt_in_flag_enabled, store_feature_enabled,
    )
    from api.Modules.Tenancy.Models import Store
    with SessionLocal() as db:
        store = db.get(Store, int(store_id))
        if store is None:
            return None, {}
        keys = set(RESOURCE_MODULE.values())
        return frozenset(
            key for key in keys
            if (
                opt_in_flag_enabled(db, int(store_id), key)
                if key in _OPT_IN
                else store_feature_enabled(db, store, key)
            )
        ), clean_admin_boxes(store.admin_boxes)


def _store_entry(
    store_id: int,
) -> tuple[frozenset[str] | None, dict[str, bool]]:
    now = time.monotonic()
    with _lock:
        hit = _cache.get(int(store_id))
        if hit is not None and now - hit[0] < _TTL:
            return hit[1], hit[2]
    modules, boxes = _read_store(int(store_id))
    with _lock:
        _cache[int(store_id)] = (now, modules, boxes)
    return modules, boxes


def store_open_modules(store_id: int) -> frozenset[str]:
    """The module switches that are on for the store."""
    return _store_entry(int(store_id))[0] or frozenset()


def store_admin_boxes(store_id: int) -> dict[str, bool]:
    """The Admin boxes the platform changed for the store."""
    return dict(_store_entry(int(store_id))[1])


def admin_boxes_open(
    store_id: int, resources: list[str],
) -> set[tuple[str, str]]:
    """Every action of every area the store's modules open, plus the
    areas that belong to no module: what the platform may give the
    store's Admin."""
    from api.Core.Permissions import actions_for
    open_modules = store_open_modules(int(store_id))
    return {
        (resource, action)
        for resource in resources
        if RESOURCE_MODULE.get(resource) is None
        or RESOURCE_MODULE[resource] in open_modules
        for action in actions_for(resource)
    }


def closed_money_services(
    store_id: int, grants: set[tuple[str, str]],
) -> set[tuple[str, str]]:
    """The boxes of ``grants`` that belong to the money services of a
    store that has them switched off (nobody switched anything off at a
    store that is not there)."""
    theirs = {g for g in grants if RESOURCE_MODULE.get(g[0]) == MONEY_SERVICES}
    if not theirs:
        return set()
    modules = _store_entry(int(store_id))[0]
    if modules is None or MONEY_SERVICES in modules:
        return set()
    return theirs


def admin_grants(
    store_id: int, resources: list[str],
) -> set[tuple[str, str]]:
    """What the store's Admin holds: the open boxes less those off by
    default, then the platform's changes for this store."""
    open_boxes = admin_boxes_open(int(store_id), resources)
    held = open_boxes - ADMIN_OFF_BY_DEFAULT
    for key, on in store_admin_boxes(int(store_id)).items():
        resource, _, action = key.partition(".")
        box = (resource, action)
        if box not in open_boxes:
            continue
        if on:
            held.add(box)
        else:
            held.discard(box)
    return held


__all__ = [
    "ADMIN_OFF_BY_DEFAULT", "MONEY_SERVICES", "RESOURCE_MODULE",
    "admin_boxes_open", "admin_grants", "clean_admin_boxes",
    "closed_money_services", "forget_store_modules",
    "store_admin_boxes", "store_open_modules",
]
