import os
from api.Core.Clock import utc_now
# Set test database BEFORE importing app so SQLAlchemy uses it
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-ci")
os.environ.setdefault("STRIPE_SECRET_KEY", "sk_test_fake_key")
os.environ.setdefault("STRIPE_BASIC_PRICE_ID", "price_basic_test")
os.environ.setdefault("STRIPE_PRO_PRICE_ID", "price_pro_test")
os.environ.setdefault("STRIPE_WEBHOOK_SECRET", "whsec_test_secret")
# Disable rate limiting in tests — the in-memory bucket persists
# across tests in a single session, so the second test that calls
# /login would 429 instantly. Tests that exercise the limiter
# itself spawn a subprocess with the env var flipped on (see
# tests/test_rate_limiting.py). Force-set (not setdefault) so a
# stray RATELIMIT_ENABLED=1 in the shell can't break CI.
os.environ["RATELIMIT_ENABLED"] = "0"
# The Admin follows the store's modules; a test that switches one
# reads the change at once (api/Core/Permissions/admin_modules.py).
os.environ["ADMIN_MODULES_CACHE_SECONDS"] = "0"

import pytest
from datetime import date, timedelta

# Speed up the test suite by downgrading password hashing to a
# single PBKDF2 iteration. Production uses the default scrypt cost
# (matches werkzeug 3.x) — deliberately slow to defeat brute force
# — but tests don't need that. Before this hook the suite spent
# roughly 12s inside set_password calls alone. MUST run before
# ``from tests._app import …`` because the Tenancy model binds
# ``generate_password_hash`` at import time.
import api.Core.PasswordHash as _ph
_ORIG_HASH = _ph.generate_password_hash
_ph.generate_password_hash = lambda pw, method="pbkdf2:sha256:1", salt_length=8: (
    _ORIG_HASH(pw, method=method, salt_length=salt_length)
)

from tests._app import db, db_session


# ─────────────────────────────────────────────────────────────
# ``--shard N/TOTAL``: CI runs the suite in several jobs at once
# (tests/_shards.py). Without the option every test runs.
# ─────────────────────────────────────────────────────────────

def pytest_addoption(parser):
    parser.addoption("--shard", default=None, metavar="N/TOTAL",
                     help="run only this share of the suite")
    parser.addoption("--shard-report", default=None, metavar="FILE",
                     help="write what this share collected and ran")


def pytest_collection_modifyitems(config, items):
    if not config.getoption("--shard"):
        return
    import json
    from collections import Counter
    from pathlib import Path

    from tests._shards import parse_shard, select
    try:
        index, total = parse_shard(config.getoption("--shard"))
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from None
    files = [item.nodeid.split("::", 1)[0] for item in items]
    keep = select(files, index, total)
    if config.getoption("--shard-report"):
        Path(config.getoption("--shard-report")).write_text(json.dumps({
            "index": index, "total": total,
            "collected": Counter(files),
            "selected": Counter(f for f, mine in zip(files, keep) if mine),
        }))
    config.hook.pytest_deselected(
        items=[item for item, mine in zip(items, keep) if not mine])
    items[:] = [item for item, mine in zip(items, keep) if mine]



# ─────────────────────────────────────────────────────────────
# Flask-compatible test client backed by Starlette's TestClient
#
# Production runs every request through ``asgi.py``'s top-level
# ASGI router (FastAPI / SPA / PublicRoutes / cutover / Flask
# fallback). Tests now do too — via Starlette's TestClient sitting
# on the same ``asgi_app``. The wrapper exposes a Flask-test-client-
# compatible surface (``.get/post/...``, ``.get_json()``,
# ``.get_data()``, ``.mimetype``) so test files don't need to
# change to switch transports.
#
# What's gone: the WSGI bridges that used to translate ``/api/v2``,
# ``/app``, PublicRoutes, and cutover into Flask test_client. The
# new client speaks ASGI natively; no a2wsgi in the request path.
from starlette.testclient import TestClient as _StarletteTestClient  # noqa: E402


