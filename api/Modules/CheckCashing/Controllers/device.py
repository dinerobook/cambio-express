"""Check cashing — the activated computer (FastAPI router).

Mounts at ``/api/v2/check-cashing/*`` WITHOUT the computer gate the
other check cashing routes carry, because this is how a computer
gets activated:

  GET  /device              is this the store's check cashing computer?
  GET  /device/challenge    something fresh for the computer to sign
  POST /device/prove        the signature back: opens check cashing here
                            for a few minutes
  POST /device/activate     make this computer the one (manage switch)
  POST /device/switch-off   switch the activated computer off (manage)

and, for the platform, at ``/api/v2/superadmin/stores/{id}/*``:

  GET  /check-computer             the store's computer and next move
  POST /check-computer/allow-move  let it move once more now

Same module flag and rights as the rest. Each change writes an audit
row. Rules: ``INVARIANTS.md`` ("One computer").
"""
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Request, Response
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator, audit_superadmin
from api.Core.Clock import iso
from api.Core.Database import get_db
from api.Modules.Auth.Controllers import _is_https_prod, get_principal
from api.Modules.Auth.Services.principal import require_permission
from api.Modules.CheckCashing.Controllers import MANAGE, _conflict, _scope
from api.Modules.CheckCashing.Models import CheckDevice
from api.Modules.CheckCashing.Requests import (
    CheckDeviceBody, CheckDeviceChallengeResponse, CheckDeviceProofBody,
    CheckDeviceResponse, CheckStoreDeviceResponse,
)
from api.Modules.CheckCashing.Services import (
    CheckCashingConflictError, get_settings,
)
from api.Modules.CheckCashing.Services.device import (
    COOKIE_PATH, PROOF_TTL, activate, active_device, allow_move, cookie_name,
    device_state, move_blocked_until, new_challenge, new_proof, signed_here,
    switch_off, touch,
)
from api.Modules.CheckCashing.Services.ofac_list import refresh_if_due
from api.Modules.Staff.Services import require_platform
from api.Modules.Tenancy.Models import Store, User

router = APIRouter(prefix="/check-cashing", tags=["check-cashing"])
platform_router = APIRouter(prefix="/superadmin/stores", tags=["superadmin"])


def _require_signature(sid: int, proof: CheckDeviceProofBody) -> None:
    if not signed_here(sid, **proof.model_dump()):
        raise HTTPException(
            status_code=409,
            detail="This computer could not be checked. Try again.",
        )


def _set_proof(response: Response, device: CheckDevice) -> None:
    response.set_cookie(
        key=cookie_name(device.store_id), value=new_proof(device),
        max_age=int(PROOF_TTL.total_seconds()),
        httponly=True, samesite="strict", secure=_is_https_prod(),
        path=COOKIE_PATH,
    )


def _response(
    db: Session, state: str, device: CheckDevice | None,
    next_move: datetime | None = None,
) -> CheckDeviceResponse:
    by = ""
    if device is not None and device.created_by:
        user = db.get(User, device.created_by)
        by = (user.full_name or user.username or "") if user else ""
    return CheckDeviceResponse(
        state=state,  # type: ignore[arg-type]
        name=device.name if device else "",
        activated_at=iso(device.created_at) if device else "",
        activated_by=by,
        last_seen_at=iso(device.last_seen_at) if device else "",
        next_move_at=iso(next_move) if next_move else "",
    )


