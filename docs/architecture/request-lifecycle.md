# DineroBook — Request Lifecycle

> Last updated: 2026-12-21
> Audience: anyone touching auth, routing or observability.

Where does a request go? This doc traces one end to end. If you change
`asgi.py`, the middleware stack or how a session is opened, update it in
the same PR.

## Bird's-eye view

```
   Browser (React SPA)
      │
      ▼
   Cloudflare DNS → Render edge (TLS)
      │
      ▼
   gunicorn -k uvicorn.workers.UvicornWorker   (2 workers, render.yaml)
      │
      ▼
   asgi.py  asgi_app = with_page_security_headers(_route)
      │
      ├─ lifespan                 → FastAPI (boot: init_db, seeds)
      ├─ /api/v2/*                → FastAPI, prefix stripped (api/main.py)
      ├─ /webhooks/*              → FastAPI (Stripe, Resend)
      ├─ /app, /app/*             → the SPA build (api/spa.py)
      ├─ /static/*                → Starlette StaticFiles on ./static
      ├─ public root paths        → api/PublicRoutes.py
      │    (/, /privacy, /sw.js, /offline, /tv/*, /api/tv-pair/*)
      ├─ any other old URL        → 301 to its /app/* page (api/SpaCutover.py)
      └─ no match                 → FastAPI's JSON 404
      │
      ▼
   SQLAlchemy session (api/Core/Database)
      │
      ▼
   PostgreSQL ("dinerobook-db" on Render; SQLite in tests)
```

There is one app. Flask was removed in PR #550, so there is no
`app.py`, no Blueprint and no server-rendered page behind sign-in.

## Inside FastAPI

`api/main.py` `create_app()` registers one router per module at its own
prefix. Routes are declared **relative**: `/transfers`, never
`/api/v2/transfers`; the mount in `asgi.py` carries the prefix.

Middleware on every API request (`api/main.py`):

| Middleware | What it does |
|---|---|
| `RequestIDMiddleware` | Gives the request an id, on its logs and in the `X-Request-ID` answer header |
| `SecurityHeadersMiddleware` | The API's full CSP and the other headers |
| `SubscriptionGateMiddleware` | Refuses a store whose trial or plan has ended, except the exempt routes |
| `MaintenanceWriteGate` | While Maintenance is on, a store's writes answer 503 |
| `SlowAPIMiddleware` | Rate limits, counted per `client_ip` |

Then the route:

```
   dependency: get_principal   → who is calling, checked in the DB every time
   dependency: get_db          → one SQLAlchemy session for the request
   permission check            → api.Core.Permissions (never the role's name)
   store scope                 → api.Core.StoreScope (a client's store id is
                                 a request, not a scope)
   controller                  → validates the body, calls a Service
   Service / Repository        → rules / queries
   Pydantic answer             → documented, and checked by the test suite
```

Each module under `api/Modules/<Name>/` has `Controllers`, `Services`,
`Repositories` and `Models`. The map of modules is in
[`api/CLAUDE.md`](../../api/CLAUDE.md).

## Sign-in

The SPA signs in at `POST /api/v2/auth/login`. The access token travels
in an httpOnly, `SameSite=Lax` cookie (`db_access_token`); scripts and
tests may send it as `Bearer` instead. A superadmin gets a pending token
first and full access only after the 2FA step. The rules are in
[`api/Modules/Auth/CLAUDE.md`](../../api/Modules/Auth/CLAUDE.md); the
CSRF defence (no GET route changes state) is root `CLAUDE.md`
invariant 17.

Routes that sign in another way: webhooks check the provider's
signature, and the register computer sends its own `X-Agent-Key`.

## Database

`api/Core/Database/session.py` owns the engine and `SessionLocal`;
routes take a session through `get_db`. Background workers open their
own `SessionLocal`. The schema comes only from Alembic, which
`init_db()` (`api/Core/Boot.py`) runs to `head` at boot; see
[`migrations.md`](migrations.md).

## Observability

All under `api/Core/Observability/`:

- **Logs:** structlog, one JSON object a line in production, with the
  request id on each. Use `get_logger(__name__)`, never `print()`.
- **Sentry:** on when `SENTRY_DSN` is set. The SPA has its own
  (`VITE_SENTRY_DSN`, `frontend/src/lib/sentry.ts`).

## Slow work

Email, Stripe calls that can wait and anything sent to many people go
through `api.Core.Jobs.enqueue(...)`. Without `JOB_QUEUE_ENABLED=1` and
`REDIS_URL` it runs inside the request (`render.yaml` runs no worker
today).

## Common questions

- **"Where does this URL go?"** `/api/v2/<module>/…`: the module's
  `Controllers/`. A page: `frontend/src/App.tsx`. An old URL:
  `api/SpaCutover.py`. Anything public at the root: `api/PublicRoutes.py`.
- **"Why did this 500?"** Take the `X-Request-ID` from the answer and
  search the Render logs (or Sentry) for it.
- **"Why is it slow?"** Usually one query per row inside a Service loop.
- **"The app won't start."** Read the first error in the deploy log. Two
  Alembic heads on `main` do this; see [`migrations.md`](migrations.md).
