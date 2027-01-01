"""Browser smoke tests for the SPA chrome layer (sidebar, sign-out,
critical buttons). Runs each visited page through real Chromium and
asserts no JS pageerror occurred — that's the gap that let both
PR #197 (owner avatar dropdown) and PR #198 (return-check +Payment
button) ship to production: the unit suite never executes JS.

These tests target the React SPA chrome at ``/app/*``. The topbar
exposes a circular avatar button (PR #577) — click to open a
dropdown with Settings / Notifications / Sign out. The dropdown
itself is rendered conditionally via React state, so the smoke
tests open it explicitly before asserting on the menu items.
"""
import re

import pytest

from tests.smoke.conftest import _login_via_form

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect


# Pages a store Admin opens every day, with the heading each one
# shows. The heading is what proves the page itself rendered: the
# "You don't have access" and "not found" screens throw no JS error,
# so checking for errors alone passed on both.
_ADMIN_SPA_ROUTES = [
    ("/app/dashboard", "Dashboard"),
    ("/app/transfers", "Transfers"),
    ("/app/return-checks", "Returned checks"),
    # The old batches page is a tab of Reconcile now.
    ("/app/batches", "Reconcile"),
    ("/app/daily", "MSB daily book"),
    ("/app/customers", "Customers"),
    # Retail's: a day's entry with its two tabs, and its P&L.
    ("/app/store-book", "Daily book"),
    ("/app/store-book/expenses", "Daily book"),
    ("/app/retail-pl", "Retail P&L"),
    ("/app/admin/audit-log", "Audit log"),
    ("/app/settings/profile", "Personal info"),
    ("/app/account/notifications", "Notifications"),
]


def _assert_healthy(page):
    """No uncaught JS error, and no API call refused or crashed."""
    assert not page.js_errors, f"{page.url} threw JS errors: {page.js_errors}"
    assert not page.api_errors, f"{page.url} had failed API calls: {page.api_errors}"


# ── Pages render with no uncaught JS errors ─────────────────────


@pytest.mark.parametrize("path, heading", _ADMIN_SPA_ROUTES)
def test_admin_page_loads_without_js_errors(admin_page, smoke_server, path, heading):
    admin_page.goto(smoke_server + path)
    # "Audit log" is read out as "Audit log More info" when the
    # heading carries an (i), so match how it starts.
    title = re.compile(rf"^{re.escape(heading)}\b")
    expect(admin_page.get_by_role("heading", name=title).first).to_be_visible()
    admin_page.wait_for_load_state("networkidle")
    _assert_healthy(admin_page)


# ── User-menu dropdown (avatar button → Settings / Sign out) ─────


def _open_user_menu(page):
    """Click the avatar button in the topbar to open the dropdown.

    The button carries an ``aria-label`` of ``User menu for <user>``
    set by ``UserMenu.tsx`` — that's the stable selector across
    role flavors."""
    avatar = page.locator("button[aria-label^='User menu for']").first
    avatar.click()


def test_admin_user_menu_dropdown_opens(admin_page, smoke_server):
    """Click the topbar avatar → Settings / Notifications / Sign out
    items appear. PR #577 restored this dropdown after the SPA
    migration dropped it. Without it, users had no entry into the
    per-user account screens."""
    admin_page.goto(smoke_server + "/app/dashboard")
    admin_page.wait_for_load_state("networkidle")
    _open_user_menu(admin_page)
    # menuitem role covers both the <Link>s (Settings / Notifications)
    # and the <button> (Sign out) — they all share that semantic role.
    expect(admin_page.get_by_role("menuitem", name="Settings").first).to_be_visible()
    expect(admin_page.get_by_role("menuitem", name="Notifications").first).to_be_visible()
    expect(admin_page.get_by_role("menuitem", name="Sign out").first).to_be_visible()
    _assert_healthy(admin_page)


# ── Critical entry-point: +New Transfer ─────────────────────────


