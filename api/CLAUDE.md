# Backend — rules and map

> Loaded automatically when Claude reads a file under `api/`. The root
> `CLAUDE.md` keeps the one-line version of each invariant; this file
> holds the detail. A module with money rules also has its own
> `CLAUDE.md` + `INVARIANTS.md` — read it before editing that module.

## Running locally
```bash
pip install -r requirements.txt
uvicorn asgi:asgi_app --reload --port 5000   # dev server on :5000
pytest tests/                                # full suite
python -m scripts.purge_expired_stores       # daily cron in render.yaml (suspended by hand on Render: README) — deletes inactive stores past retention
python -m scripts.send_trial_reminders       # by hand (no cron in render.yaml) — trial-ending emails
python -m scripts.send_daily_summaries       # daily cron (render.yaml) — per-store close-out summary
python -m scripts.send_missed_shift_digest   # by hand (no cron in render.yaml) — missed planned shifts
python -m scripts.broadcast_announcement N   # resend announcement #N
python -m scripts.backfill_federal_tax       # one-shot — recompute Transfer.federal_tax (only when the owner asks)
```
`--reload` restarts the server on Python edits. The Vite dev server
(port 5173) handles SPA reload on its own.
Set `LOCAL_2FA_OFF=1` to sign in as the superadmin with the password
alone on your own computer; a deployed server ignores it (invariant 13,
`api/Modules/Auth/CLAUDE.md`).

**Prefer Postgres for dev** (parity with prod):
```bash
docker compose up -d          # local Postgres 16 on 127.0.0.1:5432
export DATABASE_URL=postgresql://dinerobook:dinerobook@localhost:5432/dinerobook
uvicorn asgi:asgi_app --reload --port 5000
```
`docker compose --profile queue up -d` also starts Redis for the job
queue (then set `JOB_QUEUE_ENABLED=1` + `REDIS_URL`). The `Dockerfile`
builds the full production image; Render doesn't use it (it runs the
native Python service from `render.yaml`) — it exists so the app stays
portable.

First boot on an empty database seeds one login, `superadmin /
super2025!`. `SUPERADMIN_PASSWORD` replaces that password and is read
only then; no store login is seeded (the tests make their own).

Passkey env (optional; today only the time clock's passkeys use it, a
login has none): `WEBAUTHN_RP_ID` pins the WebAuthn Relying Party
ID in prod (`dinerobook.com`). Dev falls back to the request's host with
the port stripped. **Changing this value invalidates every existing
passkey** — they're bound to the rpId active at registration.

## Tests
Fixtures live in `tests/conftest.py`: an in-memory SQLite with a seeded
superadmin + one trial store. Features smoke-tested in chat must
graduate into committed tests (tracked in `BACKLOG.md`). Every change
carries grant / deny / success / failure tests.

**The repo is public: no real store's name, figures or register files**
in a test, a comment, a doc or PR text, here or in the SPA. Invent
figures in the real shape and say they are invented; what a rule was
checked on is written as a count ("three days", "103,954 sales"), never
as the money, the name, or a date beside an amount.

## Every JSON answer documents its shape
A route answers with a Pydantic model: `response_model=X`, or — for a
route that still builds a plain dict — `response_model=None,
responses={200: {"model": X}}` (201 for a create). The second form is
documentation only: the dict leaves unchanged, nothing is filtered, so
typing a live route cannot drop a field a page reads. conftest checks
every 2xx JSON answer the test suite receives against its documented
model (`tests/_response_contract.py`: no missing required key, no
undocumented key, right types), so the model must be exactly what the
route sends — when you type a route, add a test whose answer carries
every list filled in (e.g. `tests/Modules/Superadmin/test_typed_answers.py`).
`tests/Core/test_response_contract.py` fails when any JSON route has
no documented answer; a file download declares
`response_class=Response`. A whole answer of `{"ok": true}` uses the
shared `OkResponse` (`api/Core/Responses.py`). Then `npm run generate-types` and use the generated type in
the SPA (`frontend/CLAUDE.md`).

