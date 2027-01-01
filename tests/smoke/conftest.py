"""Smoke-test infrastructure: a real HTTP server + Playwright.

The unit/integration suite uses ``starlette.testclient.TestClient``
sitting on the ASGI app, which never executes JavaScript — that's
how silent JS errors in chrome (e.g. owner avatar dropdown wiring
missing the `.is-open` class toggle, search.js loading deferred
while inline scripts depended on it synchronously) shipped to
production. This layer fills the gap by spinning up a real uvicorn
server on top of ``asgi.asgi_app`` and driving it through a
headless Chromium so any uncaught JS error fails a test.

Design choices:
- Session-scoped server. Cheap to start once, expensive to start per
  test. Tests must not mutate state in ways that break other tests
  (or they should reset within the test).
- Tempfile-based SQLite (NOT in-memory). The threaded server has its
  own connection pool; in-memory SQLite scopes to one connection.
- Browser is also session-scoped. Per-test contexts give isolation.
- The unit-suite conftest's autouse `clean_db` is overridden here
  with a no-op so it doesn't truncate the smoke DB between tests.
- Smoke tests skip themselves if Playwright's Chromium isn't
  installed — they're a strict superset, not a hard requirement.

Run only the smoke layer: `pytest tests/smoke/`
Run everything else:     `pytest tests/ --ignore=tests/smoke`
"""
import socket
import threading
import time

import pytest
from tests._app import db, db_session


# ── Skip the whole module if Playwright/Chromium aren't installed ──
# Treat the smoke layer as opt-in: not every dev environment has the
# browser binaries, and the unit suite must keep working without them.
playwright_module = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright_module.sync_playwright


# ── Override the parent conftest's clean_db autouse fixture ────────
# The unit suite recreates the schema before every test; we want one
# stable DB for the entire smoke session so a real HTTP server can
# share state with the test driver.
@pytest.fixture(autouse=True)
def clean_db():
    yield


def _free_port():
    """Bind+release to discover a free TCP port — avoids a hardcoded
    port collision when the suite runs alongside dev servers."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _bind_everything_to(engine):
    """Point the app and the test shim at ``engine``.

    The parent conftest imports the app, which builds the engine from
    ``sqlite:///:memory:`` before any fixture runs, so changing
    ``DATABASE_URL`` here is too late. That database is one connection
    shared by every thread: fine for the unit suite, but a real server
    answering several requests at once trips over it, and an Admin's
    pages came back as 403 and 404."""
    from api.Core.Database import session as core_session
    from api.Core.Permissions import _reset_enforcer
    from tests import _app

    db.session.remove()
    core_session._engine = engine
    core_session._session_factory = None
    _app._engine = engine
    _app._Session.configure(bind=engine)
    type(db).engine = engine
    _reset_enforcer()


@pytest.fixture(scope="session")
def smoke_server(tmp_path_factory):
    """Boot uvicorn in a daemon thread bound to a tempfile SQLite.
    Yields a base URL for Playwright to point at; shuts the server
    down when the session ends and hands the unit suite its own
    database back."""
    import uvicorn
    from sqlalchemy import create_engine

    from api.Core.Permissions import seed_defaults
    from api.Modules.Billing.Models import StoreFeatureOverride
    from api.Modules.Tenancy.Models import Store
    from tests.conftest import seed_test_data

    db_path = tmp_path_factory.mktemp("smoke") / "smoke.db"
    unit_engine = db.engine
    smoke_engine = create_engine(
        f"sqlite:///{db_path}", future=True,
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    _bind_everything_to(smoke_engine)
    with db_session():
        db.create_all()
        # Permissions first: they build their own table over a second
        # connection, which SQLite refuses while a seed is uncommitted.
        seed_defaults()
        # Then the same fixture data the unit conftest creates, so
        # our test logins match what the rest of the suite expects.
        seed_test_data()
        # A money services store by its kind. Retail is switched on
        # beside it, so Retail's pages load in a real browser too.
        store = db.session.query(Store).filter_by(slug="test-store").one()
        for module in ("module_day_close", "module_price_book"):
            db.session.add(StoreFeatureOverride(
                store_id=store.id, flag_key=module, enabled=True,
            ))
        db.session.commit()

    from asgi import asgi_app
    port = _free_port()
    config = uvicorn.Config(
        asgi_app, host="127.0.0.1", port=port,
        log_level="warning", lifespan="off",
    )
    srv = uvicorn.Server(config)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    # Spin until the port responds — uvicorn returns before the
    # listener is fully ready, and Playwright fails fast.
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    t.join(timeout=5)
    _bind_everything_to(unit_engine)
    smoke_engine.dispose()


@pytest.fixture(scope="session")
def playwright_session():
    """One Playwright instance per session — starting/stopping it
    has real cost and there's nothing per-test about it."""
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(playwright_session):
    """Chromium launched once. Use the `page` fixture for per-test
    isolation — it gives each test a fresh BrowserContext."""
    # Honor PLAYWRIGHT_BROWSERS_PATH if the env set it (the chromium
    # in this dev image lives under /opt/pw-browsers/, not the default
    # ~/.cache location). Playwright reads the env var natively.
    b = playwright_session.chromium.launch(headless=True, args=[
        "--no-sandbox", "--disable-dev-shm-usage",
    ])
    yield b
    b.close()


@pytest.fixture
def page(browser):
    """Per-test page in an isolated BrowserContext (cookies / storage
    don't leak between tests). Captures real JS pageerror events so
    the test body can `assert not js_errors` to fail on silent
    failures.

    `console.error` is intentionally NOT captured: external CDNs
    (jsDelivr fonts, flag-icons CSS) flood that channel with cert /
    network failures in sandboxed test environments, and those
    aren't bugs in our code. `pageerror` only fires for genuine
    uncaught JS exceptions, which is what we care about."""
    yield from _watched_page(browser.new_context())


@pytest.fixture
def phone_page(browser):
    """`page` on a phone, for what a finger does (`.tap()`): a tap's
    click lands where the finger WAS, on whatever lies there by then."""
    yield from _watched_page(browser.new_context(
        viewport={"width": 390, "height": 800}, has_touch=True, is_mobile=True,
    ))


def _watched_page(ctx):
    ctx.set_default_timeout(15_000)
    p = ctx.new_page()
    js_errors = []
    p.on("pageerror", lambda e: js_errors.append(str(e)))
    p.js_errors = js_errors  # Tests read this directly.
    # Any API call the server refused or crashed on.
    api_errors = []
    p.on("response", lambda r: api_errors.append(f"{r.status} {r.url}")
         if "/api/v2/" in r.url and r.status >= 400 else None)
    p.api_errors = api_errors
    yield p
    ctx.close()


def _login_via_form(page, base_url, username, password):
    """Sign in the way a person does: by the labels on the form."""
    page.goto(f"{base_url}/app/login")
    page.locator("input[autocomplete='username']").fill(username)
    page.locator("input[type='password']").fill(password)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url("**/app/dashboard")
    page.wait_for_load_state("networkidle")


@pytest.fixture
def admin_page(page, smoke_server):
    """A `page` already signed in as the seeded test admin."""
    _login_via_form(page, smoke_server,
                     username="admin@test.com",
                     password="testpass123!")
    return page


