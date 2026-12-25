"""Test helper: switch a store's modules on or off.

The Admin role follows the store's modules (api/Core/Permissions/
admin_modules.py). The default test store is ``msb_hybrid``, whose
Retail modules (lottery, day close, price book) are off, so a test
that drives a Retail route as the store's Admin turns them on first.
"""
from tests._app import db, db_session

RETAIL_MODULES = ("module_lottery", "module_day_close", "module_price_book")


def set_store_modules(store_id: int, *keys: str, enabled: bool = True) -> None:
    """Write a per-store override for each flag key (on by default)."""
    from api.Core.Permissions.admin_modules import forget_store_modules
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        for key in keys:
            row = (
                db.session.query(StoreFeatureOverride)
                .filter_by(store_id=store_id, flag_key=key)
                .first()
            )
            if row is None:
                db.session.add(StoreFeatureOverride(
                    store_id=store_id, flag_key=key, enabled=enabled,
                ))
            else:
                row.enabled = enabled
        db.session.commit()
    forget_store_modules(store_id)


def turn_on_retail(store_id: int) -> None:
    """Lottery, day close and the price book on for the store."""
    set_store_modules(store_id, *RETAIL_MODULES)


def clear_store_modules(store_id: int, *keys: str) -> None:
    """Drop the per-store overrides so the business type's bundle
    answers again (for tests of the bundle itself)."""
    from api.Core.Permissions.admin_modules import forget_store_modules
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        q = db.session.query(StoreFeatureOverride).filter_by(store_id=store_id)
        if keys:
            q = q.filter(StoreFeatureOverride.flag_key.in_(keys))
        q.delete(synchronize_session=False)
        db.session.commit()
    forget_store_modules(store_id)


def give_admin_boxes(store_id: int, *boxes: str) -> None:
    """Turn boxes that start off (every Retail delete,
    ``ADMIN_OFF_BY_DEFAULT``) on for the store's Admin, the way the
    platform does from the store page's Admin role."""
    from api.Core.Permissions.admin_modules import forget_store_modules
    from api.Modules.Tenancy.Models import Store
    with db_session():
        store = db.session.get(Store, store_id)
        store.admin_boxes = {
            **(store.admin_boxes or {}), **{box: True for box in boxes},
        }
        db.session.commit()
    forget_store_modules(store_id)
