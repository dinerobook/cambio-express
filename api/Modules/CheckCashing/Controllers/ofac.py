"""Check cashing — OFAC list answers (FastAPI router).

Mounts at ``/api/v2/check-cashing/*``:

  GET  /ofac                how fresh the list is, and every answer given
  POST /ofac/decisions      a manager compared a name with a list entry

Same gate as every check cashing route (``check_desk`` flag, the
activated computer, a ``check_cashing`` right); both are the manager's
(``check_cashing_manage.update``). What a name brings up is shown by
the review (``POST /checks/review``). Rules: ``INVARIANTS.md`` ("OFAC").
"""
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import iso, utc_now
from api.Core.Database import get_db
from api.Core.Pagination import PaginationParams, paginate, pagination_dep
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import require_permission
from api.Modules.CheckCashing.Controllers import (
    MANAGE, _conflict, _not_found, _scope, _store_names, require_check_device,
)
from api.Modules.CheckCashing.Models import OfacDecision
from api.Modules.CheckCashing.Requests import (
    OfacDecisionBody,
    OfacDecisionListResponse,
    OfacDecisionResponse,
    OfacDecisionRow,
    OfacListStatus,
)
from api.Modules.CheckCashing.Services import (
    CheckCashingConflictError, CheckCashingNotFoundError, get_company,
    get_customer, get_settings, umbrella,
)
from api.Modules.CheckCashing.Services import ofac, ofac_list
from api.Modules.Tenancy.Models import User

router = APIRouter(
    prefix="/check-cashing", tags=["check-cashing"],
    dependencies=[Depends(require_check_device)],
)


def _manager_scope(db: Session, claims: dict[str, Any]) -> int:
    sid = _scope(db, claims, "read")
    require_permission(claims, MANAGE, "update")
    return sid


def _rows(db: Session, rows: list[OfacDecision]) -> list[OfacDecisionRow]:
    stores = _store_names(db, {int(r.store_id) for r in rows})
    user_ids = {int(r.decided_by) for r in rows if r.decided_by}
    users = {
        int(u.id): (u.full_name or u.username or "")
        for u in db.query(User).filter(User.id.in_(user_ids))
    } if user_ids else {}
    latest = ofac.latest_ids(db, rows)
    return [
        OfacDecisionRow(
            id=r.id, party="customer" if r.customer_id else "company",
            party_id=r.customer_id or r.company_id,
            party_name=r.party_name, party_dob=r.party_dob,
            entry_uid=r.entry_uid, entry_name=r.entry_name,
            decision=r.decision, counts=int(r.id) in latest, note=r.note or "",
            decided_by=users.get(int(r.decided_by or 0), ""),
            decided_at=iso(r.decided_at),
            store_name=stores.get(int(r.store_id), ""),
        )
        for r in rows
    ]


@router.get("/ofac", response_model=OfacDecisionListResponse)
def list_ofac_route(
    q: str = Query("", max_length=120),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OfacDecisionListResponse:
    sid = _manager_scope(db, claims)
    held = ofac_list.current(db)
    payload = paginate(ofac.decisions_query(db, umbrella(db, sid), q), pagination)
    return OfacDecisionListResponse(
        status=OfacListStatus(
            enabled=get_settings(db, sid)["ofac_enabled"],
            ready=held is not None,
            stale=held is not None and ofac_list.is_stale(held, utc_now()),
            entry_count=held.entry_count if held else 0,
            checked_at=iso(held.checked_at) if held else "",
        ),
        rows=_rows(db, payload["rows"]),
        total=payload["total"], page=payload["page"],
        total_pages=payload["total_pages"],
    )


@router.post("/ofac/decisions", response_model=OfacDecisionResponse, status_code=201)
def decide_ofac_route(
    body: OfacDecisionBody,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OfacDecisionResponse:
    sid = _manager_scope(db, claims)
    stores = umbrella(db, sid)
    get = get_customer if body.party == "customer" else get_company
    try:
        row = ofac.decide(
            db, get(db, stores, body.party_id), entry_uid=body.entry_uid,
            decision=body.decision, note=body.note, user_id=int(claims["sub"]),
        )
    except CheckCashingNotFoundError as exc:
        raise _not_found(exc)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    said = "not the same" if row.decision == "not_same" else "THE SAME"
    audit_operator(
        db, claims, action="decide_check_ofac",
        target_type=f"check_{body.party}", target_id=str(body.party_id),
        target_label=row.party_name,
        summary=f"OFAC list {row.entry_name} ({row.entry_uid}): {said}: {row.note}",
    )
    db.commit()
    return OfacDecisionResponse(row=_rows(db, [row])[0])
