"""HTTP integration tests for the Announcements Controllers.

Mounts at /api/v2/announcements/*. Superadmin-scoped CRUD over the
global banner the legacy /superadmin/controls page already manages.
"""
from datetime import timedelta
from tests._app import db, db_session
from api.Core.Clock import utc_now


def _login_admin(client, store_id):
    resp = client.post(
        "/api/v2/auth/login",
        json={
            "username": "admin@test.com",
            "password": "testpass123!",
            "store_id": store_id,
        },
    )
    return resp.get_json()["access_token"]


def _login_superadmin(client):
    """Wraps the SPA two-step login (password → TOTP exchange)
    using the seeded superadmin's pre-enrolled TOTP secret. See
    tests/conftest.py for the secret + helper definition."""
    from tests.conftest import login_superadmin
    return login_superadmin(client)


def _seed(message="Heads up", level="info", is_active=True,
          starts_at=None, expires_at=None):
    from api.Modules.Announcements.Models import Announcement
    from tests._app import db
    a = Announcement(
        message=message, level=level, is_active=is_active,
        starts_at=starts_at, expires_at=expires_at,
    )
    db.session.add(a); db.session.commit()
    return a.id


# ── Auth gating ─────────────────────────────────────────────


def test_list_requires_jwt(client):
    resp = client.get("/api/v2/announcements")
    assert resp.status_code == 401


def test_list_rejects_admin_role(client, test_store_id):
    token = _login_admin(client, test_store_id)
    resp = client.get(
        "/api/v2/announcements",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


def test_create_rejects_admin_role(client, test_store_id):
    token = _login_admin(client, test_store_id)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "x"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


# ── Schema validation ───────────────────────────────────────


def test_create_rejects_empty_message(client):
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": ""},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422


def test_create_rejects_invalid_level(client):
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "x", "level": "neon-pink"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422


def test_create_rejects_extra_fields(client):
    """Pydantic schema is extra="forbid" — typos must 422."""
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "x", "color": "red"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422


# ── Happy paths ─────────────────────────────────────────────


def test_create_returns_row_and_persists(client):
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "Maintenance window Friday", "level": "warning",
              "expires_days": 3},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    body = resp.get_json()
    a = body["announcement"]
    assert a["message"] == "Maintenance window Friday"
    assert a["level"] == "warning"
    assert a["is_active"] is True
    assert a["is_visible"] is True
    assert a["expires_at"]