class AsgiTestResponse:
    """Flask-test-client-compatible response wrapping httpx's response.

    Tests authored for Flask's ``test_client()`` use a small but
    distinctive surface (``.get_json()``, ``.get_data(as_text=...)``,
    ``.mimetype``, ``.status_code``). Mirror it so the migration to
    httpx + ASGITransport is invisible at the call sites.
    """

    __slots__ = ("_resp",)

    def __init__(self, httpx_resp):
        self._resp = httpx_resp

    @property
    def status_code(self) -> int:
        return self._resp.status_code

    @property
    def headers(self):
        return self._resp.headers

    @property
    def text(self) -> str:
        return self._resp.text

    @property
    def data(self) -> bytes:
        return self._resp.content

    @property
    def content(self) -> bytes:
        return self._resp.content

    @property
    def mimetype(self) -> str:
        ct = self._resp.headers.get("content-type", "")
        return ct.split(";", 1)[0].strip()

    @property
    def is_json(self) -> bool:
        return self.mimetype == "application/json"

    def get_data(self, as_text: bool = False):
        return self._resp.text if as_text else self._resp.content

    def get_json(self):
        try:
            return self._resp.json()
        except Exception:
            return None

    def json(self):
        return self._resp.json()


# Single, session-scoped Starlette TestClient that drives the
# production ASGI app. Spun up at import time so its anyio portal
# + lifespan setup happen once; tests share it through the
# ``AsgiTestClient`` wrapper below.
from asgi import asgi_app as _asgi_app  # noqa: E402

_starlette_client = _StarletteTestClient(_asgi_app)
_starlette_client.__enter__()  # spin up the portal + lifespan


def _check_response_contract(method: str, path: str, resp) -> None:
    """Fail the test when a JSON answer doesn't match the shape its
    route documents (``tests/_response_contract.py``)."""
    route_path = path.split("?", 1)[0]
    if not route_path.startswith("/api/v2/"):
        return
    if "application/json" not in resp.headers.get("content-type", ""):
        return
    from api.main import api_app
    from tests._response_contract import check
    try:
        body = resp.json()
    except ValueError:
        return
    errors = check(api_app, method.upper(), route_path[len("/api/v2"):],
                   resp.status_code, body)
    assert not errors, (
        f"{method.upper()} {route_path} answered a shape its documented "
        "model doesn't match:\n  " + "\n  ".join(errors)
    )


class AsgiTestClient:
    """Flask-test-client-compatible client that runs requests
    through the production ``asgi:asgi_app``.

    Surface kept intentionally narrow — only the methods + kwargs
    historical tests use:

      * ``get`` / ``post`` / ``put`` / ``patch`` / ``delete`` / ``head``
        / ``options``
      * ``headers`` dict, ``json`` body, ``data`` form body, raw
        ``content`` body
      * ``follow_redirects`` (Flask flag name; mapped to httpx's
        ``follow_redirects``)
      * ``query_string`` (Flask flag; appended to the path)

    Tests that need a JWT use the ``login_*`` helpers further down.
    Tests that need to scope ORM access import ``db_session`` from
    ``tests._app``.
    """

    def _request(self, method: str, path: str, *,
                 headers=None, json=None, data=None, content=None,
                 follow_redirects: bool = False,
                 query_string=None, **_extra):
        if query_string:
            if isinstance(query_string, dict):
                from urllib.parse import urlencode
                qs = urlencode(query_string, doseq=True)
            else:
                qs = str(query_string)
            sep = "&" if "?" in path else "?"
            path = f"{path}{sep}{qs}"
        kwargs = {"headers": headers, "follow_redirects": follow_redirects}
        if json is not None:
            kwargs["json"] = json
        if data is not None:
            # httpx splits the Flask-style ``data=`` kwarg into two:
            # ``data=<dict>`` for form-encoded fields, ``content=
            # <bytes|str>`` for a raw body.  Passing raw bytes through
            # ``data=`` works but emits a DeprecationWarning ("Use
            # `content=<...>` to upload raw bytes/text content") on
            # every call.  Coerce here so test sites can keep using
            # the Flask-ish vocabulary without polluting CI logs.
            if isinstance(data, (bytes, bytearray, str)):
                kwargs["content"] = data
            else:
                kwargs["data"] = data
        if content is not None:
            kwargs["content"] = content
        resp = _starlette_client.request(method, path, **kwargs)
        _check_response_contract(method, path, resp)
        return AsgiTestResponse(resp)

    def get(self, path, **kwargs):
        return self._request("GET", path, **kwargs)

    def post(self, path, **kwargs):
        return self._request("POST", path, **kwargs)

    def put(self, path, **kwargs):
        return self._request("PUT", path, **kwargs)

    def patch(self, path, **kwargs):
        return self._request("PATCH", path, **kwargs)

    def delete(self, path, **kwargs):
        return self._request("DELETE", path, **kwargs)

    def head(self, path, **kwargs):
        return self._request("HEAD", path, **kwargs)

    def options(self, path, **kwargs):
        return self._request("OPTIONS", path, **kwargs)


