"""Superadmin — Repositories.

Pure query functions for the cross-store / platform-level
endpoints. No permission checks (superadmin gate stays in the
Controller), no Pydantic, no audit logging.

The Repository layer exists so the 1670-line Controllers file
doesn't keep accumulating inline ``db.query()`` boilerplate; new
endpoints should reach for a helper here or add one.
"""
from api.Modules.Superadmin.Repositories.audit import (
    audit_target_names,
    audit_target_type,
    superadmin_audit_query,
)
from api.Modules.Superadmin.Repositories.discounts import (
    get_discount_code,
    list_discount_codes,
)
from api.Modules.Superadmin.Repositories.stores import (
    get_store_by_slug,
    list_all_stores,
    list_all_stores_newest_first,
    stores_query,
    list_stores_by_ids,
)
from api.Modules.Superadmin.Repositories.users import (
    list_active_admins_for_store,
    list_users_in_store,
    list_users_with_store_query,
)

__all__ = [
    "get_discount_code",
    "get_store_by_slug",
    "list_active_admins_for_store",
    "list_all_stores",
    "list_all_stores_newest_first",
    "stores_query",
    "list_discount_codes",
    "list_stores_by_ids",
    "list_users_in_store",
    "list_users_with_store_query",
    "audit_target_names",
    "audit_target_type",
    "superadmin_audit_query",
]
