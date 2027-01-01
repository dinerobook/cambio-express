"""ACH auto-reconcile routes, under ``/api/v2/batches/ach``.

Reading needs ``batches.read``; setting a company's calendar, "Check
now", accepting and unmatching need ``batches.update`` (reconciling a
batch is editing it). The store's ``ach_auto_reconcile`` switch: off,
the reads answer ``enabled: false`` and every write is a 403
``ach_auto_off``. Every write leaves an operator-audit row. Nothing
here writes the daily book (Batches CLAUDE.md).
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Clock import parse_iso_day
from api.Core.Database import get_db
from api.Core.Money import to_cents, to_dollars
from api.Core.Responses import OkResponse
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import require_permission, resolve_store_scope
from api.Modules.Batches.Models import ACHSchedule
from api.Modules.Batches.Requests.ach import (
    AchAcceptRequest, AchBankRow, AchDay, AchDayChoice, AchDayState, AchDayStatesResponse,
    AchDaysSuggestion, AchOwedResponse, AchOwedRow,
    AchPart, AchPlLine, AchPullDaysRequest, AchPullDetailResponse, AchPullKey,
    AchPullResponse, AchPullRow,
    AchPullsResponse, AchRunResponse, AchSchedule, AchScheduleRequest,
    AchScheduleResponse, AchSetupResponse,
)
from api.Modules.Batches.Services import ach_auto, ach_calendar, ach_days
from api.Modules.Batches.Services.ach_auto import AchError, PullView
from api.Modules.Batches.Services.owed import owed_on
from api.Modules.Catalog.Services import bank_rows

router = APIRouter()

_STATUS_CODES = {"not_found": 404, "already_reconciled": 409,
                 "bank_row_taken": 409, "not_matched": 409, "in_use": 409,
                 "duplicate": 409, "day_taken": 409}


def _fail(exc: AchError) -> HTTPException:
    return HTTPException(
        status_code=_STATUS_CODES.get(exc.code, 422),
        detail={"code": exc.code, "message": str(exc)},
    )


def _read_scope(claims: dict[str, Any]) -> int:
    require_permission(claims, "batches", "read")
    return int(resolve_store_scope(claims))


def _write_scope(db: Session, claims: dict[str, Any]) -> int:
    require_permission(claims, "batches", "update")
    sid = int(resolve_store_scope(claims))
    if not ach_auto.enabled(db, sid):
        raise HTTPException(status_code=403, detail={
            "code": "ach_auto_off",
            "message": "ACH auto-reconcile is not switched on for this store.",
        })
    bank_rows.hold(db, sid)     # a pull is a bank row too
    return sid


def _audit(db: Session, claims: dict[str, Any], action: str, *,
           target_id: str, label: str, summary: str) -> None:
    from api.Core.Audit import audit_operator
    audit_operator(db, claims, target_type="ach_pull", target_id=target_id,
                   target_label=label, action=action, summary=summary)


def _schedule(s: ACHSchedule) -> AchSchedule:
    return AchSchedule(
        id=int(s.id), company=s.company, stream=s.stream,  # type: ignore[arg-type]
        pull_days=s.pull_days, bank_words=s.bank_words or "",
        parts=ach_auto.parse_parts(s.parts),
        tolerance=to_dollars(int(s.tolerance_cents or 0)),
        starts_on=s.starts_on.isoformat(), active=bool(s.active),
    )


def pull_row(v: PullView) -> AchPullRow:
    """One pull on the wire; also the Reconcile page's Expected tab
    (BankSync ``reconcile/expected``)."""
    p = v.pull
    return AchPullRow(
        schedule_id=v.schedule_id, company=v.company, stream=v.stream,  # type: ignore[arg-type]
        scheduled_on=v.scheduled_on.isoformat(), bank_day=v.bank_day.isoformat(),
        days=[d.isoformat() for d in v.days],
        expected=to_dollars(v.expected_cents), status=v.status,  # type: ignore[arg-type]
        batch_id=int(p.batch_id) if p is not None and p.batch_id else None,
        bank_transaction_id=(int(p.bank_transaction_id)
                             if p is not None and p.bank_transaction_id else None),
        bank_amount=(to_dollars(v.bank_amount_cents)
                     if v.bank_amount_cents is not None else None),
        bank_date=v.bank_date.isoformat() if v.bank_date else None,
        bank_description=v.bank_description,
        difference=(to_dollars(v.difference_cents)
                    if v.difference_cents is not None else None),
        reconciled_expected=(to_dollars(int(p.expected_cents or 0))
                             if p is not None and p.state != ach_auto.REVIEW else None),
        note=(p.note or "") if p is not None else "",
        method=(p.method or "") if p is not None else "",
        pl_slug=(p.pl_slug or "") if p is not None else "",
        pl_amount=(to_dollars(int(p.pl_cents))
                   if p is not None and p.pl_cents else None),
    )


def _key(body: AchPullKey) -> tuple[int, Any]:
    return body.schedule_id, parse_iso_day(body.scheduled_on, field="scheduled_on")


# ── Setup ──────────────────────────────────────────────────


@router.get("/ach/setup", response_model=AchSetupResponse)
def setup_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchSetupResponse:
    """The one-time setup: the store's companies, their ACH
    calendars, and the figures a pull can be made of."""
    sid = _read_scope(claims)
    if not ach_auto.enabled(db, sid):
        return AchSetupResponse(
            enabled=False, companies=[], schedules=[], parts=[], default_parts={},
        )
    from api.Modules.Tenancy.Models import Store
    from api.Modules.Transfers.Services.companies import store_mt_companies
    return AchSetupResponse(
        enabled=True,
        companies=store_mt_companies(db.get(Store, sid)),
        schedules=[_schedule(s) for s in ach_auto._schedules(db, sid, active_only=False)],
        parts=[AchPart(key=k, stream=p.stream, sign=p.sign)  # type: ignore[arg-type]
               for k, p in ach_auto.PARTS.items()],
        default_parts={k: list(v) for k, v in ach_auto.DEFAULT_PARTS.items()},
        small_difference=to_dollars(ach_auto.small_difference_cents(db.get(Store, sid))),
    )


def _save(db: Session, claims: dict[str, Any], sid: int,
          body: AchScheduleRequest, schedule_id: int | None) -> ACHSchedule:
    try:
        row = ach_auto.save_schedule(
            db, sid, schedule_id=schedule_id, company=body.company,
            stream=body.stream, pull_days=body.pull_days,
            bank_words=body.bank_words, parts=body.parts,
            tolerance_cents=to_cents(body.tolerance),
            starts_on=parse_iso_day(body.starts_on, field="starts_on"),
            active=body.active,
        )
    except AchError as exc:
        raise _fail(exc)
    _audit(db, claims, "update" if schedule_id else "create",
           target_id=f"schedule:{row.id}", label=f"{row.company} {row.stream}",
           summary=(f"days={row.pull_days} parts={row.parts} "
                    f"starts={row.starts_on.isoformat()} active={row.active}"))
    return row


@router.post("/ach/schedules", response_model=AchScheduleResponse, status_code=201)
def create_schedule_route(
    body: AchScheduleRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchScheduleResponse:
    sid = _write_scope(db, claims)
    row = _save(db, claims, sid, body, None)
    db.commit()
    return AchScheduleResponse(schedule=_schedule(row))


@router.put("/ach/schedules/{schedule_id}", response_model=AchScheduleResponse)
def update_schedule_route(
    body: AchScheduleRequest,
    schedule_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchScheduleResponse:
    sid = _write_scope(db, claims)
    row = _save(db, claims, sid, body, schedule_id)
    db.commit()
    return AchScheduleResponse(schedule=_schedule(row))


@router.delete("/ach/schedules/{schedule_id}", response_model=OkResponse)
def delete_schedule_route(
    schedule_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Delete a calendar no pull was matched with yet; one with pulls
    is switched off instead (409 ``in_use``)."""
    sid = _write_scope(db, claims)
    try:
        row = ach_auto.delete_schedule(db, sid, schedule_id)
    except AchError as exc:
        raise _fail(exc)
    _audit(db, claims, "delete", target_id=f"schedule:{schedule_id}",
           label=f"{row.company} {row.stream}", summary="schedule deleted")
    db.commit()
    return OkResponse(ok=True)


