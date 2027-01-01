"""The top-bar notification bell (``/api/v2/notifications/bell``).

What these pin, per api/Modules/Notifications/CLAUDE.md "The bell":

  * opt-in: with the store's ``notification_bell`` flag off the bell
    answers ``enabled: false`` and refuses dismissals;
  * every source shows when its condition is true, disappears when
    the work is done, is hidden from a person without its
    permission (default role, store-level revoke, per-user revoke),
    its module or feature, and never shows another store's data;
  * a dismissal hides an item for that person on that STORE day
    only, Undo brings it back, tomorrow it returns;
  * "Sign in as" sees the bell but may not dismiss;
  * a broken source is skipped, the rest of the bell still answers.
"""
from __future__ import annotations

from datetime import date, timedelta

import jwt
import pytest

from tests._app import db, db_session
from tests.conftest import (
    AsgiTestClient, login_admin, login_superadmin, make_employee_client,
)
from api.Core.Clock import utc_now

BELL = "/api/v2/notifications/bell"
DISMISS = "/api/v2/notifications/bell/dismiss"
UNDISMISS = "/api/v2/notifications/bell/undismiss"

# One fixed store day for every test; ``today`` fixture freezes it.
TODAY = date(2026, 11, 4)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def today(monkeypatch):
    """Freeze the store day the bell reads. Records the timezone it
    was asked for, so a test can check the store's zone is used."""
    from api.Modules.Notifications.Services import bell

    state = {"day": TODAY, "zones": []}

    def fake_local_today(tz):
        state["zones"].append(tz)
        return state["day"]

    monkeypatch.setattr(bell, "local_today", fake_local_today)
    return state


def _flag(store_id, on=True):
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        row = db.session.query(StoreFeatureOverride).filter_by(
            store_id=store_id, flag_key="notification_bell",
        ).first()
        if row is None:
            db.session.add(StoreFeatureOverride(
                store_id=store_id, flag_key="notification_bell", enabled=on,
            ))
        else:
            row.enabled = on
        db.session.commit()


def _override(store_id, key, on):
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        db.session.add(StoreFeatureOverride(
            store_id=store_id, flag_key=key, enabled=on,
        ))
        db.session.commit()


@pytest.fixture
def on(test_store_id, today):
    _flag(test_store_id)
    return test_store_id


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