def test_new_transfer_button_reachable(admin_page, smoke_server):
    """The +New Transfer entry point must always be live. If the
    sidebar nav breaks (CSS regression, JS error, missing route),
    cashiers can't log work."""
    admin_page.goto(smoke_server + "/app/transfers")
    admin_page.locator("a[href='/app/transfers/new']").first.click()
    admin_page.wait_for_url("**/app/transfers/new")
    # The form must render its sender section and its Save button.
    expect(admin_page.get_by_role("heading", name="Sender", exact=True)).to_be_visible()
    expect(admin_page.get_by_role("button", name="Save transfer")).to_be_visible()
    _assert_healthy(admin_page)


# ── Return checks: a row opens its check ──────────────


def test_return_check_row_opens_the_check(admin_page, smoke_server):
    """A click on a returned check's row opens it, with its "Record
    payment" button. If that breaks, cashiers lose the only way from
    the list to the check.

    Seeds one return check first so the table renders at least one
    row."""
    from datetime import date as _date

    from api.Modules.ReturnChecks.Models import ReturnCheck
    from tests._app import db, db_session
    from api.Modules.Tenancy.Models import Store

    with db_session():
        store = db.session.query(Store).filter_by(slug="test-store").first()
        rc = ReturnCheck(
            store_id=store.id,
            bounced_on=_date.today(),
            customer_name="Smoke Test Co",
            check_number="SMK-1",
            payer_bank="Smoke Bank",
            amount=150.0,
            status="pending",
        )
        db.session.add(rc)
        db.session.commit()
        rc_id = rc.id

    admin_page.goto(smoke_server + "/app/return-checks")
    admin_page.wait_for_load_state("networkidle")
    # The whole row opens the check.
    admin_page.get_by_role("cell", name="Smoke Test Co").first.click()
    admin_page.wait_for_url(f"**/return-checks/{rc_id}/edit")
    expect(admin_page.get_by_role("heading", name=f"Returned check #{rc_id}")).to_be_visible()
    # Record-payment form is the partial-pay UI added in PR #576.
    # The "Record payment" button is the discoverable affordance.
    expect(admin_page.get_by_role("button", name="Record payment").first).to_be_visible()
    _assert_healthy(admin_page)


# ── A purchase invoice: an item's boxes stand in one row ─────


# For every line of the list: where its boxes begin, and what of it is
# outside of it or cut.
_INVOICE_LINES = """() => [...document.querySelectorAll('li[data-line]')].map((li) => {
  const edge = li.getBoundingClientRect();
  const tops = [...li.querySelectorAll('.ds-money, select, input[inputmode=numeric]')]
    .map((el) => el.getBoundingClientRect()).map((r) => r.top + r.height / 2).sort((a, b) => a - b);
  return {
    // A name on two lines (another font) is no row of its own.
    rows: tops.filter((top, i) => i === 0 || top - tops[i - 1] > 30).length,
    outside: [...li.querySelectorAll('*')].map((el) => el.getBoundingClientRect())
      .filter((r) => r.width > 1 && (r.right > edge.right + 1 || r.left < edge.left - 1)).length,
    cut: [...li.querySelectorAll('input[inputmode]')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1).length,
  };
})"""


