"""FeatureFlags module — Controllers (FastAPI router).

Mounts at `/api/v2/feature-flags/*`: one store's override of a
module, add-on or flag, set from the superadmin store page (Modules &
permissions) by the superadmin and platform staff holding
`sa_feature_flags.update`.

  PUT    /feature-flags/{key}/stores/{store_id} → set the override
  DELETE /feature-flags/{key}/stores/{store_id} → back to the default

The platform-wide Feature flags page (list, create, store-wide
default, delete, overrides by flag) was removed (owner, 2026-12-04):
no store-wide switching, and a deleted flag reads as ON (fail-open).
A new flag and its default are declared in code
(``DEFAULT_FEATURE_FLAGS``, seeded at boot).

Every mutation goes through `audit_superadmin()` so the
`/superadmin/audit-log` feed stays the single source of truth
(CLAUDE.md invariant #7).
"""
from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from api.Core.Audit import audit_superadmin
from api.Core.Database import get_db
from api.Core.Permissions.admin_modules import forget_store_modules
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Staff.Services import require_platform
from api.Modules.FeatureFlags.Requests import (
    StoreOverrideRequest,
    StoreOverrideResponse,
    StoreOverrideRow,
)
from typing import Any
from api.Core.Clock import utc_now


router = APIRouter()


def _adapt_override(o, *, store) -> StoreOverrideRow:
    return StoreOverrideRow(
        store_id=o.store_id,
        store_slug=store.slug or "" if store else "",
        store_name=store.name or "" if store else "",
        flag_key=o.flag_key,
        enabled=bool(o.enabled),
        updated_at=o.updated_at.isoformat() if o.updated_at else "",
    )


@router.put(
    "/{key}/stores/{store_id}", response_model=StoreOverrideResponse,
)
def upsert_override_route(
    body: StoreOverrideRequest,
    key: str = Path(..., min_length=1, max_length=60),
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreOverrideResponse:
    """Set (or update) a per-store override. The flag must exist
    globally; the target store must exist. Idempotent."""
    user = require_platform(db, claims, "sa_feature_flags", "update")
    from api.Modules.Billing.Models import FeatureFlag, StoreFeatureOverride
    from api.Modules.Billing.Services.feature_flags import PERMANENT_FLAG_KEYS
    from api.Modules.Tenancy.Models import Store
    if key in PERMANENT_FLAG_KEYS:
        # On for every store (owner, 2026-12-16): nothing to switch.
        raise HTTPException(status_code=409, detail={
            "code": "flag_permanent",
            "message": "This feature is on for every store and has no switch.",
        })
    flag = db.query(FeatureFlag).filter(FeatureFlag.key == key).one_or_none()
    if flag is None:
        raise HTTPException(status_code=404, detail="Feature flag not found")
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    o = (
        db.query(StoreFeatureOverride)
          .filter(
              StoreFeatureOverride.flag_key == key,
              StoreFeatureOverride.store_id == store_id,
          )
          .one_or_none()
    )
    if o is None:
        o = StoreFeatureOverride(
            store_id=store_id, flag_key=key,
            enabled=body.enabled, updated_by=user.id,
        )
        db.add(o); db.flush()
    else:
        o.enabled = body.enabled
        o.updated_at = utc_now()
        o.updated_by = user.id
    details = f"enabled={body.enabled}"
    from api.Modules.StoreBook.Services.register_day import (
        REGISTER_DAY_FLAG, record_register_start,
    )
    if key == REGISTER_DAY_FLAG and body.enabled:
        # Days before this store day stay as they were (owner,
        # 2026-12-16, P16 part 2); switching off and on keeps the first.
        from api.Core.Clock import store_local_today
        today = store_local_today(db, store_id)
        if record_register_start(db, store_id, today, user_id=user.id):
            details += f", register daily book from {today.isoformat()}"
    audit_superadmin(
        db, user, action="set_feature_override", target_type="feature_flag",
        target_id=f"{key}:{store_id}",
        details=details,
    )
    db.commit()
    # A flag may open or close a module: the Admin follows at once.
    forget_store_modules()
    return StoreOverrideResponse(override=_adapt_override(o, store=store))


@router.delete("/{key}/stores/{store_id}", status_code=204)
def clear_override_route(
    key: str = Path(..., min_length=1, max_length=60),
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> None:
    """Clear a per-store override — the store reverts to what it
    would have without one. 404 only when no override exists, so
    DELETE is idempotent for existing overrides."""
    user = require_platform(db, claims, "sa_feature_flags", "update")
    from api.Modules.Billing.Models import StoreFeatureOverride
    o = (
        db.query(StoreFeatureOverride)
          .filter(
              StoreFeatureOverride.flag_key == key,
              StoreFeatureOverride.store_id == store_id,
          )
          .one_or_none()
    )
    if o is None:
        raise HTTPException(status_code=404, detail="Override not found")
    db.delete(o)
    audit_superadmin(
        db, user, action="clear_feature_override", target_type="feature_flag",
        target_id=f"{key}:{store_id}",
    )
    db.commit()
    # A flag may open or close a module: the Admin follows at once.
    forget_store_modules()
    return None