# Stable TOTP secret for the seeded superadmin so test helpers can
# compute current codes deterministically via `pyotp.TOTP().now()`.
# Picked once at module import; never rotated within a session.
import pyotp as _pyotp
SUPERADMIN_TOTP_SECRET = _pyotp.random_base32()


def login_superadmin(client) -> str:
    """Log in as the seeded superadmin and return the access token.
    Wraps the two-step SPA flow (password → TOTP exchange) so tests
    don't have to repeat the `pyotp.TOTP(secret).now()` boilerplate.
    Returns the bearer JWT ready for `Authorization: Bearer <…>`."""
    pending = client.post(
        "/api/v2/auth/login",
        json={
            "username": "superadmin",
            "password": "super2025!",
            "store_id": None,
        },
    ).get_json()["pending_token"]
    code = _pyotp.TOTP(SUPERADMIN_TOTP_SECRET).now()
    return client.post(
        "/api/v2/auth/login/totp",
        json={"pending_token": pending, "code": code},
    ).get_json()["access_token"]


def login_admin(client, store_id: int) -> str:
    """Log in as the seeded admin@test.com user (or whatever admin
    exists on `store_id`) and return the JWT."""
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = (
            User.query
            .filter_by(store_id=store_id, role="admin")
            .first()
        )
        assert u is not None, (
            f"No admin user on store_id={store_id} — did seed run?"
        )
        username = u.username
    return client.post(
        "/api/v2/auth/login",
        json={
            "username": username, "password": "testpass123!",
            "store_id": store_id,
        },
    ).get_json()["access_token"]


def login_employee(client, store_id: int, username: str,
                   password: str = "x") -> str:
    """Log in as an employee user already seeded by the caller."""
    return client.post(
        "/api/v2/auth/login",
        json={"username": username, "password": password,
              "store_id": store_id},
    ).get_json()["access_token"]


def seed_test_data():
    from api.Modules.Tenancy.Models import Store, User
    from api.Modules.TVDisplay.Services.seed import seed_catalogs
    from tests._app import db
    # TV-display catalogs (companies + banks) are seeded by init_db
    # in production but the test fixture drop_all/create_all cycle
    # resets every table — we rebuild them here so picker UI tests
    # see the same canonical 12 + 34 entries production does.
    seed_catalogs(db.session)
    # The retail department types a live database got from its
    # migration (d5f1b8c3a7e9); the tests build tables without one.
    from api.Modules.DayClose.Services.department_types import seed_default_types
    seed_default_types(db.session)
    if not db.session.query(User).filter_by(username="superadmin", store_id=None).first():
        # Pre-enrol the seeded superadmin so SPA login returns a real
        # access_token directly via the TOTP exchange step. The flow
        # is: POST /auth/login with creds → pending_token → POST
        # /auth/login/totp with `pyotp.TOTP(SUPERADMIN_TOTP_SECRET).now()`
        # → access_token. Tests use the `login_superadmin(client)`
        # helper below to wrap that two-step exchange. See CLAUDE.md
        # invariant #13 — production superadmins MUST be enrolled.
        sa = User(username="superadmin", full_name="Platform Owner",
                  role="superadmin", store_id=None,
                  totp_secret=SUPERADMIN_TOTP_SECRET,
                  totp_enrolled_at=utc_now())
        sa.set_password("super2025!")
        db.session.add(sa)
    if not db.session.query(Store).filter_by(slug="test-store").first():
        s = Store(name="Test Store", slug="test-store",
                  email="admin@test.com", plan="trial")
        # trial columns added in Task 2 — set them if available
        if hasattr(Store, "trial_ends_at"):
            s.trial_ends_at = utc_now() + timedelta(days=7)
        if hasattr(Store, "grace_ends_at"):
            s.grace_ends_at = utc_now() + timedelta(days=11)
        db.session.add(s)
        db.session.flush()
        a = User(store_id=s.id, username="admin@test.com",
                 full_name="Test Admin", role="admin")
        a.set_password("testpass123!")
        db.session.add(a)
        # Every store starts with its Employee and Accountant roles
        # (Admin Services/starter_roles.py), the test store too.
        from api.Modules.Admin.Services.starter_roles import seed_starter_roles
        seed_starter_roles(db.session, int(s.id))
    db.session.commit()


