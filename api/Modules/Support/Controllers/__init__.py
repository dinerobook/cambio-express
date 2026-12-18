"""Support module — Controllers (FastAPI router).

User-facing:
  POST /tickets                — submit a new ticket
  GET  /tickets                — list my tickets (scoped to store)
  GET  /tickets/{id}           — ticket detail
  GET  /tickets/{id}/messages  — the conversation thread (reads only)
  POST /tickets/{id}/messages  — reply into the thread
  POST /tickets/{id}/read      — mark the thread read for the caller's side
  POST /tickets/{id}/reopen    — reopen a closed ticket

Filing a ticket and replying send email, so both are rate limited per
client address (invariant 15).

Superadmin:
  GET  /tickets/all      — every ticket across all stores
  PUT  /tickets/{id}     — update status / priority / reply

Thread rules (see the ticket-status lifecycle):
  - Replies are allowed while the ticket is open / in_progress /
    resolved. A CLOSED ticket returns 409 — the store side gets a
    "Reopen" action instead.
  - A store-side reply to a RESOLVED ticket auto-reopens it to
    "open" (replying means it wasn't actually resolved).
"""
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query, Request
from sqlalchemy.orm import Session

from api.Core.Database import get_db
from api.Core.Pagination import PaginationParams, paginate, pagination_dep
from api.Core.RateLimit import limiter as _rate_limiter
from api.Core.Responses import OkResponse
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services import (
    has_permission, require_permission, resolve_store_scope,
)
from api.Modules.Support.Models import SupportMessage, SupportTicket
# Canonical platform-staff tuple lives in Support/Services (shared
# with the Notifications recipient query).
from api.Modules.Support.Services import PLATFORM_STAFF_ROLES
from api.Modules.Support.Requests import (
    CreateMessageRequest,
    CreateTicketRequest,
    MessageListResponse,
    MessageRow,
    TICKET_CATEGORIES,
    TICKET_PRIORITIES,
    TICKET_STATUSES,
    TicketListResponse,
    TicketResponse,
    TicketRow,
    UnreadCountResponse,
    UpdateTicketRequest,
)
from api.Core.Clock import utc_now

router = APIRouter()


def _notify(fn: Any, *args: Any) -> None:
    """Fire a ticket notification through the job queue (D5 pattern
    — sync fallback when Redis isn't configured). Best-effort by
    contract: a notification failure must never fail the ticket
    mutation, so callers invoke this AFTER commit and we swallow.
    Args are primitives only (worker reloads state itself)."""
    from api.Core.Jobs import enqueue
    try:
        enqueue(fn, *args)
    except Exception:  # pragma: no cover — best-effort delivery
        import logging
        logging.getLogger(__name__).exception(
            "ticket notification failed: %s", getattr(fn, "__name__", fn),
        )


def _snippet(text: str, limit: int = 300) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _staff_grants(claims: dict[str, Any]) -> list[str]:
    """A platform staff login's live permissions (api/Modules/Staff);
    empty for everyone else."""
    if claims.get("role") != "staff" or claims.get("sub") is None:
        return []
    from api.Core.Permissions import permissions_for
    return permissions_for("staff", user_id=int(claims["sub"]))


def _is_platform_staff(claims: dict[str, Any]) -> bool:
    """The superadmin, or a staff login whose role shows Tickets."""
    if claims.get("role") in PLATFORM_STAFF_ROLES:
        return True
    return "sa_tickets.read" in _staff_grants(claims)


def _require_store_tickets(claims: dict[str, Any], action: str) -> None:
    """The store side's Support tickets box (owner, 2026-12-02):
    create = file a ticket, reply, reopen; read = see the store's
    tickets; update = change a ticket's status. Platform staff are
    gated by their own Tickets area instead."""
    if not _is_platform_staff(claims):
        require_permission(claims, "support_tickets", action)


def _require_ticket_work(claims: dict[str, Any]) -> None:
    """A staff login that may only see tickets cannot answer, claim
    or change one."""
    if claims.get("role") == "staff" and "sa_tickets.update" not in _staff_grants(claims):
        raise HTTPException(403, "You do not have permission to do this.")


def _can_take_over(claims: dict[str, Any]) -> bool:
    """Take over or release someone else's claim: the superadmin, or
    a staff login given that switch."""
    return claims.get("role") == "superadmin" or (
        "sa_ticket_takeover.update" in _staff_grants(claims)
    )