def test_an_invoice_lines_boxes_stand_in_one_row(admin_page, smoke_server):
    """Owner, 2027-01-01: one row, each box as wide as what goes in it.
    Only a real browser knows where a box stands."""
    def send(path, body):
        answer = admin_page.request.post(f"{smoke_server}/api/v2/catalog{path}", data=body)
        assert answer.ok, answer.text()
        return answer.json()

    vendor = send("/vendors", {"name": "Smoke Wholesale"})["vendor"]["id"]
    item = send("/items", {
        "pos_code": "012345678905", "name": "Cola 20 oz bottle", "price": 2.29,
        "cost": 1.5, "case_size": 24, "case_cost": 36,
    })["item"]["id"]
    goods = {"quantity": 1200, "buy_unit": "case", "units_per_case": 24,
             "unit_cost": 38.4, "discount": 1.2}
    invoice = send("/invoices", {
        "vendor_id": vendor, "invoice_number": "SMK-1", "invoice_date": "2026-12-30",
        "lines": [
            {"item_id": item, **goods},
            {"item_id": item, "quantity": 12.25, "buy_unit": "each", "unit_cost": 1.6},
            {"item_id": None, "new_code": "049000000443", "description": "Gum", **goods},
        ],
    })["invoice"]["id"]

    admin_page.goto(f"{smoke_server}/app/purchase-invoices/{invoice}")
    expect(admin_page.get_by_label("Cola 20 oz bottle: Margin %").first).to_be_visible()
    for language in ("en", "es"):
        admin_page.evaluate("(to) => localStorage.setItem('dinerobook.language', to)", language)
        admin_page.reload()
        expect(admin_page.locator("html")).to_have_attribute("lang", language)
        expect(admin_page.locator("li[data-line]")).to_have_count(3)
        admin_page.evaluate("() => document.fonts.ready.then(() => true)")
        # Tall: a line out of sight is not laid out. The widest phone row
        # holds two boxes, a tablet's four; a new item has its department.
        for width, rows in [(1920, [1, 1, 1]), (1366, [1, 1, 1]), (1100, [1, 1, 2]),
                            (768, [2, 2, 3]), (375, [4, 4, 5])]:
            admin_page.set_viewport_size({"width": width, "height": 2600})
            assert admin_page.evaluate(_INVOICE_LINES) == [
                {"rows": n, "outside": 0, "cut": 0} for n in rows], f"{language}, {width} wide"
    _assert_healthy(admin_page)


# ── Customer directory: search-box debounce + live results ─────


def test_customers_search_finds_seeded_row(admin_page, smoke_server):
    """The customers page is a live-search surface — type two
    characters and matching rows appear. Backlog gap: nothing in
    the smoke layer verifies this path, and the entry-point is
    used by cashiers dozens of times a day.

    Seeds one customer first so a search has something to match.
    The search debounces 300ms (CLAUDE.md "Table search UX"), so
    the test fills the input and waits for the search to reach the
    URL rather than asserting immediately.
    """
    from api.Modules.Customers.Models import Customer
    from api.Modules.Tenancy.Models import Store
    from tests._app import db, db_session

    with db_session():
        store = db.session.query(Store).filter_by(slug="test-store").first()
        # Idempotent: skip if a prior smoke test already seeded.
        existing = db.session.query(Customer).filter_by(
            store_id=store.id, full_name="Smoke Customer LLC",
        ).first()
        if existing is None:
            db.session.add(Customer(
                store_id=store.id,
                full_name="Smoke Customer LLC",
                phone_country="+1",
                phone_number="5551234567",
                address="123 Test St",
            ))
            db.session.commit()

    admin_page.goto(smoke_server + "/app/customers")
    admin_page.wait_for_load_state("networkidle")
    # The search input is type=search — the live-search pattern
    # uses that across every list page (CLAUDE.md "Table search
    # UX").
    search = admin_page.locator("input[type='search']").first
    search.fill("Smoke")
    # The search reached the URL (after the 300ms debounce), and the
    # result row renders the seeded full_name verbatim.
    admin_page.wait_for_url("**/customers?*Smoke*")
    expect(admin_page.get_by_text("Smoke Customer LLC").first).to_be_visible()
    _assert_healthy(admin_page)


# ── Admin subscription: page renders without crash ─────────────


def test_admin_subscription_page_loads(admin_page, smoke_server):
    """``/app/admin/subscription`` is the billing / plan-management
    surface and a frequent operator destination. The page does a
    Stripe-summary API call on mount; we only assert that the
    page renders without JS errors (the demo store starts in
    trial state, so the "Choose a Plan" CTA is the entry point
    we lock in)."""
    admin_page.goto(smoke_server + "/app/admin/subscription")
    admin_page.wait_for_load_state("networkidle")
    # PageHeader's title is the canonical "did the page render"
    # marker.
    expect(admin_page.get_by_role("heading", name="Store settings", exact=True)).to_be_visible()
    # On a trial store, the "Choose a Plan" link is the visible
    # CTA. The link target may be ``/subscribe`` or a Stripe
    # portal URL depending on plan state — assert by role rather
    # than href so the test isn't tied to a specific plan flow.
    cta = admin_page.get_by_role("link", name=re_choose())
    expect(cta.first).to_be_visible()
    _assert_healthy(admin_page)