@pytest.fixture(autouse=True)
def clean_db():
    # The session-scoped Starlette TestClient carries cookies across
    # tests by default. After PR #559 added httpOnly access-token
    # cookies, a test that logs in leaves a valid auth cookie on the
    # jar — any subsequent "expects 401" test would then pass with
    # 200. Clear cookies between tests so the unauthenticated state
    # is the default.
    _starlette_client.cookies.clear()
    # What this process noted of a store id is of the last test's store.
    from api.Modules.PosImport.Services import agent as _agent
    _agent._REFUSED.clear()
    with db_session():
        # Drop the thread-local scoped session before drop_all so
        # the schema reset doesn't fight a connection still bound
        # to the previous test's transactions.
        db.session.remove()
        db.drop_all()
        db.create_all()
        seed_test_data()
        # Retry-once guard against a teardown that races the seed —
        # cheap, deterministic, makes CI flake-free.
        from api.Modules.Tenancy.Models import Store
        if db.session.query(Store).filter_by(slug="test-store").first() is None:
            db.session.remove()
            db.drop_all()
            db.create_all()
            seed_test_data()
        try:
            from api.Core.Permissions import (
                _reset_enforcer, _get_enforcer, seed_defaults,
            )
            _reset_enforcer()
            e = _get_enforcer()
            e.clear_policy()
            e.save_policy()
            seed_defaults()
        except Exception:
            pass
        yield
        db.session.remove()
        try:
            from api.Core.Permissions import _reset_enforcer as _re
            _re()
        except Exception:
            pass


@pytest.fixture
def client():
    return AsgiTestClient()


@pytest.fixture
def logged_in_client():
    """Drop-in for the legacy fixture — returns an
    ``AsgiTestClient``. The SPA-cutover redirects every test
    using this fixture asserts on are unauthenticated, so no
    real login is needed. Tests that need a bearer JWT call
    ``login_admin(client, store_id)`` explicitly."""
    return AsgiTestClient()


# ─────────────────────────────────────────────────────────────
# Shared test helpers
#
# Multiple test files were reinventing the same "find the test store",
# "log me in as an employee", and "seed a transfer row" helpers. Pulled
# the common ones here so new tests don't have to copy-paste.
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def test_store_id():
    """The Store.id of the seeded test-store fixture row."""
    from api.Modules.Tenancy.Models import Store
    with db_session():
        return db.session.query(Store).filter_by(slug="test-store").first().id


@pytest.fixture
def test_admin_id():
    """The User.id of the seeded admin@test.com user."""
    from api.Modules.Tenancy.Models import User
    with db_session():
        return db.session.query(User).filter_by(username="admin@test.com").first().id


def make_employee_client(store_id, *, username_suffix="emp",
                         permissions=None):
    """Return ``(client, jwt)`` for a fresh employee user at
    ``store_id``. Replaces the legacy Flask-session variant with a
    real JWT — tests using this pair the client with bearer-auth
    headers when hitting /api/v2/*.

    ``permissions`` is a per-person overlay (``set_user_permissions``
    rows, e.g. ``{"day_close": {"read": False, ...}}``) written
    before sign-in, for the deny half of a grant / deny test."""
    from api.Modules.Tenancy.Models import User
    with db_session():
        username = f"{username_suffix}_{store_id}_{os.urandom(2).hex()}@test.com"
        emp = User(
            store_id=store_id, username=username,
            full_name="Test Employee", role="employee",
        )
        emp.set_password("x")
        db.session.add(emp)
        db.session.commit()
        user_id = emp.id
    if permissions is not None:
        from api.Core.Permissions import set_user_permissions
        set_user_permissions(store_id, user_id, permissions)
    c = AsgiTestClient()
    jwt = login_employee(c, store_id, username)
    return c, jwt


def seed_transfer(store_id, creator_id, *, send_date=None,
                  sender_name="Jane Doe", send_amount=500.0, fee=5.0,
                  company="Intermex", service_type="Money Transfer",
                  status="Sent"):
    """Seed a single Transfer row directly (no form POST). Returns the
    new transfer's id. federal_tax follows the default 1% rate —
    callers that need a specific tax value can .query the row and
    override after."""
    from api.Modules.Transfers.Models import Transfer
    with db_session():
        t = Transfer(
            store_id=store_id,
            created_by=creator_id,
            send_date=send_date or date.today(),
            company=company,
            service_type=service_type,
            sender_name=sender_name,
            send_amount=send_amount,
            fee=fee,
            federal_tax=round(send_amount * 0.01, 2),
            commission=0.0,
            status=status,
        )
        db.session.add(t)
        db.session.commit()
        return t.id


