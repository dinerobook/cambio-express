"""PosImport module — Controllers (FastAPI router).

Mounts at `/api/v2/posimport/*`:

  GET  /agent-keys      the store's connected computers (their keys).
  POST /agent-keys/{id}/revoke
                        stop one computer uploading.
  POST /agent-pairing   a one-time connect code for DineroBook
                        Manager on a store PC (10 minutes, one use).
                        The SPA shows both on Account → Devices.
  POST /agent/pair      PUBLIC, rate limited: DineroBook Manager
                        trades a connect code for the store's agent
                        key, so nobody at the store types a password.
  POST /agent/upload    one register file per call (own key): staged,
                        and a business day books itself once the
                        register's day rolls (``agent.py``).
  POST /agent/upload-boinbox
                        one file of Passport's BOInBox per call (same
                        key): kept to be looked at, books nothing
                        (``boinbox.py``).

Then the price book seed, item movement, transactions, item lines and
cashier names, each with its own permission. There is no manual
upload any more (owner, 2026-12-16: the Register import page went);
every file arrives through DineroBook Manager. Every mutation records
an operator-audit row (invariant #7).
"""
from datetime import datetime
from typing import Any

from fastapi import (
    APIRouter, Depends, Header, HTTPException, Path, Query as FQuery,
    Request,
)
from fastapi.responses import JSONResponse, Response as PlainResponse
from sqlalchemy.orm import Session

from api.Core.Clock import parse_iso_day, utc_now
from api.Core.Sorting import SORT_DIR_PATTERN
from api.Core.Audit import audit_operator, operator_display_name
from api.Core.Database import get_db
from api.Core.Uploads import decode_base64
from api.Core.RateLimit import limiter as _rate_limiter
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import (
    require_permission,
    resolve_store_scope,
)
from api.Modules.PosImport.Requests import (
    AgentKeyListResponse,
    AgentKeyRow,
    AgentPairingResponse,
    AgentPairRequest,
    AgentPairResponse,
    AgentUploadRequest,
    AgentUploadResponse,
    ItemMovementResponse,
    ItemMovementRow,
    PosCashierListResponse,
    PosCashierRow,
    PosCashierWriteRequest,
    PosLineListResponse,
    PosTransactionDetail,
    PosTransactionDetailResponse,
    PosTransactionListResponse,
    PriceBookHarvestResponse,
    PriceBookHarvestRow,
    PriceBookSeedResponse,
)
from api.Modules.PosImport.Services.boinbox import stage_boinbox_file
from api.Modules.PosImport.Services.pairing import (
    PAIRING_TTL,
    issue_pairing_code,
    redeem_pairing_code,
)
from api.Modules.PosImport.Services.transaction_lines import (
    list_transaction_lines,
)
from api.Modules.PosImport.Services.transactions import (
    TransactionQueryError,
    list_cashiers,
    list_transactions,
    set_cashier_names,
    transaction_detail,
)
from api.Modules.PosImport.Services import (
    PosImportError,
    agent_store_block,
    authenticate_agent,
    book_after_upload,
    fill_daily_book,
    harvest_price_book,
    list_agent_keys,
    revoke_agent_key,
    seed_price_book,
    stage_journal_file,
)

router = APIRouter(prefix="/posimport", tags=["posimport"])


def _decode_payload(content_base64: str) -> bytes:
    return decode_base64(
        content_base64, detail="content_base64 is not valid base64.",
    )


# ── Site agent (Phase B) ───────────────────────────────────


def _key_row(c) -> AgentKeyRow:
    return AgentKeyRow(
        id=c.id,
        label=c.label or "",
        created_at=c.created_at.isoformat() if c.created_at else "",
        last_used_at=(
            c.last_used_at.isoformat() if c.last_used_at else None
        ),
        revoked=c.revoked_at is not None,
    )


@router.get("/agent-keys", response_model=AgentKeyListResponse)
def list_agent_keys_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AgentKeyListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "register_connection", "update")
    return AgentKeyListResponse(
        keys=[_key_row(c) for c in list_agent_keys(db, sid)],
    )


