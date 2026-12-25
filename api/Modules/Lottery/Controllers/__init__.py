"""Lottery module — Controllers (FastAPI router).

Mounts at `/api/v2/lottery/*`:

  GET  /games                    list games
  POST /games                    create game (a deleted one of that
                                 number comes back)
  PUT  /games/{id}               update game (price and pack size only
                                 until a pack is counted)
  DELETE /games/{id}             delete game (no pack still in the store)
  GET  /packs                    list packs (?status=, one or a comma
                                 list: received,active)
  POST /packs                    receive a pack (optionally put it on
                                 sale in the same save)
  PUT  /packs/{id}               fix bin / opening ticket (no count yet)
  POST /packs/{id}/activate      received → active (bin + opening #)
  POST /packs/{id}/settle        active → settled
  POST /packs/{id}/return        received|active → returned
  POST /packs/{id}/reopen        undo either (a wrong press)
  DELETE /packs/{id}             delete pack (its counted days stay)
  GET  /day/{date}               day-close summary (sold + value
                                 per pack; flags uncounted packs)
  POST /day/{date}/counts        upsert one pack's day-close count
  GET  /sheet/{date}             the terminal's receipt against the
                                 register (lottery over / short)
  PUT  /sheet/{date}             save the day's receipt
  DELETE /sheet/{date}           take it off again (wrong day)

Cashiers (employees) hold lottery.create/read so they can enter
day-close counts; game/pack lifecycle needs admin update rights;
deleting a game or a pack needs the Delete box, which a store holds
only once the platform turns it on.
Every mutation records an operator-audit row (invariant #7).
"""
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import parse_iso_day
from api.Core.Database import get_db
from api.Core.Money import to_dollars
from api.Core.Responses import OkResponse
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import (
    require_permission,
    resolve_store_scope,
)
from api.Modules.Lottery.Models import LotteryPack, PACK_STATUSES
from api.Modules.Lottery.Requests import (
    DayCountRow,
    DayCountWriteRequest,
    DaySummaryResponse,
    GameListResponse,
    GameResponse,
    GameRow,
    GameUpdateRequest,
    GameWriteRequest,
    PackActivateRequest,
    PackDateRequest,
    PackListResponse,
    PackReceiveRequest,
    PackResponse,
    PackRow,
    PackUpdateRequest,
)
from api.Modules.Lottery.Services import (
    LotteryNotFoundError,
    LotteryStateError,
    activate_pack,
    counted_game_ids,
    counted_pack_ids,
    create_game,
    day_summary,
    delete_game,
    delete_pack,
    list_games,
    list_packs,
    previous_reference,
    receive_pack,
    record_day_count,
    reopen_pack,
    return_pack,
    settle_pack,
    update_game,
    update_pack,
)

from api.Modules.Lottery.Requests import (
    LotterySheetResponse, LotterySheetRow, LotterySheetWriteRequest,
    PackReturnRequest,
)

router = APIRouter(prefix="/lottery", tags=["lottery"])


def _game_row(g, counted: set[int]) -> GameRow:
    return GameRow(
        id=g.id, game_number=g.game_number or "", name=g.name or "",
        ticket_price=g.ticket_price,
        tickets_per_pack=int(g.tickets_per_pack or 0),
        has_counts=g.id in counted,
    )


def _pack_row(p: LotteryPack, counted: set[int]) -> PackRow:
    return PackRow(
        id=p.id, game_id=p.game_id,
        game_number=p.game.game_number or "",
        game_name=p.game.name or "",
        ticket_price=p.game.ticket_price,
        tickets_per_pack=int(p.game.tickets_per_pack or 0),
        pack_number=p.pack_number or "",
        status=p.status or "",
        bin_number=p.bin_number or "",
        received_on=p.received_on.isoformat() if p.received_on else None,
        activated_on=p.activated_on.isoformat() if p.activated_on else None,
        settled_on=p.settled_on.isoformat() if p.settled_on else None,
        opening_ticket=int(p.opening_ticket or 0),
        counted=p.id in counted,
    )


# ── Games ──────────────────────────────────────────────────


@router.get("/games", response_model=GameListResponse)
def list_games_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> GameListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "read")
    counted = counted_game_ids(db, sid)
    return GameListResponse(
        games=[_game_row(g, counted) for g in list_games(db, sid)],
    )