@router.get("/device", response_model=CheckDeviceResponse)
def device_route(
    request: Request,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CheckDeviceResponse:
    sid = _scope(db, claims, "read")
    found = device_state(db, sid, request.cookies.get(cookie_name(sid)))
    return _response(db, found.state, found.device, move_blocked_until(db, sid))


@router.get("/device/challenge", response_model=CheckDeviceChallengeResponse)
def challenge_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CheckDeviceChallengeResponse:
    sid = _scope(db, claims, "read")
    return CheckDeviceChallengeResponse(challenge=new_challenge(sid))


@router.post("/device/prove", response_model=CheckDeviceResponse)
def prove_route(
    body: CheckDeviceProofBody,
    background: BackgroundTasks,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CheckDeviceResponse:
    """The Windows app says which computer this is. The store's own
    gets a proof for the next few minutes; any other hears where check
    cashing is, and when it could move here."""
    sid = _scope(db, claims, "read")
    _require_signature(sid, body)
    device = active_device(db, sid)
    if device is not None and device.public_key == body.public_key:
        if touch(db, device):
            db.commit()
        # The app opened: a fresh OFAC list before the first check.
        if get_settings(db, sid)["ofac_enabled"]:
            refresh_if_due(db, background)
        _set_proof(response, device)
        return _response(db, "this", device)
    found = device_state(db, sid, request.cookies.get(cookie_name(sid)))
    return _response(
        db, found.state, found.device,
        move_blocked_until(db, sid, body.public_key),
    )


@router.post("/device/activate", response_model=CheckDeviceResponse)
def activate_route(
    body: CheckDeviceBody,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CheckDeviceResponse:
    sid = _scope(db, claims, "read")
    require_permission(claims, MANAGE, "update")
    if body.proof is None:
        raise HTTPException(
            status_code=409,
            detail="Open the DineroBook Check Desk app on the store's "
                   "desktop computer to activate it.",
        )
    _require_signature(sid, body.proof)
    try:
        row, old = activate(
            db, sid, name=body.name, user_id=int(claims["sub"]),
            user_agent=request.headers.get("user-agent", ""),
            public_key=body.proof.public_key,
        )
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    summary = f"check cashing computer: {row.name}"
    if old is not None:
        summary += f" (replaces {old.name})"
    audit_operator(
        db, claims, action="activate_check_device",
        target_type="check_device", target_id=str(row.id),
        target_label=row.name, summary=summary,
    )
    db.commit()
    _set_proof(response, row)
    return _response(db, "this", row)


@router.post("/device/switch-off", response_model=CheckDeviceResponse)
def switch_off_route(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CheckDeviceResponse:
    sid = _scope(db, claims, "read")
    require_permission(claims, MANAGE, "update")
    try:
        row = switch_off(db, sid, user_id=int(claims["sub"]))
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    audit_operator(
        db, claims, action="switch_off_check_device",
        target_type="check_device", target_id=str(row.id),
        target_label=row.name, summary=f"check cashing computer switched off: {row.name}",
    )
    db.commit()
    if request.cookies.get(cookie_name(sid)):
        response.delete_cookie(cookie_name(sid), path=COOKIE_PATH)
    return _response(db, "none", None)


# ── The platform ───────────────────────────────────────────


def _store_device(db: Session, store_id: int) -> CheckStoreDeviceResponse:
    if db.get(Store, store_id) is None:
        raise HTTPException(status_code=404, detail="Store not found.")
    device = active_device(db, store_id)
    until = move_blocked_until(db, store_id)
    return CheckStoreDeviceResponse(
        name=device.name if device else "",
        last_seen_at=iso(device.last_seen_at) if device else "",
        next_move_at=iso(until) if until else "",
    )


@platform_router.get(
    "/{store_id}/check-computer", response_model=CheckStoreDeviceResponse,
)
def store_device_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CheckStoreDeviceResponse:
    require_platform(db, claims, "sa_stores", "read")
    return _store_device(db, store_id)


@platform_router.post(
    "/{store_id}/check-computer/allow-move",
    response_model=CheckStoreDeviceResponse,
)
def allow_move_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CheckStoreDeviceResponse:
    actor = require_platform(db, claims, "sa_stores", "update")
    _store_device(db, store_id)  # 404 for a store that is not there
    try:
        row = allow_move(db, store_id)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    audit_superadmin(
        db, actor, action="allow_check_device_move", target_type="store",
        target_id=str(store_id), details=f"check cashing computer: {row.name}",
    )
    db.commit()
    return _store_device(db, store_id)
