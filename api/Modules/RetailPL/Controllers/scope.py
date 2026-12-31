"""RetailPL — whose store a request is for, and whether it may ask."""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from api.Modules.Auth.Services.principal import (
    has_permission, require_permission, resolve_store_scope,
)
from api.Modules.Billing.Services.feature_flags import module_on


def retail_store(
    db: Session, claims: dict[str, Any], box: tuple[str, str],
    *others: tuple[str, str],
) -> int:
    """The caller's store, with the Daily book module on and this box (or
    one of ``others``) held. The module is asked first: the pages are not
    there without it, whatever a role says."""
    store_id = resolve_store_scope(claims)
    if not module_on(db, store_id, "module_day_close"):
        raise HTTPException(
            status_code=404,
            detail="The Daily book is not switched on for this store.",
        )
    if not any(has_permission(claims, area, act) for area, act in others):
        require_permission(claims, *box)
    return store_id


__all__ = ["retail_store"]