## Invariant detail

**3. Trial state machine** — `Store.plan ∈ {trial, basic, pro,
inactive}`. `get_trial_status(store)` returns `active | expiring_soon |
grace | expired | exempt`. In `grace` and `expired` (and for a frozen
store) `SubscriptionGateMiddleware` (`api/Core/Subscription.py`)
refuses every write with a 402; reads are never blocked. Paths under
`WRITE_EXEMPT_PREFIXES` stay writable (`/auth/`, `/billing/`,
`/subscribe`, `/webhooks/`, `/tickets`, `/superadmin/`) — extend it
when you add a route a lapsed store must still be able to write to.

**4. Data retention** — on Stripe `customer.subscription.deleted` we set
`Store.data_retention_until = now + 180 days`; on resubscribe
(`checkout.session.completed`) we clear it. `purge_expired_stores()`
cascades through every per-store table (`_store_owned_models()` in
`api/Modules/Billing/Services/retention.py`, whose names are
`STORE_OWNED_MODELS`) before deleting the `Store` row. Add a new
per-store model to both: `tests/Modules/Billing/test_retention_service.py`
fails when they differ.
The superadmin's "Keep this store's data" (Billing → Overview,
`clear-retention`) takes only `data_retention_until` off:
`canceled_at` stays, so the store is still a cancellation and a
redelivered `subscription.deleted` does not restart the clock (it
stamps only when both are empty). `restart-retention` gives a kept
store a fresh `DEFAULT_RETENTION_DAYS` window from today. A trial
that lapses (trial and grace over, never subscribed) gets the same
clock (owner, 2026-12-18): the daily clean-up first runs
`start_lapsed_trial_clocks`, which sets `plan = "inactive"`,
`canceled_at` and `data_retention_until` 180 days from that day, under
the same both-empty guard. Until then Billing lists it as "Trial ended".

**5. Customer upsert (linked stores)** — `Customers.Services.upsert()`
(`api/Modules/Customers/Services/customers.py`) is the only path that
creates or updates `Customer` rows from the transfer form. Lookup order:
1. explicit `customer_id` (only reused if the target customer lives in
   a sibling store — a store linked to the current one);
2. `(phone_country, phone_number)` across **every store that shares a
   link with the current store** via `sibling_store_ids()` — so a
   cashier at Store B finds the sender that Store A logged;
3. else create a new record pinned to the current `store_id`.

A Customer row always stays pinned to its home store; transfers at
sibling stores point `customer_id` at it (no duplication). Newest
values overwrite. Unrelated stores (no shared link) stay isolated.
The links are the rows of `tenancy_store_owner_link` (stores that
shared an owner before the owner role was removed, 2026-12-04); they
are kept for this and nothing creates new ones.

