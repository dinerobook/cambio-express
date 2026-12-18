"""Announcements module — Controllers (FastAPI router).

Mounts at `/api/v2/announcements/*`. Endpoints:

  GET    /announcements          → list every announcement (newest first)
  GET    /announcements/recipient-count → who the email would reach (read only)
  POST   /announcements          → create a new banner (+ optional broadcast)
  POST   /announcements/{id}/toggle → enable / disable
  DELETE /announcements/{id}     → hard-delete

Auth: requires JWT principal with role="superadmin". Mirrors the
legacy /superadmin/announcements/* form handlers but returns JSON
envelopes the SPA can render directly.

Every mutation calls `audit_superadmin()` so the
`/superadmin/audit-log` view stays the single source of truth for
"who did what" — same invariant as the legacy site (CLAUDE.md
invariant #7).
"""
from datetime import datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Database import get_db
from api.Modules.Announcements.Requests import (
    ActiveAnnouncementRow,
    ActiveAnnouncementsResponse,
    AnnouncementCreateRequest,
    AnnouncementListResponse,
    AnnouncementRecipientCountResponse,
    AnnouncementResponse,
    AnnouncementRow,
    AnnouncementToggleRequest,
)
from api.Modules.Announcements.Services import active_announcements
from api.Core.Audit import audit_superadmin
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Staff.Services import require_may_delete, require_platform
from typing import Any
from api.Core.Clock import utc_now


router = APIRouter()


from api.Core.Clock import iso as _iso


def _is_visible(a) -> bool:
    """Mirrors the active_announcements predicate: row must be
    is_active AND inside its starts_at/expires_at window."""
    if not a.is_active:
        return False
    now = utc_now()
    if a.starts_at and now < a.starts_at:
        return False
    if a.expires_at and now > a.expires_at:
        return False
    return True


def _targets_for(
    db: Session, ann_ids: list[int],
) -> dict[int, list[tuple[int, str]]]:
    """Map announcement_id → [(store_id, store_name), …] for the
    given announcements, in one query. Announcements with no rows
    are simply absent from the dict (callers treat missing as
    global / no targets)."""
    if not ann_ids:
        return {}
    from api.Modules.Announcements.Models import AnnouncementStore
    from api.Modules.Tenancy.Models import Store
    rows = (
        db.query(
            AnnouncementStore.announcement_id,
            Store.id,
            Store.name,
        )
        .join(Store, Store.id == AnnouncementStore.store_id)
        .filter(AnnouncementStore.announcement_id.in_(ann_ids))
        .order_by(Store.name)
        .all()
    )
    out: dict[int, list[tuple[int, str]]] = {}
    for ann_id, store_id, store_name in rows:
        out.setdefault(ann_id, []).append((store_id, store_name or ""))
    return out


def _adapt(a, targets: list[tuple[int, str]] | None = None) -> AnnouncementRow:
    targets = targets or []
    return AnnouncementRow(
        id=a.id,
        message=a.message or "",
        level=a.level or "info",
        is_active=bool(a.is_active),
        is_visible=_is_visible(a),
        starts_at=_iso(a.starts_at),
        expires_at=_iso(a.expires_at),
        created_at=_iso(a.created_at),
        created_by=a.created_by,
        broadcast_requested=bool(a.broadcast_requested),
        broadcast_sent_at=_iso(getattr(a, "broadcast_sent_at", None)),
        broadcast_sent_count=a.broadcast_sent_count,
        broadcast_recipient_count=a.broadcast_recipient_count,
        target_store_ids=[sid for sid, _ in targets],
        target_store_names=[name for _, name in targets],
    )


@router.get("/active", response_model=ActiveAnnouncementsResponse)
def active_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ActiveAnnouncementsResponse:
    """Currently visible banners for the authed user's SPA chrome.

    Every authed role consumes this — admin, employee, owner,
    superadmin — so it's gated only on a valid JWT, not on
    `role=superadmin` like the rest of the controller. The slim
    `ActiveAnnouncementRow` shape intentionally omits audit /
    lifecycle fields (no schedule timestamps, no `created_by`)
    because a cashier doesn't need them and the network response
    is the same surface every persona sees."""
    # JWT verification already happened in get_principal; we don't
    # care which role — every authed user sees the same active
    # banners. The `sub` claim presence is implicit (FastAPI would
    # 401 before we get here if the token were missing).
    if claims.get("sub") is None:
        raise HTTPException(status_code=401, detail="Missing principal.")
    # Scope banners to the viewer's store: a targeted announcement is
    # only visible to its target stores. `store_id` is None for a
    # superadmin (no store) — they see global banners only.
    raw_store_id = claims.get("store_id")
    store_id = int(raw_store_id) if raw_store_id is not None else None
    rows = active_announcements(db, store_id)
    return ActiveAnnouncementsResponse(
        rows=[
            ActiveAnnouncementRow(
                id=a.id, message=a.message or "", level=a.level or "info",
            )
            for a in rows
        ],
    )