@router.post("/games", response_model=GameResponse, status_code=201)
def create_game_route(
    body: GameWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> GameResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "update")
    try:
        game = create_game(
            db, sid, game_number=body.game_number.strip(),
            name=body.name.strip(), ticket_price=body.ticket_price,
            tickets_per_pack=body.tickets_per_pack,
        )
    except LotteryStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="create_lottery_game",
        target_type="lottery_game", target_id=str(game.id),
        summary=f"game #{game.game_number} {game.name} "
                f"${game.ticket_price:,.2f} x{game.tickets_per_pack}",
    )
    db.commit()
    return GameResponse(game=_game_row(game, counted_game_ids(db, sid)))


@router.put("/games/{game_id}", response_model=GameResponse)
def update_game_route(
    game_id: int = Path(..., ge=1),
    body: GameUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> GameResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "update")
    try:
        game = update_game(
            db, sid, game_id,
            name=body.name.strip() if body.name is not None else None,
            ticket_price=body.ticket_price,
            tickets_per_pack=body.tickets_per_pack,
        )
    except LotteryNotFoundError:
        raise HTTPException(status_code=404, detail="Game not found")
    except LotteryStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="update_lottery_game",
        target_type="lottery_game", target_id=str(game.id),
        summary=f"game #{game.game_number} {game.name} "
                f"${game.ticket_price:,.2f} x{game.tickets_per_pack}",
    )
    db.commit()
    return GameResponse(game=_game_row(game, counted_game_ids(db, sid)))


@router.delete("/games/{game_id}", response_model=OkResponse)
def delete_game_route(
    game_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "delete")
    try:
        game = delete_game(db, sid, game_id)
    except LotteryNotFoundError:
        raise HTTPException(status_code=404, detail="Game not found")
    except LotteryStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="delete_lottery_game",
        target_type="lottery_game", target_id=str(game_id),
        summary=f"game #{game.game_number} {game.name} deleted",
    )
    db.commit()
    return OkResponse(ok=True)


# ── Packs ──────────────────────────────────────────────────


@router.get("/packs", response_model=PackListResponse)
def list_packs_route(
    status: str | None = Query(None, max_length=80),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PackListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "read")
    wanted = [s.strip() for s in status.split(",")] if status is not None else []
    if any(s not in PACK_STATUSES for s in wanted):
        raise HTTPException(status_code=422, detail="Unknown pack status")
    counted = counted_pack_ids(db, sid)
    return PackListResponse(
        packs=[_pack_row(p, counted) for p in list_packs(db, sid, status=wanted)],
    )


@router.post("/packs", response_model=PackResponse, status_code=201)
def receive_pack_route(
    body: PackReceiveRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PackResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "update")
    received_on = parse_iso_day(body.received_on, field="received_on")
    activated_on = (
        parse_iso_day(body.activate.activated_on, field="activated_on")
        if body.activate is not None else None
    )
    try:
        pack = receive_pack(
            db, sid, game_id=body.game_id,
            pack_number=body.pack_number.strip(),
            received_on=received_on,
            created_by=int(claims["sub"]),
        )
        # "Put on sale now": one save, so a refused activation leaves
        # no half-done pack behind.
        # (One that came back from deleted is on sale already.)
        if activated_on is not None and pack.status == "received":
            if activated_on < received_on:
                raise LotteryStateError(
                    "A pack can't go on sale before the day it was received.",
                )
            assert body.activate is not None
            activate_pack(
                db, sid, pack.id, activated_on=activated_on,
                opening_ticket=body.activate.opening_ticket,
                bin_number=body.activate.bin_number.strip(),
            )
    except LotteryNotFoundError:
        db.rollback()
        raise HTTPException(status_code=404, detail="Game not found")
    except LotteryStateError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="receive_lottery_pack",
        target_type="lottery_pack", target_id=str(pack.id),
        summary=f"pack {pack.pack_number} game #{pack.game.game_number}",
    )
    if body.activate is not None:
        audit_operator(
            db, claims, action="activate_lottery_pack",
            target_type="lottery_pack", target_id=str(pack.id),
            summary=f"pack {pack.pack_number} game #{pack.game.game_number} "
                    f"→ {pack.status} bin={pack.bin_number or '-'} "
                    f"opening={pack.opening_ticket}",
        )
    db.commit()
    return PackResponse(pack=_pack_row(pack, counted_pack_ids(db, sid)))


