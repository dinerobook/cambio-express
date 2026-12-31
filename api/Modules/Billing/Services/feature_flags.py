"""Feature-flag + add-on resolution.

Two related helpers, both pure reads:
  store_feature_enabled — per-store override → global default →
                          fail-open (undeclared flag = True).
  store_has_addon       — predicate over the comma-separated
                          Store.addons string.

Per CLAUDE.md invariant #6: undeclared flags fail open. Don't
change that without a coordinated plan — there are gated routes
that depend on it for forward-compat with new flag keys.
"""
from sqlalchemy.orm import Session

from api.Modules.Billing.Models import (
    FeatureFlag,
    Store,
    StoreFeatureOverride,
)
from api.Modules.Billing.Services.store_state import store_addon_keys


# ── Business-type module bundles (the pivot, HANDOFF.md §2) ────────
#
# ``module_*`` flags gate whole PRODUCT MODULES per business type —
# a convenience store shouldn't see the money-transfer ledger it
# never uses, while the original MSB profile keeps everything. The
# resolution order in ``store_feature_enabled`` slots the bundle
# BETWEEN the per-store override and the global default, so:
#   • superadmin can still flip any module per store (override wins),
#   • non-module flags behave exactly as before,
#   • an unknown business_type falls through to the old behavior
#     (fail-open — same spirit as CLAUDE.md invariant #6).
#
# NOTE: module flags are a product/UX boundary, not a security
# boundary — routes stay store-scoped regardless. When modules
# become billing-tiered, add backend enforcement at that point.
MODULE_FLAG_KEYS = (
    "module_money_services", "module_day_close", "module_price_book",
)

# A switch that is gone (Returned checks follow Money services, owner,
# 2026-12-30). A page left open over the deploy still asks for it, so a
# store with money services is told "on" for one more release
# (BACKLOG "After the Expenses release").
_ASKED_BY_OLD_PAGES = ("module_check_cashing",)

# Not a switch: the add-on whose page a store keeps with money services
# off, because it pays for it. The menu asks for this one name.
TV_DISPLAY_PAGE = "tv_display"

# Upgrades that became how DineroBook works (owner, 2026-12-16: "make
# them permanent features without switches for all"): on for every
# store, whatever a stored override or registry row says. They are
# off the superadmin store page and an override for one is refused
# (409 ``flag_permanent``). The stored rows stay untouched (no data
# change) and are simply never read. A switch that is still being
# built or tested, a business module, an add-on or a store email
# keeps its switch.
PERMANENT_FLAG_KEYS = frozenset({
    "bank_matching", "notification_bell", "pl_transactions",
    "ach_auto_reconcile", "transfer_receipt",
    # Owner, 2026-12-16 ("reconcile in one place ... a full feature
    # without any switches"): Money → Reconcile and its one engine.
    "reconcile_one_place",
})

# Opt-in flags that show a sidebar group or page, sent to the SPA
# beside the module flags (``features`` on /auth/session-status) so
# its nav can hide it. Resolved with ``opt_in_flag_enabled`` (never
# fails open).
# ``register_day_book``: the Chart of accounts page (Retail).
# ``fuel_book``: the Fuel page (Retail; ``FOLLOWS_MODULE``).
# ``transfer_receipt``: Print receipt on a money transfer (MSB).
OPT_IN_NAV_FLAG_KEYS = (
    "check_desk", "register_day_book", "fuel_book", "transfer_receipt",
)

# A page that is on by itself wherever its module is, and keeps its
# switch for the store that has no use for it (owner, 2026-12-28, the
# Fuel book: on for every Retail store, off by hand for one without
# pumps). The store's own switch wins; with none, the module answers.
# The registry row's default is never read for these: live databases
# still hold the "off" it was seeded with.
FOLLOWS_MODULE: dict[str, str] = {"fuel_book": "module_day_close"}

_BUSINESS_TYPE_MODULE_DEFAULTS: dict[str, dict[str, bool]] = {
    # module_money_services: money-transfer ledger + ACH batches +
    # sender directory + the MSB daily book, returned checks and the
    # Monthly P&L.
    # module_day_close: register/shift Z-report totals + department
    # sales (P1-7). ON for the retail types; OFF for msb_hybrid,
    # whose day-close is the daily book itself.
    # module_price_book: item catalog + vendors (P2-1). ON for the
    # retail types (shelves full of scannable items); OFF for the
    # pure money-services profile, which has no shelf inventory.
    "cstore": {
        "module_money_services": False,
        "module_day_close": True,
        "module_price_book": True,
    },
    "gas_station": {
        "module_money_services": False,
        "module_day_close": True,
        "module_price_book": True,
    },
    "grocery": {
        "module_money_services": False,
        "module_day_close": True,
        "module_price_book": True,
    },
    "msb_hybrid": {
        "module_money_services": True,
        "module_day_close": False,
        "module_price_book": False,
    },
}


def module_bundle_default(
    business_type: str | None, flag_key: str,
) -> bool | None:
    """The business-type bundle's answer for a module flag, or None
    when the bundle has no opinion (non-module flag, or unknown
    type)."""
    if business_type is None:
        return None
    return _BUSINESS_TYPE_MODULE_DEFAULTS.get(business_type, {}).get(flag_key)