@router.get("", response_model=AnnouncementListResponse)
def list_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AnnouncementListResponse:
    """Every announcement, newest first. Includes inactive + expired
    rows so the superadmin has the full history; the SPA can dim
    the rows where `is_visible` is False."""
    require_platform(db, claims, "sa_announcements", "read")
    from api.Modules.Announcements.Models import Announcement
    rows = (
        db.query(Announcement)
          .order_by(Announcement.created_at.desc(), Announcement.id.desc())
          .all()
    )
    targets = _targets_for(db, [a.id for a in rows])
    return AnnouncementListResponse(
        rows=[_adapt(a, targets.get(a.id)) for a in rows], total=len(rows),
    )


@router.get(
    "/recipient-count", response_model=AnnouncementRecipientCountResponse,
)
def recipient_count_route(
    target_store_ids: list[int] = Query(
        [], description="The stores the banner is for; none = every store.",
    ),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AnnouncementRecipientCountResponse:
    """How many people the email would go to now, by the rule the send
    uses (``eligible_recipients``). Read only: the post popup's
    "Post and email N people". Only for whoever may send that email."""
    require_platform(db, claims, "sa_announcements", "create")
    require_platform(db, claims, "sa_announce_email", "update")
    from api.Modules.Notifications.Services.broadcasts import (
        eligible_recipients,
    )
    ids = list(dict.fromkeys(int(s) for s in target_store_ids))
    return AnnouncementRecipientCountResponse(
        count=len(eligible_recipients(db, store_ids=ids or None)),
    )


@router.post("", response_model=AnnouncementResponse, status_code=201)
def create_route(
    body: AnnouncementCreateRequest,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AnnouncementResponse:
    """Mint a new banner. `expires_days=0` (or omitted) means no
    expiry.

    `start_at_iso` schedules the banner for a later time — the
    visibility helper (`active_announcements`) skips rows whose
    `starts_at` is still in the future. Empty = now. A value that is
    not a date, or one already past (beyond a short grace for the
    seconds the request took), is a 422: a half-typed or stale time
    must never quietly become "now" (and, with email, mail everyone
    at once).

    `broadcast=True` emails the opted-in people of the audience. The
    email goes only with a banner posted now: nothing sends it later
    (no sweep exists), so a scheduled banner with email is a 422.
    The send is queued through ``api.Core.Jobs.enqueue`` (top-level
    worker, the announcement id) as a background task, so it starts
    after the response has left: with the queue off it runs in this
    process once the answer is sent, never inside the request (a slow
    mail server used to time the request out, and a repost doubled the
    banner and the email). The worker is idempotent on
    ``broadcast_sent_at``."""
    user = require_platform(db, claims, "sa_announcements", "create")
    if body.broadcast:
        # Emailing everyone is a power of its own.
        require_platform(db, claims, "sa_announce_email", "update")
    from api.Modules.Announcements.Models import Announcement
    now = utc_now()
    starts_at = _parse_starts_at(body.start_at_iso, now=now)
    scheduled = starts_at > now
    if body.broadcast and scheduled:
        raise HTTPException(
            status_code=422,
            detail=(
                "A scheduled banner can't be emailed: the email goes only "
                "with a banner posted now."
            ),
        )
    # expires_days is measured from the start time so a scheduled
    # banner gets its full visibility window — "10-day banner that
    # goes live next Monday" expires 10 days after Monday, not 10
    # days from create time.
    expires_at = (
        starts_at + timedelta(days=body.expires_days)
        if body.expires_days else None
    )
    a = Announcement(
        message=body.message[:2000],
        level=body.level,
        is_active=True,
        starts_at=starts_at,
        expires_at=expires_at,
        created_by=user.id,
        broadcast_requested=body.broadcast,
    )
    db.add(a); db.flush()
    # Persist targeting rows. An empty list = global (no rows). Any
    # id that doesn't resolve to a real Store is a 422 rather than a
    # silent drop — a targeted announcement that silently reaches
    # fewer stores than the operator picked is a worse failure than
    # a clear error.
    targets = _persist_targets(db, a.id, body.target_store_ids)
    audit_superadmin(
        db, user, action="create_announcement",
        target_type="announcement", target_id=str(a.id),
        details=(
            f"level={body.level}, broadcast={body.broadcast}, "
            f"scheduled={scheduled}, "
            f"targets={len(targets) or 'all'}"
        ),
    )
    db.commit()
    # After the commit, so the worker re-reads the row by id.
    if body.broadcast:
        from api.Core.Jobs import enqueue
        from api.Modules.Notifications.Services.broadcasts import (
            broadcast_announcement,
        )
        background.add_task(enqueue, broadcast_announcement, int(a.id))
    return AnnouncementResponse(announcement=_adapt(a, targets))


def _persist_targets(
    db: Session, ann_id: int, store_ids: list[int],
) -> list[tuple[int, str]]:
    """Insert one ``AnnouncementStore`` row per target store and
    return the resolved (store_id, store_name) pairs (for the
    response). An empty ``store_ids`` inserts nothing = global.

    Raises 422 if any requested id doesn't resolve to a real Store
    so a typo can't silently narrow the audience."""
    from api.Modules.Announcements.Models import AnnouncementStore
    from api.Modules.Tenancy.Models import Store
    wanted = list(dict.fromkeys(int(s) for s in store_ids))  # de-dupe, keep order
    if not wanted:
        return []
    found = {
        sid: name for sid, name in
        db.query(Store.id, Store.name).filter(Store.id.in_(wanted)).all()
    }
    missing = [s for s in wanted if s not in found]
    if missing:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown store id(s): {missing}",
        )
    for sid in wanted:
        db.add(AnnouncementStore(announcement_id=ann_id, store_id=sid))
    db.flush()
    return [(sid, found[sid] or "") for sid in wanted]


# A time picked "now" reaches the server a few seconds later; anything
# further back is a stale or mistyped schedule.
_PAST_GRACE = timedelta(minutes=5)


def _parse_starts_at(raw: str, *, now: datetime) -> datetime:
    """The banner's start from the ISO-8601 datetime the SPA sends.
    Accepts naive ("2026-05-15T14:00", read as UTC) and offset-aware
    ("...Z" / "+00:00") forms; the result is naive UTC like the column.

    Empty = ``now``. Not a date, or more than ``_PAST_GRACE`` in the
    past, is a 422 naming the field (it used to fall back to "now", so
    a half-typed schedule posted, and emailed, at once). A time inside
    the grace counts as now."""
    if not raw or not raw.strip():
        return now
    text = raw.strip()
    # datetime.fromisoformat in 3.11+ handles "Z" suffix; coerce to
    # the "+00:00" form for older runtimes just in case.
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "The start time is not a date and time.",
                "field_errors": {"start_at_iso": "Pick a date and a time."},
            },
        )
    if parsed.tzinfo is not None:
        # Convert to UTC + drop tzinfo (Announcement.starts_at is naive UTC).
        from datetime import timezone
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    if parsed < now - _PAST_GRACE:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "The start time has already passed.",
                "field_errors": {
                    "start_at_iso": (
                        "Pick a time later than now, or leave it empty "
                        "to post now."
                    ),
                },
            },
        )
    return max(parsed, now)