def _pack_transition(
    db: Session, claims: dict[str, Any], pack_id: int, *,
    fn, action: str, **kwargs,
) -> PackResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "update")
    try:
        pack = fn(db, sid, pack_id, **kwargs)
    except LotteryNotFoundError:
        raise HTTPException(status_code=404, detail="Pack not found")
    except LotteryStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action=action,
        target_type="lottery_pack", target_id=str(pack.id),
        summary=f"pack {pack.pack_number} game #{pack.game.game_number} "
                f"→ {pack.status} bin={pack.bin_number or '-'} "
                f"opening={pack.opening_ticket}",
    )
    db.commit()
    return PackResponse(pack=_pack_row(pack, counted_pack_ids(db, sid)))


@router.put("/packs/{pack_id}", response_model=PackResponse)
def update_pack_route(
    pack_id: int = Path(..., ge=1),
    body: PackUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PackResponse:
    return _pack_transition(
        db, claims, pack_id, fn=update_pack,
        action="update_lottery_pack",
        bin_number=body.bin_number.strip() if body.bin_number is not None else None,
        opening_ticket=body.opening_ticket,
    )


@router.post("/packs/{pack_id}/activate", response_model=PackResponse)
def activate_pack_route(
    pack_id: int = Path(..., ge=1),
    body: PackActivateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PackResponse:
    return _pack_transition(
        db, claims, pack_id, fn=activate_pack,
        action="activate_lottery_pack",
        activated_on=parse_iso_day(body.activated_on, field="activated_on"),
        opening_ticket=body.opening_ticket,
        bin_number=body.bin_number.strip(),
    )


@router.post("/packs/{pack_id}/settle", response_model=PackResponse)
def settle_pack_route(
    pack_id: int = Path(..., ge=1),
    body: PackDateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PackResponse:
    return _pack_transition(
        db, claims, pack_id, fn=settle_pack,
        action="settle_lottery_pack",
        settled_on=parse_iso_day(body.on, field="on"),
        created_by=int(claims["sub"]),
    )


@router.post("/packs/{pack_id}/return", response_model=PackResponse)
def return_pack_route(
    pack_id: int = Path(..., ge=1),
    body: PackReturnRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PackResponse:
    return _pack_transition(
        db, claims, pack_id, fn=return_pack,
        action="return_lottery_pack",
        returned_on=parse_iso_day(body.on, field="on"),
        next_ticket=body.next_ticket, created_by=int(claims["sub"]),
    )


@router.post("/packs/{pack_id}/reopen", response_model=PackResponse)
def reopen_pack_route(
    pack_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PackResponse:
    return _pack_transition(
        db, claims, pack_id, fn=reopen_pack, action="reopen_lottery_pack",
    )


@router.delete("/packs/{pack_id}", response_model=OkResponse)
def delete_pack_route(
    pack_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "delete")
    pack = db.get(LotteryPack, pack_id)
    name = (
        f"pack {pack.pack_number} game #{pack.game.game_number}"
        if pack is not None else ""
    )
    try:
        delete_pack(db, sid, pack_id)
    except LotteryNotFoundError:
        raise HTTPException(status_code=404, detail="Pack not found")
    audit_operator(
        db, claims, action="delete_lottery_pack",
        target_type="lottery_pack", target_id=str(pack_id),
        summary=f"{name} deleted",
    )
    db.commit()
    return OkResponse(ok=True)


# ── Day close ──────────────────────────────────────────────


def _summary_response(
    db: Session, sid: int, day: date,
) -> DaySummaryResponse:
    summary = day_summary(db, sid, day)
    rows = []
    for r in summary.rows:
        rows.append(DayCountRow(
            pack_id=r.pack.id,
            pack_number=r.pack.pack_number or "",
            bin_number=r.pack.bin_number or "",
            game_number=r.pack.game.game_number or "",
            game_name=r.pack.game.name or "",
            ticket_price=r.pack.game.ticket_price,
            counted=r.counted,
            open=r.pack.status == "active",
            closing_ticket=r.closing_ticket,
            previous_reference=previous_reference(db, r.pack, day),
            sold=r.sold,
            value=to_dollars(r.value_cents),
        ))
    return DaySummaryResponse(
        date=day.isoformat(),
        rows=rows,
        total_sold=summary.total_sold,
        total_value=to_dollars(summary.total_value_cents),
        uncounted_active_packs=summary.uncounted_active_packs,
    )


@router.get("/day/{day}", response_model=DaySummaryResponse)
def day_summary_route(
    day: str = Path(..., min_length=10, max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DaySummaryResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "read")
    return _summary_response(db, sid, parse_iso_day(day, field="day"))


@router.post("/day/{day}/counts", response_model=DaySummaryResponse)
def record_count_route(
    day: str = Path(..., min_length=10, max_length=10),
    body: DayCountWriteRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DaySummaryResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "create")
    d = parse_iso_day(day, field="day")
    try:
        row = record_day_count(
            db, sid, pack_id=body.pack_id, day=d,
            closing_ticket=body.closing_ticket,
            created_by=int(claims["sub"]),
        )
    except LotteryNotFoundError:
        raise HTTPException(status_code=404, detail="Pack not found")
    except LotteryStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="record_lottery_count",
        target_type="lottery_day_count", target_id=str(row.id),
        summary=f"pack_id={body.pack_id} {d.isoformat()} "
                f"closing={body.closing_ticket}",
    )
    db.commit()
    return _summary_response(db, sid, d)


# ── The day sheet ─────────────────────────────────────────────


def _sheet_response(db: Session, store_id: int, day: date) -> LotterySheetResponse:
    from api.Modules.Lottery.Services.day_sheet import day_sheet
    sheet = day_sheet(db, store_id, day)
    return LotterySheetResponse(
        date=day.isoformat(), saved=sheet.saved, values=sheet.values,
        settlements_register=sheet.settlements_register_cents,
        rows=[
            LotterySheetRow(
                key=r.key, receipt_cents=r.receipt_cents,
                register_cents=r.register_cents,
                over_short_cents=r.over_short_cents, typed=r.typed,
                own_cents=r.own_cents,
            )
            for r in sheet.rows
        ],
        balance_cents=sheet.balance_cents,
        over_short_cents=sheet.over_short_cents,
        is_locked=sheet.is_locked,
        updated_at=sheet.updated_at.isoformat() if sheet.updated_at else None,
    )


@router.get("/sheet/{day}", response_model=LotterySheetResponse)
def lottery_sheet_route(
    day: str = Path(..., min_length=10, max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> LotterySheetResponse:
    """The lottery terminal's receipt for one day against the
    register's lottery departments (owner, 2026-12-15)."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "read")
    return _sheet_response(db, sid, parse_iso_day(day, field="day"))


@router.put("/sheet/{day}", response_model=LotterySheetResponse)
def save_lottery_sheet_route(
    body: LotterySheetWriteRequest,
    day: str = Path(..., min_length=10, max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> LotterySheetResponse:
    """Save the day's receipt. Cashiers hold lottery.create, like the
    day-close counts."""
    from api.Modules.Lottery.Services.day_sheet import (
        LotteryDayLocked, LotterySheetError, save_sheet,
    )
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "create")
    d = parse_iso_day(day, field="day")
    try:
        changed = save_sheet(
            db, sid, d, body.model_dump(exclude_unset=True),
            user_id=int(claims["sub"]),
        )
    except LotterySheetError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409 if isinstance(exc, LotteryDayLocked) else 422,
            detail=str(exc),
        )
    if changed:
        audit_operator(
            db, claims, action="save_lottery_sheet",
            target_type="lottery_day_sheet", target_id=d.isoformat(),
            summary=f"{d.isoformat()}: " + "; ".join(changed),
        )
    db.commit()
    return _sheet_response(db, sid, d)


@router.delete("/sheet/{day}", response_model=LotterySheetResponse)
def clear_lottery_sheet_route(
    day: str = Path(..., min_length=10, max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> LotterySheetResponse:
    """Take a day's receipt off again, for one typed on the wrong day."""
    from api.Modules.Lottery.Services.day_sheet import (
        LotteryDayLocked, clear_sheet,
    )
    sid = resolve_store_scope(claims)
    require_permission(claims, "lottery", "create")
    d = parse_iso_day(day, field="day")
    try:
        cleared = clear_sheet(db, sid, d)
    except LotteryDayLocked as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if cleared:
        audit_operator(
            db, claims, action="clear_lottery_sheet",
            target_type="lottery_day_sheet", target_id=d.isoformat(),
            summary=f"{d.isoformat()}: receipt cleared",
        )
    db.commit()
    return _sheet_response(db, sid, d)