# ── Pulls ──────────────────────────────────────────────────


@router.get("/ach/pulls", response_model=AchPullsResponse)
def pulls_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchPullsResponse:
    """Expected pulls: the last five weeks and the next week, plus
    any older pull still waiting for a person; newest first."""
    sid = _read_scope(claims)
    if not ach_auto.enabled(db, sid):
        return AchPullsResponse(enabled=False, pulls=[], to_review=0)
    views = ach_auto.list_pulls(db, sid)
    return AchPullsResponse(
        enabled=True, pulls=[pull_row(v) for v in views],
        to_review=len(ach_auto.needs_person(views)),
    )


@router.get("/ach/pull", response_model=AchPullDetailResponse)
def pull_route(
    schedule_id: int = Query(..., ge=1),
    scheduled_on: str = Query(..., min_length=10, max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchPullDetailResponse:
    """One pull: each covered day's figures and the bank rows a person
    may pick for it."""
    sid = _read_scope(claims)
    if not ach_auto.enabled(db, sid):
        raise HTTPException(status_code=403, detail={
            "code": "ach_auto_off",
            "message": "ACH auto-reconcile is not switched on for this store.",
        })
    day = parse_iso_day(scheduled_on, field="scheduled_on")
    try:
        view, cands = ach_auto.pull_detail(db, sid, schedule_id, day)
    except AchError as exc:
        raise _fail(exc)
    from api.Modules.BankSync.Services.categorize import bank_date_for
    sched = ach_auto.find_schedule(db, sid, schedule_id)
    parts = ach_auto.parse_parts(sched.parts)
    _bank_day, first, last = ach_calendar.bank_window(day)
    picker = ach_days.around(db, sid, [day])
    done = view.pull is not None and view.pull.state in ach_days.DONE
    found = picker.suggest_for(sched, day)
    return AchPullDetailResponse(
        pull=pull_row(view),
        days=[
            AchDay(
                day=f.day.isoformat(), has_book=f.has_book,
                parts={p: to_dollars(ach_auto.PARTS[p].sign * f.parts.get(p, 0))
                       for p in parts},
                total=to_dollars(f.total(parts)),
            )
            for f in view.figures
        ],
        day_choices=[] if done else [
            AchDayChoice(
                day=c.day.isoformat(), has_book=c.figures.has_book,
                total=to_dollars(c.cents), in_pull=c.in_pull, taken=c.taken,
                pull_day=(ach_calendar.bank_window(c.run)[0].isoformat()
                          if c.run is not None else None),
            )
            for c in picker.choices(sched, day)
        ],
        suggestion=AchDaysSuggestion(
            scheduled_on=found.scheduled_on.isoformat(),
            days=[d.isoformat() for d in found.days],
            expected=to_dollars(found.expected_cents),
            bank_amount=to_dollars(found.bank_cents),
            bank_date=found.bank_date.isoformat(),
        ) if found is not None else None,
        candidates=[
            AchBankRow(id=int(c.id), date=bank_date_for(c).isoformat(),
                       amount=to_dollars(abs(int(c.amount_cents))),
                       description=c.description or "")
            for c in cands
        ],
        reason=ach_auto.explain(view),  # type: ignore[arg-type]
        words=ach_auto.bank_words(sched),
        window_first=first.isoformat(),
        window_last=last.isoformat(),
        income_lines=_pl_lines(db, sid, bank_took_less=True),
        expense_lines=_pl_lines(db, sid, bank_took_less=False),
        suggested_income=ach_auto.SUGGESTED_INCOME_SLUG,
    )


def _pl_lines(db: Session, sid: int, *, bank_took_less: bool) -> list[AchPlLine]:
    from api.Modules.Monthly.Services.labels import line_label, resolved_line_labels
    labels = resolved_line_labels(db, sid)
    return [AchPlLine(slug=slug, label=line_label(labels, col))
            for slug, col in ach_auto.difference_lines(bank_took_less)]


@router.post("/ach/run", response_model=AchRunResponse)
def run_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchRunResponse:
    """"Check now": match every due pull against the bank rows already
    synced (the bank sync runs this by itself too)."""
    sid = _write_scope(db, claims)
    from api.Modules.BankSync.Services import engine
    if engine.enabled(db, sid):
        # One engine (BankSync INVARIANTS "One engine"): the same order
        # as every bank sync, so "Check now" never skips the rules.
        eng = engine.run(db, sid)
        reconciled, review = eng.ach_reconciled, eng.ach_review
    else:
        res = ach_auto.run_store(db, sid)
        reconciled, review = res.reconciled, res.review
    _audit(db, claims, "run", target_id="store", label="ACH check now",
           summary=f"reconciled={reconciled} review={review}")
    db.commit()
    return AchRunResponse(reconciled=reconciled, review=review)


def _pull_answer(
    db: Session, sid: int, schedule_id: int, day: Any, learned_word: str = "",
) -> AchPullResponse:
    view, _c = ach_auto.pull_detail(db, sid, schedule_id, day)
    return AchPullResponse(pull=pull_row(view), learned_word=learned_word)


@router.post("/ach/pull/accept", response_model=AchPullResponse)
def accept_route(
    body: AchAcceptRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchPullResponse:
    """This bank row IS the pull. A different amount needs a note."""
    sid = _write_scope(db, claims)
    schedule_id, day = _key(body)
    try:
        pull, learned = ach_auto.accept(
            db, sid, schedule_id, day, body.bank_transaction_id,
            note=body.note, user_id=int(claims["sub"]), pl_slug=body.pl_slug,
        )
    except AchError as exc:
        raise _fail(exc)
    _audit(db, claims, "accept", target_id=str(pull.id),
           label=f"{pull.company} {pull.stream} {day.isoformat()}",
           summary=(f"state={pull.state} bank_row={body.bank_transaction_id}"
                    + (f" learned_word={learned}" if learned else "")
                    + (f" pl={pull.pl_slug}:{pull.pl_cents}" if pull.pl_slug else "")))
    db.commit()
    return _pull_answer(db, sid, schedule_id, day, learned)


@router.post("/ach/pull/unmatch", response_model=AchPullResponse)
def unmatch_route(
    body: AchPullKey,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchPullResponse:
    """Not this bank row: unlink it, take off DineroBook's own tag and
    the batch it made, and never offer that row for this pull again."""
    sid = _write_scope(db, claims)
    schedule_id, day = _key(body)
    try:
        pull = ach_auto.unmatch(db, sid, schedule_id, day, user_id=int(claims["sub"]))
    except AchError as exc:
        raise _fail(exc)
    _audit(db, claims, "unmatch", target_id=str(pull.id),
           label=f"{pull.company} {pull.stream} {day.isoformat()}",
           summary="bank row unmatched")
    db.commit()
    return _pull_answer(db, sid, schedule_id, day)


@router.put("/ach/pull/days", response_model=AchPullResponse)
def days_route(
    body: AchPullDaysRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchPullResponse:
    """The sales days the pull really took (a company late around a
    holiday takes two pulls' days at once). Answers the pull that has the
    days now: another one when none was left here."""
    sid = _write_scope(db, claims)
    schedule_id, day = _key(body)
    wanted = sorted({parse_iso_day(d, field="days") for d in body.days})
    try:
        shown = ach_days.choose_days(db, sid, schedule_id, day, wanted)
        sched = ach_auto.find_schedule(db, sid, schedule_id)
    except AchError as exc:
        raise _fail(exc)
    _audit(db, claims, "change_days", target_id=f"schedule:{schedule_id}",
           label=f"{sched.company} {sched.stream} {day.isoformat()}",
           summary="days=" + (",".join(d.isoformat() for d in wanted)
                              or f"none, moved to {shown.isoformat()}"))
    db.commit()
    return _pull_answer(db, sid, schedule_id, shown)


@router.get("/ach/day", response_model=AchDayStatesResponse)
def day_route(
    day: str = Query(..., min_length=10, max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchDayStatesResponse:
    """The daily book's pill: for each company and stream, the pull
    that takes this day and where it stands. Reading only."""
    sid = _read_scope(claims)
    if not ach_auto.enabled(db, sid):
        return AchDayStatesResponse(enabled=False, states=[])
    d = parse_iso_day(day, field="day")
    return AchDayStatesResponse(
        enabled=True,
        states=[
            AchDayState(
                company=v.company, stream=v.stream,  # type: ignore[arg-type]
                schedule_id=v.schedule_id,
                scheduled_on=v.scheduled_on.isoformat(),
                bank_day=v.bank_day.isoformat(), status=v.status,  # type: ignore[arg-type]
                bank_date=v.bank_date.isoformat() if v.bank_date else None,
                difference=(to_dollars(v.difference_cents)
                            if v.difference_cents is not None else None),
            )
            for v in ach_auto.day_states(db, sid, d)
        ],
    )


@router.get("/ach/owed", response_model=AchOwedResponse)
def owed_route(
    day: str = Query(..., min_length=10, max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AchOwedResponse:
    """What the store owed each company at the end of a day (Batches
    CLAUDE.md "Owed to each company"). Reading only."""
    sid = _read_scope(claims)
    d = parse_iso_day(day, field="day")
    rows = owed_on(db, sid, d)

    def dollars(cents: int | None) -> float | None:
        return None if cents is None else to_dollars(cents)

    return AchOwedResponse(
        day=d.isoformat(),
        companies=[
            AchOwedRow(
                company=r.company, stream=r.stream,  # type: ignore[arg-type]
                owed=dollars(r.owed_cents), late=to_dollars(r.late_cents),
                difference=dollars(r.difference_cents),
                oldest_day=r.oldest_day.isoformat() if r.oldest_day else None,
                known_from=r.known_from.isoformat() if r.known_from else None,
                reason=r.reason,  # type: ignore[arg-type]
            )
            for r in rows
        ],
        total=to_dollars(sum(r.owed_cents or 0 for r in rows)),
        complete=all(r.owed_cents is not None for r in rows),
    )