def re_choose():
    """Helper — Playwright's ``get_by_role`` accepts a regex via
    ``re.compile``. Matches the "Choose a Plan" CTA whether the
    plan is trial / inactive / paid."""
    return re.compile(r"Choose|Change.*plan", re.IGNORECASE)


# ── Forgot-password: form renders + accepts a username ─────────


def test_forgot_password_form_submits(page, smoke_server):
    """Logged-out flow: a user lands on /app/login, taps "Forgot
    password?", submits their email, and gets the
    "Check your email" generic response (regardless of whether the
    account exists — CLAUDE.md invariant #10).

    This is the only test in the smoke layer that drives a
    *logged-out* flow. Uses the raw ``page`` fixture (not the
    pre-logged-in ``admin_page``)."""
    page.goto(smoke_server + "/app/forgot-password")
    page.wait_for_load_state("networkidle")
    page.locator("input[type='email']").fill("admin@test.com")
    page.click("button[type='submit']")
    # Invariant #10: the same message whether or not the account exists.
    expect(page.get_by_text("Check your email", exact=False).first).to_be_visible()
    _assert_healthy(page)


# ── A finger opens what a mouse opens ───────────────────────────


def test_new_button_opens_with_a_tap(phone_page, smoke_server):
    """The menu lies over its button. On a phone the click of the very
    tap that opened it landed on the menu's top row and closed it again
    (owner, 2027-01-01)."""
    _login_via_form(phone_page, smoke_server, "admin@test.com", "testpass123!")
    menu = phone_page.get_by_role("menu")
    phone_page.get_by_role("button", name="New", exact=True).tap()
    expect(menu).to_be_visible()
    phone_page.wait_for_timeout(500)
    expect(menu).to_be_visible()
    menu.get_by_role("menuitem", name="Close").tap()
    expect(menu).to_be_hidden()

    phone_page.get_by_role("button", name="New", exact=True).tap()
    menu.get_by_role("menuitem", name="New transfer").tap()
    phone_page.wait_for_url("**/app/transfers/new")
    _assert_healthy(phone_page)


def test_new_menu_covers_its_button_on_a_phone(phone_page, smoke_server):
    """It opens out of the button and closes back into it: the button's
    place in the menu is measured (owner, 2027-01-01, it closed beside
    it)."""
    _login_via_form(phone_page, smoke_server, "admin@test.com", "testpass123!")
    button = phone_page.get_by_role("button", name="New", exact=True)
    was = button.bounding_box()
    button.tap()
    menu = phone_page.get_by_role("menu")
    expect(menu).to_be_visible()
    from_left, from_right = menu.evaluate(
        "m => ['--from-left', '--from-right'].map((v) => parseFloat(m.style.getPropertyValue(v)))"
    )
    box = menu.bounding_box()
    assert abs(box["x"] + from_left - was["x"]) <= 1
    assert abs(box["x"] + box["width"] - from_right - was["x"] - was["width"]) <= 1


def test_a_tap_beside_a_panel_only_closes_it(phone_page, smoke_server):
    """It opened the card under the finger too."""
    _login_via_form(phone_page, smoke_server, "admin@test.com", "testpass123!")
    phone_page.get_by_test_id("notification-bell").tap()
    panel = phone_page.get_by_role("dialog", name="Notifications")
    expect(panel).to_be_visible()
    was = phone_page.url
    phone_page.touchscreen.tap(195, 780)
    expect(panel).to_be_hidden()
    assert phone_page.url == was
    _assert_healthy(phone_page)
