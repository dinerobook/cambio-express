"""PosImport site-agent flow (P1-9 PR3): keys, staging, commit.

The invariants under test:

  * agent keys: made only by connecting a computer (a connect code
    redeemed by DineroBook Manager; owner, 2026-12-11: no key typed
    in by hand), listed masked, revoked keys stop authenticating
    (opaque 401),
  * upload staging is idempotent per filename and records the
    business date; unparseable files stage with the error,
  * staged-days listing counts files + errors and flags committed
    days,
  * committing a staged day books DayClose closes through the
    same mapping gate as manual uploads,
  * employees cannot manage keys or staged commits (403).
"""
import base64

from tests.Modules.PosImport.test_ingest import (
    _mk_department, _map_codes, _outside_fuel_sale,
)
from tests.Modules.PosImport.test_naxml import _sale
from tests.conftest import login_admin, make_employee_client


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _admin(client, test_store_id):
    return _headers(login_admin(client, test_store_id))


def _issue_key(client, h, label="Back office PC"):
    """The store's agent key, made the one way there is: a connect
    code made on Automatic uploads, redeemed as DineroBook Manager
    does."""
    resp = client.post("/api/v2/posimport/agent-pairing", headers=h)
    assert resp.status_code == 201, resp.text
    resp = client.post("/api/v2/posimport/agent/pair",
                       json={"code": resp.json()["code"], "label": label})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _agent_upload(client, key, filename, doc):
    return client.post(
        "/api/v2/posimport/agent/upload",
        headers={"X-Agent-Key": key},
        json={
            "filename": filename,
            "content_base64": base64.b64encode(
                doc.encode("ISO-8859-1"),
            ).decode(),
        },
    )


def test_key_lifecycle_and_auth(client, test_store_id):
    h = _admin(client, test_store_id)
    issued = _issue_key(client, h)
    assert issued["key"].startswith("pak_")

    listed = client.get(
        "/api/v2/posimport/agent-keys", headers=h,
    ).json()["keys"]
    assert len(listed) == 1
    assert listed[0]["revoked"] is False
    # The raw key never comes back from the list.
    assert "key" not in listed[0]

    # Bad key → opaque 401.
    resp = _agent_upload(client, "pak_wrong", "PJR1.xml", _sale())
    assert resp.status_code == 401

    # Good key works, and stamps the heartbeat.
    resp = _agent_upload(client, issued["key"], "PJR1.xml", _sale())
    assert resp.status_code == 200, resp.text
    listed = client.get(
        "/api/v2/posimport/agent-keys", headers=h,
    ).json()["keys"]
    assert listed[0]["last_used_at"] is not None

    # Revoked key stops authenticating.
    resp = client.post(
        f"/api/v2/posimport/agent-keys/{issued['id']}/revoke", headers=h,
    )
    assert resp.status_code == 200
    assert resp.json()["keys"][0]["revoked"] is True
    resp = _agent_upload(client, issued["key"], "PJR2.xml", _sale())
    assert resp.status_code == 401


def test_upload_staging_idempotent_and_error_capture(
    client, test_store_id,
):
    h = _admin(client, test_store_id)
    key = _issue_key(client, h)["key"]

    resp = _agent_upload(client, key, "PJR0001.xml", _sale())
    body = resp.json()
    assert body["staged"] is True
    assert body["duplicate"] is False
    assert body["business_date"] == "2024-10-14"

    # Same filename again → duplicate, not re-staged.
    body = _agent_upload(client, key, "PJR0001.xml", _sale()).json()
    assert body["duplicate"] is True

    # Garbage stages WITH the error recorded (re-parse later).
    body = _agent_upload(client, key, "PJR0002.xml", "not xml").json()
    assert body["staged"] is True
    assert body["parse_error"] != ""
    assert body["business_date"] is None