@router.post(
    "/agent-keys/{key_id}/revoke", response_model=AgentKeyListResponse,
)
def revoke_agent_key_route(
    key_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AgentKeyListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "register_connection", "update")
    try:
        cred = revoke_agent_key(db, sid, key_id)
    except PosImportError:
        raise HTTPException(status_code=404, detail="Agent key not found")
    audit_operator(
        db, claims, action="revoke_pos_agent_key",
        target_type="pos_agent_credential", target_id=str(cred.id),
        summary=f"agent key revoked ({cred.label or 'unlabeled'})",
    )
    db.commit()
    return AgentKeyListResponse(
        keys=[_key_row(c) for c in list_agent_keys(db, sid)],
    )


@router.post(
    "/agent-pairing", response_model=AgentPairingResponse, status_code=201,
)
def issue_agent_pairing_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AgentPairingResponse:
    """A connect code for DineroBook Manager: the person at the store
    scans or types it, and the Manager gets the store's agent key
    without anyone typing a name or a password. A newer code ends an
    earlier unused one."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "register_connection", "update")
    sub = claims.get("sub")
    row, code = issue_pairing_code(
        db, sid,
        created_by=int(sub) if sub else None,
        created_by_name=operator_display_name(claims),
    )
    audit_operator(
        db, claims, action="issue_pos_agent_pairing",
        target_type="pos_agent_pairing", target_id=str(row.id),
        summary="connect code made for a store computer (10 minutes, one use)",
    )
    db.commit()
    return AgentPairingResponse(
        code=code, expires_at=row.expires_at.isoformat(),
        minutes=int(PAIRING_TTL.total_seconds() // 60),
    )


@router.post("/agent/pair", response_model=AgentPairResponse)
@_rate_limiter.limit("10/minute;50/hour")
def agent_pair_route(
    request: Request,
    body: AgentPairRequest,
    x_agent_key: str = Header(""),
    db: Session = Depends(get_db),
) -> AgentPairResponse | JSONResponse:
    """DineroBook Manager trades a connect code for the store's agent
    key. Public (the code is the credential), rate limited per
    address, one opaque 401 for a code that is wrong, used or
    expired. ``X-Agent-Key``, when sent, is the computer's previous
    key: it is revoked if it belongs to the same store. A closed
    store gets the upload route's own answer and no key."""
    from api.Modules.Tenancy.Models import Store

    paired = redeem_pairing_code(
        db, body.code, label=body.label.strip(), replaces_key=x_agent_key,
    )
    if paired is None:
        db.rollback()
        raise HTTPException(
            status_code=401,
            detail=(
                "This connect code does not work: it was mistyped, "
                "already used, or is older than 10 minutes. Make a new "
                "one in DineroBook: Account → Devices → Connect a computer."
            ),
        )
    store_id = int(paired.pairing.store_id)
    blocked = agent_store_block(db, store_id)
    if blocked is not None:
        db.rollback()
        return JSONResponse(
            status_code=blocked.status_code,
            content={"detail": blocked.detail, "reason": blocked.reason},
        )
    db.commit()
    store = db.get(Store, store_id)
    # The raw key crosses the wire exactly once, here.
    return AgentPairResponse(
        id=paired.credential.id, label=paired.credential.label or "",
        key=paired.raw_key, store_id=store_id,
        store_name=(store.name if store is not None else "") or "",
        connected_by=paired.connected_by,
    )


def _uploading_store(db: Session, key: str) -> int | JSONResponse:
    """The store an agent key uploads for, or the answer that refuses
    it. The key carries no JWT, so the store's gates are asked here
    (``agent_store_block``): a disabled store is 403, a frozen or
    lapsed one 402 with the subscription gate's ``reason``. Checked
    after the key, so a stranger never learns a store's state.

    Commits the key's heartbeat: left open, it would hold the key's
    row until this upload is done, and the other Passport folder
    sends with the same key."""
    cred = authenticate_agent(db, key)
    if cred is None:
        raise HTTPException(status_code=401, detail="Invalid agent key.")
    blocked = agent_store_block(db, int(cred.store_id))
    if blocked is not None:
        return JSONResponse(
            status_code=blocked.status_code,
            content={"detail": blocked.detail, "reason": blocked.reason},
        )
    store_id = int(cred.store_id)
    db.commit()
    return store_id