def _bell(client, headers):
    resp = client.get(BELL, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _kinds(client, headers):
    return [i["kind"] for i in _bell(client, headers)["items"]]


def _item(client, headers, kind):
    items = [i for i in _bell(client, headers)["items"] if i["kind"] == kind]
    assert len(items) == 1, items
    return items[0]


def _report(store_id, day, *, locked=False):
    from api.Modules.DailyBook.Models import DailyReport
    with db_session():
        db.session.add(DailyReport(
            store_id=store_id, report_date=day,
            locked_at=utc_now() if locked else None,
        ))
        db.session.commit()


def _lock(store_id, day):
    from api.Modules.DailyBook.Models import DailyReport
    with db_session():
        r = db.session.query(DailyReport).filter_by(
            store_id=store_id, report_date=day,
        ).one()
        r.locked_at = utc_now()
        db.session.commit()


def _open_entry(store_id, *, day, settle_by, amount_cents=50_000,
                kind="other_cash_out"):
    from api.Modules.DailyBook.Models import DailyLineItem
    with db_session():
        item = DailyLineItem(
            store_id=store_id, report_date=day, kind=kind,
            amount_cents=amount_cents, note="Lent",
            expects_settlement=True, settle_by=settle_by,
        )
        db.session.add(item)
        db.session.commit()
        return item.id


def _settle(store_id, origin_id, *, amount_cents):
    from api.Modules.DailyBook.Models import DailyLineItem
    with db_session():
        db.session.add(DailyLineItem(
            store_id=store_id, report_date=TODAY, kind="other_cash_in",
            amount_cents=amount_cents, settles_item_id=origin_id,
        ))
        db.session.commit()


def _bank_rows(store_id, n, *, category="", status="posted", prefix="t"):
    from api.Modules.BankSync.Models import BankTransaction, StripeBankAccount
    with db_session():
        acct = db.session.query(StripeBankAccount).filter_by(
            store_id=store_id,
        ).first()
        if acct is None:
            acct = StripeBankAccount(
                store_id=store_id, stripe_account_id=f"fca_{store_id}",
            )
            db.session.add(acct)
            db.session.flush()
        for i in range(n):
            db.session.add(BankTransaction(
                store_id=store_id, stripe_bank_account_id=acct.id,
                stripe_transaction_id=f"{prefix}_{store_id}_{i}",
                amount_cents=-1000, posted_at=utc_now(), status=status,
                category_slug=category,
            ))
        db.session.commit()


def _return_check(store_id, *, bounced_on, status="pending",
                  amount_cents=30_000):
    from api.Modules.ReturnChecks.Models import ReturnCheck
    with db_session():
        db.session.add(ReturnCheck(
            store_id=store_id, bounced_on=bounced_on, customer_name="Ann",
            amount_cents=amount_cents, status=status,
        ))
        db.session.commit()


def _second_store():
    from api.Modules.Tenancy.Models import Store, User
    with db_session():
        s = Store(name="Other", slug="other-store", plan="trial")
        db.session.add(s)
        db.session.flush()
        u = User(store_id=s.id, username="other-admin@test.com",
                 full_name="Other Admin", role="admin")
        u.set_password("testpass123!")
        db.session.add(u)
        db.session.commit()
        return s.id


def _seed_everything(store_id):
    """One of each item, all true."""
    _report(store_id, TODAY - timedelta(days=1))
    _open_entry(store_id, day=TODAY - timedelta(days=3),
                settle_by=TODAY - timedelta(days=1))
    _bank_rows(store_id, 2)
    _return_check(store_id, bounced_on=TODAY - timedelta(days=45))


# ── The switch ──────────────────────────────────────────────────


class TestOptIn:
    def test_on_by_default_with_no_switch(
        self, client, admin, test_store_id, today,
    ):
        _seed_everything(test_store_id)
        body = _bell(client, admin)
        assert body["enabled"] is True
        assert body["items"]

    def test_dismiss_works_with_no_switch(self, client, admin, today):
        resp = client.post(DISMISS, json={"key": "bank.to_check"},
                           headers=admin)
        assert resp.status_code != 404

    def test_permanent_with_no_registry_row(self):
        from api.Core.Bootstrap import DEFAULT_FEATURE_FLAGS
        from api.Modules.Billing.Services.feature_flags import PERMANENT_FLAG_KEYS
        assert "notification_bell" in PERMANENT_FLAG_KEYS
        assert not [f for f in DEFAULT_FEATURE_FLAGS if f[0] == "notification_bell"]

    def test_a_stored_off_is_ignored(
        self, client, admin, test_store_id, today,
    ):
        from api.Modules.Billing.Models import FeatureFlag
        with db_session():
            db.session.add(FeatureFlag(
                key="notification_bell", label="Notification bell",
                enabled_by_default=False,
            ))
            db.session.commit()
        _flag(test_store_id, on=False)
        assert _bell(client, admin)["enabled"] is True

    def test_on_and_nothing_to_do(self, client, admin, on):
        body = _bell(client, admin)
        assert body["enabled"] is True
        assert body["items"] == []
        assert body["store_day"] == TODAY.isoformat()
        assert body["can_dismiss"] is True

    def test_signed_out_is_refused(self, client):
        assert client.get(BELL).status_code == 401
        assert client.post(DISMISS, json={"key": "bank.to_check"}).status_code == 401

    def test_superadmin_gets_no_bell(self, client, on):
        assert _bell(client, _h(login_superadmin(client)))["enabled"] is False


# ── Sources ─────────────────────────────────────────────────────


class TestUnlockedDays:
    def test_yesterday_unlocked_is_due(self, client, admin, on):
        _report(on, TODAY - timedelta(days=1))
        item = _item(client, admin, "daily_book.unlocked")
        assert item == {
            "key": "daily_book.unlocked", "kind": "daily_book.unlocked",
            "urgency": "due", "count": 1,
            "day": (TODAY - timedelta(days=1)).isoformat(),
            "amount_cents": None, "view": None,
        }

    def test_groups_days_and_points_at_the_oldest(self, client, admin, on):
        for back in (1, 3, 5):
            _report(on, TODAY - timedelta(days=back))
        item = _item(client, admin, "daily_book.unlocked")
        assert item["count"] == 3
        assert item["urgency"] == "overdue"
        assert item["day"] == (TODAY - timedelta(days=5)).isoformat()

    def test_today_too_old_never_started_and_locked_do_not_show(
        self, client, admin, on,
    ):
        _report(on, TODAY)                                  # still entering
        _report(on, TODAY - timedelta(days=8))              # past look-back
        _report(on, TODAY - timedelta(days=2), locked=True)
        # TODAY - 1 was never started: no row, no nag.
        assert "daily_book.unlocked" not in _kinds(client, admin)

    def test_gone_once_locked(self, client, admin, on):
        _report(on, TODAY - timedelta(days=1))
        assert "daily_book.unlocked" in _kinds(client, admin)
        _lock(on, TODAY - timedelta(days=1))
        assert "daily_book.unlocked" not in _kinds(client, admin)

    def test_employee_without_edit_does_not_see_it(self, client, on):
        _report(on, TODAY - timedelta(days=1))
        _c, jwt_ = make_employee_client(on)
        assert _kinds(client, _h(jwt_)) == []

    def test_losing_the_lock_switch_hides_it(self, client, admin, on):
        """The Admin role always holds the switch (it follows the
        store's modules); a person's own overlay without it hides the
        item for them."""
        from api.Core.Permissions import (
            RBAC_DEFAULTS, set_user_permissions,
        )
        from api.Modules.Tenancy.Models import User
        _report(on, TODAY - timedelta(days=1))
        assert "daily_book.unlocked" in _kinds(client, admin)
        with db_session():
            uid = db.session.query(User).filter_by(
                store_id=on, role="admin",
            ).first().id
        matrix: dict[str, dict[str, bool]] = {}
        for perm in RBAC_DEFAULTS["admin"]:
            r, a = perm.split(".", 1)
            matrix.setdefault(r, {})[a] = not (r == "day_lock")
        set_user_permissions(on, uid, matrix)
        assert "daily_book.unlocked" not in _kinds(client, admin)

    def test_uses_the_store_timezone(self, client, admin, on, today):
        from api.Modules.Tenancy.Models import Store
        with db_session():
            db.session.get(Store, on).timezone = "America/Chicago"
            db.session.commit()
        _bell(client, admin)
        assert today["zones"] and set(today["zones"]) == {"America/Chicago"}


class TestDueBack:
    def test_overdue_entry_shows_with_what_is_left(self, client, admin, on):
        origin = _open_entry(on, day=TODAY - timedelta(days=5),
                             settle_by=TODAY - timedelta(days=2))
        _settle(on, origin, amount_cents=20_000)
        item = _item(client, admin, "daily_book.due_back")
        assert item["urgency"] == "overdue"
        assert item["count"] == 1
        assert item["amount_cents"] == 30_000
        assert item["day"] == (TODAY - timedelta(days=2)).isoformat()

    def test_due_today_is_due_not_overdue(self, client, admin, on):
        _open_entry(on, day=TODAY - timedelta(days=1), settle_by=TODAY)
        assert _item(client, admin, "daily_book.due_back")["urgency"] == "due"

    def test_held_check_past_its_date_counts(self, client, admin, on):
        _open_entry(on, day=TODAY - timedelta(days=2), kind="check_hold",
                    settle_by=TODAY - timedelta(days=1))
        assert _item(client, admin, "daily_book.due_back")["count"] == 1

    def test_future_undated_and_paid_back_do_not_show(
        self, client, admin, on,
    ):
        _open_entry(on, day=TODAY, settle_by=TODAY + timedelta(days=3))
        _open_entry(on, day=TODAY - timedelta(days=9), settle_by=None)
        paid = _open_entry(on, day=TODAY - timedelta(days=4),
                           settle_by=TODAY - timedelta(days=1))
        _settle(on, paid, amount_cents=50_000)
        assert "daily_book.due_back" not in _kinds(client, admin)

    def test_employee_with_view_only_does_not_see_it(self, client, on):
        _open_entry(on, day=TODAY - timedelta(days=3),
                    settle_by=TODAY - timedelta(days=1))
        _c, jwt_ = make_employee_client(on)
        assert "daily_book.due_back" not in _kinds(client, _h(jwt_))

    def test_employee_granted_edit_sees_it_and_loses_it_on_revoke(
        self, client, on,
    ):
        from api.Core.Permissions import set_user_permissions
        from api.Modules.Tenancy.Models import User
        _open_entry(on, day=TODAY - timedelta(days=3),
                    settle_by=TODAY - timedelta(days=1))
        _c, jwt_ = make_employee_client(on, username_suffix="grant")
        uid = int(jwt.decode(jwt_, options={"verify_signature": False})["sub"])
        set_user_permissions(on, uid, {"daily_book": {"read": True, "update": True}})
        assert "daily_book.due_back" in _kinds(client, _h(jwt_))
        set_user_permissions(on, uid, {"daily_book": {"read": True}})
        assert "daily_book.due_back" not in _kinds(client, _h(jwt_))
        with db_session():
            assert db.session.get(User, uid) is not None


class TestBankRows:
    def test_uncategorized_rows_are_counted(self, client, admin, on):
        _bank_rows(on, 3)
        _bank_rows(on, 2, category="bank_fee", prefix="tagged")
        _bank_rows(on, 1, status="void", prefix="void")
        item = _item(client, admin, "bank.to_check")
        assert item["count"] == 3
        # Bank matching is permanent, so the bell opens the review list.
        assert item["view"] == "review"

    def test_all_tagged_shows_nothing(self, client, admin, on):
        _bank_rows(on, 2, category="bank_fee")
        assert "bank.to_check" not in _kinds(client, admin)

    def test_with_matching_on_it_follows_the_review_count(
        self, client, admin, on,
    ):
        from api.Modules.BankSync.Services.reconcile import books_counts
        _override(on, "bank_matching", True)
        _bank_rows(on, 2)
        item = _item(client, admin, "bank.to_check")
        assert item["view"] == "review"
        with db_session():
            assert item["count"] == books_counts(db.session, on)["review"]

    def test_hidden_when_bank_sync_is_off_for_the_store(
        self, client, admin, on,
    ):
        _bank_rows(on, 2)
        _override(on, "bank_sync", False)
        assert "bank.to_check" not in _kinds(client, admin)

    def test_employee_without_bank_edit_does_not_see_it(self, client, on):
        _bank_rows(on, 2)
        _c, jwt_ = make_employee_client(on)
        assert "bank.to_check" not in _kinds(client, _h(jwt_))


class TestReturnChecks:
    def test_pending_after_thirty_days_shows(self, client, admin, on):
        _return_check(on, bounced_on=TODAY - timedelta(days=30))
        _return_check(on, bounced_on=TODAY - timedelta(days=60),
                      amount_cents=10_000)
        item = _item(client, admin, "return_checks.pending")
        assert item["count"] == 2
        assert item["amount_cents"] == 40_000
        assert item["day"] == (TODAY - timedelta(days=60)).isoformat()
        assert item["urgency"] == "overdue"

    def test_recent_and_settled_checks_do_not_show(self, client, admin, on):
        _return_check(on, bounced_on=TODAY - timedelta(days=29))
        _return_check(on, bounced_on=TODAY - timedelta(days=90),
                      status="recovered")
        assert "return_checks.pending" not in _kinds(client, admin)

    def test_follows_money_services(self, client, admin, on):
        _return_check(on, bounced_on=TODAY - timedelta(days=40))
        assert "return_checks.pending" in _kinds(client, admin)
        _override(on, "module_money_services", False)
        assert "return_checks.pending" not in _kinds(client, admin)

    def test_employee_with_view_only_does_not_see_it(self, client, on):
        _return_check(on, bounced_on=TODAY - timedelta(days=40))
        _c, jwt_ = make_employee_client(on)
        assert "return_checks.pending" not in _kinds(client, _h(jwt_))


class TestTogether:
    def test_overdue_first_then_oldest_day(self, client, admin, on):
        _seed_everything(on)
        kinds = _kinds(client, admin)
        assert kinds == [
            "return_checks.pending",   # overdue, 45 days back
            "daily_book.due_back",     # overdue, yesterday
            "daily_book.unlocked",     # due, yesterday
            "bank.to_check",           # due, no day
        ]

    def test_another_store_never_leaks_in(self, client, admin, on):
        other = _second_store()
        _flag(other)
        _seed_everything(other)
        assert _kinds(client, admin) == []
        other_admin = _h(login_admin(client, other))
        assert len(_kinds(client, other_admin)) == 4

    def test_a_broken_source_is_skipped(
        self, client, admin, on, monkeypatch,
    ):
        from api.Modules.Notifications.Services import bell
        from api.Modules.Notifications.Services.bell.types import BellSource

        def boom(ctx):
            raise RuntimeError("source fell over")

        broken = BellSource(
            kind="bank.to_check", permissions=("bank_sync.update",),
            collect=boom,
        )
        monkeypatch.setattr(bell, "SOURCES", (broken,) + bell.SOURCES[:2])
        _seed_everything(on)
        assert _kinds(client, admin) == [
            "daily_book.due_back", "daily_book.unlocked",
        ]

    def test_a_failed_query_does_not_poison_the_next_source(
        self, client, admin, on, monkeypatch,
    ):
        from sqlalchemy import text
        from api.Modules.Notifications.Services import bell
        from api.Modules.Notifications.Services.bell.types import BellSource

        def bad_sql(ctx):
            ctx.db.execute(text("SELECT * FROM no_such_table"))
            return []

        broken = BellSource(
            kind="bank.to_check", permissions=("bank_sync.update",),
            collect=bad_sql,
        )
        monkeypatch.setattr(bell, "SOURCES", (broken,) + bell.SOURCES[:1])
        _report(on, TODAY - timedelta(days=1))
        assert _kinds(client, admin) == ["daily_book.unlocked"]


# ── Dismiss ─────────────────────────────────────────────────────


class TestDismiss:
    def test_hides_for_today_and_comes_back_tomorrow(
        self, client, admin, on, today,
    ):
        _report(on, TODAY - timedelta(days=1))
        resp = client.post(DISMISS, json={"key": "daily_book.unlocked"},
                           headers=admin)
        assert resp.status_code == 200 and resp.json() == {"ok": True}
        assert _kinds(client, admin) == []
        today["day"] = TODAY + timedelta(days=1)
        assert _kinds(client, admin) == ["daily_book.unlocked"]

    def test_undo_brings_it_back(self, client, admin, on):
        _bank_rows(on, 1)
        client.post(DISMISS, json={"key": "bank.to_check"}, headers=admin)
        assert _kinds(client, admin) == []
        resp = client.post(UNDISMISS, json={"key": "bank.to_check"},
                           headers=admin)
        assert resp.status_code == 200
        assert _kinds(client, admin) == ["bank.to_check"]

    def test_twice_is_fine_and_undo_of_nothing_is_fine(self, client, admin, on):
        for _ in range(2):
            assert client.post(DISMISS, json={"key": "bank.to_check"},
                               headers=admin).status_code == 200
        assert client.post(UNDISMISS, json={"key": "daily_book.due_back"},
                           headers=admin).status_code == 200

    def test_is_per_person(self, client, admin, on):
        from api.Core.Permissions import set_user_permissions
        _bank_rows(on, 1)
        _c, jwt_ = make_employee_client(on, username_suffix="peer")
        uid = int(jwt.decode(jwt_, options={"verify_signature": False})["sub"])
        set_user_permissions(on, uid, {"bank_sync": {"read": True, "update": True}})
        client.post(DISMISS, json={"key": "bank.to_check"}, headers=admin)
        assert _kinds(client, admin) == []
        assert _kinds(client, _h(jwt_)) == ["bank.to_check"]

    def test_unknown_key_is_refused(self, client, admin, on):
        for key in ("nope", "", "x" * 121):
            resp = client.post(DISMISS, json={"key": key}, headers=admin)
            assert resp.status_code == 422, key

    def test_a_subject_key_of_a_known_kind_is_accepted(self, client, admin, on):
        resp = client.post(
            DISMISS, json={"key": "daily_book.unlocked:2026-11-01"},
            headers=admin,
        )
        assert resp.status_code == 200

    def test_old_rows_are_cleared_on_the_next_dismissal(
        self, client, admin, on,
    ):
        from api.Modules.Notifications.Models import BellDismissal
        with db_session():
            db.session.add_all([
                BellDismissal(store_id=on, user_id=999, item_key="bank.to_check",
                              dismissed_for=TODAY - timedelta(days=31)),
                BellDismissal(store_id=on, user_id=999, item_key="bank.to_check",
                              dismissed_for=TODAY - timedelta(days=30)),
            ])
            db.session.commit()
        client.post(DISMISS, json={"key": "bank.to_check"}, headers=admin)
        with db_session():
            days = sorted(
                r.dismissed_for for r in db.session.query(BellDismissal)
            )
        assert days == [TODAY - timedelta(days=30), TODAY]

    def test_no_store_scope_cannot_dismiss(self, client, on):
        sa = _h(login_superadmin(client))
        resp = client.post(DISMISS, json={"key": "bank.to_check"}, headers=sa)
        assert resp.status_code == 403


class TestSignInAs:
    def _impersonate(self, client, store_id):
        from api.Modules.Tenancy.Models import User
        sa = _h(login_superadmin(client))
        with db_session():
            uid = db.session.query(User).filter_by(
                store_id=store_id, role="admin",
            ).first().id
        resp = client.post(f"/api/v2/superadmin/impersonate/{uid}", headers=sa)
        assert resp.status_code == 200, resp.text
        return _h(resp.json()["token"])

    def test_sees_the_bell_but_may_not_dismiss(self, on):
        _report(on, TODAY - timedelta(days=1))
        c = AsgiTestClient()
        headers = self._impersonate(c, on)
        fresh = AsgiTestClient()
        body = _bell(fresh, headers)
        assert body["enabled"] is True
        assert body["can_dismiss"] is False
        assert [i["kind"] for i in body["items"]] == ["daily_book.unlocked"]
        resp = fresh.post(DISMISS, json={"key": "daily_book.unlocked"},
                          headers=headers)
        assert resp.status_code == 403
        resp = fresh.post(UNDISMISS, json={"key": "daily_book.unlocked"},
                          headers=headers)
        assert resp.status_code == 403


def _sold_under(store_id, code, *, day, cents=1_000, seq=1, name="X"):
    """The register's day report sold ``cents`` under department
    number ``code`` on ``day``."""
    from datetime import time as _time
    from api.Modules.PosImport.Models import PosMerchandiseCodeMovement
    with db_session():
        db.session.add(PosMerchandiseCodeMovement(
            store_id=store_id, source_file="report.xml",
            report_sequence_number=1, primary_report_period=2,
            secondary_report_period=0, business_date=day - timedelta(days=1),
            begin_date=day - timedelta(days=1), begin_time=_time(23, 59, 45),
            end_date=day, end_time=_time(23, 59, 18),
            detail_seq=seq, merchandise_code=code, description=name,
            sales_amount_cents=cents, sales_quantity=1.0, transaction_count=1,
        ))
        db.session.commit()


def _department_for(store_id, code, name="Snacks"):
    from api.Modules.DayClose.Models import Department
    from api.Modules.PosImport.Models import PosMerchandiseMap
    with db_session():
        dept = Department(store_id=store_id, name=name)
        db.session.add(dept)
        db.session.flush()
        db.session.add(PosMerchandiseMap(
            store_id=store_id, merchandise_code=code, department_id=dept.id,
        ))
        db.session.commit()
        return dept.id


def test_one_switched_off_long_ago_holds_no_number(client, admin, on):
    """Before 2026-12-10 a department was switched off, not deleted,
    and kept its number: nobody sees it any more, so its number is
    asked for, and setting it up settles it."""
    from api.Modules.DayClose.Models import Department
    _override(on, "module_day_close", True)
    dept_id = _department_for(on, "7")
    _sold_under(on, "7", day=TODAY - timedelta(days=1))
    with db_session():
        db.session.get(Department, dept_id).is_active = False
        db.session.commit()
    assert _item(client, admin, "departments.missing")["count"] == 1
    r = client.post("/api/v2/dayclose/departments", headers=admin, json={
        "name": "Snacks and chips", "department_type": "merchandise",
        "pos_codes": ["7"]})
    assert r.status_code in (200, 201), r.text
    assert "departments.missing" not in _kinds(client, admin)


class TestDepartmentsMissing:
    """Owner, 2026-12-10: "missing department ka unko show ho agar koi
    delete kar deta ha"."""

    @pytest.fixture
    def on(self, on):
        """The bell's store with Retail's day close (departments)."""
        _override(on, "module_day_close", True)
        return on

    def test_numbers_sold_with_no_department_show_as_one_item(
        self, client, admin, on,
    ):
        _sold_under(on, "7", day=TODAY - timedelta(days=3))
        _sold_under(on, "9", day=TODAY - timedelta(days=1), seq=2)
        _sold_under(on, "9", day=TODAY - timedelta(days=2), seq=3)
        item = _item(client, admin, "departments.missing")
        assert item["count"] == 2
        assert item["day"] == (TODAY - timedelta(days=3)).isoformat()
        assert item["urgency"] == "overdue"

    def test_gone_once_a_department_holds_the_number(self, client, admin, on):
        _sold_under(on, "7", day=TODAY - timedelta(days=1))
        _department_for(on, "7")
        assert "departments.missing" not in _kinds(client, admin)

    def test_back_when_its_department_is_deleted(self, client, admin, on):
        from api.Modules.Tenancy.Models import Store
        dept_id = _department_for(on, "7")
        _sold_under(on, "7", day=TODAY - timedelta(days=1))
        assert "departments.missing" not in _kinds(client, admin)
        with db_session():
            db.session.get(Store, on).admin_boxes = {"departments.delete": True}
            db.session.commit()
        assert client.delete(f"/api/v2/dayclose/departments/{dept_id}",
                             headers=admin).status_code == 200
        assert _item(client, admin, "departments.missing")["count"] == 1

    def test_old_or_zero_sales_do_not_count(self, client, admin, on):
        _sold_under(on, "7", day=TODAY - timedelta(days=31))
        _sold_under(on, "8", day=TODAY - timedelta(days=1), cents=0, seq=2)
        assert "departments.missing" not in _kinds(client, admin)

    def test_departments_lists_each_number_for_set_up(
        self, client, admin, on, monkeypatch,
    ):
        """The Departments page lists what the bell counts: each
        number, the register's own name for it, and what it sold on the
        latest day, the latest seller first."""
        _sold_under(on, "7", day=TODAY - timedelta(days=3), name="LOTTO")
        _sold_under(on, "4", day=TODAY - timedelta(days=2), cents=30_000,
                    seq=2, name="MONEY ORDER")
        _sold_under(on, "4", day=TODAY - timedelta(days=1), cents=37_100,
                    seq=3, name="MONEY ORDER")
        _department_for(on, "9")
        _sold_under(on, "9", day=TODAY - timedelta(days=1), seq=4)
        monkeypatch.setattr(
            "api.Modules.DayClose.Controllers.store_local_today",
            lambda _db, _sid: TODAY,
        )
        r = client.get("/api/v2/dayclose/departments/missing", headers=admin)
        assert r.status_code == 200, r.text
        assert r.json()["numbers"] == [
            {"code": "4", "name": "Money Order", "fits": None,
             "first_day": (TODAY - timedelta(days=2)).isoformat(),
             "last_day": (TODAY - timedelta(days=1)).isoformat(),
             "last_amount": 371.0},
            {"code": "7", "name": "Lotto", "fits": None,
             "first_day": (TODAY - timedelta(days=3)).isoformat(),
             "last_day": (TODAY - timedelta(days=3)).isoformat(),
             "last_amount": 10.0},
        ]

    def test_the_list_needs_departments_add(self, client, on):
        _c, jwt_ = make_employee_client(on)
        r = client.get("/api/v2/dayclose/departments/missing", headers=_h(jwt_))
        assert r.status_code == 403

    def test_hidden_without_departments_add(self, client, on):
        _sold_under(on, "7", day=TODAY - timedelta(days=1))
        _c, jwt_ = make_employee_client(on)
        assert "departments.missing" not in _kinds(client, _h(jwt_))
        _c, jwt_ = make_employee_client(on, permissions={
            "day_close": {"read": True}, "departments": {"create": True},
        })
        assert "departments.missing" in _kinds(client, _h(jwt_))

    def test_hidden_when_day_close_module_is_off(self, client, admin, on):
        from api.Core.Permissions.admin_modules import forget_store_modules
        from api.Modules.Billing.Models import StoreFeatureOverride
        _sold_under(on, "7", day=TODAY - timedelta(days=1))
        with db_session():
            db.session.query(StoreFeatureOverride).filter_by(
                store_id=on, flag_key="module_day_close",
            ).one().enabled = False
            db.session.commit()
        forget_store_modules(on)
        assert "departments.missing" not in _kinds(client, admin)

    def test_another_stores_numbers_never_show(self, client, admin, on):
        other = _second_store()
        _sold_under(other, "7", day=TODAY - timedelta(days=1))
        assert "departments.missing" not in _kinds(client, admin)


def _paid_under(store_id, code, *, day, cents=1_000, seq=1):
    """The register's day report took ``cents`` under payment number
    ``code`` on ``day`` (MSM ``sales / MOP / code``)."""
    from datetime import time as _time
    from api.Modules.PosImport.Models import PosMiscSummaryMovement
    with db_session():
        db.session.add(PosMiscSummaryMovement(
            store_id=store_id, source_file="msm.xml",
            report_sequence_number=1, primary_report_period=2,
            secondary_report_period=0, business_date=day - timedelta(days=1),
            begin_date=day - timedelta(days=1), begin_time=_time(23, 59, 45),
            end_date=day, end_time=_time(23, 59, 18),
            detail_seq=seq, summary_code="sales", summary_sub_code="MOP",
            summary_sub_code_modifier=code, summary_amount_cents=cents,
        ))
        db.session.commit()


class TestPaymentTypesUnplaced:
    """Owner, 2026-12-15: "har store ka MOP alag hota, map karna parega;
    jo missing hoga woh apne ko bata de k bhai yeh set karo"."""

    @pytest.fixture
    def on(self, on):
        """The bell's store with Retail's day close and the register's
        day close on the Daily book."""
        _override(on, "module_day_close", True)
        _override(on, "register_day_book", True)
        return on

    def test_numbers_used_and_not_placed_show_as_one_item(
        self, client, admin, on,
    ):
        _paid_under(on, "7", day=TODAY - timedelta(days=4))
        _paid_under(on, "9", day=TODAY - timedelta(days=2), seq=2)
        item = _item(client, admin, "payment_types.unplaced")
        assert item["count"] == 2
        assert item["day"] == (TODAY - timedelta(days=4)).isoformat()
        assert item["urgency"] == "overdue"

    def test_gone_once_every_number_is_placed(self, client, admin, on):
        _paid_under(on, "7", day=TODAY - timedelta(days=1))
        _paid_under(on, "9", day=TODAY - timedelta(days=1), seq=2)
        r = client.put("/api/v2/storebook/accounts", headers=admin, json={
            "payment_types": [{"code": "7", "place": "card", "name": ""}],
        })
        assert r.status_code == 200, r.text
        assert _item(client, admin, "payment_types.unplaced")["count"] == 1
        r = client.put("/api/v2/storebook/accounts", headers=admin, json={
            "payment_types": [{"code": "9", "place": "none", "name": ""}],
        })
        assert r.status_code == 200, r.text
        assert "payment_types.unplaced" not in _kinds(client, admin)

    def test_the_six_every_store_starts_with_are_not_asked_for(
        self, client, admin, on,
    ):
        """Owner, 2026-12-28 (StoreBook ``READY_MADE``)."""
        for seq, code in enumerate(("1", "3", "4", "8", "202", "203"), 1):
            _paid_under(on, code, day=TODAY - timedelta(days=1), seq=seq)
        assert "payment_types.unplaced" not in _kinds(client, admin)

    def test_old_or_zero_amounts_do_not_count(self, client, admin, on):
        _paid_under(on, "7", day=TODAY - timedelta(days=31))
        _paid_under(on, "9", day=TODAY - timedelta(days=1), cents=0, seq=2)
        assert "payment_types.unplaced" not in _kinds(client, admin)

    def test_hidden_without_the_chart_of_accounts_box(self, client, on):
        _paid_under(on, "7", day=TODAY - timedelta(days=1))
        _c, jwt_ = make_employee_client(on)
        assert "payment_types.unplaced" not in _kinds(client, _h(jwt_))
        _c, jwt_ = make_employee_client(on, permissions={
            "day_close": {"read": True},
            "chart_of_accounts": {"update": True},
        })
        assert "payment_types.unplaced" in _kinds(client, _h(jwt_))

    def test_hidden_while_the_daily_book_takes_no_register_figures(
        self, client, admin, on,
    ):
        from api.Modules.Billing.Models import StoreFeatureOverride
        _paid_under(on, "7", day=TODAY - timedelta(days=1))
        with db_session():
            db.session.query(StoreFeatureOverride).filter_by(
                store_id=on, flag_key="register_day_book",
            ).one().enabled = False
            db.session.commit()
        assert "payment_types.unplaced" not in _kinds(client, admin)

    def test_another_stores_numbers_never_show(self, client, admin, on):
        other = _second_store()
        _paid_under(other, "7", day=TODAY - timedelta(days=1))
        assert "payment_types.unplaced" not in _kinds(client, admin)


class TestAchPulls:
    """ACH auto-reconcile (Batches CLAUDE.md): pulls not seen in the
    bank, or needing a person, are one item for whoever may fix them."""

    def _setup(self, store_id, *, flag=True):
        from api.Modules.Batches.Models import ACHSchedule
        from api.Modules.DailyBook.Models import DailyReport, MoneyTransferSummary
        if flag:
            _override(store_id, "ach_auto_reconcile", True)
        with db_session():
            for day in (date(2026, 10, 29), date(2026, 10, 30)):
                db.session.add(DailyReport(store_id=store_id, report_date=day))
                db.session.add(MoneyTransferSummary(
                    store_id=store_id, report_date=day, company="Intermex",
                    amount_cents=10_000))
            db.session.add(ACHSchedule(
                store_id=store_id, company="Intermex", stream="transfers",
                pull_days="---00--", bank_words="INTERMEX", parts="sends",
                tolerance_cents=0, starts_on=date(2026, 10, 1), active=True))
            db.session.commit()

    def test_a_pull_not_seen_is_overdue(self, client, admin, on):
        self._setup(on)
        item = _item(client, admin, "batches.ach_review")
        assert item["count"] == 1 and item["urgency"] == "overdue"
        assert item["day"] == "2026-11-02"

    def test_shown_even_with_a_stored_off(self, client, admin, on):
        # ACH auto-reconcile is permanent: an old stored off is ignored.
        self._setup(on, flag=False)
        assert "batches.ach_review" in _kinds(client, admin)

    def test_employee_without_batch_edit_does_not_see_it(self, client, on):
        self._setup(on)
        deny = {"batches": {"read": True, "create": False, "update": False, "delete": False}}
        _c, jwt_ = make_employee_client(on, permissions=deny)
        assert "batches.ach_review" not in _kinds(client, _h(jwt_))

    def test_gone_once_reconciled(self, client, admin, on):
        from api.Modules.BankSync.Models import BankTransaction, StripeBankAccount
        from api.Modules.Batches.Services import ach_auto
        from datetime import datetime
        self._setup(on)
        with db_session():
            a = StripeBankAccount(store_id=on, stripe_account_id="fca_bell_ach",
                                  institution_name="B", last4="1", enabled=True)
            db.session.add(a)
            db.session.flush()
            db.session.add(BankTransaction(
                store_id=on, stripe_bank_account_id=a.id, stripe_transaction_id="t_bell_ach",
                amount_cents=-20_000, description="INTERMEX", status="posted",
                posted_at=datetime(2026, 11, 2, 9)))
            db.session.commit()
            ach_auto.run_store(db.session, on, today=TODAY)
            db.session.commit()
        assert "batches.ach_review" not in _kinds(client, admin)


    def test_one_place_counts_a_pull_on_the_bank_list_once(self, client, admin, on):
        """A pull whose bank row is on the Reconcile page's To review
        list is that row's to-do, not a second one (BankSync INVARIANTS
        "One engine"); permanent, so a stored off changes nothing."""
        from api.Modules.BankSync.Models import BankTransaction, StripeBankAccount
        from api.Modules.Batches.Services import ach_auto
        from datetime import datetime
        self._setup(on)
        with db_session():
            a = StripeBankAccount(store_id=on, stripe_account_id="fca_bell_one",
                                  institution_name="B", last4="1", enabled=True)
            db.session.add(a)
            db.session.flush()
            db.session.add(BankTransaction(
                store_id=on, stripe_bank_account_id=a.id, stripe_transaction_id="t_bell_one",
                amount_cents=-20_500, description="INTERMEX", status="posted",
                posted_at=datetime(2026, 11, 2, 9)))
            db.session.commit()
            ach_auto.run_store(db.session, on, today=TODAY)
            db.session.commit()
        _override(on, "reconcile_one_place", False)
        assert "batches.ach_review" not in _kinds(client, admin)
        assert _item(client, admin, "bank.to_check")["count"] >= 1


class TestPricesToCheck:
    """Owner, 2026-12-25: a purchase raised a cost, so somebody should
    look at the price."""

    @pytest.fixture
    def on(self, on):
        _override(on, "module_price_book", True)
        return on

    def _cost_up(self, store_id):
        from api.Modules.Catalog.Models import PriceBookItem
        with db_session():
            item = PriceBookItem(
                store_id=store_id, pos_code="1", name="Cola",
                price_cents=149, cost_cents=120, price_cost_cents=100,
            )
            db.session.add(item)
            db.session.commit()
            return item.id

    def test_shows_until_the_price_is_decided(self, client, admin, on):
        assert "price_book.cost_up" not in _kinds(client, admin)
        item_id = self._cost_up(on)
        item = _item(client, admin, "price_book.cost_up")
        assert (item["count"], item["urgency"], item["day"]) == (1, "due", None)
        assert client.post(
            f"/api/v2/catalog/items/{item_id}/price", headers=admin,
            json={"price": None},
        ).status_code == 200
        assert "price_book.cost_up" not in _kinds(client, admin)

    def test_not_without_the_box_or_the_module(self, client, admin, on):
        from tests._modules import set_store_modules
        self._cost_up(on)
        emp, token = make_employee_client(on)
        assert "price_book.cost_up" not in _kinds(
            emp, {"Authorization": f"Bearer {token}"})
        set_store_modules(on, "module_price_book", enabled=False)
        assert "price_book.cost_up" not in _kinds(client, admin)


class TestInvoicesToVerify:
    """Owner, 2026-12-26: a vendor invoice counts once somebody compared
    it with the paper, so the ones that wait are said."""

    @pytest.fixture
    def on(self, on):
        _override(on, "module_price_book", True)
        return on

    def _add(self, client, admin, number):
        vendors = client.get("/api/v2/catalog/vendors", headers=admin).json()["vendors"]
        vendor = vendors[0]["id"] if vendors else client.post(
            "/api/v2/catalog/vendors", headers=admin, json={"name": "Core-Mark"},
        ).json()["vendor"]["id"]
        resp = client.post("/api/v2/catalog/invoices", headers=admin, json={
            "vendor_id": vendor, "invoice_number": number,
            "invoice_date": "2026-11-03", "paper_total": 50 + int(number),
        })
        assert resp.status_code == 201, resp.text
        return resp.json()["invoice"]["id"]

    def test_shows_until_the_last_one_is_verified(self, client, admin, on):
        assert "purchases.to_verify" not in _kinds(client, admin)
        ids = [self._add(client, admin, number) for number in ("1", "2")]
        item = _item(client, admin, "purchases.to_verify")
        assert (item["count"], item["urgency"], item["day"]) == (2, "due", None)
        for invoice_id in ids:
            resp = client.put(
                f"/api/v2/catalog/invoices/{invoice_id}", headers=admin,
                json={"verify": True},
            )
            assert resp.status_code == 200, resp.text
        assert "purchases.to_verify" not in _kinds(client, admin)

    def test_only_to_a_person_who_may_verify(self, client, admin, on):
        from tests._modules import set_store_modules
        self._add(client, admin, "1")
        enters = {"purchases": {"create": True, "read": True, "update": True}}
        emp, token = make_employee_client(on, permissions=enters)
        assert "purchases.to_verify" not in _kinds(emp, _h(token))
        emp, token = make_employee_client(
            on, permissions={**enters, "purchases_verify": {"update": True}})
        assert "purchases.to_verify" in _kinds(emp, _h(token))
        set_store_modules(on, "module_price_book", enabled=False)
        assert "purchases.to_verify" not in _kinds(client, admin)