def test_list_returns_newest_first(client):
    with db_session():
        old_id = _seed(message="oldest")
        new_id = _seed(message="newest")
    token = _login_superadmin(client)
    body = client.get(
        "/api/v2/announcements",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()
    ids = [a["id"] for a in body["rows"]]
    assert ids[0] == new_id
    assert ids[-1] == old_id


def test_list_marks_expired_as_not_visible(client):
    with db_session():
        past = utc_now() - timedelta(days=1)
        _seed(message="dead", expires_at=past)
    token = _login_superadmin(client)
    body = client.get(
        "/api/v2/announcements",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()
    row = next(a for a in body["rows"] if a["message"] == "dead")
    assert row["is_visible"] is False


def test_toggle_flips_is_active(client):
    with db_session():
        ann_id = _seed(message="x", is_active=True)
    token = _login_superadmin(client)
    resp = client.post(
        f"/api/v2/announcements/{ann_id}/toggle",
        json={"is_active": False},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["announcement"]["is_active"] is False


def test_toggle_404_when_missing(client):
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements/9999999/toggle",
        json={"is_active": False},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


def test_delete_removes_row(client):
    from api.Modules.Announcements.Models import Announcement
    with db_session():
        ann_id = _seed(message="zap")
    token = _login_superadmin(client)
    resp = client.delete(
        f"/api/v2/announcements/{ann_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 204
    with db_session():
        assert db.session.query(Announcement).filter_by(id=ann_id).first() is None


def test_delete_404_when_missing(client):
    token = _login_superadmin(client)
    resp = client.delete(
        "/api/v2/announcements/9999999",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


# ── Audit log integration ───────────────────────────────────


def test_create_records_audit_entry(client):
    """Every superadmin mutation must record_audit (CLAUDE.md
    invariant #7). Confirms the Controller calls it."""
    from api.Modules.Audit.Models import SuperadminAuditLog
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "audited", "level": "info"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    with db_session():
        rows = db.session.query(SuperadminAuditLog).filter_by(
            action="create_announcement",
        ).all()
        assert len(rows) >= 1


# ── Scheduled announcements (BACKLOG: scheduled banners) ────


def test_create_with_future_start_at_is_not_visible_yet(client):
    """A `start_at_iso` in the future schedules the banner — it
    persists with is_active=True but `is_visible` is False until
    the scheduled time arrives. Confirms the visibility helper
    (active_announcements) skips not-yet-started rows."""
    from datetime import datetime, timedelta, timezone
    future = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={
            "message": "Scheduled maintenance Friday",
            "level": "warning",
            "start_at_iso": future,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    body = resp.get_json()
    a = body["announcement"]
    assert a["is_active"] is True
    assert a["is_visible"] is False


# ── /active read-side (SPA banner) ──────────────────────────


def test_active_requires_jwt(client):
    """No token → 401. The active list is authed-only — anonymous
    visitors don't get a banner peek into platform-wide notices."""
    resp = client.get("/api/v2/announcements/active")
    assert resp.status_code == 401


def test_active_is_open_to_any_role(client, test_store_id):
    """An ordinary store admin (NOT a superadmin) can read /active —
    every authed persona sees the same banner stack."""
    with db_session():
        _seed(message="hello world", level="info")
    token = _login_admin(client, test_store_id)
    resp = client.get(
        "/api/v2/announcements/active",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    rows = resp.get_json()["rows"]
    assert any(r["message"] == "hello world" for r in rows)


def test_active_omits_expired_rows(client, test_store_id):
    with db_session():
        past = utc_now() - timedelta(days=1)
        _seed(message="dead", expires_at=past)
        _seed(message="alive")
    token = _login_admin(client, test_store_id)
    rows = client.get(
        "/api/v2/announcements/active",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()["rows"]
    msgs = {r["message"] for r in rows}
    assert "alive" in msgs
    assert "dead" not in msgs


def test_active_omits_scheduled_future_rows(client, test_store_id):
    """A scheduled banner (starts_at in the future) is is_active=True
    but must NOT appear in /active until its time arrives — same
    contract as the visibility helper."""
    with db_session():
        future = utc_now() + timedelta(hours=4)
        _seed(message="not-yet", starts_at=future)
        _seed(message="live-now")
    token = _login_admin(client, test_store_id)
    rows = client.get(
        "/api/v2/announcements/active",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()["rows"]
    msgs = {r["message"] for r in rows}
    assert "live-now" in msgs
    assert "not-yet" not in msgs


def test_active_omits_inactive_rows(client, test_store_id):
    """is_active=False rows never show even if dates are in window."""
    with db_session():
        _seed(message="off", is_active=False)
    token = _login_admin(client, test_store_id)
    rows = client.get(
        "/api/v2/announcements/active",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()["rows"]
    assert all(r["message"] != "off" for r in rows)


def test_active_response_shape_is_slim(client, test_store_id):
    """Banner endpoint must NOT leak audit fields (created_by,
    starts_at, broadcast_*). The SPA only needs id/message/level."""
    with db_session():
        _seed(message="slim", level="warning")
    token = _login_admin(client, test_store_id)
    rows = client.get(
        "/api/v2/announcements/active",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()["rows"]
    row = next(r for r in rows if r["message"] == "slim")
    assert set(row.keys()) == {"id", "message", "level"}


def test_create_with_a_past_start_at_is_refused(client):
    """A start already past is a stale or mistyped schedule: 422,
    never quietly "now" (audit A4)."""
    from datetime import datetime, timedelta, timezone
    from api.Modules.Announcements.Models import Announcement
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={
            "message": "Back-dated banner",
            "start_at_iso": past,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422
    assert "already passed" in str(resp.get_json()["detail"])
    with db_session():
        assert db.session.query(Announcement).filter_by(
            message="Back-dated banner").count() == 0


def test_create_with_a_start_at_just_picked_counts_as_now(client):
    """The seconds between picking "now" and the request arriving are
    forgiven: the banner shows at once."""
    from datetime import datetime, timedelta, timezone
    just = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "Right now", "start_at_iso": just},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    assert resp.get_json()["announcement"]["is_visible"] is True


def test_create_with_empty_start_at_starts_now(client):
    """Omitting / empty start_at_iso falls back to start-now —
    the legacy behaviour, preserved for callers that haven't
    been updated yet."""
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "Hello", "start_at_iso": ""},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    a = resp.get_json()["announcement"]
    assert a["is_visible"] is True


def test_create_expires_days_measured_from_start_at(client):
    """A scheduled banner gets its full visibility window — expires
    `expires_days` days AFTER its start time, not from create."""
    from datetime import datetime, timedelta, timezone
    future = (datetime.now(timezone.utc) + timedelta(days=2))
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={
            "message": "Future + expiring",
            "expires_days": 3,
            "start_at_iso": future.isoformat(),
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    a = resp.get_json()["announcement"]
    # expires_at is ISO; parse + verify it's ~5 days from now (2 + 3)
    exp = datetime.fromisoformat(a["expires_at"])
    diff_days = (exp - utc_now()).total_seconds() / 86400
    assert 4.9 < diff_days < 5.1


def test_create_bad_start_at_iso_is_refused(client, monkeypatch):
    """An unparseable start_at_iso is a 422 naming the field. It used
    to fall back to "now", so a half-typed schedule with email ticked
    posted and mailed everyone at once (audit A4)."""
    calls = []
    monkeypatch.setattr(
        "api.Core.Jobs.enqueue",
        lambda fn, *a, **k: calls.append(fn.__name__),
    )
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "Bad schedule", "start_at_iso": "2026-12-",
              "broadcast": True},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422
    assert resp.get_json()["detail"]["field_errors"] == {
        "start_at_iso": "Pick a date and a time.",
    }
    assert "broadcast_announcement" not in calls


# ── Broadcast fan-out auto-fires on create ──────────────────


def test_create_with_broadcast_enqueues_broadcast_job(client, monkeypatch):
    """`broadcast=True` on create must enqueue the fan-out worker —
    otherwise the email never goes out (the row just gets
    broadcast_requested=True and waits for the CLI). Confirms the
    controller invokes ``enqueue(broadcast_announcement, ann_id)``
    in sync mode (the default test env)."""
    calls = []

    def fake_enqueue(fn, *args, **kwargs):
        calls.append((fn.__name__, args, kwargs))
        return None

    monkeypatch.setattr("api.Core.Jobs.enqueue", fake_enqueue)
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "Holiday hours", "broadcast": True},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    ann_id = resp.get_json()["announcement"]["id"]
    assert any(
        name == "broadcast_announcement" and args == (ann_id,)
        for (name, args, _kw) in calls
    ), f"Expected enqueue(broadcast_announcement, {ann_id}); got {calls!r}"


def test_create_without_broadcast_does_not_enqueue(client, monkeypatch):
    """Default `broadcast=False` keeps fan-out out of the request
    path — a banner-only post shouldn't email anyone."""
    calls = []

    def fake_enqueue(fn, *args, **kwargs):
        calls.append((fn.__name__, args, kwargs))
        return None

    monkeypatch.setattr("api.Core.Jobs.enqueue", fake_enqueue)
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "banner-only"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    assert all(
        name != "broadcast_announcement" for (name, _args, _kw) in calls
    )


def test_create_with_broadcast_and_a_schedule_is_refused(
    client, monkeypatch,
):
    """Nothing sends a scheduled banner's email later (no sweep), so
    email + schedule is a plain 422 and nothing is posted (audit A1)."""
    from api.Modules.Announcements.Models import Announcement
    from datetime import datetime, timedelta, timezone
    future = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()
    calls = []

    def fake_enqueue(fn, *args, **kwargs):
        calls.append((fn.__name__, args, kwargs))
        return None

    monkeypatch.setattr("api.Core.Jobs.enqueue", fake_enqueue)
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={
            "message": "Future maintenance",
            "broadcast": True,
            "start_at_iso": future,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422
    assert "scheduled banner can't be emailed" in resp.get_json()["detail"]
    assert all(
        name != "broadcast_announcement" for (name, _args, _kw) in calls
    )
    with db_session():
        assert db.session.query(Announcement).filter_by(
            message="Future maintenance").count() == 0


def test_create_with_a_schedule_and_no_email_is_posted(client):
    from datetime import datetime, timedelta, timezone
    future = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "Later", "start_at_iso": future},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    assert resp.get_json()["announcement"]["is_visible"] is False


def test_create_broadcast_sends_after_the_response(client):
    """Sync mode (no queue): the send runs as a background task once
    the answer is built, never inside the request (audit A2). The
    answer says nothing went out yet; the row then says how many did.
    SMTP isn't configured in tests, so none did: 0 of N, and no
    "sent" stamp (audit A3)."""
    from api.Modules.Announcements.Models import Announcement
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = db.session.query(User).filter_by(username="admin@test.com").one()
        u.notify_announcement_email = True
        u.email = "admin@test.com"
        u.email_bounced_at = None
        u.is_active = True
        db.session.commit()
    token = _login_superadmin(client)
    resp = client.post(
        "/api/v2/announcements",
        json={"message": "Sync-mode test", "broadcast": True},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    row = resp.get_json()["announcement"]
    assert row["broadcast_requested"] is True
    assert row["broadcast_recipient_count"] is None
    assert row["broadcast_sent_count"] is None
    with db_session():
        ann = db.session.get(Announcement, row["id"])
        assert ann.broadcast_recipient_count is not None
        assert ann.broadcast_recipient_count >= 1
        assert ann.broadcast_sent_count == 0
        assert ann.broadcast_sent_at is None


# ── Recipient count (read only) ──────────────────────────────


def test_recipient_count_matches_the_send_rule(client):
    from api.Modules.Notifications.Services.broadcasts import (
        eligible_recipients,
    )
    token = _login_superadmin(client)
    resp = client.get(
        "/api/v2/announcements/recipient-count",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    with db_session():
        assert resp.get_json() == {"count": len(eligible_recipients(db.session))}


def test_recipient_count_for_chosen_stores(client, test_store_id):
    from api.Modules.Notifications.Services.broadcasts import (
        eligible_recipients,
    )
    token = _login_superadmin(client)
    resp = client.get(
        f"/api/v2/announcements/recipient-count?target_store_ids={test_store_id}"
        "&target_store_ids=999999",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    with db_session():
        want = len(eligible_recipients(db.session, store_ids=[test_store_id, 999999]))
    assert resp.get_json() == {"count": want}


def test_recipient_count_refuses_a_store_admin(client, test_store_id):
    token = _login_admin(client, test_store_id)
    resp = client.get(
        "/api/v2/announcements/recipient-count",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
