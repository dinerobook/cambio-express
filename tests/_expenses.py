"""Test helpers: a shop's Expenses tab and its names, driven through the
routes the way the page does."""
from __future__ import annotations

from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests._unique import unique
from tests.conftest import login_admin

EXPENSES = "/api/v2/expenses"
NAMES = f"{EXPENSES}/categories"
STARTING = f"{EXPENSES}/starting-categories"
PL = "/api/v2/retail-pl"
NOV = "from=2026-11-01&to=2026-11-30"


def new_shop(business: str = "cstore", timezone: str | None = None) -> int:
    """A store as sign-up leaves it, with its Admin: no switch touched, no
    names, and no timezone unless one is given."""
    from api.Modules.Tenancy.Models import Store, User
    slug = f"shop-{unique()}"
    with db_session():
        store = Store(
            name=slug, slug=slug, email=f"{slug}@x.com", plan="basic",
            business_type=business, timezone=timezone or "",
        )
        db.session.add(store)
        db.session.flush()
        admin = User(
            store_id=store.id, username=f"{slug}@x.com", full_name="Admin",
            role="admin",
        )
        admin.set_password("testpass123!")
        db.session.add(admin)
        db.session.commit()
        return int(store.id)


class Page:
    """One signed-in person's Expenses tab and its names."""

    def __init__(self, client, store_id: int, token: str | None = None):
        self.client, self.store_id = client, store_id
        self.headers = {
            "Authorization": f"Bearer {token or login_admin(client, store_id)}",
        }

    def _call(self, method: str, url: str, **kw):
        return getattr(self.client, method)(url, headers=self.headers, **kw)

    # ── The tab ──
    def month(self, month: str = "2026-11"):
        answer = self._call("get", f"{EXPENSES}?month={month}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    def rows(self, month: str = "2026-11"):
        return self.month(month)["rows"]

    def add(self, slug: str = "", cents: int = 120_000, **said):
        return self._call("post", EXPENSES, json={
            "section": "expense", "day": "2026-11-05", "slug": slug,
            "amount_cents": cents, "paid_by": "check", **said,
        })

    def change(self, row: dict, **said):
        """Save a row as its popup would, with ``said`` changed."""
        body = {
            key: row[key] for key in
            ("section", "day", "slug", "amount_cents", "paid_by", "note", "version")
        }
        return self._call("put", f"{EXPENSES}/{row['id']}", json={**body, **said})

    def delete(self, entry_id: int):
        return self._call("delete", f"{EXPENSES}/{entry_id}")

    # ── The names ──
    def names(self):
        answer = self._call("get", NAMES)
        assert answer.status_code == 200, answer.text
        return answer.json()["rows"]

    def name(self, text: str, section: str = "expense") -> str:
        """Add one; its slug."""
        answer = self.add_name(text, section)
        assert answer.status_code == 201, answer.text
        return next(
            r["slug"] for r in self.names()
            if r["name"].lower() == text.lower())

    def add_name(self, text: str, section: str = "expense"):
        return self._call("post", NAMES, json={"name": text, "section": section})

    def rename(self, slug: str, text: str):
        return self._call("put", f"{NAMES}/{slug[4:]}", json={"name": text})

    def delete_name(self, slug: str):
        return self._call("delete", f"{NAMES}/{slug[4:]}")

    def may_delete(self) -> "Page":
        """The two Delete boxes on for the store's Admin."""
        give_admin_boxes(
            self.store_id, "expenses.delete", "expense_categories.delete")
        return self

    # ── What it comes to ──
    def pl(self, dates: str = NOV):
        answer = self._call("get", f"{PL}?{dates}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    def bank_names(self) -> dict[str, dict[str, str]]:
        """What Reconcile offers: group → slug → name."""
        answer = self._call("get", "/api/v2/bank/categories")
        assert answer.status_code == 200, answer.text
        return {
            g["label"]: {o["slug"]: o["label"] for o in g["options"]}
            for g in answer.json()["groups"]
        }


def lines(statement: dict, part: str) -> dict[tuple[str, str], int]:
    """(source, what the page calls it) → cents."""
    return {
        (x["source"], x["name"] or x["key"]): x["amount_cents"]
        for x in statement[part]
    }


def why(statement: dict) -> dict[tuple[str, str], int]:
    return {
        (x["name"] or x["key"], x["reason"]): x["amount_cents"]
        for x in statement["left_out"]
    }
