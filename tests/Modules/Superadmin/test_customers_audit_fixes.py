"""The platform's Customers pages after the Super Admin audit
(2026-12-17, ids S1-S15 / B5 / B6 in .claude/notes): who may change a
store's plan, invite an Admin or act on many stores, what a bulk
action counts and logs, the staff's way out of "Sign in as", the
store email through the job queue, one rule for an empty switch, the
Stores list's plan / on-off filters and the Users list's paging and
further stores."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from api.Core.Clock import utc_now
from tests._app import db, db_session
from tests.conftest import login_superadmin
from tests.Modules.Staff.test_staff import _login, _role, _staff

SA = "/api/v2/superadmin"


@pytest.fixture
def sa(client):
    return {"Authorization": f"Bearer {login_superadmin(client)}"}


def _mk_store(slug, **fields):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name=fields.pop("name", slug.title()), slug=slug,
                  plan=fields.pop("plan", "trial"), **fields)
        db.session.add(s)
        db.session.commit()
        return s.id


def _store(sid):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = db.session.get(Store, sid)
        return {"plan": s.plan, "is_active": s.is_active,
                "trial_ends_at": s.trial_ends_at}


def _audit(action, target_id=None):
    from api.Modules.Audit.Models import SuperadminAuditLog
    with db_session():
        q = db.session.query(SuperadminAuditLog).filter_by(action=action)
        if target_id is not None:
            q = q.filter_by(target_id=str(target_id))
        return [(r.target_id, r.details) for r in q.all()]


def _staff_with(client, sa, name, grants):
    _staff(client, sa, name, _role(client, sa, name.title(), grants))
    return _login(client, name)


# ── S1: a plan change on Edit store ───────────────────────────


def test_plan_change_needs_the_plan_right(client, sa):
    sid = _mk_store("plan-right")
    h = _staff_with(client, sa, "edith", ["sa_stores.read", "sa_stores.update"])
    refused = client.patch(f"{SA}/stores/{sid}", headers=h, json={"plan": "pro"})
    assert refused.status_code == 403
    assert _store(sid)["plan"] == "trial"
    # The same plan sent back with the other fields is no change.
    same = client.patch(f"{SA}/stores/{sid}", headers=h,
                        json={"plan": "trial", "name": "Renamed"})
    assert same.status_code == 200, same.text
    h2 = _staff_with(client, sa, "plato", [
        "sa_stores.read", "sa_stores.update", "sa_store_plan.update"])
    ok = client.patch(f"{SA}/stores/{sid}", headers=h2, json={"plan": "inactive"})
    assert ok.status_code == 200, ok.text
    assert _store(sid)["plan"] == "inactive"


def test_plan_change_is_refused_for_stripe_and_comped_stores(client, sa):
    paying = _mk_store("plan-stripe", plan="basic",
                       stripe_customer_id="cus_x", stripe_subscription_id="sub_x")
    comped = _mk_store("plan-comped", plan="pro", comped_at=utc_now())
    for sid, word in ((paying, "Comp"), (comped, "End comp")):
        r = client.patch(f"{SA}/stores/{sid}", headers=sa, json={"plan": "trial"})
        assert r.status_code == 409
        assert word in r.json()["detail"]
    assert _store(paying)["plan"] == "basic"
    assert _store(comped)["plan"] == "pro"
    # Their other details still save.
    assert client.patch(f"{SA}/stores/{paying}", headers=sa,
                        json={"name": "Paying Co"}).status_code == 200


def test_plan_change_audit_names_old_and_new(client, sa):
    sid = _mk_store("plan-audit")
    assert client.patch(f"{SA}/stores/{sid}", headers=sa,
                        json={"plan": "pro"}).status_code == 200
    [(_, details)] = _audit("update_store", sid)
    assert "plan trial → pro" in details


# ── S2: inviting an Admin ─────────────────────────────────────


def test_admin_invite_needs_the_store_roles_right(client, sa, test_store_id):
    h = _staff_with(client, sa, "ivy", ["sa_users.read", "sa_users.update"])
    with patch("api.Modules.Notifications.Services.store_invite.send_store_invite_email"):
        refused = client.post(f"{SA}/stores/{test_store_id}/invites", headers=h,
                              json={"email": "new.admin@x.com", "role": "admin"})
    assert refused.status_code == 403
    assert _audit("store_invite_sent") == []
    h2 = _staff_with(client, sa, "ian", [
        "sa_users.read", "sa_users.update", "sa_store_permissions.update"])
    with patch("api.Modules.Notifications.Services.store_invite.send_store_invite_email"):
        ok = client.post(f"{SA}/stores/{test_store_id}/invites", headers=h2,
                         json={"email": "new.admin@x.com", "role": "admin"})
    assert ok.status_code == 201, ok.text


# ── B6 / S3 / S4: the bulk action ─────────────────────────────


def test_bulk_needs_the_actions_own_right(client, sa):
    a = _mk_store("bulk-right-a")
    h = _staff_with(client, sa, "bea", ["sa_stores.read", "sa_store_bulk.update"])
    for action in ("disable", "enable", "extend_trial"):
        r = client.post(f"{SA}/bulk-action", headers=h,
                        json={"store_ids": [a], "action": action})
        assert r.status_code == 403, action
    assert _store(a)["is_active"] is not False
    h2 = _staff_with(client, sa, "ben", [
        "sa_stores.read", "sa_store_bulk.update", "sa_store_active.update"])
    r = client.post(f"{SA}/bulk-action", headers=h2,
                    json={"store_ids": [a], "action": "disable"})
    assert r.status_code == 200, r.text
    assert _store(a)["is_active"] is False
    # The trial right is its own.
    assert client.post(f"{SA}/bulk-action", headers=h2, json={
        "store_ids": [a], "action": "extend_trial"}).status_code == 403


def test_bulk_counts_changed_stores_and_audits_each(client, sa):
    on = _mk_store("bulk-on")
    off = _mk_store("bulk-off", is_active=False)
    paid = _mk_store("bulk-paid", plan="pro")
    r = client.post(f"{SA}/bulk-action", headers=sa,
                    json={"store_ids": [on, off], "action": "disable"})
    data = r.json()
    assert data["count"] == 1
    by_id = {x["store_id"]: x for x in data["results"]}
    assert by_id[on]["is_active"] is False
    assert by_id[off]["skipped"]
    assert [t for t, _ in _audit("bulk_disable")] == [str(on)]

    r = client.post(f"{SA}/bulk-action", headers=sa, json={
        "store_ids": [on, off, paid], "action": "extend_trial", "days": 7})
    data = r.json()
    assert data["count"] == 2
    assert {x["store_id"] for x in data["results"] if x.get("skipped")} == {paid}
    assert sorted(t for t, _ in _audit("bulk_extend_trial")) == sorted(
        [str(on), str(off)])


def test_bulk_audit_names_every_store_of_a_long_list(client, sa):
    ids = [_mk_store(f"bulk-many-{i}", is_active=False) for i in range(25)]
    r = client.post(f"{SA}/bulk-action", headers=sa,
                    json={"store_ids": ids, "action": "enable"})
    assert r.json()["count"] == 25
    assert sorted(int(t) for t, _ in _audit("bulk_enable")) == sorted(ids)


# ── S6: a staff member's way out of "Sign in as" ──────────────


def test_staff_can_end_their_sign_in_as(client, sa, test_store_id):
    from api.Modules.Tenancy.Models import User
    with db_session():
        target = db.session.query(User).filter_by(
            store_id=test_store_id, role="admin").first().id
    h = _staff_with(client, sa, "sid", ["sa_impersonate.update"])
    token = client.post(f"{SA}/impersonate/{target}", headers=h).json()["token"]
    r = client.post(f"{SA}/impersonate/stop",
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    assert "db_access_token=" in r.headers.get("set-cookie", "")
    assert len(_audit("impersonation_ended", target)) == 1


# ── S7: the store email goes through the job queue ────────────


def test_store_email_is_queued_with_plain_values(client, sa, test_store_id):
    from api.Modules.Superadmin.Services.store_email import send_store_admin_email
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(username="owner@mail.test", email="owner@mail.test", role="admin",
                 store_id=test_store_id, is_active=True)
        u.set_password("whatever123!")
        db.session.add(u)
        db.session.commit()
    with patch("api.Core.Jobs.enqueue", return_value=None) as enq:
        r = client.post(f"{SA}/stores/{test_store_id}/email", headers=sa,
                        json={"subject": "Hi", "message": "Hello"})
    assert r.status_code == 200, r.text
    fn, addresses, subject, message = enq.call_args.args
    assert fn is send_store_admin_email
    assert all(isinstance(a, str) for a in addresses) and addresses
    assert (subject, message) == ("Hi", "Hello")
    # Queued: the answer names who it was queued for.
    assert r.json()["sent_to"] == addresses
    assert len(_audit("email_store", test_store_id)) == 1


def test_store_email_refuses_a_blank_subject(client, sa, test_store_id):
    r = client.post(f"{SA}/stores/{test_store_id}/email", headers=sa,
                    json={"subject": "   ", "message": "Hello"})
    assert r.status_code == 422
    assert _audit("email_store") == []


# ── S12 / B5: an empty switch counts as on everywhere ─────────


def _null_switch(sid):
    from sqlalchemy import text
    with db_session():
        db.session.execute(text("UPDATE tenancy_store SET is_active = NULL WHERE id = :i"),
                           {"i": sid})
        db.session.commit()


def test_an_empty_switch_is_on_in_list_page_and_dashboard(client, sa):
    before = client.get(f"{SA}/dashboard", headers=sa).json()["active_count"]
    sid = _mk_store("null-switch")
    _null_switch(sid)
    assert _store(sid)["is_active"] is None
    rows = client.get(f"{SA}/stores", headers=sa).json()["rows"]
    assert next(r for r in rows if r["store_id"] == sid)["is_active"] is True
    assert client.get(f"{SA}/stores/{sid}", headers=sa).json()["store"]["is_active"] is True
    assert client.get(f"{SA}/stores/{sid}/drill", headers=sa).json()["store"]["is_active"] is True
    assert client.get(f"{SA}/dashboard", headers=sa).json()["active_count"] == before + 1


# ── The Stores list's filters (the dashboard's tiles) ─────────


def test_stores_list_filters_by_plan_and_switch(client, sa):
    trial = _mk_store("flt-trial")
    basic = _mk_store("flt-basic", plan="basic")
    pro = _mk_store("flt-pro", plan="pro")
    gone = _mk_store("flt-gone", plan="inactive")
    off = _mk_store("flt-off", is_active=False)
    nul = _mk_store("flt-null")
    _null_switch(nul)

    def ids(qs):
        r = client.get(f"{SA}/stores?page=1&per_page=200&{qs}", headers=sa)
        assert r.status_code == 200, r.text
        return {x["store_id"] for x in r.json()["rows"]}

    assert {basic, pro} <= ids("plan=paid") and not {trial, gone} & ids("plan=paid")
    assert trial in ids("plan=trial") and basic not in ids("plan=trial")
    assert gone in ids("plan=inactive") and trial not in ids("plan=inactive")
    assert {trial, nul} <= ids("status=on") and off not in ids("status=on")
    assert ids("status=off") == {off}
    assert client.get(f"{SA}/stores?plan=gold", headers=sa).status_code == 422
    counts = client.get(f"{SA}/dashboard", headers=sa).json()
    assert counts["paid_count"] == len(ids("plan=paid"))
    assert counts["active_count"] == len(ids("status=on"))


# ── S9 / S15: the Users list ──────────────────────────────────


def test_users_paging_never_repeats_a_login(client, sa, test_store_id):
    from api.Modules.Tenancy.Models import User
    same = utc_now()
    with db_session():
        for i in range(7):
            u = User(username=f"tie{i}@t.com", email=f"tie{i}@t.com", role="employee",
                     store_id=test_store_id, created_at=same)
            u.set_password("whatever123!")
            db.session.add(u)
        db.session.commit()
    seen: list[int] = []
    for page in (1, 2, 3, 4):
        rows = client.get(f"{SA}/users?q=tie&page={page}&per_page=2",
                          headers=sa).json()["rows"]
        seen += [r["id"] for r in rows]
    assert len(seen) == 7 and len(set(seen)) == 7


def test_users_list_names_a_logins_further_stores(client, sa, test_store_id):
    from api.Modules.Tenancy.Models import StoreMember, User
    other = _mk_store("member-b", name="Store B")
    with db_session():
        u = User(username="both@t.com", email="both@t.com", role="admin",
                 store_id=test_store_id, full_name="Both Stores")
        u.set_password("whatever123!")
        db.session.add(u)
        db.session.flush()
        db.session.add(StoreMember(user_id=u.id, store_id=other, role="admin"))
        db.session.commit()
        uid = u.id
    rows = client.get(f"{SA}/users?q=both", headers=sa).json()["rows"]
    row = next(r for r in rows if r["id"] == uid)
    assert row["other_store_names"] == ["Store B"]
    lone = client.get(f"{SA}/users", headers=sa).json()["rows"]
    assert all(isinstance(r["other_store_names"], list) for r in lone)