def store_feature_enabled(
    db: Session, store: Store | None, flag_key: str,
) -> bool:
    """Resolve a feature flag for a store.

    Lookup priority:
      1. per-store override (StoreFeatureOverride row) — if present,
         that value wins regardless of the global default.
      2. business-type module bundle (``module_*`` flags only) —
         which modules this kind of business gets by default; a
         ``FOLLOWS_MODULE`` flag asks its module instead.
      3. global default (FeatureFlag.enabled_by_default).
      4. fail-open: undeclared flag → True (CLAUDE.md invariant #6).

    Reads the same DB the legacy helper does; the only difference is
    the explicit `db` parameter so the Service can be exercised from
    any caller (FastAPI, CLI, tests).

    A permanent feature (``PERMANENT_FLAG_KEYS``) is always on.
    """
    if flag_key in PERMANENT_FLAG_KEYS:
        return True
    if store is not None:
        override = (
            db.query(StoreFeatureOverride)
              .filter_by(store_id=store.id, flag_key=flag_key)
              .first()
        )
        if override is not None:
            return bool(override.enabled)
        bundled = module_bundle_default(
            getattr(store, "business_type", None), flag_key,
        )
        if bundled is not None:
            return bundled
    if flag_key in FOLLOWS_MODULE:
        return store_feature_enabled(db, store, FOLLOWS_MODULE[flag_key])
    flag = db.query(FeatureFlag).filter_by(key=flag_key).first()
    if flag is None:
        # Unknown flag = allow by default (fail-open for undeclared
        # features). See CLAUDE.md invariant #6.
        return True
    return bool(flag.enabled_by_default)


def stores_feature_enabled(
    db: Session, stores: list[Store], flag_key: str,
) -> dict[int, bool]:
    """``store_feature_enabled`` for many stores at once, as
    ``{store_id: enabled}`` — two queries however many stores, for
    platform lists. Same priority: override → business-type bundle (or
    the module a flag follows) → global default → fail-open."""
    if not stores:
        return {}
    if flag_key in PERMANENT_FLAG_KEYS:
        return {int(s.id): True for s in stores}
    overrides = {
        int(row.store_id): bool(row.enabled)
        for row in db.query(StoreFeatureOverride).filter(
            StoreFeatureOverride.flag_key == flag_key,
            StoreFeatureOverride.store_id.in_([s.id for s in stores]),
        )
    }
    if flag_key in FOLLOWS_MODULE:
        followed = stores_feature_enabled(db, stores, FOLLOWS_MODULE[flag_key])
        return {**followed, **overrides}
    flag = db.query(FeatureFlag).filter_by(key=flag_key).first()
    fallback = True if flag is None else bool(flag.enabled_by_default)
    out: dict[int, bool] = {}
    for store in stores:
        sid = int(store.id)
        if sid in overrides:
            out[sid] = overrides[sid]
            continue
        bundled = module_bundle_default(
            getattr(store, "business_type", None), flag_key,
        )
        out[sid] = fallback if bundled is None else bundled
    return out


def opt_in_flag_enabled(db: Session, store_id: int, flag_key: str) -> bool:
    """Resolve an OPT-IN flag: a switch for new behaviour that must
    stay off until someone turns it on (the owner's store first,
    every store once it has proven itself).

    Lookup: per-store override → the module it follows
    (``FOLLOWS_MODULE``) → the registry row's default → the default
    declared in ``DEFAULT_FEATURE_FLAGS`` → off. Unlike
    ``store_feature_enabled`` it never fails open: a database with no
    registry row yet (a test database, a boot before the seed) reads
    the declared default, so nothing changes for a store until it is
    switched on. A permanent feature (``PERMANENT_FLAG_KEYS``) is
    always on.
    """
    if flag_key in PERMANENT_FLAG_KEYS:
        return True
    override = (
        db.query(StoreFeatureOverride)
          .filter_by(store_id=store_id, flag_key=flag_key)
          .first()
    )
    if override is not None:
        return bool(override.enabled)
    if flag_key in FOLLOWS_MODULE:
        store = db.get(Store, store_id)
        return store is not None and store_feature_enabled(
            db, store, FOLLOWS_MODULE[flag_key],
        )
    flag = db.query(FeatureFlag).filter_by(key=flag_key).first()
    if flag is not None:
        return bool(flag.enabled_by_default)
    from api.Core.Bootstrap import DEFAULT_FEATURE_FLAGS
    for key, _label, _desc, default in DEFAULT_FEATURE_FLAGS:
        if key == flag_key:
            return bool(default)
    return False


def enabled_module_flags(db: Session, store: Store | None) -> list[str]:
    """The module flags currently ON for this store — the SPA reads
    this off /auth/session-status to decide which nav sections and
    routes to show. ``store=None`` (superadmin / owner without store
    scope) enables everything: platform operators see all modules."""
    if store is None:
        return [*MODULE_FLAG_KEYS, TV_DISPLAY_PAGE]
    on = [
        key for key in MODULE_FLAG_KEYS
        if store_feature_enabled(db, store, key)
    ]
    if "module_money_services" in on:
        on += (TV_DISPLAY_PAGE, *_ASKED_BY_OLD_PAGES)
    elif store_has_addon(store, TV_DISPLAY_PAGE):
        on.append(TV_DISPLAY_PAGE)
    return on + [
        key for key in OPT_IN_NAV_FLAG_KEYS
        if opt_in_flag_enabled(db, int(store.id), key)
    ]


def module_on(db: Session, store_id: int, key: str) -> bool:
    """Whether a business module is on for a store: what a page or a job
    of that module asks before it does anything."""
    return store_feature_enabled(db, db.get(Store, store_id), key)


def store_has_addon(store: Store | None, addon_key: str) -> bool:
    """Single predicate every add-on-gated route uses.

    Reads the comma-separated `Store.addons` field; doesn't touch
    the DB. Future `customer.subscription.updated` syncs that flip
    add-ons via the same field automatically propagate to every
    gated surface.
    """
    return addon_key in store_addon_keys(store)