def _viewer_kind(claims: dict[str, Any]) -> str:
    """Which conversation side the caller reads as — drives the
    per-side read receipts and unread counts."""
    return "staff" if _is_platform_staff(claims) else "user"


def _to_row(
    t: SupportTicket, store_name: str | None = None, unread: int = 0,
) -> TicketRow:
    return TicketRow(
        id=t.id,
        store_id=t.store_id,
        user_id=t.user_id,
        submitted_by=t.submitted_by or "",
        category=t.category or "question",
        priority=t.priority,
        subject=t.subject or "",
        body=t.body or "",
        status=t.status or "open",
        admin_reply=t.admin_reply,
        replied_at=t.replied_at.isoformat() if t.replied_at else None,
        replied_by=t.replied_by,
        created_at=t.created_at.isoformat() if t.created_at else "",
        updated_at=t.updated_at.isoformat() if t.updated_at else "",
        closed_at=t.closed_at.isoformat() if t.closed_at else None,
        store_name=store_name,
        assigned_to_user_id=t.assigned_to_user_id,
        assigned_to_name=t.assigned_to_name,
        unread_count=unread,
    )


# ── User-facing ──────────────────────────────────────────────


@router.post("", response_model=TicketResponse, status_code=201)
@_rate_limiter.limit("20/hour;100/day")
def create_ticket(
    request: Request,
    body: CreateTicketRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TicketResponse:
    """Submit a new support ticket."""
    _require_store_tickets(claims, "create")
    sid = resolve_store_scope(claims)
    if body.category not in TICKET_CATEGORIES:
        raise HTTPException(422, f"Invalid category: {body.category}")
    ticket = SupportTicket(
        store_id=sid,
        user_id=int(claims["sub"]),
        submitted_by=claims.get("name") or claims.get("username") or "",
        category=body.category,
        subject=body.subject.strip()[:200],
        body=body.body.strip()[:5000],
        status="open",
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    from api.Modules.Notifications.Services.ticket_updates import (
        send_ticket_event_to_platform,
    )
    _notify(
        send_ticket_event_to_platform, int(ticket.id), "created",
        _snippet(ticket.body or ""), ticket.submitted_by or "",
    )
    return TicketResponse(ticket=_to_row(ticket))


@router.get("", response_model=TicketListResponse)
def list_my_tickets(
    status: str | None = Query(None),
    q: str = Query(
        "", max_length=120,
        description="2+ characters: matches the subject, the text and who filed it.",
    ),
    page: int | None = Query(
        None, ge=1,
        description="1-based page. Omit for every ticket (the legacy shape).",
    ),
    per_page: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TicketListResponse:
    """List tickets submitted by users in the caller's store.
    Platform staff see all tickets (same as /all) since they have no store."""
    if _is_platform_staff(claims):
        # Same answer as /all with no search, no store filter and the
        # default page — the SPA's queue page passes those itself.
        return list_all_tickets(
            status=status, category=None, q=q, store_id=None,
            pagination=PaginationParams(page=page or 1, per_page=per_page),
            db=db, claims=claims,
        )
    _require_store_tickets(claims, "read")
    sid = resolve_store_scope(claims)
    query = db.query(SupportTicket).filter(
        SupportTicket.store_id == sid,
    )
    if status:
        query = query.filter(SupportTicket.status == status)
    needle = q.strip()
    if len(needle) >= 2:
        like = f"%{needle}%"
        query = query.filter(
            SupportTicket.subject.ilike(like)
            | SupportTicket.body.ilike(like)
            | SupportTicket.submitted_by.ilike(like)
        )
    query = query.order_by(SupportTicket.created_at.desc(), SupportTicket.id.desc())
    from api.Modules.Support.Services import unread_message_counts
    if page is None:
        rows = query.all()
        unread = unread_message_counts(db, [t.id for t in rows], "user")
        return TicketListResponse(
            tickets=[_to_row(t, unread=unread.get(t.id, 0)) for t in rows],
            total=len(rows),
        )
    paged = paginate(query, PaginationParams(page=page, per_page=per_page))
    rows = paged["rows"]
    unread = unread_message_counts(db, [t.id for t in rows], "user")
    return TicketListResponse(
        tickets=[_to_row(t, unread=unread.get(t.id, 0)) for t in rows],
        total=paged["total"],
        page=paged["page"],
        per_page=per_page,
        total_pages=paged["total_pages"],
    )


@router.get("/all", response_model=TicketListResponse)
def list_all_tickets(
    status: str | None = Query(None),
    category: str | None = Query(None),
    q: str = Query("", max_length=120),
    store_id: int | None = Query(None, ge=1),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TicketListResponse:
    """Platform staff: every ticket across all stores, newest first,
    paged. ``q`` (2+ characters) matches the subject, who filed it
    and the store's name; ``store_id`` narrows to one store."""
    if not _is_platform_staff(claims):
        raise HTTPException(403, "Superadmin only")
    from api.Modules.Tenancy.Models import Store
    query = (
        db.query(SupportTicket, Store.name)
          .outerjoin(Store, Store.id == SupportTicket.store_id)
    )
    if status:
        query = query.filter(SupportTicket.status == status)
    if category:
        query = query.filter(SupportTicket.category == category)
    if store_id is not None:
        query = query.filter(SupportTicket.store_id == store_id)
    needle = q.strip()
    if needle.startswith("#") and needle[1:].isdigit():
        # "#12" is one ticket by its number (the audit log links here).
        query = query.filter(SupportTicket.id == int(needle[1:]))
    elif len(needle) >= 2:
        like = f"%{needle}%"
        query = query.filter(
            SupportTicket.subject.ilike(like)
            | SupportTicket.submitted_by.ilike(like)
            | Store.name.ilike(like)
        )
    query = query.order_by(SupportTicket.created_at.desc(), SupportTicket.id.desc())
    page = paginate(query, pagination)
    pairs = page["rows"]
    from api.Modules.Support.Services import unread_message_counts
    unread = unread_message_counts(db, [t.id for t, _ in pairs], "staff")
    return TicketListResponse(
        tickets=[
            _to_row(t, store_name or "", unread.get(t.id, 0))
            for t, store_name in pairs
        ],
        total=page["total"],
        page=page["page"],
        per_page=pagination.per_page,
        total_pages=page["total_pages"],
    )


@router.get("/unread", response_model=UnreadCountResponse)
def unread_count(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> UnreadCountResponse:
    """Total unread ticket replies for the caller's side — drives
    the phone-style badge on the Support nav button. Store side
    counts unopened staff replies on its store's tickets; platform
    staff counts unopened user replies across every store.

    NOTE: registered before ``/{ticket_id}`` so the literal path
    wins over the int matcher (same reason ``/all`` sits up here).
    """
    from api.Modules.Support.Services import unread_total

    if _is_platform_staff(claims):
        return UnreadCountResponse(unread=unread_total(db, "staff"))
    if not has_permission(claims, "support_tickets", "read"):
        # The badge, asked on every page: no tickets box, nothing to
        # count (never a 403 in the console).
        return UnreadCountResponse(unread=0)
    sid = resolve_store_scope(claims)
    return UnreadCountResponse(
        unread=unread_total(db, "user", store_id=sid),
    )


@router.get("/{ticket_id}", response_model=TicketResponse)
def get_ticket(
    ticket_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TicketResponse:
    """View a single ticket. Scoped: user sees own store's
    tickets; platform staff sees any."""
    _require_store_tickets(claims, "read")
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise HTTPException(404, "Ticket not found")
    if not _is_platform_staff(claims):
        sid = resolve_store_scope(claims)
        if ticket.store_id != sid:
            raise HTTPException(404, "Ticket not found")
    return TicketResponse(ticket=_to_row(ticket))


# ── Conversation thread ──────────────────────────────────────


def _message_row(m: SupportMessage) -> MessageRow:
    return MessageRow(
        id=m.id,
        ticket_id=m.ticket_id,
        author_name=m.author_name or "",
        author_kind=m.author_kind or "user",
        body=m.body or "",
        created_at=m.created_at.isoformat() if m.created_at else "",
    )


def _load_scoped_ticket(
    db: Session, claims: dict[str, Any], ticket_id: int,
) -> SupportTicket:
    """Ticket by id, with the same opaque-404 tenancy scoping as
    ``get_ticket``: store principals only reach their own store's
    tickets; platform staff reaches any."""
    _require_store_tickets(claims, "read")
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise HTTPException(404, "Ticket not found")
    if not _is_platform_staff(claims):
        sid = resolve_store_scope(claims)
        if ticket.store_id != sid:
            raise HTTPException(404, "Ticket not found")
    return ticket


def _audit_ticket_action(
    db: Session, claims: dict[str, Any], ticket: SupportTicket,
    *, action: str, summary: str,
) -> None:
    """Audit a ticket mutation into the right sink for the caller
    (invariant #7): platform staff (superadmin + support) → the
    superadmin log (per-person via admin_id/admin_name), store
    principal → that store's operator log."""
    if _is_platform_staff(claims):
        from api.Core.Audit import audit_superadmin
        from api.Modules.Tenancy.Models import User
        sa_user = db.get(User, int(claims["sub"]))
        if sa_user is not None:
            audit_superadmin(
                db, sa_user, action=action,
                target_type="support_ticket", target_id=str(ticket.id),
                details=f"{summary} store_id={ticket.store_id}",
            )
    else:
        from api.Core.Audit import audit_operator
        audit_operator(
            db, claims, action=action,
            target_type="support_ticket", target_id=str(ticket.id),
            target_label=(ticket.subject or "")[:160],
            summary=summary, store_id=ticket.store_id,
        )


@router.get("/{ticket_id}/messages", response_model=MessageListResponse)
def list_ticket_messages(
    ticket_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MessageListResponse:
    """The ticket's conversation thread, oldest first. Same scoping
    as the ticket detail. Reads only (invariant 17: no GET changes
    state); the SPA marks the thread read with ``POST .../read``
    once it has shown it."""
    ticket = _load_scoped_ticket(db, claims, ticket_id)
    rows = (
        db.query(SupportMessage)
          .filter(SupportMessage.ticket_id == ticket.id)
          .order_by(SupportMessage.created_at.asc(), SupportMessage.id.asc())
          .all()
    )
    return MessageListResponse(
        messages=[_message_row(m) for m in rows],
        total=len(rows),
    )


@router.post("/{ticket_id}/read", response_model=OkResponse)
def mark_ticket_read(
    ticket_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Stamp the caller's side's read receipt (``user_last_seen_at``
    / ``staff_last_seen_at``): it clears that side's unread badge.
    The read state is shared by the whole side, so only someone who
    may answer the ticket clears it — a view-only login reading a
    thread must not hide new replies from the people who work them."""
    _require_ticket_work(claims)
    _require_store_tickets(claims, "create")
    ticket = _load_scoped_ticket(db, claims, ticket_id)
    if _viewer_kind(claims) == "staff":
        ticket.staff_last_seen_at = utc_now()
    else:
        ticket.user_last_seen_at = utc_now()
    db.commit()
    return {"ok": True}


@router.post(
    "/{ticket_id}/messages",
    response_model=TicketResponse, status_code=201,
)
@_rate_limiter.limit("60/hour;600/day")
def create_ticket_message(
    request: Request,
    ticket_id: int = Path(..., ge=1),
    body: CreateMessageRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TicketResponse:
    """Reply into the thread. Any principal in the ticket's store
    (or superadmin). Closed tickets are read-only — 409, the UI
    offers Reopen instead. A store-side reply to a resolved ticket
    auto-reopens it (replying means it wasn't resolved). Returns the
    ticket so the client sees any status flip without a second
    fetch."""
    _require_ticket_work(claims)
    _require_store_tickets(claims, "create")
    ticket = _load_scoped_ticket(db, claims, ticket_id)
    if (ticket.status or "open") == "closed":
        raise HTTPException(
            409, "Ticket is closed — reopen it to continue the conversation.",
        )
    is_staff = _is_platform_staff(claims)
    author_name = claims.get("name") or claims.get("username") or ""
    text = body.body.strip()[:5000]
    if not text:
        raise HTTPException(422, "Message cannot be empty.")
    msg = SupportMessage(
        ticket_id=ticket.id,
        store_id=ticket.store_id,
        author_user_id=int(claims["sub"]),
        author_name=author_name,
        author_kind="staff" if is_staff else "user",
        body=text,
        created_at=utc_now(),
    )
    db.add(msg)
    reopened = False
    if not is_staff and (ticket.status or "") == "resolved":
        # The user is telling us it isn't actually resolved.
        ticket.status = "open"
        ticket.closed_at = None
        reopened = True
    claimed = False
    if is_staff:
        # Dual-write the legacy single-reply column so anything still
        # reading it (older clients, exports) sees the latest staff
        # reply. The thread is the source of truth.
        ticket.admin_reply = text
        ticket.replied_at = utc_now()
        ticket.replied_by = author_name
        # The first answer claims a ticket nobody has: whoever answers
        # is working it, so the rest of the team sees it is taken.
        if ticket.assigned_to_user_id is None:
            ticket.assigned_to_user_id = int(claims["sub"])
            ticket.assigned_to_name = author_name
            claimed = True
    ticket.updated_at = utc_now()
    _audit_ticket_action(
        db, claims, ticket,
        action="reply_support_ticket",
        summary=(
            f"reply ({'staff' if is_staff else 'user'})"
            + (" auto-reopened" if reopened else "")
            + (f"; claimed by {author_name}" if claimed else "")
        ),
    )
    db.commit()
    db.refresh(ticket)
    from api.Modules.Notifications.Services.ticket_updates import (
        send_ticket_event_to_platform,
        send_ticket_update_to_user,
    )
    if is_staff:
        _notify(
            send_ticket_update_to_user, int(ticket.id),
            "staff_reply", _snippet(text),
        )
    else:
        _notify(
            send_ticket_event_to_platform, int(ticket.id),
            "user_reply", _snippet(text), author_name,
        )
    return TicketResponse(ticket=_to_row(ticket))


@router.post("/{ticket_id}/reopen", response_model=TicketResponse)
def reopen_ticket(
    ticket_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TicketResponse:
    """Reopen a CLOSED ticket (the store side's one action on a
    closed ticket — e.g. the issue came back). Open/in-progress/
    resolved tickets don't need this: 409."""
    _require_ticket_work(claims)
    _require_store_tickets(claims, "create")
    ticket = _load_scoped_ticket(db, claims, ticket_id)
    if (ticket.status or "open") != "closed":
        raise HTTPException(409, "Ticket is not closed.")
    ticket.status = "open"
    ticket.closed_at = None
    ticket.updated_at = utc_now()
    _audit_ticket_action(
        db, claims, ticket,
        action="reopen_support_ticket", summary="reopened",
    )
    db.commit()
    db.refresh(ticket)
    from api.Modules.Notifications.Services.ticket_updates import (
        send_ticket_event_to_platform,
        send_ticket_update_to_user,
    )
    if _is_platform_staff(claims):
        _notify(
            send_ticket_update_to_user, int(ticket.id),
            "status_change", "Reopened",
        )
    else:
        _notify(
            send_ticket_event_to_platform, int(ticket.id), "reopened",
            "", claims.get("name") or claims.get("username") or "",
        )
    return TicketResponse(ticket=_to_row(ticket))


@router.post("/{ticket_id}/claim", response_model=TicketResponse)
def claim_ticket(
    ticket_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TicketResponse:
    """Platform staff claims a ticket — marks who is working it so
    the rest of the support team sees it's taken. A support person
    can't take over someone else's claim (409); superadmin can
    reassign to themselves."""
    if not _is_platform_staff(claims):
        raise HTTPException(403, "Platform staff only")
    _require_ticket_work(claims)
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise HTTPException(404, "Ticket not found")
    if (ticket.status or "open") == "closed":
        raise HTTPException(409, "This ticket is closed. Reopen it first.")
    me = int(claims["sub"])
    if (
        ticket.assigned_to_user_id is not None
        and ticket.assigned_to_user_id != me
        and not _can_take_over(claims)
    ):
        raise HTTPException(
            409, f"Already claimed by {ticket.assigned_to_name or 'someone else'}.",
        )
    ticket.assigned_to_user_id = me
    ticket.assigned_to_name = (
        claims.get("name") or claims.get("username") or ""
    )
    ticket.updated_at = utc_now()
    _audit_ticket_action(
        db, claims, ticket,
        action="claim_support_ticket",
        summary=f"claimed by {ticket.assigned_to_name}",
    )
    db.commit()
    db.refresh(ticket)
    return TicketResponse(ticket=_to_row(ticket))


@router.post("/{ticket_id}/release", response_model=TicketResponse)
def release_ticket(
    ticket_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TicketResponse:
    """Release a claim. Support can release only their own claim;
    superadmin can release anyone's."""
    if not _is_platform_staff(claims):
        raise HTTPException(403, "Platform staff only")
    _require_ticket_work(claims)
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise HTTPException(404, "Ticket not found")
    if ticket.assigned_to_user_id is None:
        raise HTTPException(409, "Ticket is not claimed.")
    me = int(claims["sub"])
    if ticket.assigned_to_user_id != me and not _can_take_over(claims):
        raise HTTPException(
            409, f"Claimed by {ticket.assigned_to_name or 'someone else'}.",
        )
    released_from = ticket.assigned_to_name or ""
    ticket.assigned_to_user_id = None
    ticket.assigned_to_name = None
    ticket.updated_at = utc_now()
    _audit_ticket_action(
        db, claims, ticket,
        action="release_support_ticket",
        summary=f"released claim (was {released_from})",
    )
    db.commit()
    db.refresh(ticket)
    return TicketResponse(ticket=_to_row(ticket))


@router.put("/{ticket_id}", response_model=TicketResponse)
def update_ticket(
    ticket_id: int = Path(..., ge=1),
    body: UpdateTicketRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TicketResponse:
    """Update a ticket's status, priority, or admin reply. The
    store side needs Support tickets Edit (the store admin's alone
    before the box existed) and reaches its own store's tickets;
    platform staff reach any."""
    _require_store_tickets(claims, "update")
    _require_ticket_work(claims)
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise HTTPException(404, "Ticket not found")
    if not _is_platform_staff(claims):
        sid = resolve_store_scope(claims)
        if ticket.store_id != sid:
            raise HTTPException(404, "Ticket not found")
    old_status = ticket.status or "open"
    if body.status is not None:
        if body.status not in TICKET_STATUSES:
            raise HTTPException(422, f"Invalid status: {body.status}")
        ticket.status = body.status
        if body.status in ("resolved", "closed"):
            ticket.closed_at = utc_now()
        else:
            ticket.closed_at = None
    if body.priority is not None:
        # "" clears it (the picker's "None").
        if body.priority and body.priority not in TICKET_PRIORITIES:
            raise HTTPException(422, f"Invalid priority: {body.priority}")
        ticket.priority = body.priority or None
    # ``admin_reply`` is the platform's answer: a store user's copy is
    # ignored (they answer in the thread, as themselves).
    reply = body.admin_reply if _is_platform_staff(claims) else None
    if reply is not None:
        reply_text = reply.strip()[:5000]
        replier = claims.get("name") or claims.get("username") or ""
        ticket.admin_reply = reply_text
        ticket.replied_at = utc_now()
        ticket.replied_by = replier
        # The thread is the source of truth — a legacy single-reply
        # write also lands there as a staff message (only when it
        # actually says something; clearing the field appends nothing).
        if reply_text:
            db.add(SupportMessage(
                ticket_id=ticket.id,
                store_id=ticket.store_id,
                author_user_id=int(claims["sub"]),
                author_name=replier,
                author_kind="staff",
                body=reply_text,
                created_at=utc_now(),
            ))
    ticket.updated_at = utc_now()
    # CLAUDE.md invariant #7 — every admin/superadmin mutation records
    # an audit row. Superadmin edits any store's ticket and carries no
    # store_id claim, so it lands in the superadmin log; a store admin
    # lands in that store's operator log (store_id pinned to the
    # ticket, which the guard above already proved matches the claim).
    _summary = (
        f"status={ticket.status} priority={ticket.priority} "
        f"reply={'yes' if reply is not None else 'no'}"
    )
    if _is_platform_staff(claims):
        from api.Core.Audit import audit_superadmin
        from api.Modules.Tenancy.Models import User
        sa_user = db.get(User, int(claims["sub"]))
        if sa_user is not None:
            audit_superadmin(
                db, sa_user, action="update_support_ticket",
                target_type="support_ticket", target_id=str(ticket.id),
                details=f"{_summary} store_id={ticket.store_id}",
            )
    else:
        from api.Core.Audit import audit_operator
        audit_operator(
            db, claims, action="update_support_ticket",
            target_type="support_ticket", target_id=str(ticket.id),
            target_label=(ticket.subject or "")[:160],
            summary=_summary, store_id=ticket.store_id,
        )
    db.commit()
    db.refresh(ticket)
    # Staff acted → tell the person who filed the ticket. One
    # notification per PUT: a reply wins over a bare status flip
    # (the reply email already shows the current status).
    if _is_platform_staff(claims):
        from api.Modules.Notifications.Services.ticket_updates import (
            send_ticket_update_to_user,
        )
        new_reply = (reply or "").strip()
        if new_reply:
            _notify(
                send_ticket_update_to_user, int(ticket.id),
                "staff_reply", _snippet(new_reply),
            )
        elif (ticket.status or "open") != old_status:
            _notify(
                send_ticket_update_to_user, int(ticket.id),
                "status_change",
                (ticket.status or "open").replace("_", " ").capitalize(),
            )
    return TicketResponse(ticket=_to_row(ticket))