@router.post("/agent/upload", response_model=AgentUploadResponse)
@_rate_limiter.limit("120/minute;6000/hour")
def agent_upload_route(
    request: Request,
    body: AgentUploadRequest,
    x_agent_key: str = Header(""),
    db: Session = Depends(get_db),
) -> AgentUploadResponse | JSONResponse:
    """Site-agent push: one journal file per call, authenticated by
    the per-store agent key (opaque 401 on any failure — no
    enumeration hints). Idempotent per filename so retries are
    free. Commits its own transactions: the file first, so it is kept
    whatever happens next, then what it makes due
    (``book_after_upload``). Staging isn't an operator mutation, so
    there's no audit row to co-commit. A store closed to uploads
    (``_uploading_store``) stages and books nothing."""
    store_id = _uploading_store(db, x_agent_key)
    if isinstance(store_id, JSONResponse):
        return store_id
    try:
        result = stage_journal_file(
            db, store_id,
            filename=body.filename,
            content=_decode_payload(body.content_base64),
        )
    except PosImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    book_after_upload(db, store_id, result)
    db.commit()
    fill_daily_book(db, store_id, result)
    db.commit()
    return AgentUploadResponse(
        staged=not result.duplicate,
        duplicate=result.duplicate,
        business_date=(
            result.file.business_date.isoformat()
            if result.file.business_date else None
        ),
        parse_error=result.file.parse_error or "",
    )


@router.post("/agent/upload-boinbox", response_model=AgentUploadResponse)
@_rate_limiter.limit("120/minute;6000/hour")
def agent_upload_boinbox_route(
    request: Request,
    body: AgentUploadRequest,
    x_agent_key: str = Header(""),
    db: Session = Depends(get_db),
) -> AgentUploadResponse | JSONResponse:
    """One file of Passport's BOInBox folder, with the same key, gates
    and answer as ``/agent/upload``. It is only kept, for Developer →
    Files (``stage_boinbox_file``): it books nothing and has no
    business day. A route of its own so the two folders never share a
    rate limit: a busy one cannot hold up the other (owner,
    2026-12-25)."""
    store_id = _uploading_store(db, x_agent_key)
    if isinstance(store_id, JSONResponse):
        return store_id
    try:
        result = stage_boinbox_file(
            db, store_id,
            filename=body.filename,
            content=_decode_payload(body.content_base64),
        )
    except PosImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return AgentUploadResponse(
        staged=not result.duplicate, duplicate=result.duplicate,
        business_date=None, parse_error="",
    )


# ── Price-book warm start (P2-3) ───────────────────────────