def test_staged_days_and_commit(client, test_store_id):
    h = _admin(client, test_store_id)
    key = _issue_key(client, h)["key"]

    _agent_upload(client, key, "PJR0001.xml", _sale())
    _agent_upload(client, key, "PJR0002.xml", _outside_fuel_sale())
    _agent_upload(client, key, "PJRBAD.xml", "garbage")

    days = client.get(
        "/api/v2/posimport/staged", headers=h,
    ).json()["days"]
    assert days == [{
        "business_date": "2024-10-14", "file_count": 2,
        "error_count": 0, "committed": False, "report_count": 0,
    }]

    # Commit gate: unmapped codes block, then mapping unblocks.
    resp = client.post("/api/v2/posimport/staged/commit", headers=h,
                       json={"day": "2024-10-14"})
    assert resp.status_code == 422
    misc = _mk_department(client, h, "Misc")
    fuel = _mk_department(client, h, "Fuel")
    _map_codes(client, h, {"17": misc["id"], "1024": fuel["id"]})

    resp = client.post("/api/v2/posimport/staged/commit", headers=h,
                       json={"day": "2024-10-14"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["closes_written"] == 2

    days = client.get(
        "/api/v2/posimport/staged", headers=h,
    ).json()["days"]
    assert days[0]["committed"] is True

    day = client.get(
        "/api/v2/dayclose/day/2024-10-14", headers=h,
    ).json()
    assert {c["register_label"] for c in day["closes"]} == {
        "Register 1", "Pay at pump",
    }
    assert all(c["source"] == "gilbarco" for c in day["closes"])


def test_employee_denied_key_and_staged_surfaces(client, test_store_id):
    emp_client, emp_jwt = make_employee_client(test_store_id)
    emp_h = _headers(emp_jwt)
    assert client.post(
        "/api/v2/posimport/agent-pairing", headers=emp_h,
    ).status_code == 403
    assert client.get(
        "/api/v2/posimport/agent-keys", headers=emp_h,
    ).status_code == 403
    assert client.get(
        "/api/v2/posimport/staged", headers=emp_h,
    ).status_code == 403


# ── Auto-commit on day roll (G-1) ───────────────────────────


def test_auto_commit_books_day_when_it_rolls(client, test_store_id):
    """With mapping in place, the first upload carrying a NEWER
    business date auto-books the completed prior day — no operator
    click. The audit row attributes the booking to the agent."""
    h = _admin(client, test_store_id)
    key = _issue_key(client, h)["key"]
    misc = _mk_department(client, h, "Misc G1")
    _map_codes(client, h, {"17": misc["id"]})

    _agent_upload(client, key, "G1-D1-001.xml", _sale(
        business_date="2024-11-01",
    ))
    # Same-day second file: day hasn't rolled — nothing books.
    _agent_upload(client, key, "G1-D1-002.xml", _sale(
        business_date="2024-11-01",
    ))
    day = client.get("/api/v2/dayclose/day/2024-11-01", headers=h).json()
    assert day["closes"] == []

    # First file of Nov 2 = Nov 1 rolled → Nov 1 auto-books.
    _agent_upload(client, key, "G1-D2-001.xml", _sale(
        business_date="2024-11-02",
    ))
    day = client.get("/api/v2/dayclose/day/2024-11-01", headers=h).json()
    assert len(day["closes"]) == 1
    assert day["closes"][0]["source"] == "gilbarco"

    # The staged list shows it committed; Nov 2 is still open.
    days = {
        d["business_date"]: d["committed"]
        for d in client.get(
            "/api/v2/posimport/staged", headers=h,
        ).json()["days"]
    }
    assert days["2024-11-01"] is True
    assert days["2024-11-02"] is False

    from api.Modules.Audit.Models import OperatorAuditLog
    from tests._app import db, db_session
    with db_session():
        row = (
            db.session.query(OperatorAuditLog)
            .filter_by(
                store_id=test_store_id,
                action="commit_pos_import_auto",
                target_id="2024-11-01",
            )
            .one()
        )
        assert row.user_id is None
        assert row.user_name == "Gilbarco site agent"


def test_auto_commit_gates(client, test_store_id):
    """Unmapped codes hold a rolled day (it books after mapping on
    the next upload); a day with manual closes is never doubled;
    days outside the lookback window stay a manual warm start."""
    h = _admin(client, test_store_id)
    key = _issue_key(client, h)["key"]

    # Rolled but unmapped ("909") → stays staged.
    _agent_upload(client, key, "G2-D1-001.xml", _sale(
        business_date="2024-12-01", merch="909",
    ))
    _agent_upload(client, key, "G2-D2-001.xml", _sale(
        business_date="2024-12-02", merch="909",
    ))
    assert client.get(
        "/api/v2/dayclose/day/2024-12-01", headers=h,
    ).json()["closes"] == []

    # Mapping lands → the NEXT upload books the held day.
    dept = _mk_department(client, h, "Misc G2")
    _map_codes(client, h, {"909": dept["id"]})
    _agent_upload(client, key, "G2-D2-002.xml", _sale(
        business_date="2024-12-02", merch="909",
    ))
    assert len(client.get(
        "/api/v2/dayclose/day/2024-12-01", headers=h,
    ).json()["closes"]) == 1

    # A day with MANUAL closes is skipped even after it rolls.
    from api.Modules.DayClose.Services import upsert_register_close
    from tests._app import db, db_session
    from datetime import date
    with db_session():
        upsert_register_close(
            db.session, test_store_id, date(2024, 12, 3),
            register_label="Register 1", shift_label="",
            gross_sales=10.0, sales_tax=0.0, cash_total=10.0,
            card_total=0.0, other_total=0.0, cash_counted=None,
            notes="", department_sales={}, created_by=None,
            source="manual",
        )
        db.session.commit()
    _agent_upload(client, key, "G2-D3-001.xml", _sale(
        business_date="2024-12-03", merch="909",
    ))
    _agent_upload(client, key, "G2-D4-001.xml", _sale(
        business_date="2024-12-04", merch="909",
    ))
    closes = client.get(
        "/api/v2/dayclose/day/2024-12-03", headers=h,
    ).json()["closes"]
    assert len(closes) == 1
    assert closes[0]["source"] == "manual"

    # A rolled day OUTSIDE the lookback window (fresh-install
    # backlog) is not auto-booked.
    _agent_upload(client, key, "G2-OLD-001.xml", _sale(
        business_date="2024-06-01", merch="909",
    ))
    _agent_upload(client, key, "G2-D5-001.xml", _sale(
        business_date="2024-12-05", merch="909",
    ))
    assert client.get(
        "/api/v2/dayclose/day/2024-06-01", headers=h,
    ).json()["closes"] == []


def test_oversized_agent_upload_is_refused_before_decoding(client, test_store_id):
    """The body is capped at the agent's file ceiling (in base64
    length), so a huge post is a 422 at validation, not a decode of
    the whole thing into memory first."""
    from api.Modules.PosImport.Services.agent import MAX_AGENT_FILE_BYTES
    key = _issue_key(client, _admin(client, test_store_id))["key"]
    too_long = "A" * ((MAX_AGENT_FILE_BYTES + 2) // 3 * 4 + 4)
    resp = client.post(
        "/api/v2/posimport/agent/upload",
        headers={"X-Agent-Key": key},
        json={"filename": "big.xml", "content_base64": too_long},
    )
    assert resp.status_code == 422
    assert "content_base64" in resp.text


def test_upload_at_the_ceiling_still_validates():
    from api.Modules.PosImport.Requests import AgentUploadRequest, NaxmlUploadRequest
    from api.Modules.PosImport.Services.agent import MAX_AGENT_FILE_BYTES
    from api.Modules.PosImport.Services.ingest import MAX_PAYLOAD_BYTES
    exact = base64.b64encode(b"x" * MAX_AGENT_FILE_BYTES).decode()
    AgentUploadRequest(filename="a.xml", content_base64=exact)
    limit = NaxmlUploadRequest.model_fields["content_base64"].metadata
    assert any(getattr(m, "max_length", None) == (MAX_PAYLOAD_BYTES + 2) // 3 * 4
               for m in limit)


def test_no_key_is_made_by_hand(client, test_store_id):
    """Owner, 2026-12-11 ("saaf karo"): the old "New agent key" box went
    with the Python site agent's setup. A key comes only from
    connecting a computer; the list and Revoke stay."""
    h = _admin(client, test_store_id)
    resp = client.post("/api/v2/posimport/agent-keys", headers=h,
                       json={"label": "x"})
    assert resp.status_code == 405
    assert client.get("/api/v2/posimport/agent-keys", headers=h).status_code == 200
