"""Store settings → Money services (``/admin/money-services``).

Mounted at ``/admin`` (``api/main.py``). The company roster and what
each company handles, the money order charges, the transfer form's
countries, the federal remittance tax rate and the transfer receipt
(owner, 2026-12-14: all MSB setup in one spot). Its own box,
``money_services`` (View / Edit), copied once from Store settings
(``split_resources.LATER_WAVES``), and the store's Admin holds it only
while the Money services module is on (``admin_modules``).

The settings stay in their ``Store`` columns and are written by the
same ``update_store_info`` the General tab uses, so there is one
writer and one set of checks.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.Core.Database import get_db
from api.Modules.Admin.Repositories import find_store
from api.Modules.Admin.Requests.money_services import (
    MoneyServicesResponse, MoneyServicesUpdateRequest,
)
from api.Modules.Admin.Services.money_services import (
    BANK_FIELDS, apply_bank_settings, money_services_settings,
)
from api.Modules.Admin.Services.store_info import update_store_info
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services import resolve_store_scope
from api.Modules.Auth.Services.principal import (
    has_permission, require_permission,
)

router = APIRouter()


def _store_with_money_services(db: Session, claims: dict[str, Any]) -> Any:
    """The caller's store, 404 where Money services is switched off
    for it (the switch is checked BEFORE the box, so a store without
    the module never sees a confusing 403)."""
    from api.Modules.Billing.Services.feature_flags import store_feature_enabled
    store = find_store(db, resolve_store_scope(claims))
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    if not store_feature_enabled(db, store, "module_money_services"):
        raise HTTPException(
            status_code=404,
            detail="Money services is off for this store.",
        )
    return store


def _can_see_bank(claims: dict[str, Any]) -> bool:
    """The connected accounts are the store's bank: listed, and
    pickable as the MSB account, only for a caller who may see it."""
    return has_permission(claims, "bank_sync", "read")


@router.get("/money-services", response_model=MoneyServicesResponse)
def get_money_services(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MoneyServicesResponse:
    """The store's Money services settings."""
    store = _store_with_money_services(db, claims)
    require_permission(claims, "money_services", "read")
    return MoneyServicesResponse(settings=money_services_settings(
        db, store, can_see_bank=_can_see_bank(claims),
    ))


@router.put("/money-services", response_model=MoneyServicesResponse)
def update_money_services(
    body: MoneyServicesUpdateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MoneyServicesResponse:
    """Save the fields sent (a card sends only its own). Audited with
    the names of the fields changed, never their values."""
    store = _store_with_money_services(db, claims)
    require_permission(claims, "money_services", "update")
    fields = body.model_dump(exclude_unset=True)
    fields = {k: v for k, v in fields.items() if v is not None}
    bank = {k: v for k, v in fields.items() if k in BANK_FIELDS}
    info = {k: v for k, v in fields.items() if k not in BANK_FIELDS}
    try:
        apply_bank_settings(db, store, bank, can_see_bank=_can_see_bank(claims))
        update_store_info(db, store, info)
    except PermissionError:
        db.rollback()
        raise HTTPException(
            status_code=403,
            detail="You need Bank access to pick the MSB account.",
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    if fields:
        from api.Core.Audit import audit_operator
        audit_operator(
            db, claims,
            action="update_money_services",
            target_type="store",
            target_id=str(store.id),
            target_label=(store.name or "")[:160],
            summary=f"changed: {', '.join(sorted(fields.keys()))}",
        )
    db.commit()
    return MoneyServicesResponse(settings=money_services_settings(
        db, store, can_see_bank=_can_see_bank(claims),
    ))