@router.post(
    "/{ann_id}/toggle", response_model=AnnouncementResponse,
)
def toggle_route(
    body: AnnouncementToggleRequest,
    ann_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> AnnouncementResponse:
    user = require_platform(db, claims, "sa_announcements", "update")
    from api.Modules.Announcements.Models import Announcement
    a = db.query(Announcement).filter(Announcement.id == ann_id).one_or_none()
    if a is None:
        raise HTTPException(status_code=404, detail="Announcement not found")
    a.is_active = body.is_active
    audit_superadmin(
        db, user, action="toggle_announcement",
        target_type="announcement", target_id=str(a.id),
        details=f"is_active={body.is_active}",
    )
    db.commit()
    return AnnouncementResponse(
        announcement=_adapt(a, _targets_for(db, [a.id]).get(a.id)),
    )


@router.delete("/{ann_id}", status_code=204)
def delete_route(
    ann_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> None:
    user = require_platform(db, claims, "sa_announcements", "delete")
    from api.Modules.Announcements.Models import Announcement
    a = db.query(Announcement).filter(Announcement.id == ann_id).one_or_none()
    if a is None:
        raise HTTPException(status_code=404, detail="Announcement not found")
    # Delete reaches downward only (api/Modules/Staff).
    require_may_delete(db, user, a.created_by)
    audit_superadmin(
        db, user, action="delete_announcement",
        target_type="announcement", target_id=str(a.id),
        details=(a.message or "")[:80],
    )
    # Clear targeting rows first — on Postgres the FK
    # (announcement_store.announcement_id → announcement.id) would
    # otherwise reject the parent delete.
    from api.Modules.Announcements.Models import AnnouncementStore
    (
        db.query(AnnouncementStore)
          .filter(AnnouncementStore.announcement_id == a.id)
          .delete(synchronize_session=False)
    )
    db.delete(a)
    db.commit()
    return None