**6. Feature flags** — `store_feature_enabled(db, store, key)` resolves
per-store override → the business type's module bundle (`module_*`
flags only; `FOLLOWS_MODULE` below) → global default → **fail-open** (undeclared flag
returns True). New optional features gate on `addon_<key>` (add-ons) or
a descriptive key (`bank_sync`). Declare defaults
in `DEFAULT_FEATURE_FLAGS`, and list the key in its part of
`STORE_MODULE_GROUPS` (`frontend/src/lib/storeModules.ts`: MSB, Retail,
Money, Store or Emails) so the superadmin store page shows it in the
right tab (`tests/Core/test_store_module_groups.py`). The label and
description in the registry are what that page shows; renaming one
there reaches every store (the stored row's words are only a fallback
for a flag the registry no longer declares).
A module still being built (check cashing, `check_desk`) is the
exception to fail-open: it reads its flag through `opt_in_flag_enabled`
(off unless a superadmin turns it on for the store), lists the key in
`OPT_IN_NAV_FLAG_KEYS` so the SPA shows it only where it is on (check
cashing as its own app behind the top-bar switch, frontend/CLAUDE.md),
refuses every route with a 403 while off, and connects to no other
module until it is finished.
**Permanent features** (owner, 2026-12-16: "make them permanent
features without switches for all"): `PERMANENT_FLAG_KEYS` in
`api/Modules/Billing/Services/feature_flags.py` (`bank_matching`,
`notification_bell`, `pl_transactions`, `ach_auto_reconcile`,
`transfer_receipt`, `reconcile_one_place`).
Every resolver answers
on for them whatever is stored; they are not in
`DEFAULT_FEATURE_FLAGS`, not on the superadmin store page, and
`PUT /feature-flags/{key}/stores/{id}` refuses them (409
`flag_permanent`). Stored rows are left as they are, never read.
Switches that stay: features still being built or tested
(`check_desk`, `register_day_book`), the business modules, add-ons and plans, the store
emails, and `fuel_book`, which not every store needs. When one being built is finished, move it to the set.
**A page that follows its module** (`FOLLOWS_MODULE`, owner,
2026-12-28): `fuel_book` is on wherever Day close is, until the store's
own switch says otherwise. Every resolver and the superadmin store page
ask the module, never the stored row's default.
**Money services and Retail are two modules** (owner, 2026-12-30: "dono
alag module ha toh share nahi honi chiya, bs woo shareable ho jo same
ho"): they share the bank account, the people and the sign-in. Each has
its own P&L, its own list of names and its own boxes;
`module_money_services` off takes every page of its business away, with
the server's jobs for it (rules, matching, the bell), and on again
brings it back with what it held (`module_on` answers for a job).

**7. Audit log** — every superadmin mutation calls
`audit_superadmin(db, user, action=..., target_type=..., target_id=...,
details=...)` (a row in `audit_superadmin_log`); a store login's action
is audited with `audit_operator(db, claims, ...)`
(`audit_operator_log`). Both are in `api.Core.Audit` and only add the
row: the route's commit saves it (the Superadmin controllers end with
`_audit_and_commit`). Don't commit a superadmin route that mutates
state without an audit entry.

**12. Referrals** — `ReferralCode` is one-per-store, minted lazily by
`ensure_referral_code(store)` when an admin on a paid plan loads any
page and explicitly by the `checkout.session.completed` webhook.
Credits are applied by `apply_pending_referral_credits(referee_store)`
in that webhook — $50 to the referee, $100 to the referrer, via Stripe
`create_balance_transaction`. Idempotent: `ReferralRedemption` is the
lockout row and `Store.referee_credit_applied_at` gates retries. The
topbar crown reads `referral_code` on the store info answer — none
hides it.

**15. Rate limiting** — every auth route, password-reset route and
webhook ingest endpoint is bucketed by slowapi.
- Shared singleton in `api/Core/RateLimit.py`. Endpoints carry
  `@_rate_limiter.limit(...)` (`from api.Core.RateLimit import limiter
  as _rate_limiter`).
- Limits count per client address: `client_ip`, the RIGHTMOST
  `X-Forwarded-For` entry (the one Render's proxy appended — entries
  left of it are client-written and forgeable), else the socket peer.
  Keying on the socket peer put every customer behind Render's proxy
  into one shared bucket. Public Starlette routes (`api/PublicRoutes.py`)
  use the same limiter. Any address we show or store (Account → Devices,
  sign-in alerts) comes from the same `client_ip`.
- Storage defaults to memory, so each web worker counts on its own;
  `RATELIMIT_STORAGE_URI=redis://...` shares the count (`render.yaml` sets
  none). `RATELIMIT_ENABLED=0` disables the limiter (the test
  conftest sets it — never in prod).
- slowapi captures `enabled` at import time; tests that exercise the 429
  path spawn a subprocess (`tests/test_rate_limiting.py`).
- Don't tighten limits casually — integration tests and Stripe webhook
  retries burn budget. Loosening is always safer.

**16. Background-job queue** — heavy / slow work in a request handler
goes through `api.Core.Jobs.enqueue(...)`, not a direct call: SMTP sends
(`send_password_reset_email`), Stripe round-trips that needn't land
before the response, anything that fans out to N recipients.
- Opt-in via `JOB_QUEUE_ENABLED=1` + `REDIS_URL` on web + worker; either
  missing → synchronous (the default; same semantics as a direct call).
- The worker service is staged, commented, in `render.yaml` with its
  activation runbook.
- Args MUST be primitives (ids, dicts, strings), never ORM objects;
  workers open their own `SessionLocal`. Worker functions are top-level
  so RQ can pickle them.
- `tests/Core/test_jobs.py` covers sync, queued and partial-env modes.

**17. CSRF** — the SPA signs in with an httpOnly `db_access_token`
cookie (plus `Bearer` for scripts/tests), so the CSRF defence is the
cookie's `SameSite=Lax`: a browser never sends it on another site's
POST / PUT / PATCH / DELETE. That holds only while **no GET route
changes state**. Webhooks verify provider signatures (Stripe
`Stripe-Signature`, Resend HMAC). Never loosen the cookie to
`SameSite=None`; a cookie-authenticated HTML form POST needs a CSRF
token.

**19. A store id from the client is a request, not a scope.** Any route
that reads `store_id` / `store_ids` from the URL or query string runs it
through `api.Core.StoreScope` (`authorize_store_id` /
`authorize_store_ids`) before touching data: admins and employees get
only the store on their token, superadmin
any; outside that is a 403. The token's OWN store is
`resolve_store_scope(claims)` (`Auth/Services/principal.py`).
`tests/Core/test_store_scope_routes.py` walks every such route.

**20. Signed-in callers only** — `tests/Core/test_route_auth.py` walks
the live router and expects 401 from every route a stranger calls,
except its `PUBLIC` table (sign-in and recovery, sign-up, price list,
liveness, webhooks). A new public route goes on that list in the same
PR, with a rate limit. A route that signs in with its own key
(`OWN_KEY` there — DineroBook Processor's `X-Agent-Key`) sends no JWT, so
the subscription gate and the disabled-store check never see it: it
asks both itself, the way `agent_store_block`
(`api/Modules/PosImport/Services/agent.py`) does.

**21. NaN / Infinity** — every request model with a `float` carries
`ConfigDict(allow_inf_nan=False)` (`tests/Core/test_request_bodies.py`
walks them); the 422 handler in `api/main.py` echoes such a value back
as text.

**22. Security headers** on every response — API, SPA shell, landing,
TV board, `/static`. `asgi.py` wraps the router in
`with_page_security_headers`
(`api/Core/Observability/security_headers.py`); the API keeps its full
CSP, pages carry framing / base / plugin rules. A script allowlist on
pages must be tried against the live Stripe bank-connect flow first.

## Module map (`api/Modules`)
Every domain owns four layers: `Models`, `Repositories`, `Services`,
`Controllers`. Controllers register on the router in `api/main.py`.

| Module | Owns |
|---|---|
| `Admin` | Store settings, employees, tax export |
| `Announcements` | Global banner system + email broadcast |
| `Audit` | Operator + superadmin audit logs, transfer audit |
| `Auth` | Login (password + TOTP), JWT issuance, password reset, sessions, notification prefs |
| `BankSync` | Stripe Financial Connections, `BankTransaction`, `BankRule`, `BUILTIN_BANK_RULES` |
| `Batches` | ACH batch CRUD + linked transfers; ACH auto-reconcile (`Batches/CLAUDE.md`) |
| `Billing` | Stripe checkout, subscriptions, add-ons, referrals, data retention |
| `CheckCashing` | Check cashing, its own app behind the top-bar "Back office \| Check cashing" switch: a desk program on one activated computer (`require_check_device`), opt-in `check_desk`, standalone: it does not read or write the daily book, the monthly P&L, Returned checks or the Transfers `Customer` table (`api/Modules/CheckCashing/CLAUDE.md`) |
| `Customers` | `upsert` (find or create a sender), autocomplete search, `PHONE_COUNTRY_CODES` |
| `DailyBook` | Daily report, line items, drops, deposits |
| `Developer` | The store's Developer tab: its register's import files (BOOutBox) and what a back office wrote for the register (BOInBox), with their raw XML, for the superadmin, or a staff role with the Developer box, on an impersonation token; GET only but one audited delete (a range of booked days' files, superadmin only) |
| `Dashboard` | The one Dashboard every store login opens, each card by its own box (`Dashboard/SCENARIOS.md`) |
| `FeatureFlags` | A store's override of a module / add-on / flag, from the superadmin store page (defaults live in code, `DEFAULT_FEATURE_FLAGS`) |
| `Monthly` | P&L with the bank-fed lines + the store's own names for its P&L lines |
| `Notifications` | SMTP send, email templates, push, trial reminders, digests, sign-in alerts |
| `ReportImport` | Parse remittance-company daily close reports (Intermex first; deterministic text-layer parse, no OCR) + commit reviewed giros into the day's MT breakdown |
| `Reports` | Per-store + platform reports, CSV exports (registry-driven) |
| `ReturnChecks` | Returned-check tracking + payments |
| `Staff` | Platform staff: staff roles made from every superadmin feature (`STAFF_AREAS`) and staff logins (`role = "staff"`, no store); `require_platform(area, action)` is what every `/superadmin` route asks (`api/Modules/Staff/CLAUDE.md`) |
| `Superadmin` | `/superadmin/*` controls, anomalies, BI reports |
| `Support` | In-app support tickets (admin → superadmin) |
| `Tenancy` | `Store`, `User`, `StoreEmployee`, `StoreMember`; `StoreOwnerLink` / `OwnerConnectCode` kept for the store links only |
| `TimeClock` | Shift clock-in / clock-out + admin payroll history |
| `Transfers` | Transfer CRUD + cancellation flow |
| `TVDisplay` | Rate-board add-on, public display, Fire TV pairing |
| `Webhooks` | Stripe + Resend ingest |

Retail modules (`DayClose`, `StoreBook`, `PosImport`, `Catalog`,
`Fuel`, `RetailPL`) follow the same layout.

## Cross-cutting (`api/Core/`)

| Module | Owns |
|---|---|
| `Audit` | `audit_operator`, `audit_superadmin`, `@audit_action` — claims-aware wrappers around the recorder Services |
| `Boot` | `init_db()`, `warn_default_seed_passwords()`, `warn_default_signing_secret()` — called from the `api/main.py` lifespan |
| `Bootstrap` | Alembic upgrade, index safety-net, legacy backfills |
| `Clock` | `utc_now()` (the one UTC timestamp — never call `datetime.utcnow()`, model column defaults included; Alembic revisions are the exception); `utc_timestamp` (Unix seconds for a stored naive-UTC datetime — never call `.timestamp()`, which reads naive as the computer's local time); `store_local_today`; `local_to_utc` (a store device's wall clock as naive UTC, to compare it with a stored moment; a register time is SENT as written, `register_clock` in PosImport); `parse_iso_day` (a `YYYY-MM-DD` value or a 422 naming the field — never hand-write `strptime` in a controller); `paper_day` (a day typed from a bill or an invoice: a year no paper says is a 422); `resolve_period` (a report's `from`/`to`). `tests/Core/test_one_copy_helpers.py` holds the line |
| `Config` | Pydantic-settings env loader |
| `Csv` | `build_csv(headers, rows)` |
| `Database` | SQLAlchemy engine + `SessionLocal` + `get_db` dependency; `one_row` (the row with this unique key, made once even when two people save it at the same moment; `one_row_made` also says whether this call made it); `lock_store` (hold a store's row so two people doing the same work wait for each other) |
| `Jobs` | RQ-backed `enqueue(fn, *args)` with sync fallback |
| `Maintenance` | `MaintenanceWriteGate`: while the superadmin's Maintenance switch is on, every write from a store login gets a 503 with the maintenance sentence (owner, 2026-12-18). Reads, `/auth/`, `/superadmin/`, `/webhooks/`, the register computer's `/posimport/agent/` and platform staff (also while "Signed in as") still go through. Fails open |
| `Names` | `capital_words(name, was="")`: every word of a Daily book or department name with a capital, ATM / EBT / POS kept, a name whose capitals alone a person changed left as typed (owner, 2026-12-31) |
| `Observability` | structlog, Sentry, `RequestIDMiddleware`, `SecurityHeadersMiddleware`, `with_page_security_headers` |
| `Pagination` | `PaginationParams` + `paginate()` + `paginate_list()` — the list-endpoint envelope |
| `PasswordHash` | `generate_password_hash` / `check_password_hash`: scrypt, in werkzeug's string format; old `pbkdf2:sha256` hashes still verify |
| `Permissions` | Casbin RBAC — `check_permission`, `permissions_for`, `set_store_permissions`, the rank rule (`ranks.py`), the one matrix-route path (`matrix_update.py`) |
| `RateLimit` | slowapi singleton + `client_ip` |
| `StoreScope` | `authorize_store_id(s)` — which stores a client-supplied id may reach (invariant 19). The token's own store is `resolve_store_scope(claims)`; never re-write that 403 inline |
| `Uploads` | A file sent as base64 JSON: `b64_len(n)` for the request field's `max_length`, `decode_base64(text, detail=…)` for the bytes or a 422. Never call `b64decode` in a controller (`tests/Core/test_one_copy_helpers.py`) |
| `Xlsx` | `iter_first_sheet(data, max_rows=…)` — the first sheet of an .xlsx upload as rows of `Cell(text, numeric)`, read with `defusedxml` and a byte cap per part (no zip bombs, no spreadsheet library). The Modisoft price book and department imports share it |

Top-level files:

| File | Owns |
|---|---|
| `asgi.py` | Production ASGI router — FastAPI mount, SPA shell, `/static/`, PublicRoutes, cutover redirects |
| `api/main.py` | `create_app()` + lifespan + router registration |
| `api/spa.py` | Vite build serve (`/app/*`) |
| `api/PublicRoutes.py` | Landing, PWA, TV display, pair-code API |
| `api/SpaCutover.py` | Pure `redirect_target(path, qs)` for legacy URLs |
| `tests/_app.py` | Test-only re-export shim (`db`, helpers) |

## Templates and static files
Every page, logged-in or not, is an SPA route. Server-side leftovers:
- `templates/offline.html` — the service worker's offline page.
- `templates/tv_display_public.html` — the public TV rate board.
- `templates/emails/` — transactional email bodies.
- `static/design-tokens.css` — dark+neon tokens + legacy aliases.
  **New tokens go here.**
- `static/sw.js` — the service worker. Every file in its `SHELL`
  precache list must exist (`tests/test_service_worker_shell.py`): one
  404 and nothing is cached, not even the offline page.

## mypy — strict ratchet
```bash
python -m mypy   # runs against the curated file list in pyproject.toml
```
`pyproject.toml` enumerates the files held to `--strict`; the rest is
unchecked. **Adding a file to the ratchet:**
1. `python -m mypy --strict --follow-imports=silent path/to/file.py`
2. Fix what fires (targeted `# type: ignore[error-code]` only for
   untyped third-party seams).
3. Append the path to `files = [...]` in `pyproject.toml`.
4. `python -m mypy` re-runs the full ratchet — CI runs the same command.

Known traps:
- **SQLAlchemy `Column(...)` declarations** type attributes as
  `Column[T]`, which trips every assignment in a service that touches
  ORM rows. Migrate the model to `Mapped[T] = mapped_column(...)` first
  (own PR) or keep the service out of the ratchet.
- **FastAPI `@router.<verb>(...)`** fires `untyped-decorator` in older
  stubs — quarantined.