@router.get(
    "/pricebook/preview", response_model=PriceBookHarvestResponse,
)
def pricebook_preview_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PriceBookHarvestResponse:
    """Distinct sellable items the store's register sold (its booked
    days, and the newest week still waiting to be booked): what a seed
    run would create. Writes the price
    book, so it carries catalog.update rather than the day-close
    permission the rest of this router uses."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    items = harvest_price_book(db, sid)
    return PriceBookHarvestResponse(
        items=[
            PriceBookHarvestRow(
                pos_code=h.pos_code,
                pos_code_format=h.pos_code_format,
                description=h.description,
                merchandise_code=h.merchandise_code,
                department_id=h.department_id,
                department_name=h.department_name,
                price=h.price_cents / 100.0,
                last_seen=h.last_seen.isoformat(),
                seen_count=h.seen_count,
                already_in_price_book=h.already_in_price_book,
            )
            for h in items
        ],
        new_count=sum(1 for h in items if not h.already_in_price_book),
        existing_count=sum(1 for h in items if h.already_in_price_book),
    )


@router.post("/pricebook/commit", response_model=PriceBookSeedResponse)
def pricebook_commit_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PriceBookSeedResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    result = seed_price_book(db, sid)
    audit_operator(
        db, claims, action="seed_price_book",
        target_type="price_book_item", target_id=str(sid),
        summary=(
            f"price book seeded from register data: {result.created} "
            f"item(s) created, {result.skipped_existing} already present"
        ),
    )
    db.commit()
    return PriceBookSeedResponse(
        created=result.created,
        skipped_existing=result.skipped_existing,
    )


@router.get("/item-movement", response_model=ItemMovementResponse)
def item_movement_route(
    start: str = FQuery(..., description="YYYY-MM-DD"),
    end: str = FQuery(..., description="YYYY-MM-DD"),
    q: str = FQuery("", max_length=80),
    page: int = FQuery(1, ge=1),
    per_page: int = FQuery(50, ge=1, le=200),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ItemMovementResponse:
    """Item movement (G-2): per-item net quantity + dollars over a
    date range, from the booked journal data. Sorted by dollars
    descending — the top-sellers view. ``q`` matches description
    substring or scan-code prefix, mirroring the price-book
    search."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "reports", "read")
    start_d = parse_iso_day(start, field="start")
    end_d = parse_iso_day(end, field="end")
    if end_d < start_d:
        raise HTTPException(
            status_code=422, detail="end must not be before start.",
        )
    if (end_d - start_d).days > 366:
        raise HTTPException(
            status_code=422, detail="Range is limited to one year.",
        )

    from sqlalchemy import func as _f

    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.PosImport.Models import PosItemDaySale

    base = (
        db.query(
            PosItemDaySale.pos_code,
            _f.max(PosItemDaySale.description),
            _f.max(PosItemDaySale.merchandise_code),
            _f.coalesce(_f.sum(PosItemDaySale.quantity), 0.0),
            _f.coalesce(_f.sum(PosItemDaySale.amount_cents), 0),
        )
        .filter(
            PosItemDaySale.store_id == sid,
            PosItemDaySale.business_date >= start_d,
            PosItemDaySale.business_date <= end_d,
        )
        .group_by(PosItemDaySale.pos_code)
    )
    needle = q.strip().lower()
    if needle:
        base = base.having(
            _f.lower(_f.max(PosItemDaySale.description)).contains(needle)
            | PosItemDaySale.pos_code.startswith(needle),
        )
    rows = base.all()

    known_codes = {
        c for (c,) in db.query(PriceBookItem.pos_code)
        .filter(
            PriceBookItem.store_id == sid,
            PriceBookItem.is_active.is_(True),
            PriceBookItem.pos_code.in_([r[0] for r in rows]),
        )
        .all()
    } if rows else set()

    rows.sort(key=lambda r: -int(r[4] or 0))
    total_qty = round(sum(float(r[3] or 0) for r in rows), 3)
    total_amount = round(sum(int(r[4] or 0) for r in rows) / 100.0, 2)
    total = len(rows)
    total_pages = max(1, -(-total // per_page)) if total else 1
    page = min(page, total_pages)
    window = rows[(page - 1) * per_page:page * per_page]
    return ItemMovementResponse(
        rows=[
            ItemMovementRow(
                pos_code=r[0],
                description=r[1] or "",
                merchandise_code=r[2] or "",
                quantity=round(float(r[3] or 0), 3),
                amount=round(int(r[4] or 0) / 100.0, 2),
                avg_price=(
                    round(int(r[4] or 0) / 100.0 / float(r[3]), 2)
                    if float(r[3] or 0) > 0 else 0.0
                ),
                in_price_book=r[0] in known_codes,
            )
            for r in window
        ],
        total=total,
        page=page,
        total_pages=total_pages,
        start=start_d.isoformat(),
        end=end_d.isoformat(),
        total_quantity=total_qty,
        total_amount=total_amount,
    )


@router.get("/naxml/pricebook-export", response_class=PlainResponse)
def pricebook_export_route(
    changed_since: str = FQuery(
        "", description="YYYY-MM-DD — only items updated on/after",
    ),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> "PlainResponse":
    """Download the price book as a NAXML ItemMaintenance file
    (G-4, BETA) for Gilbarco Passport's back-office import — the
    write-back half of the loop. ``changed_since`` limits to
    recent edits ("send today's price changes"); omitted exports
    the full book. Read-only: no audit row (invariant #7 covers
    mutations)."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "read")
    since = None
    if changed_since.strip():
        since = datetime.combine(
            parse_iso_day(changed_since.strip(), field="changed_since"),
            datetime.min.time(),
        )
    from api.Modules.PosImport.Services.naxml_export import export_items
    xml, count = export_items(db, sid, changed_since=since)
    if count == 0:
        raise HTTPException(
            status_code=422,
            detail=(
                "No active items match — nothing to export."
                if since else "The price book has no active items."
            ),
        )
    stamp = utc_now().strftime("%Y%m%d")
    return PlainResponse(
        content=xml,
        media_type="application/xml",
        headers={
            "Content-Disposition": (
                f'attachment; filename="dinerobook-pricebook-{stamp}.xml"'
            ),
            "X-Item-Count": str(count),
        },
    )


# ── Transactions (G-6) ──────────────────────────────────────


@router.get("/transactions", response_model=PosTransactionListResponse)
def list_transactions_route(
    start: str = FQuery(..., description="YYYY-MM-DD"),
    end: str = FQuery(..., description="YYYY-MM-DD"),
    q: str = FQuery("", max_length=80),
    kind: str = FQuery("", max_length=16),
    register_id: str = FQuery("", max_length=20),
    voided_only: bool = FQuery(False),
    page: int = FQuery(1, ge=1),
    per_page: int = FQuery(50, ge=1, le=200),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PosTransactionListResponse:
    """Register tickets for a date range (G-6).

    Reading tickets is a reporting act, not an import one, so this
    takes ``day_close.read`` — a cashier looking up "what was on
    ticket 4417?" should not need the admin rights that booking a
    day requires.
    """
    sid = resolve_store_scope(claims)
    require_permission(claims, "day_close", "read")
    start_d = parse_iso_day(start, field="start")
    end_d = parse_iso_day(end, field="end")
    try:
        result = list_transactions(
            db, sid, start_d, end_d, q=q, kind=kind,
            register_id=register_id, voided_only=voided_only,
            page=page, per_page=per_page,
        )
    except TransactionQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return PosTransactionListResponse(**result)


@router.get(
    "/transactions/{transaction_id}",
    response_model=PosTransactionDetailResponse,
)
def transaction_detail_route(
    transaction_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PosTransactionDetailResponse:
    """One ticket, with every line and tender.

    Cancelled lines are included and flagged — a voided item is what
    the operator opened this for. The event's money fields already
    exclude them.
    """
    sid = resolve_store_scope(claims)
    require_permission(claims, "day_close", "read")
    detail = transaction_detail(db, sid, transaction_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return PosTransactionDetailResponse(
        transaction=PosTransactionDetail(**detail),
    )


# ── Items view: every line sold ─────────────────────────────


@router.get("/transaction-lines", response_model=PosLineListResponse)
def list_transaction_lines_route(
    start: str = FQuery(..., description="YYYY-MM-DD"),
    end: str = FQuery(..., description="YYYY-MM-DD"),
    q: str = FQuery("", max_length=80),
    department: str = FQuery("", max_length=20),
    show: str = FQuery("", max_length=20),
    sort: str = FQuery("", max_length=20),
    dir: str = FQuery("desc", pattern=SORT_DIR_PATTERN),
    page: int = FQuery(1, ge=1),
    per_page: int = FQuery(50, ge=1, le=200),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PosLineListResponse:
    """Every item the register sold over a range, one row per line —
    the Transactions page's Items view. Read like the tickets:
    ``day_close.read``."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "day_close", "read")
    start_d = parse_iso_day(start, field="start")
    end_d = parse_iso_day(end, field="end")
    try:
        result = list_transaction_lines(
            db, sid, start_d, end_d, q=q, department=department, show=show,
            sort=sort, direction=dir, page=page, per_page=per_page,
        )
    except TransactionQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return PosLineListResponse(**result)


# ── Cashier names ───────────────────────────────────────────


def _cashier_list(db: Session, store_id: int) -> PosCashierListResponse:
    return PosCashierListResponse(rows=[
        PosCashierRow(**row) for row in list_cashiers(db, store_id)
    ])


@router.get("/cashiers", response_model=PosCashierListResponse)
def list_cashiers_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PosCashierListResponse:
    """Every cashier number on the store's tickets, with the name the
    store gave it. Read like the tickets themselves: ``day_close.read``."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "day_close", "read")
    return _cashier_list(db, sid)


@router.put("/cashiers", response_model=PosCashierListResponse)
def set_cashiers_route(
    body: PosCashierWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PosCashierListResponse:
    """Name the register's cashier numbers (a blank name forgets one).
    Store setup, like mapping department numbers: ``day_close.update``."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "day_close", "update")
    names = {row.cashier_id: row.name for row in body.cashiers}
    changed = set_cashier_names(db, sid, names)
    audit_operator(
        db, claims, action="set_pos_cashier_names",
        target_type="pos_cashier", target_id=str(sid),
        summary=f"{changed} cashier name(s) changed",
    )
    db.commit()
    return _cashier_list(db, sid)
