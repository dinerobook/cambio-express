# Backlog

Tracked work we're deferring. Anything in **Before going live** must be
closed out before public / paid launch; the other sections can happen on
any cadence.

## Flask removal — complete

**Status (May 2026): Flask is fully removed.** Production runs on
``asgi:asgi_app`` only — FastAPI + Starlette + Pure SQLAlchemy.
``app.py``, ``api/Flask/``, ``blueprints/``, ``flask`` /
``Flask-WTF`` / ``Flask-Limiter`` / ``werkzeug`` are all gone from
the repo and the dep tree.

PRs that closed out the multi-month arc:

* **#546** — delete dead Flask-Limiter / CSRF / session /
  context-processors (no live consumers after blueprint migrations)
* **#547** — migrate 65 CSV report routes to FastAPI; SPA uses
  fetch + blob download for JWT-authed CSV exports
* **#548** — move SPA-cutover redirects + error handlers off Flask
  into the ASGI layer
* **#549** — migrate test fixtures from ``Flask.test_client`` to
  ``httpx + ASGITransport``
* **#550** — delete ``app.py``, ``blueprints/``, ``api/Flask/``;
  drop ``flask`` + ``pytest-flask`` from requirements
* **#551** — sweep test suite from ``Model.query.X`` to
  ``db.session.query(Model).X`` (SQLA 2.0 invariant #11)
* **#552** — trim residual Flask scaffolding from the conftest
  (CSRF, logger, root_path, config shims)
* **#553** — replace 1030 ``flask_app.app_context()`` blocks with
  honestly-named ``db_session()`` context manager
* **#554** — collapse ``tests/_db_shim.py`` + ``tests/_models.py``
  into ``tests/_app.py``
* **#555** — replace bare ``TestClient(api_app)`` with yield
  fixtures; drop the autoclose monkey-patch
* **#556** — drop ``werkzeug`` dep; replace with stdlib-only
  ``api/Core/PasswordHash.py`` that reads/writes the same
  ``scrypt:N:r:p$salt$hex`` format (no migration, no forced
  password rotation)

## Post-SPA-migration cleanup (new — work top-down)

The SPA migration finished in May 2026 (PRs #395–#419). Every landing
+ all 35 report drilldowns are on React. This section captures the
follow-up work surfaced during + immediately after that migration. PRs
should reference the item number for traceability.

### A. UX polish (USER-VISIBLE, do these first)

The migration was scope-controlled — get every surface onto React,
ship redirects, retire templates. Visual fit-and-finish was
deliberately deferred. None of these change behavior; they're all
the kind of thing that makes the product feel premium vs. functional.

- [x] **A1. Animations & transitions per CLAUDE.md design system.**
      Landed in two waves:
      - `frontend/src/components/ui/ui.css` (PR #431) — `.ds-card`
        hover lift, `.ds-btn` scale-press + hover tint, `.ds-input`
        focus glow, `.ds-link` underline reveal, `.ds-page`
        fade-up entry, `.ds-skel` shimmer, `.ds-pill--pulse`.
        Every `<Card>` / `<Button>` / `<Input>` / `<PageShell>` in
        `components/ui/index.tsx` opts in by default.
      - Motion fallback (this PR) — global `transition` baseline on
        every raw `<button>`/`<a>`/`<input>`/`<select>`/`<textarea>`
        so pages with hand-rolled inline-style elements still
        animate. Raw buttons get `opacity` shift on hover/active.
        New `.ds-popover` class for dropdown fade-scale-in,
        applied to `SenderAutocomplete`.
      Honors `prefers-reduced-motion: reduce` via the global rule
      in `frontend/src/styles.css`.
- [x] **A2. Padding / spacing consistency.** Landed — `<PageShell>`,
      `<PageHeader>`, `<Section>`, `<Card>`, `<KpiCard>`,
      `<KpiGrid>`, `<Table>` live in
      `frontend/src/components/ui/index.tsx`. Inline `pageStyle` /
      `cardStyle` blocks were swept (PR #439).
- [x] **A3. Typography consistency.** Landed alongside A2 — type
      ramp lives in `static/design-tokens.css` (`--db-text-*`).
- [x] **A4. Empty states.** `<EmptyState>` ships in
      `frontend/src/components/ui/` (PR #431).
- [x] **A5. Loading skeletons.** `<TableSkeleton>` + `<Loading>`
      ship in `frontend/src/components/ui/` (PR #431).
- [x] **A6. Error states.** `<ErrorState>` ships with a retry button
      + route-level `<RouteErrorBoundary>` (PRs #431, #435).

### B. Missing charts on superadmin reports

I migrated owner dashboards + store detail with chart.js but the 20
superadmin BI reports go through a generic auto-rendering
component (`SuperadminBIDrilldown.tsx`) that ONLY shows KPIs + a
table. The user expected charts because the legacy Jinja superadmin
reports rendered ApexCharts inline.

- [x] **B1. Time-series chart on superadmin reports.** Landed
      (PR #423) — `SuperadminBIDrilldown.tsx` auto-detects date-like
      keys and renders a chart.js Line chart above the table for
      reports including `dau-mau`, `login-activity`,
      `webhook-health` (`signup-funnel`, `mrr-arr` and
      `churn-cohort` were removed on 2026-12-04).
- [x] **B2. Bar charts** for categorical breakdowns. Landed
      alongside B1 (PR #423) using the same auto-detection heuristic.
- [x] **B3. Owner dashboard chart hover tooltips + axis formatting.**
      Landed (PR #436) — shared `moneyChartOptions` / `countChartOptions`
      helpers in `frontend/src/lib/chartOptions.ts` give consistent
      tooltips, currency Y-axis, gridline opacity, etc.
- [x] **B4. Add chart toggle.** Landed —
      `SuperadminBIDrilldown.tsx` now renders a 3-state segmented
      control (Chart / Table / Both) above the chart, defaulting
      to "Both". User's choice persists to localStorage per-report
      slug (`dinerobook.bi.view-mode.<slug>`). When a report has
      no detectable chart shape (no numeric column or no
      date/string identity column) the toggle is hidden and the
      view falls back to table-only.

### C. SPA architectural cleanup

- [x] **C1. Code-split the bundle by route.** Landed (PR #428) —
      every `<Route element=>` now uses `lazy(() => import())` with
      a shared `<Suspense fallback={<Loading />}>` wrapper.
- [x] **C2. Move inline styles to CSS Modules or Vanilla Extract.**
      Landed in a long sweep across PRs #563-#581 (Apr–May 2026).
      Every route (33) and every SPA component (4) now uses kit
      primitives from `components/ui/` plus a co-located
      `<Route>.module.css` for page-specific styles. The
      `components/ui/` kit was also split into one-file-per-
      component (PR #569) to match modern design-system
      conventions. Two new kit primitives — `<Alert>` and
      `<Field error= hint=>` — absorbed the most-duplicated
      patterns. The codebase no longer contains a single
      page-level inline `const xStyle: CSSProperties = {...}`
      block. Pattern documented in CLAUDE.md under "Inline styles
      vs CSS Modules" and "Component reuse".
- [x] **C3. Shared `<Page>` layout component.** Landed (PR #439) —
      `<PageShell>` / `<PageHeader>` / `<Section>` enforce the
      padding scale on every route.
- [x] **C4. Per-route error boundaries.** Landed (PR #435) —
      `<RouteErrorBoundary>` (Sentry-aware) wraps every route's
      `<Outlet />`.

### D. Backend cleanup (legacy Flask half)

Most of this section closed out when Flask was retired (see the
top-level "Flask removal — complete" entry). What's left is
infrastructure that's still relevant in the FastAPI-only world.

- [x] **D1. Delete the 16 remaining Jinja templates that are no
      longer rendered.** Landed (PR #424).
- [x] **D2. Split `app.py` into Flask Blueprints.** Done as an
      intermediate step; the entire monolith + all blueprints
      were retired in PRs #546–#550 (see top of file).
- [x] **D3. Retire `@login_required` cookie-session path.**
      Closed by the Flask removal — the session-cookie auth path
      no longer exists. JWT in the Authorization header is the
      sole auth surface on `/api/v2/*`.
- [x] **D4. Adopt Alembic.** Landed (PR #430) — baseline migration
      `99691740424c_baseline_2026_05` pins the current schema;
      `_ADDED_COLUMNS` still primary but Alembic now available for
      drops / renames / backfills.
- [~] **D5. Background job queue** for Stripe webhooks, email send,
      ACH retries, retention purge. RQ + Redis is the lowest-cost
      path on Render. **Partial — scaffolding + first migration
      shipped, worker activation pending.**
      Done so far:
      * ``api/Core/Jobs.py`` — ``enqueue(fn, *args)`` wrapper with
        sync fallback (default) + RQ-backed queued mode (when
        ``JOB_QUEUE_ENABLED=1`` + ``REDIS_URL`` are set).
        ``tests/Core/test_jobs.py`` covers both modes.
      * ``/forgot-password`` SMTP send migrated — the route now
        ``enqueue``s ``send_password_reset_email(user_id,
        raw_token)``. Sync mode keeps prod behavior bit-for-bit
        identical until queuing is activated.
      * ``render.yaml`` — worker block staged commented with a
        4-step activation runbook embedded in the comments.
      Remaining (deferred — not blocking; the sync fallback keeps
      every existing route working at current latency):
      * Provision a managed Redis (Render or Upstash).
      * Set ``REDIS_URL`` + ``JOB_QUEUE_ENABLED=1`` on both web +
        worker services in the Render dashboard.
      * Uncomment the ``- type: worker`` block in ``render.yaml``
        + sync the blueprint.
      * Migrate the next SMTP / Stripe-SDK call sites (trial
        reminders, locked-day digest, announcement broadcast
        already migrated).
      Owner action when ready to activate: follow the 4-step
      runbook embedded as comments above the worker block in
      ``render.yaml``. Until then, the system is fully
      functional — D5 is a latency win, not a correctness fix.
- [x] **D6. Edge rate limiting.** Landed — `slowapi` 0.1.9 on every
      auth route + the two webhooks. The Flask-Limiter twin is
      gone (Flask itself is gone). Storage shared across workers
      via `RATELIMIT_STORAGE_URI` (in-memory in dev, Redis in prod);
      `RATELIMIT_ENABLED` is the kill-switch. Tunings:
      - Auth burst: 10/min + 50/hour per IP on
        `/api/v2/auth/login`.
      - Forgot/reset password: 5/min + 20/hour per IP (lower
        because each request triggers an SMTP send).
      - Signup: 5/hour + 20/day per IP (signup is rare; an
        attacker minting stores at scale is the threat).
      - Webhooks (`/webhooks/{stripe,resend}`): 120/min per IP.
        Signature verification is the real defense; this is just a
        flood ceiling.
      Regression guards in `tests/test_rate_limiting.py`.

### E. Observability + ops

- [x] **E1. Sentry on Python + React.** Landed (PR #429) — opt-in
      via DSN env vars.
- [x] **E2. Structured JSON logs.** Landed (PR #429) — structlog +
      X-Request-ID middleware in `api/Core/Observability/`.
- [x] **E3. Build SPA in CI.** Landed (PR #426).
- [x] **E4. Coverage tracks `api/` too.** Landed (PR #425) —
      `coverage --source=app,api`.
- [~] **E5. mypy strict on `api/Modules/*`** — partial.  Ratchet
      pattern lives in ``pyproject.toml`` — strict on a curated
      list of files; CI re-runs the same command (``python -m
      mypy``) on every push.  See CLAUDE.md "mypy — strict
      ratchet" for the workflow to add a file.
      Currently in the ratchet: **74 files clean** across
      ``api/Core``, ``Admin``, ``Announcements``, ``Audit``,
      ``Auth``, ``BankSync``, ``Batches``, ``Billing``,
      ``Customers``, ``DailyBook``, ``Dashboard``, ``Monthly``,
      ``Notifications``, ``Reports``, ``Superadmin``,
      ``TVDisplay``, ``Tenancy``, ``TimeClock``, ``Transfers``.
      Mostly Repositories, Requests (Pydantic schemas), and
      Services that don't mutate ORM rows.
      Switched ``api/Core/Database/session.py`` to the
      SQLAlchemy 2.0 ``class Base(DeclarativeBase)`` style —
      eliminated the "cannot subclass Any" error on every
      model declaration (5+ Models files immediately gained
      proper class-level typing).
      Remaining blockers for full strict coverage:
        * Controllers — ``@router.<verb>(...)`` decorators trip
          ``untyped-decorator`` on the current FastAPI stubs.
          Pin a newer FastAPI or selectively
          ``# type: ignore[misc]``.
        * Services that write to ORM rows — SQLAlchemy 1.x
          ``Column(...)`` declarations type assignments as
          ``Column[T]`` instead of ``T``. Migrating to
          ``Mapped[T] = mapped_column(...)`` is its own
          multi-PR effort.
- [x] **E6. eslint --max-warnings 0** in CI on frontend. Landed
      (PR #426).
- [x] **E7. Generate TS types from FastAPI OpenAPI.** Landed
      (PR #558). `openapi-typescript` runs via
      `npm run generate-types`; the SPA imports request/response
      shapes from `frontend/src/api/openapi.d.ts`. Regenerate after
      every Pydantic-schema edit (no CI gate — drift surfaces at
      the call site).
- [ ] **E8. E2E smoke tests** with Playwright on the SPA. Partial:
      `tests/smoke/test_chrome_smoke.py` covers chrome regressions
      (every authed route loads with no JS errors, the topbar
      avatar-dropdown opens, +New Transfer entry-point clickable,
      a returned check's row opens it), and it blocks a merge. Still
      missing: end-to-end **flow** tests — full login → log a
      transfer → see it in the list → run a report.

### F. Documentation

- [x] **F1. `docs/architecture/` ADR index.** Landed.
      - [`README.md`](docs/architecture/README.md) — index + format spec.
      - [`ADR-001`](docs/architecture/ADR-001-spa-migration.md): SPA
        migration recap (ACCEPTED — executed).
      - [`ADR-002`](docs/architecture/ADR-002-jwt-only-auth.md):
        JWT-only auth (PROPOSED — tracks D3).
      - [`ADR-003`](docs/architecture/ADR-003-background-job-queue.md):
        Background job queue / RQ + Redis (PROPOSED — tracks D5).
      - [`ADR-004`](docs/architecture/ADR-004-alembic-adoption.md):
        Alembic adoption (PROPOSED — tracks D4).
- [x] **F2. Request-lifecycle doc.** Landed —
      [`docs/architecture/request-lifecycle.md`](docs/architecture/request-lifecycle.md).
      Traces a request end-to-end from Cloudflare → Render edge
      → gunicorn-uvicorn → `asgi.py` dispatcher → Flask Blueprint
      OR FastAPI module → SQLAlchemy → Postgres. Covers the
      observability layer (Sentry, structured logs, request-ID
      middleware on both Flask and FastAPI sides), the SPA →
      Flask vs SPA → FastAPI routing split, and common debugging
      tasks.
- [x] **F3. Frontend component catalog.** Landed at
      [`docs/architecture/component-catalog.md`](docs/architecture/component-catalog.md).
      Flat reference for every primitive in
      `frontend/src/components/ui/index.tsx` (layout, forms,
      tables, states, buttons, pills, tokens, motion classes)
      with usage notes + a "where to add new ad-hoc styling"
      decision tree. Storybook-as-screenshots is still nice-to-
      have but the markdown reference is the
      first-day-onboarding artifact.
- [x] **F4. Onboarding README.** Landed —
      [`README.md`](README.md). Covers stack-at-a-glance,
      quick-start commands, project layout, a "where do I look
      to do X?" table for the common new-route / new-column /
      new-report / new-rule cases, common workflows
      (single-test run, superadmin password reset, data-retention
      purge), production env vars, and cross-links to
      `CLAUDE.md`, `BACKLOG.md`, and the `docs/architecture/`
      ADRs + runbooks.

### How to use this list

- Cross out items as PRs ship (`- [x]`).
- Each PR should reference the item number in its description (e.g.
  "Closes A1, A2 from BACKLOG.md").
- A items are user-visible and should ship first.
- B items are user-visible and were a surfaced gap from the
  migration — chart.js is in the bundle, the rendering plumbing
  just doesn't fire on superadmin reports yet.
- C/D items are internal but high-leverage.
- E/F items are ongoing — don't block on them, but never let them
  fall to zero.

## Architecture roadmap (priority-ordered)

Honest review of the SPA migration architecture. Top of the list = highest
impact ÷ effort. Numbers are an estimate.

### P0 — do before public launch
1. [x] **Cookie-based JWT** (httpOnly + Secure + SameSite=Lax) —
       landed in PR #559.  The access token lives in the
       `db_access_token` httpOnly cookie; localStorage now holds
       only the non-secret identity claims (role, store_id,
       permissions) for chrome rendering.  XSS-exfil vector
       closed — even an attacker with JS execution can't read the
       cookie.  Auth dependency accepts EITHER the cookie (SPA
       flow) OR an `Authorization: Bearer` header (scripts /
       tests / external API callers) so non-browser clients are
       unaffected.  See `frontend/src/lib/auth.ts` and
       `api/Modules/Auth/Controllers/__init__.py::get_principal`.
2. [x] **Refresh tokens** — landed in PR #560.  `/auth/refresh`
       rotates an opaque refresh secret (stored as a separate
       `db_refresh_token` httpOnly cookie scoped to
       `/api/v2/auth`) and mints a fresh 30-min access token.
       SPA's `api()` helper does a silent refresh on any 401 and
       retries the original request once — users no longer get
       bumped mid-workflow.  Single in-flight refresh promise so
       concurrent 401s share one round-trip.  See
       `frontend/src/lib/api.ts::_silentRefresh` +
       `api/Modules/Auth/Controllers/__init__.py::refresh_route`.
3. [x] **CI builds the SPA.** Landed (PR #426). `npm ci && npm run lint
       --max-warnings 0 && npm run build` runs in `.github/workflows/
       ci.yml`; a TypeScript regression fails the PR.
4. [x] **Sentry + structured (JSON) logging.** Landed (BACKLOG E1 / E2,
       PR #429). Sentry Python + React opt-in via DSN env vars;
       structlog with X-Request-ID middleware in
       `api/Core/Observability/`.

### P1 — do before/during full SPA cutover
5. [x] **Coverage tracks `api/` too.** Landed in PR #550 — coverage
       source is now `--source=api` (app.py is gone). Total coverage
       is ~93% as of the last run.
6. [x] **Generate TS types from FastAPI OpenAPI schema** — landed.
       `frontend/src/api/openapi.d.ts` is generated from the
       FastAPI runtime spec via `npm run generate-types`
       (`scripts/dump_openapi.py` → `openapi-typescript`).  Both
       files are checked in so the SPA build doesn't need a live
       backend.  Regenerate after any Pydantic-schema edit — see
       CLAUDE.md "OpenAPI → TypeScript types" for the contract.
7. [x] **Retire the WSGI-wraps-ASGI bridge.** Closed by the Flask
       removal (PR #550). `asgi.py` is the production entrypoint —
       FastAPI runs as native ASGI under uvicorn; no a2wsgi anywhere
       in the request path. The SPA-cutover flag (`SPA_CUTOVER_ENABLED`)
       is also gone; cutover redirects live in the ASGI router
       (`api/SpaCutover.py`).

### P2 — quality of life as the codebase grows
8. [x] **Alembic for migrations.** Landed (PR #430). Baseline migration
       `99691740424c_baseline_2026_05` pins the current schema;
       `_ADDED_COLUMNS` is now a safety net rather than the primary
       schema mechanism.
9. [x] **Shared SPA component library** — landed across the UI
       polish series (most recently PRs #631 / #634 / #635).  Every
       route reaches for the primitives in
       `frontend/src/components/ui/index.tsx` (`Button`, `Input`,
       `Select`, `Textarea`, `Card`, `Field`, `Alert`, `Pill`,
       `Pager`, `Table`, `EmptyState`, `ErrorState`, `KpiCard`,
       `RowActions`, `PageShell`, `PageHeader`, `Section`,
       `FormActions`) instead of redeclaring inline style blocks.
       Hover ≠ active vocabulary, `:focus-visible` rings, and the
       shared `--db-tone-*` palette ship with the kit.
10. [x] **`react-hook-form` + Zod for forms** — landed in PR #562.
       Standard stack across the SPA; one `useForm()` per page,
       schema co-located with the route.  Canonical example for
       the full layout-+-form pattern is
       `frontend/src/components/TransferForm.tsx`.  See CLAUDE.md's
       "Forms" invariant.

### P3 — defer until traffic / scale
11. [x] **Postgres in dev** (docker-compose). Landed — see the
       "Postgres in dev (optional)" block in `README.md` plus the
       `docker-compose.yml` at the repo root. Postgres 16-alpine
       bound to `127.0.0.1:5432`, persistent volume, healthcheck.
       Opt-in via `DATABASE_URL=postgresql://...`; the default
       dev loop and CI keep running on SQLite for speed.
12. [x] **Code-split the SPA.** Landed (BACKLOG C1, PR #428) —
       every `<Route element=>` uses `lazy(() => import())` with
       a shared `<Suspense fallback={<Loading />}>` wrapper, so
       each route ships as its own chunk. Verified by the per-
       route filenames in `dist/assets/` on every build.

## Before going live (public / paid launch)

> Items marked **(ops)** can't be closed by a code PR — they're
> Render dashboard or vendor-portal actions. Owner of each ops
> item lives in [`docs/architecture/deployment.md`](docs/architecture/deployment.md).

- [x] **Bank matching and the notification bell** — permanent for every
      store since 2026-12-16, no switch (`PERMANENT_FLAG_KEYS`).
- [x] **Stripe webhook address** — looked at in Stripe on 2026-12-21:
      it is `https://www.dinerobook.com/webhooks/stripe`, with the
      `www` it needs.
- [x] **Stripe plan change and bank events** — added to the live
      endpoint on 2026-12-21 (owner's yes):
      `customer.subscription.updated` (a plan change in the Billing
      Portal reaches the store) and
      `financial_connections.account.refreshed_transactions` (bank
      rows arrive without the Sync button). It now listens to all
      four events the app handles.
- [ ] **Stripe balance event** (ops, optional) — add
      `financial_connections.account.refreshed_balance` to the live
      endpoint: the daily bank balance is then saved the same minute.
      Without it the next bank sync saves it, on its own day.
- [ ] **First Stripe webhook delivery** (ops) — nothing had been
      delivered in the week before 2026-12-21, so the signing secret on
      Render is unproven. Open the endpoint's Event deliveries after the
      next bank refresh (daily, from about 1:48 AM US Central) and see
      a 200; a 400 means `STRIPE_WEBHOOK_SECRET` does not match.
- [ ] **First-boot passwords out of `render.yaml`** — change
      `SUPERADMIN_PASSWORD` and `ADMIN_PASSWORD` to `sync: false`
      (`docs/architecture/secrets-audit.md`).
- [ ] **SMTP configured** (ops) — set `SMTP_HOST` / `SMTP_USER` /
      `SMTP_PASS` (optionally `SMTP_PORT` / `SMTP_FROM`) on Render
      → Environment so `/forgot-password` actually emails. Gmail +
      an app password works. Until this is set, reset URLs are
      logged at WARNING level and superadmin has to relay them
      manually. See [`deployment.md`](docs/architecture/deployment.md)
      §1 step 4 for the Gmail walkthrough.
- [x] **Error tracking** — landed (BACKLOG E1) in PR #429. Sentry
      Python + React with opt-in via DSN env vars. Both apps share
      one DSN so the Sentry UI shows traces that cross the
      Flask/FastAPI boundary as one event. See
      [`docs/architecture/deployment.md`](docs/architecture/deployment.md)
      §3 for the SENTRY_DSN env var setup.
- [ ] **DB backups verified** (ops) — confirm Render snapshots
      Postgres daily (verify on the current plan via Render →
      Database → Backups). Do a trial restore into a staging DB at
      least once before paid launch. See
      [`deployment.md`](docs/architecture/deployment.md) §4
      "Backups" for the trial-restore steps.
- [x] **Rate limiting** — landed (BACKLOG D6). slowapi on every
      auth route + the two webhooks (Flask-Limiter was retired
      alongside Flask itself in PR #546). `RATELIMIT_STORAGE_URI`
      → Redis in prod; `RATELIMIT_ENABLED` is the kill-switch.
      Tests in `tests/test_rate_limiting.py`.
- [x] **Employee action audit** — landed. Transfers, daily reports,
      batches, return-checks (create/update/delete/payment/loss/
      fraud/reopen), roster (create/reactivate/deactivate/rename),
      employee password resets, and owner-link redemption all
      append an `OperatorAuditLog` row via the in-app
      `record_op_audit()` helper. The full target-type +
      action vocabulary is documented on
      `api.Modules.Audit.Services.recorder.record_operator_action`.
      Regression tests in
      `tests/test_employee_action_audit.py` (7 tests covering
      the formerly-unaudited surfaces).
- [ ] **Stripe LIVE mode** (ops) — swap test → live keys, verify
      via the "Stripe connection" card at `/superadmin/controls`
      Overview. Confirm webhook endpoint is pointed at production
      `/webhooks/stripe`. Step-by-step verification:
      [`deployment.md`](docs/architecture/deployment.md) §3
      "Secrets rotation → Stripe live mode swap".
- [ ] **Re-enable cron services** (ops) — the two crons declared in
      `render.yaml` (`dinerobook-data-retention-purge`,
      `dinerobook-daily-summary`) are suspended by hand in the Render
      dashboard. Until the purge cron runs, no 180-day clock starts for
      a lapsed trial and no store past its date is deleted. Resume both
      there, with the SMTP variables filled in on the daily-summary
      cron. The web service does not need them; both are idempotent.
- [x] **Data retention cron** — landed. `render.yaml` declares
      a `type: cron` service `dinerobook-data-retention-purge`
      that runs `python -m scripts.purge_expired_stores` daily at
      03:15 UTC. Shares the production DB via `fromDatabase:`. CLI
      is idempotent — re-running on a quiet day is a no-op.
      Regression guard in `tests/test_data_retention_cron.py`.
      (Originally invoked via `flask purge-expired-stores`; moved
      to the standalone script in PR #550 when Flask was retired.)
- [x] **CI/CD agents** — landed across PRs #425 (coverage source),
      #426 (SPA build + eslint --max-warnings 0 in CI), and the
      pre-existing "Syntax + Import + Tests" job. Every PR now
      runs:
      - `pytest tests/` (full Python suite ≥2,400 tests).
      - `npm run build` (SPA TypeScript + Vite production build).
      - `npm run lint` (ESLint --max-warnings 0).
      - Python import smoke check via the `Syntax + Import +
        Tests` job declared in `.github/workflows/`.
      Items still desired but not gating: secret-scanning (no
      tool wired yet — the `secrets-audit.md` recurring checklist
      is the manual stand-in), coverage-floor enforcement (we
      track coverage but don't fail PRs on regressions).
- [x] **Deployment runbook** — landed at
      [`docs/architecture/deployment.md`](docs/architecture/deployment.md).
      Covers the Render service / DB layout, first-time
      setup (Stripe webhook + custom domain + secret rotation),
      the routine deploy / roll-back flow, secret rotation
      (Stripe LIVE swap, SECRET_KEY, SMTP, WEBAUTHN_RP_ID),
      schema migrations + Alembic state, backup verification,
      data-retention purge cron, and an incident playbook
      indexed by symptom.
- [x] **Secrets audit** — landed at
      [`docs/architecture/secrets-audit.md`](docs/architecture/secrets-audit.md).
      Repo scan confirmed no live Stripe / AWS / bearer tokens
      committed; only documented dev-fallback values. The Flask-
      era SECRET_KEY safety gate is gone (no cookie session to
      sign) but the seed-password warning survives — fires a
      CRITICAL log line when `SUPERADMIN_PASSWORD` /
      `ADMIN_PASSWORD` are missing in prod (loud but doesn't block
      deploy). See `api/Core/Boot.py::warn_default_seed_passwords`.
      Tests in `tests/test_secrets_audit_safety_gate.py`.
- [x] **CSRF protection** — closed by the Flask removal. Flask was
      the only cookie-authenticated POST surface; `/api/v2/*` uses
      Bearer JWT in the Authorization header, which is naturally
      CSRF-immune (browsers don't attach it cross-origin). Webhook
      endpoints verify provider signatures (Stripe
      `Stripe-Signature`, Resend HMAC). If a cookie-authenticated
      POST surface is ever reintroduced, add CSRF protection at
      that point.
- [x] **Session cookie hardening** — closed by the Flask removal.
      Flask's session cookie was the only one we minted and it
      doesn't exist anymore. The `ds_last_store` slug-tracker
      cookie went with the per-store sign-in page (one sign-in
      page for everyone).

## G-7 — the movement reports (stored; not yet wired to any total)

Passport writes seven NAXML document families to its back-office
folder: PJR (POSJournal, one file per register event) and six
movement reports, one file per family per period close. DineroBook
Processor sends all seven; staging routes each file by its root
element (`stage_journal_file`), and the five movement families with
content land in their own tables, one row per detail, money in
integer cents (`api/Modules/PosImport/Services/movement.py` parses,
`movement_ingest.py` stores and summarises).

| Family | Document | Table |
|---|---|---|
| FGM | FuelGradeMovement | `retail_pos_fuel_grade_movement` — one row per grade × pump position × price tier |
| ISM | ItemSalesMovement | `retail_pos_item_sales_movement` — one row per item × sell price |
| MCM | MerchandiseCodeMovement | `retail_pos_merchandise_code_movement` — department totals |
| MSM | MiscellaneousSummaryMovement | `retail_pos_misc_summary_movement` — payouts, pay-ins, drops, loans, statistics, totalizers |
| TLM | TaxLevelMovement | `retail_pos_tax_level_movement` — taxable / exempt / forgiven sales and tax per level |
| TPM | TankProductMovement | nothing — the file is accepted; the sample is header only |

Element names were taken from a live Passport 23.01 site's export
(three business days, every family, `PrimaryReportPeriod` 2). That
export is store data and is not in the repo; tests use synthetic
fixtures of the same shape (`tests/Modules/PosImport/movement_fixtures.py`).

**What the data settled.**
- **The MSM "2×" is a subtotal, not double counting.** An MSM row
  with no `MiscellaneousSummarySubCodeModifier` is the subtotal of the
  rows of the same code / sub code / tender that have one. On all
  three days `payouts/total` = `payouts/vendorPay` (no modifier) = the
  sum of the `payouts/vendorPay/3` rows; adding every vendorPay row
  is what gave 2×. **Sum the leaves or use the subtotal, never both.**
  Not every code works that way: `totalizer/sales` repeats an
  identical leaf with no subtotal, so no MSM code can be summed
  wholesale either. The day view marks rows `subtotal` / `part`
  (`msm_roles`) and adds nothing up.
- **FGM non-resettable totals belong to the pump position**, not the
  price tier: the file states them once per position and each tier
  row repeats them. They are lifetime meters — read one per (grade,
  position), from the latest report of the day, never summed across
  tiers (`summarise_fuel`).
- **A re-sent report replaces its rows.** The replace key is (store,
  family, business date, begin date + time, primary + secondary
  report period). The periods are in the key so a shift report that
  starts when the day starts can never overwrite the day report.
- Columns that stayed empty on all three days at this site: FGM
  discounts, dispenser discounts, pump tests, tax-exempt volume; ISM
  `TransactionCount` and discounts; MCM discounts; TLM refunded,
  exempt and forgiven-refunded amounts. Connect 2–3 more
  stores before deciding which of them to show or drop.

**Still to do (not built — each needs the owner's go-ahead):**
- [x] Movement figures on the store daily book's lines (owner's
      go-ahead, 2026-11-22): taxable, non tax, sales tax, fuel,
      lottery and lotto sales and paid out, money orders and
      transfers with their fees, check fees, cards, pay-at-pump cards
      and payouts. Opt-in per store (`register_day_book`), shown under
      each line as the register's figure, never over a typed number
      (`api/Modules/StoreBook/CLAUDE.md`). The Retail P&L reads the book.
- [ ] After the Retail clean-up release (2026-12-30): drop
      `cash_counted_cents` and `notes` from `retail_register_close`
      (no model maps them; `WAITING` in
      `tests/Core/test_no_leftover_columns.py`). Booking the register's
      files still writes the closes; the Dashboard's sales, the
      department reports and the journal export read them.
- [ ] A field of the store's own is matched to a built-in line by the
      line's English name (`stand_ins`). One typed in Spanish ("Compras
      en efectivo") and deleted does not stand in for "Cash purchases";
      beside a live one only the page refuses the built-in line by its
      Spanish name, the server by the English one. Nor does one that got
      another name: "House account" typed by hand, then renamed, is other
      money on the days before the rename too, so a day sent again fills
      the built-in line beside it.
- [ ] Commission of money typed by hand on a field two departments share,
      when they leave it (on `main` too, before the field's Delete). Made
      the same day and moved off (or deleted) that day, in one save or two:
      the last one alone has the commission of all of it ("Air pump" 5%,
      "Bait" 50%, 100.00 typed: 5.00 becomes 50.00). One deleted before
      2026-12-10 beside one still used: its percent takes over the typed
      days when the other leaves, and the other's is back when it is added
      again on the field. Added again after the field was deleted, the total stays and only
      its line on the Retail P&L changes (lottery or other commission).
      `remember_line` (`api/Modules/StoreBook/Services/accounts.py`)
      needs a rule of its own: whose percent typed money has.
- [x] Chart of accounts (owner, 2026-11-28): a store says which
      daily book line each register department goes to, added or
      subtracted (`/account/chart-of-accounts`, same flag). The default is
      the department's type, so nothing moves until a store changes
      it (`api/Modules/StoreBook/CLAUDE.md`).
- [x] A store's own daily book lines (owner, 2026-11-28; "Custom
      fields" on the Chart of accounts since 2026-12-29, a box of its
      own, off until the platform turns it on): add a field (name, In or
      Out), rename / delete its own, switch a built-in one off;
      departments go on them on the same page
      (`api/Modules/StoreBook/CLAUDE.md`).
- [x] Retail P&L (owner, 2026-12-22; `api/Modules/RetailPL/CLAUDE.md`):
      store and fuel profit for any dates, typed amounts and changed
      figures beside the bank.
- [x] Expenses typed on the Daily book's Expenses tab, Retail's own
      expense names, money services and Retail apart (owner,
      2026-12-30; `api/Modules/RetailPL/SCENARIOS.md`).
- [ ] After the Expenses release: take `_ASKED_BY_OLD_PAGES`
      (`module_check_cashing` for a page left open over the deploy) out
      of `api/Modules/Billing/Services/feature_flags.py`, with its test.
- [ ] Retail's own Data export (expenses, purchases, Daily book) and a
      Retail daily summary email: today both hold money services only.
- [ ] Typing beside an automatic bank on the MSB pages (owner,
      2026-12-22, audited): the Monthly P&L locks a line one bank row
      feeds; a day whose cash nobody counted reads as a loss. Built:
      the same money once, a typed number kept, signed refunds.
- [x] Store's own lines on a P&L (the Retail P&L). Also built: formulas, lines carried from the day
      before, lines left out of the total (#1130), In / Out (#1146).
- [x] Payment types are the store's (owner, 2026-12-14): the Chart of
      accounts page's Payment types tab says what each register number
      is (cash, card, pump, none); the bell names a number nobody set
      (`api/Modules/StoreBook/CLAUDE.md`). A store adds one itself, and
      one may have a line of its own in Out (owner, 2026-12-24). Every
      store starts with the six usual numbers set up (owner,
      2026-12-28); it changes them, or deletes them with the Delete box.
- [x] A department's discounts and refunds can go on their own lines
      (#1160, 2026-12-17).
- [x] Fuel book (owner, 2026-11-28; on in every Retail store since
      2026-12-28, the `fuel_book` switch turns it off): `/fuel` with
      Daily and Grades tabs. Gallons sold by grade from the register's
      fuel report, deliveries and the closing stick typed, the book
      inventory and over / short; Plus as a blend of the tanks
      (`api/Modules/Fuel/CLAUDE.md`).
- [x] Fuel invoices (#1152) and fuel payments (#1153), 2026-12-16.
- [x] Regular, Plus and Super ready in every store (owner,
      2026-12-29; `api/Modules/Fuel/Services/ready_grades.py`).
- [ ] Fuel book, not built yet: the fuel page's link to the daily
      book's fuel line; a fuel payment's card total typed by hand; a
      low-tank alert (a bell item).
- [x] Platform staff (owner, 2026-11-30): the superadmin makes staff
      roles from every superadmin feature and staff logins; every
      `/superadmin` route asks its permission (`api/Modules/Staff`).
- [ ] Platform staff, not built yet: refuse a staff login's email on
      the store side too (sign-up, adding an employee, an owner
      invite); giving
      a staff user only some stores; the store side's own roles
      discussion (owner, next).
- [ ] Before switching `register_day_book` on beyond the first store:
      check a second site against its current back office, and first
      compare its six ready-made payment numbers with Passport's Tender
      Code Report and set the others. Settled since: which date a period
      belongs to (the date holding most of it, #1150 / #1157) and closing
      cash (counted cash in the box, the register's expected figure
      under it).
- [ ] Only business-day reports (`PrimaryReportPeriod` 2,
      `DAY_REPORT_PERIOD`) are summarised; confirm what other
      periods a site sends before using them.

## Fuel prepay — left open by the 2026-11-20 audit

Every file of two stores' real exports (105,171 files) was run
through the readers and the day books. All read, every day's
tenders match what was due, nothing is counted twice. The fix that
shipped with this entry pairs a prepay CANCEL ticket, and the
suspended middle ticket of a three-ticket chain, with the deposit
they replace (`_supersede_unlinked` in
`api/Modules/PosImport/Services/naxml.py`). Still open (each needs
the owner's go-ahead):
- [ ] **Voided completion** (7 deposits): the deposit stays a sale
      by design (`test_void_completion_keeps_the_deposit`), but its
      fuel never reaches the department lines.
- [ ] **Deposit with nothing after it** (10): the completion file is
      missing or the customer never pumped; the files can't tell.
- [ ] **3 tickets right after an already-completed deposit** may
      repeat that deposit's store items (small amounts).
- [ ] **Across business days**: a cancel or chain ticket on another
      day than its deposit is not paired (the staged lookup is keyed
      on `prepay_key`); the live hourly chart counts the deposit
      until the day is committed.
- [ ] **Days booked before the fix** keep their old figures until
      re-booked.
- [ ] Check a day against Passport's own MSM day report once a store
      has both the MSM and that day's PJR files on the server.
- [ ] In the files, shown nowhere: safe drop amount, register
      alerts, refund / void reasons, price overrides, promotion
      amounts, loyalty, kiosk order number, food stamps in the
      drawer, tax per tax level. (Card holder and age-check ID data
      stay unsaved on purpose.)

## ACH auto-reconcile — left for later (owner, 2026-12-14)

Built behind `ach_auto_reconcile` (`api/Modules/Batches/CLAUDE.md`).
Not built yet:

- **A bank account shared by several stores** (owner: "not now, but
  for sure if needed eventually"): one company debit covering two
  stores' pulls from one account.
- **One debit split across pulls, or one pull in several debits**:
  today a pull matches exactly one bank row.
- **A bank account picker per schedule**: today every linked account
  of the store is searched, narrowed by the bank words.
- **A different formula per company beyond the ticks**: the ticks
  cover the parts; a fixed fee per pull is not a part yet.

## Nice to have (post-launch)
- [ ] **Universal product catalog follow-ups (shipped 2026-11-19 with
      the Modisoft price book import).** Price-book items saved before
      `retail_product` existed link only when they are edited or
      re-imported: a one-off backfill (run on Render, owner's call)
      would feed every live store's GTINs into the shared catalog at
      once. Later: a superadmin screen to correct a shared name
      (`is_verified`), brand and NACS category, and a vendor-file
      source of verified names.
- [ ] **Accountant follow-ups (D1 shipped 2026-11-04 as one login per
      store; the in-app store switch shipped 2026-11-05 as linked logins).**
      Not built, ask the owner first: a one-click "remove from all my stores" for the
      owner; MSB daily book view-only for accountants (owner left it
      off); Store reports (retail) for accountants — the server list
      only carries `/reports/*`, `/monthly/*`, the Retail P&L, the
      expenses and the tax pack.
- [x] **Daily Book Money Transfers — editable per-company breakdown.**
      Landed. New `GET/PUT /api/v2/daily/{store}/{date}/mt-breakdown`
      endpoints back the Transfers tab: each row carries saved
      (operator's last entry) + auto (transfer-log aggregate) so
      the form pre-fills from saved-when-present, auto-otherwise.
      Save fires a bulk-replace into `MoneyTransferSummary` AND
      syncs the grand total into `DailyReport.money_transfer` in
      one transaction. Locked-day → 403. Service + Pydantic schemas
      + 9 unit tests (read defaults, auto/saved pull, unknown-company
      ordering, bulk-replace, idempotency, zero-row skip, locked guard,
      empty-rows-preserves-money_transfer).
- [x] **Multi-device auto-refresh on the Transfers list** — landed.
      `useTransfers` now accepts a `pollMs` parameter that wires
      TanStack Query's `refetchInterval`; the `/app/transfers`
      route passes 20_000ms by default. Polling pauses while a
      debounced search query is mid-flight (`qDraft !== q`) so we
      don't double-fetch on every keystroke, and the
      `refetchIntervalInBackground=false` default pauses the timer
      when the tab is hidden. The header carries a "Live · synced
      HH:MM" pill so the cashier sees the freshness at a glance.
- [x] Auto-fill `federal_tax` at the store's configured rate —
      landed. New/Edit Transfer forms now show a read-only
      "Federal tax preview" field that updates live as the
      cashier types. Mirrors the server-side rule in
      `api/Modules/Transfers/Services/tax.py` (exempt for Bill
      Payment / Top Up / Recharge, and for US-domestic recipients
      even on Money Transfer). The number is purely a preview;
      the server still recomputes on save per CLAUDE.md invariant
      #9. Hook + helper: `previewFederalTax` in
      `frontend/src/api/transfers.ts`.
- [x] Backfill script for `federal_tax` on historical transfers —
      landed. `python -m scripts.backfill_federal_tax` dry-runs by
      default + prints how many rows would change; pass
      `--commit` to write. Reuses the same `federal_tax_for`
      helper the create/edit routes use so the math can't drift
      from the live path. Honors Bill Payment / domestic-country
      exemptions and is idempotent (rerunning is a no-op). Tests
      in `tests/test_backfill_federal_tax.py`.
- [x] Dedicated `/customers` page with search / merge-duplicates —
      landed. ``/app/customers`` already had search + CSV export;
      this batch shipped the "Merge duplicates" mode + the
      backing endpoint. Admin / owner picks two customers, the UI
      shows winner / loser side-by-side, and confirming fires
      ``POST /api/v2/customers/{winner_id}/merge`` which:
      * re-points every ``Transfer.customer_id`` from loser →
        winner across the owner umbrella,
      * deletes the loser ``Customer`` row,
      * stamps an ``OperatorAuditLog`` entry (target_type=
        ``customer``, action=``merge``).
      Atomic — any failure rolls back the whole transaction.
      Cross-umbrella merges 404 (same shape as a non-existent
      id, so a cashier probing the API can't tell "this id exists
      somewhere" from "no such id"). Cashiers get 403 because the
      operation is destructive. Inline-edit (separate from merge)
      is still a backlog item.
- [x] Recipient suggestions — landed. When the cashier picks a
      sender (``customer_id`` set via SenderAutocomplete), a row
      of "recent recipients" chips appears above the
      ``recipient_name`` input. Each chip is one of the last 5
      distinct recipients that customer has sent to (umbrella-
      scoped, canceled / rejected transfers excluded). Tapping
      a chip fills name / country / phone in one action — the
      country only applies if it's still in the dropdown's
      canonical list, so legacy free-text values don't break
      validation. Component:
      ``frontend/src/components/RecipientSuggestions.tsx``;
      wired into the shared TransferForm (New + Edit transfer). Backed by
      ``GET /api/v2/customers/{id}/recent-recipients``.
- [x] **Announcement banner in the SPA chrome** — landed. New
      `GET /api/v2/announcements/active` returns the slim
      `{id, message, level}` rows the banner needs (no audit /
      schedule fields leak to non-superadmin callers). Open to
      every authed role — admin, employee, owner, superadmin.
      `<AnnouncementBanner>` mounts inside `AppShell` between
      the topbar and the routed content; per-banner dismiss is
      stored in localStorage so a cashier closing it on one
      device doesn't suppress it on the back-office laptop.
      Polls every 5 minutes (pauses in background tabs). Tests
      in `tests/Modules/Announcements/test_announcements_controllers.py`
      cover the auth-open contract, slim shape, expired/scheduled/
      inactive omission.
- [x] Rich text / markdown links in announcements — landed.
      `<AnnouncementBanner>` auto-links bare `http(s)://...` URLs
      in the message body (trailing sentence punctuation is
      stripped so "see https://x.com/post." doesn't include the
      period). Anchors open in a new tab with `noopener`. No
      markdown parser pulled in — the only rich-text need
      operators actually surface is clickable links, and
      tokenising `http(s)` URLs covers ~100% of that.
- [x] Scheduled announcements — landed. The Announcement create
      endpoint accepts an optional `start_at_iso` (ISO-8601 UTC);
      omit / empty starts the banner immediately. expires_days is
      measured from start_at_iso so a scheduled banner gets its
      full visibility window. The existing `active_announcements`
      visibility helper already skipped not-yet-started rows.
      Superadmin → Announcements form has a "Schedule for later"
      datetime-local input; history table shows a "scheduled · in
      4h" pill for future rows. 5 new controller tests cover the
      future / past / empty / bad-parse / expiry-from-start_at
      cases.
- [ ] CAPTCHA on `/forgot-password` if bot traffic shows up.
- [x] Mask phone numbers in list views per compliance — landed.
      `maskPhone` helper in `frontend/src/lib/format.ts` keeps
      the last 4 digits + replaces the rest with middle dots.
      Applied to `/app/customers`, `/app/reports/top-customers`,
      and `/app/reports/top-senders`. Customer / transfer detail
      pages still show the full number on click-through.
- [x] CSV export on the customer directory — landed.
      `GET /api/v2/customers/export.csv` returns every customer
      in the owner umbrella alphabetically, admin-only. Frontend
      has an "Export CSV" button on `/app/customers` for admin /
      owner / superadmin roles. Tenancy from JWT (not query
      param) so cashiers can't pivot to another store. Tests in
      `tests/Modules/Customers/test_customers_controllers.py`.
- [x] **Email locked-day digest to owner** — landed. The FastAPI
      lock controller fires `send_locked_day_digest(report)` on a
      was-not-locked → locked transition; recipient query +
      static copy live in
      `api/Modules/Notifications/Services/locked_day_digest.py`,
      template at `templates/emails/locked_day_digest.html`,
      opt-out toggle on `User.notify_locked_day_digest` (default
      TRUE, flipped off on Resend complaint webhook).

## Compliance (gated on check-cashing feature)
- [ ] **OFAC SDN screening** — once we expand from remittance
      bookkeeping into check cashing (or any role where DineroBook
      acts as the regulated party rather than a pure ledger of what
      Intermex/Maxi/Barri already screened), implement weekly SDN
      list ingest + nightly customer-name match + flagged-customer
      review queue. Today this isn't required because the money-
      transfer companies do the screening upstream and DineroBook
      is downstream bookkeeping; if/when check cashing lands, this
      becomes a regulatory must-have and should ship in the same
      release.
- [ ] **One-click CTR filing for check cashing** (owner, 2026-11-09:
      Lytcheck's main selling point, "definitely on our list"). PR 6a
      built detection, the CTR details at the counter, the Compliance
      page and saving the BSA ID (CheckCashing INVARIANTS "CTR"). Still
      to do: the BSA E-Filing batch XML file download (and the test
      forms a first-time batch filer sends FinCEN), then direct
      filing (FinCEN SDTM, needs FinCEN's approval). Suspicious
      activity reports (SAR) go in the same piece of work.

## Stripe Issuing (research first, then build)
- [ ] **Phase 1: Research.** Stripe Issuing lets us mint virtual or
      physical cards tied to a funded Issuing balance. Open questions
      before any code: (a) money-transmitter licensing implications
      — does issuing a payment card to a store change DineroBook's
      regulatory category in any state where the store operates?
      (b) Cardholder vs. company card model — issue to the store
      entity, or to individual employees with spending limits per
      role? (c) Funding model — auto-sweep from the store's bank
      account (Stripe FC), pre-funded balance, or credit line?
      (d) Reconciliation flow — Issuing transactions land via
      webhook; do they auto-post to the daily book as expenses, or
      flow through bank-rule categorisation like FC transactions?
      (e) Liability for fraud / disputes / chargebacks — who eats
      the loss if a card is cloned? Until these are answered with
      legal + Stripe-account-manager input, do not start
      implementation.
- [ ] **Phase 2: Wiring (after research clears).** New
      `IssuedCard` + `IssuedCardTransaction` models, Stripe
      Issuing webhook handler, per-store cardholder onboarding
      flow on `/admin/settings`, transaction list + categorisation
      UI mirroring the bank-transactions page, monthly P&L
      auto-feed for Issuing-tagged categories. Ship behind
      `addon_issued_cards` feature flag (default False; turn on
      per-store as part of beta program).
- [x] Helpers (`simplefin_fetch`, `simplefin_claim_token`, `get_sfin_cfg`),
      routes (`/bank/setup`, `/bank/disconnect`, `/api/bank/refresh`),
      legacy `<details>` section on `/bank`, `bank_data`/`bank_error`/`cfg`
      context on the dashboard, and the CLAUDE.md section-map entry —
      all removed in 2026.
- [x] `SimpleFINConfig` model + `_STORE_OWNED_MODELS` entry removed.
      `simplefin_config` table dropped via `_drop_legacy_tables()` on
      next boot (idempotent, `DROP TABLE IF EXISTS`).

## Code quality
- [x] **Inline-CSS audit (closed by Flask removal).** D1 retired
      most templates; the rest (`base.html`, `_base_chrome.html`,
      `admin_settings.html`, `error.html`, `login.html`) all went
      away in PRs #546–#550 when Flask itself was removed. Only
      `templates/tv_display_public.html` + `templates/offline.html`
      survive — both standalone, both already on `--db-*` tokens.
- [x] **Browser smoke layer — make CI green** (2026-12-24). The tests
      failed on every run behind `continue-on-error`: the sign-in form
      had changed, and the test server shared one in-memory database
      connection between threads, so pages came back 403 / 404. Now the
      server has its own database file, each page is checked by its
      heading and its API calls, and a failure blocks the merge.
- [ ] Graduate inline chat smoke tests to committed regression tests in
      `tests/`. Current gap: subscription, superadmin controls, customer
      directory, forgot-password flow.
- [x] `pytest-cov` report + target ≥ 80% line coverage. Landed —
      the CI workflow runs `coverage report --fail-under=80`
      (currently passing at ~93%, scope is `--source=api`).
- [x] Split `app.py` into Flask blueprints, then delete both.
      Blueprint split landed via D2 (29 phases); the entire
      monolith + blueprints + Flask itself were retired in
      PRs #546–#550 (see the "Flask removal — complete" entry
      at the top).
- [ ] Replace the PR description smoke-test lists with committed tests
      so the "Test plan" checklist can stay short.
- [x] **Data-fn unit tests for 5 superadmin reports** — closed
      out during the Reports → FastAPI migration. The functions
      moved to ``api/Modules/Superadmin/Services/reports.py``
      and gained coverage in the matching test modules:
      ``trial_expiry_timing`` in ``test_conversion_service.py``
      (``churn_cohort`` was removed on 2026-12-04);
      ``bank_sync_adoption`` + ``tv_display_adoption`` in
      ``test_adoption_service.py``; ``login_activity`` in
      ``test_reports_service.py``.
- [x] **SQLAlchemy 2.0 migration** — landed (PR #551). 507
      ``Model.query.X`` sites across 127 test files swept to
      ``db.session.query(Model).X`` (filter_by / filter / all /
      first / one / count / delete / update / ...). ``.get(id)``
      sites rewritten to ``db.session.get(Model, id)``. The
      ``LegacyAPIWarning`` no longer appears in the suite output.
      The optional further step — moving to ``db.session.execute(
      select(...))`` — is a much smaller and cosmetic delta and
      can ride a separate cleanup whenever it's worth doing.
- [x] **Hex sweep on `daily_list.html`** — closed by Flask
      removal. The Jinja calendar template was retired in PRs
      #546–#550; the SPA's daily-book surfaces use `--db-*`
      tokens via co-located CSS Modules.

## AI helper bot ("Dino")
- [x] **v1 — searchable help center (no LLM, $0 forever).**
      Shipped.  Floating green ``?`` bubble bottom-right on
      every authenticated route (mounted in ``AppShell`` inside
      ``RequireAuth`` so it never bleeds onto landing / login).
      Click → modal panel with a search input + ranked answer
      cards.  Backdrop click / ESC / × button close.
        * Registry: ``frontend/src/lib/help/registry.ts`` —
          ~26 Q&A entries covering daily workflow, reports,
          time clock, customers, notifications, billing.
          Each carries a title, hidden ``keywords`` (synonyms),
          inline HTML body, optional ``deepLink``, and an
          authored ``weight`` for the empty-query fallback
          ordering.
        * Search: ``frontend/src/lib/help/search.ts`` —
          token-overlap + whole-query-substring scoring.  No
          Fuse.js dep; ~30-line scoring function ships fewer
          KB than the library for a 26-entry corpus.  Empty
          query returns top-N by weight so the panel is never
          blank.
        * Adding a new Q&A is a one-file edit; no plumbing
          changes.  The same registry feeds the v2 LLM
          fallback's system prompt as ground-truth.
- [ ] **v2 — Claude Haiku 4.5 fallback** when the FAQ search has no
      good match. Single-turn Q&A; system prompt embeds the same
      answer registry plus DineroBook product facts (sidebar map,
      plan matrix, report catalogue). Use prompt caching on the
      system prompt so repeat questions are ~$0.0005 each. Rate-limit
      20 msgs/user/hour. Feature-flag `addon_ai_helper` (default
      True; gate behind Pro plan if cost grows). Tests mock
      `anthropic.Anthropic.messages.create`.
- [ ] **v3 — context-aware** — pass the current route + user role to
      Dino so "how do I do this?" on `/daily/2026-05-04` knows it's
      being asked about the daily book. Pure prompt-engineering on
      top of v2.

## Settings surface — roadmap

PR #94 landed `/account/profile` + `/account/security` as the per-user
pages every role reaches. The rest of the Settings surface still has
gaps. Ordered by "what I'd do next" at the top.

## Email deliverability polish
- [ ] **BIMI logo in Gmail** — the sender avatar currently shows as a
      gray circle. Fixing it takes three pieces of work, all small:
      (1) tighten the DMARC record from `p=none` to `p=quarantine` at
      Cloudflare DNS (safe given only Resend sends from `dinerobook.com`
      today); (2) host a DineroBook logo in SVG Tiny 1.2 format at a
      stable public URL (e.g. `https://dinerobook.com/static/bimi.svg`
      — needs a square viewBox, no raster images, no gradients);
      (3) add a BIMI DNS record at Cloudflare: `default._bimi.dinerobook.com`
      TXT `v=BIMI1; l=https://dinerobook.com/static/bimi.svg;`.
      Gmail starts showing the logo within a day or two once DMARC is
      enforced. A Verified Mark Certificate (~$1500/yr from DigiCert
      or Entrust) would make the logo appear on more clients, but
      Google's unverified variant is free and covers Gmail + Apple
      Mail for the vast majority of users. Defer the VMC until
      Gmail's unverified logo is actually live + we've seen real user
      impact.
- [x] **Resend delivery webhooks** — landed. `/webhooks/resend`
      verifies the Resend (svix) signature header and stamps an
      `EmailEvent` row per (event-type × recipient) tuple. Hard-
      bounce events set `User.email_bounced_at` so future
      `_send_email` calls skip the address; complaint events
      additionally flip every `notify_*` toggle to False. The
      route is `csrf.exempt`-listed (external caller, no session
      cookie) and rate-limited at 120/min (signature verification
      is the actual auth). See `app.py` `resend_webhook()` for
      the handler.
- [x] **Announcement-broadcast email** — landed. Ticking the
      "Also email all users" checkbox on the superadmin
      Announcements form now actually sends the email via the
      D5 enqueue path. ``broadcasts.broadcast_announcement``
      is the worker entry-point (top-level, primitive args so
      RQ can pickle it). In sync mode the orchestrator runs
      inline before the response returns; in queued mode
      (Redis activated) it pushes to RQ. Scheduled banners
      defer the broadcast until the schedule activates — the
      CLI replay is still available for that. Underlying
      ``broadcasts.run()`` was already idempotent on
      ``broadcast_sent_at`` so retries / replays are safe.
      Opt-out toggle on ``/account/notifications`` and the
      ``emails/announcement.html`` template were already
      shipped; this closes the missing trigger.
- [x] **Daily summary email** — landed. Per-store nightly close-out
      digest sent to opted-in admins + linked owners. Body carries
      transfer count, send volume, receipts, disbursements, over /
      short, and net position for the prior day. Quiet days (no
      transfer + no daily-report row) skip the email entirely so
      we don't spam zero-volume stores.

      Vertical slice landed:
      * Service: ``api/Modules/Notifications/Services/daily_summary.py``
        — ``compute_daily_totals``, ``eligible_recipients``,
        ``stores_with_activity``, ``run`` (orchestrator stamps
        ``Store.daily_summary_sent_for`` for idempotency), and
        ``send_daily_summary`` (D5 worker entry-point).
      * Template: ``templates/emails/daily_summary.html``.
      * CLI: ``scripts/send_daily_summaries.py`` with
        ``--date YYYY-MM-DD`` for backfills.
      * Cron: ``dinerobook-daily-summary`` in ``render.yaml`` at
        10:00 UTC daily (each store summarizes its own yesterday,
        so the run waits for every zone's midnight).
      * Migration: ``7a1c93f0d2b8`` adds
        ``User.notify_daily_summary`` (opt-out, default True for
        admins/owners) + ``Store.daily_summary_sent_for`` (dedup).
      * Notifications endpoint exposes the toggle + a
        ``daily_summary_applies`` predicate (employees get a
        greyed-out informational row).
      * SPA toggle on ``/app/account/notifications`` next to the
        locked-day digest toggle.
      * Tests: 15 service tests + 3 toggle tests + 3 CLI tests.
- [ ] **DMARC reporting mailbox + dashboard** — once DMARC is tightened
      for BIMI, the `rua=` address receives daily XML aggregate reports
      from receivers. Parse them into a superadmin page showing which
      senders are passing/failing SPF/DKIM for our domain. Catches
      misconfigured Google Workspace setups before they break
      deliverability.

### Personal (`/account/*`)
- [ ] **Notifications page** — toggles for email + push. v1 below;
      follow-ups include announcement-broadcast email (needs a new
      sender in the superadmin announcement POST) and daily-summary
      email (needs a new cron). Ship the senders alongside the
      toggles, not before — empty toggles are a trust-eroder.
- [x] **Sessions / active devices** — landed.
      ``/app/account/sessions`` (new Devices sidebar entry under
      Account) lists every browser the current user is signed in
      on. Backed by the refresh-token chain: each ``/auth/login``
      call mints a stable ``session_id`` UUID that propagates
      forward through every ``rotate()``, so a chain of refresh
      tokens for one browser collapses to one panel row. The JWT
      now carries a ``sid`` claim so each request can identify
      its own session cheaply.
      Three endpoints:
        * ``GET /api/v2/auth/sessions``
        * ``DELETE /api/v2/auth/sessions/{session_id}`` (revoke one)
        * ``DELETE /api/v2/auth/sessions/others`` (revoke every
          session except the current one — "Sign out everywhere
          else").
      Per-row User-Agent + IP are captured on login and
      re-captured on every rotation. Migration ``9c5e21a4f8b3``
      adds the columns + an index on ``(user_id, session_id)``.
      Tests: 13 service tests + 11 endpoint tests cover the chain
      collapse, current-session flag, cross-user isolation,
      legacy-NULL bucket, and per-row JSON shape.
- [x] **Audit log (mine)** — landed.
      `GET /api/v2/auth/activity` returns the cross-store
      `OperatorAuditLog` + `TransferAudit` rows authored by the
      current user, paginated 50/page newest-first. Open to every
      authed role — a cashier sees their transfers, an admin sees
      their admin actions, a multi-store owner sees rows from
      every store with `store_name` attached for disambiguation.
      Frontend lives at `/app/account/activity` (new sidebar
      entry under Account). Service in
      `api/Modules/Audit/Services/my_activity.py`; tests in
      `tests/Modules/Audit/test_my_activity_endpoint.py` (10
      cases: auth gating, my-rows-only, store_name attachment,
      target/action filters, transfer-vs-other-target suppression,
      ordering, pagination).
- [ ] **Personal API tokens** — scoped tokens for scripts /
      integrations. Postpone until someone asks.
- [ ] **Connected accounts (Google / Apple SSO)** — premature today;
      passkeys cover most of the "sign in without a password" need.

### Store (`/admin/settings`)
- [x] **Store timezone** — landed. New ``Store.timezone`` column
      (whitelisted IANA strings, validated on PUT
      ``/api/v2/admin/store-info``) plus a settings-page dropdown
      so admins set the default for cashiers who haven't
      customized their own ``User.timezone``. SPA renders through
      a single ``frontend/src/lib/datetime.ts`` helper.
      2026-10-09: the store's zone now applies everywhere. Order is
      ``store TZ → user TZ (store-less principals) → device``, sent
      once on ``/auth/session-status`` (``timezone``) and set by
      ``DisplayTimezone`` in the shell, so employees get it too.
      ``parseTimestamp`` reads the server's offset-less UTC strings
      as UTC (every time had been shown off by the UTC offset);
      ``todayIso`` / ``storeNow`` are the store's day; datetime-local
      inputs go through ``zonedInputToUtcIso``. Server: store-scoped
      "today" is ``Core.Clock.local_today(store.timezone)``
      (dashboard, return-check status dates, report/CSV period
      defaults, the tax-pack default year, the daily-summary cron's
      per-store "yesterday", ``ReturnCheck.days_outstanding(today)``;
      ``Core.Clock.store_local_today(db, store_id)`` when only the
      id is at hand). Platform-wide superadmin defaults stay UTC.
- [~] **Store hours** (open/close per day) — schema + admin UI
      + read-side indicators landed.
      Schema: ``Store.store_hours`` is a JSON list of 7 entries
      (Mon-first, ``{day, open, close, closed}``); migration
      ``8a4b2e9d7c61`` adds the column idempotently.
      ``Admin.Services.store_hours`` owns validation (exactly 7
      entries, unique days, ``HH:MM`` 24-hour times, open<close
      unless closed), read-side coercion, and an ``is_open_at``
      predicate that powers both backend gates and SPA
      indicators. NULL on read renders a sensible Mon-Sat 9-6 /
      Sun closed default so the operator can save in one click.
      SPA: Dashboard carries an "Open now" / "Closed now" pill
      (uses store.timezone for the comparison), and the New
      Transfer form shows a soft yellow warning banner when the
      cashier is logging outside hours. ``getOpenStatus`` in
      ``frontend/src/lib/datetime.ts`` is the single source of
      truth.
      Server-side gating: ``Store.enforce_business_hours``
      boolean (default False, migration ``e5b4c3d2f1a9``) +
      a controller helper that calls ``is_open_at`` against
      ``store_now(store.timezone)`` and refuses transfer
      create / update with 422 when the toggle is on and
      outside hours. Settings page exposes the toggle right
      under the 7-day editor.
      Peak-hour heatmap landed too: new
      ``GET /api/v2/dashboard/peak-hours?days=N`` aggregates
      transfers into a 7×24 grid keyed on (weekday, hour-of-day)
      in the store's local timezone. Admin dashboard renders
      it via ``PeakHoursHeatmap`` — neon-green intensity ramp,
      dashed amber outline on cells outside the configured
      ``store_hours`` window so off-hours activity stands out.
      Excludes canceled / rejected transfers from the counts.
- [x] **Transfer receipt** — live for every store since 2026-12-16
      (`transfer_receipt` is a permanent feature); its logo, footer and
      tax id are in Store settings → Money services.
- [ ] **Currency / locale** — hardcoded USD today. Needed before any
      non-US expansion.
- [x] **Data export (`/app/admin/data-export`)** — shipped.
      Single hub for every authed CSV / ZIP download:
        * Year-end tax pack (ZIP) — bundles transfers + monthly
          P&L + closed daily books for a calendar year.
        * Customer directory CSV — every customer row across the
          owner umbrella.
        * Transfers CSV — custom date range.
        * Time-clock entries CSV — custom date range, includes
          derived ``late_minutes`` from the lateness Service.
        * Audit log CSV — full operator + transfer audit feed
          for the principal's store, honors the same filters as
          the SPA audit-log page.
        * Pointer card to the per-report CSV exports on
          ``/app/reports/*`` (each renders its own toolbar).
      All endpoints share the JWT-scoped tenancy + role gating
      pattern (admin / owner / superadmin only).
- [ ] **Webhooks** — "notify my POS / accounting app when a transfer
      is saved."
- [ ] **Integrations (QuickBooks, Square, Zapier)** — big-ticket
      feature, high owner-operator value.
- [ ] **Receipt printer setup** — USB / Bluetooth thermal printer
      picker. Today cashiers print from the browser dialog.

### Time clock / payroll
- [~] **Time clock v1 + admin CRUD + approval workflow** —
      landed. Per-StoreEmployee shift tracking
      (``TimeClockEntry`` table, migrations ``f6e7a8b9c0d1``
      + ``a9c2b4e7d1f5``). Endpoints:
      ``POST   /api/v2/timeclock/clock-in``,
      ``POST   /api/v2/timeclock/clock-out``,
      ``GET    /api/v2/timeclock/status``,
      ``GET    /api/v2/admin/timeclock?from=&to=&store_employee_id=``
      (returns ``total_hours`` + ``approved_hours`` +
      ``pending_hours``),
      ``POST   /api/v2/admin/timeclock`` (admin back-fill),
      ``PUT    /api/v2/admin/timeclock/{id}`` (admin edit —
      can change ``status`` ∈ ``pending / approved / rejected``),
      ``DELETE /api/v2/admin/timeclock/{id}`` (admin remove),
      ``GET    /api/v2/admin/timeclock/{id}/history`` (per-entry
      audit chain).
      Schema columns: ``status`` (defaults ``pending`` on
      every fresh entry — clock-in, clock-out, admin back-fill)
      and ``adjusted`` (auto-set True on any non-no-op admin
      edit, including a pure status change). Only approved
      hours count toward payroll headlines.
      Server-side guards: one open shift per employee (409 on
      double-tap), inactive roster members can't punch,
      cross-tenant ids → 404, admin edits validate
      open<close, hours_worked recomputed on every clock-out
      / admin edit. Audit row per punch + per admin mutation;
      the admin ``admin_update`` summary carries a field-level
      diff so the per-entry history view replays what changed.
      SPA: ``/app/timeclock`` punch page for all roles,
      ``/app/admin/timeclock`` payroll history with:
        * 3 KPI tiles (Approved / Pending / Total hours)
        * per-employee grouping (one card per roster member,
          date-range header above each)
        * status + adjusted pills on every row
        * inline Edit / Logs / Delete on desktop, single
          "Actions" button that opens a Logs / Overview /
          Edit / Delete bottom sheet on narrow viewports
          (matches the inspiration screen)
        * status dropdown in the Edit modal
        * "+ New entry" modal for admin / owner
      Sidebar entries under Workspace (Time clock) and Finance
      (Payroll). v2 items below.
- [x] **Time clock v2 — passkey-required punch** — landed.
      Per-store ``timeclock_require_passkey`` toggle (default
      off) + new ``store_employee_passkey`` table that mirrors
      the existing user-side ``Passkey`` shape but keys on
      ``StoreEmployee.id`` (since cashiers share an
      ``employee`` ``User`` login). Migration
      ``b3d5e7f9a2c1`` adds both columns idempotently.
      Endpoints:
      ``POST /api/v2/timeclock/passkey/challenge`` (mints a
      WebAuthn assertion challenge for a roster member),
      and roster-credential management at
      ``GET/POST/DELETE /api/v2/admin/timeclock/credentials/*``
      (list, register/begin, register/finish, delete).
      Clock-in / clock-out gained optional ``assert_token`` +
      ``assertion`` body fields — required when the store
      toggle is on, ignored otherwise. The server verifies
      the assertion via ``webauthn.verify_authentication_response``
      against the roster member's stored credential, updates
      ``sign_count`` + ``last_used_at`` on success, and
      rejects backwards sign counts (cloned authenticator
      detection per WebAuthn §6.1.2).
      SPA: new ``/app/admin/timeclock/credentials`` page with
      a per-roster Enroll / Re-enroll / Remove flow that
      drives ``navigator.credentials.create()`` /
      ``.get()``. Settings → Store gains a "Block time-clock
      punches without a passkey" toggle, sitting under the
      business-hours enforce checkbox. The punch page does
      the WebAuthn round-trip transparently when the gate
      is on, and surfaces a helpful "ask admin to enroll
      your device" 422 when the cashier isn't registered.
      Windows Hello / Touch ID / Face ID / hardware key all
      flow through this same path natively — WebAuthn is the
      OS-level glue.
- [x] **Time clock v2 — geofence** — landed.
      ``Store.timeclock_geofence_lat/lng/radius_m`` +
      ``timeclock_require_geofence`` toggle. Punch flow reads
      ``navigator.geolocation`` and the server rejects with a
      distance hint when outside the radius (Haversine in
      ``api/Modules/TimeClock/Services/geofence.py``). Admin
      pins the location from /app/settings via "Use my current
      location" (or manual lat/lng entry); the passkey check
      stacks on top via a separate toggle so the two anti-
      buddy-punching gates are independently switchable. The
      browser permission prompt makes this a "soft" defense
      so the passkey check is the real anti-spoofing layer.
- [x] **Time clock v2 — break tracking** — landed.
      ``TimeClockEntry.break_started_at`` (DateTime, nullable;
      non-null = currently paused) + ``break_minutes`` (Float
      accumulator across pause/resume cycles within a shift),
      migration ``d2e6a4f1b8c3``. Endpoints:
      ``POST /api/v2/timeclock/break/start`` (opens a break;
      409 if not clocked in or already on break) +
      ``POST /api/v2/timeclock/break/stop`` (ends a break;
      409 if no break in progress). ``clock_out`` subtracts
      ``break_minutes / 60`` from elapsed wall-clock when
      computing ``hours_worked``, so a 9-to-5 shift with a
      60-min lunch records 7.0 hours. Auto-ends an open break
      at clock-out if the cashier forgot to tap "End break"
      so the time still gets accounted for. Audit rows for
      both ``break_start`` + ``break_stop`` actions.
      SPA: punch page shows "Start break" / "End break"
      button when the picked roster member is clocked in,
      labeled to match the current state; dropdown options
      flip to "(on break)" while paused. Paid-vs-unpaid
      distinction stays operator-managed via the notes field
      — uniform "break" semantics keeps the math simple.
- [~] **Time clock v2 — shift scheduling** — partial.
      v1 ships ``TimeClockShift`` (store_id, store_employee_id,
      shift_date Date, start_time Time, end_time Time, notes,
      created_at, created_by_user_id) + admin CRUD endpoints
      (``GET/POST/PATCH/DELETE /api/v2/admin/timeclock/shifts``)
      + a /app/admin/timeclock/schedule weekly grid (7-day
      columns, add / edit in a popup, today highlight).
      Tenancy: every CRUD path resolves ``store_id`` from the
      JWT and 404s cross-tenant ids.  Times are store-local
      (Date + Time, no tz) so a schedule survives a timezone
      change.  Overnight shifts not v1 — split into two rows
      (one ending at 23:59, one starting at 00:00) until a real
      "spans midnight" follow-up.
      Remaining: late-arrival / no-show flags derived from
      joining ``TimeClockShift`` against ``TimeClockEntry`` at
      read time (admin payroll view + a "missed shift" digest).
- [x] **Time clock v2 — late-arrival / no-show derivation** —
      shipped in two phases.

      Phase 1 (late-arrival badge):
        * Per-store ``timeclock_late_minutes_threshold``
          column (default 5) + Settings → Time clock input.
        * ``api/Modules/TimeClock/Services/lateness.py`` —
          pure-function ``compute_lateness_map`` matches each
          entry to the closest-start shift on the same date+
          employee (handles split shifts) and reports lag in
          store-local minutes (negative = early, 0 = on time).
        * ``GET /api/v2/admin/timeclock`` response now carries
          ``late_minutes`` per row + ``late_threshold_minutes``
          at the list level.
        * ``/app/admin/timeclock`` payroll history table gets a
          new "Late" column with a neon-warning pill when an
          entry crosses the threshold ("Late 8m"), "On time"
          when at or below, and "—" when the entry has no
          planned shift (admin back-fill).

      Phase 2 (missed-shift digest):
        * ``api/Modules/Notifications/Services/missed_shifts.py``
          — pure-function ``find_missed_shifts(session,
          store_id, on_date)`` returns the ``TimeClockShift``
          rows on ``on_date`` with no matching
          ``TimeClockEntry`` for the same employee+date.  A
          late clock-in still counts as "showed up" — phase 1's
          late-arrival pill handles that.
        * ``run(session, on_date)`` orchestrator iterates
          active stores, finds misses, sends email + push per
          recipient (audience gated on the existing
          ``notify_daily_summary`` opt-out so a user opted out
          of daily summaries is also opted out of this digest).
          Idempotent at the per-store level via
          ``Store.missed_shifts_sent_for``.
        * ``scripts/send_missed_shift_digest`` is the Render
          cron entry point — defaults to yesterday UTC, accepts
          ``--date YYYY-MM-DD`` for backfill.
        * ``send_missed_shift_digest(on_date_iso)`` is the RQ
          worker entry for the D5 enqueue pattern.
- [~] **Notifications v1 — preferences UI** — partial.
      Email side was already shipped: ``/app/account/notifications``
      renders four per-user boolean toggles (trial-ending,
      announcement, locked-day digest, daily summary) backed by
      ``User.notify_*`` columns + ``Auth/Services/notifications``
      service.  Push channel landed in this pass:
        * ``GET /api/v2/auth/push/status`` returns the VAPID
          public key + the user's subscription count.
        * ``POST /api/v2/auth/push/subscribe`` registers a
          browser subscription (idempotent on
          ``(user_id, endpoint)``).
        * ``DELETE /api/v2/auth/push/subscribe`` removes it.
        * ``frontend/src/lib/push.ts`` wraps ``PushManager
          .subscribe`` + service-worker registration; the
          AccountNotifications page now has a "Browser
          notifications" card with Enable / Disable buttons
          + a device counter.
        * Announcement broadcasts now fan out via Web Push in
          addition to email — best-effort, no-ops cleanly when
          VAPID isn't configured.
      Remaining for v2: per-kind push toggles (currently the
      Enable button is on/off for the channel as a whole).
      The ``UserNotificationPref`` table approach was deferred
      — current 4-kind set is small enough that adding
      ``User.notify_*_push`` boolean columns next to the email
      ones is cheaper than a new keyed table.  Revisit when the
      kind list grows past ~8.
- [~] **Payroll check / paystub printing** — partial.
      Printable paystub view landed; check printing with MICR
      lines stays a separate item (needs Store-level bank
      account + routing).
      Shipped:
        * ``StoreEmployee.hourly_rate`` column + admin
          create / update plumbing (migration
          ``c4f8a2e6d3b9``, idempotent). Settings → Team gains
          a $/hr input per row.
        * ``GET /api/v2/admin/timeclock/paystub/{id}?from=&to=``
          returns the paystub payload (approved hours × rate
          = gross pay, plus the itemized shift list).
        * ``/app/admin/timeclock/paystub/:id`` print-CSS-clean
          paystub view; the AdminTimeClock employee group
          header has a "Print paystub" button that opens it
          in a new tab.
      Pending: MICR / check-number sequence for actual check
      printing (operator currently hand-writes the check
      from the paystub summary). Needs ``Store.bank_account``
      + ``Store.bank_routing`` + ``Store.check_number_next``
      columns.

### Owner umbrella — removed
The owner role and every `/owner/*` page were removed on 2026-12-04
(#1095). The entries below are history; don't build on them.

- [x] **Cross-store defaults** — landed.
      ``POST /api/v2/owner/cross-store-defaults`` pushes the
      same field defaults (fed-tax-rate, timezone, business
      hours, enforce-hours, timeclock-require-passkey, phone,
      address) to every store in the owner's umbrella that
      the operator selects. Each store update goes through
      the same ``Admin.Services.store_info.update_store_info``
      guard the per-store settings page uses, so identical
      validation applies — bogus values surface as per-store
      ``rejected`` rows rather than failing the whole batch.
      Owner / superadmin only. Each successful update writes
      an ``OperatorAuditLog`` row (target_type=store,
      action=cross_store_update) so the per-store admin
      audit-log view shows when an owner pushed defaults.
      SPA: ``/app/owner/cross-store-defaults`` (sidebar entry
      under Owner). Form picks fields via per-field "Apply"
      checkboxes — unchecked fields stay untouched on every
      store. Result table renders per-store outcomes after
      submit, same pattern as Bulk add user.
- [x] **Bulk user management** — landed.
      ``POST /api/v2/owner/bulk-add-user`` creates the same
      login (username + password) at every store in the
      owner's umbrella that the operator selects. Per-store
      outcomes (created / skipped / rejected) come back in the
      response so the SPA can render a result table; one store
      collision doesn't fail the whole batch. Stores outside
      the umbrella surface as ``rejected`` rather than 403'ing
      the call. Each successful create writes an
      ``OperatorAuditLog`` row.
      SPA page at ``/app/owner/bulk-add-user`` (new sidebar
      entry under Owner). Form takes username + password +
      full name + role (admin / employee) + a multi-select of
      the owner's stores. Results table shows per-store
      status after submit.
      Today this creates N independent User rows sharing the
      same credentials — a single-row multi-store user (one
      ``User`` with many ``store_id`` values) is a separate
      architectural item.
- [ ] **Consolidated billing** — one Stripe customer for N stores
      instead of one-per-store. Big architectural change, meaningful
      revenue upside.
- [ ] **Business legal info** — legal name, EIN, address. Avoid
      duplicating on each store.

## Housekeeping (lowest priority)

- **Dashboard: drop what an old open page needed.** A page opened
  before the one Dashboard went live (2026-12-30) asks
  `GET /dashboard/summary` without `one=1` and gets `view` and empty
  lists in place of nulls (`_for_an_old_page`). In a release after that
  one remove the function, the `one` parameter (page and tests),
  rows 18 and 18a of `api/Modules/Dashboard/SCENARIOS.md` with their
  tests, `NO_CARDS` in the query of `src/api/dashboard.ts` (the test
  fixture keeps it). `view` stays: it tells `cardsOf` who has the
  store's numbers. A page from before the minimal Dashboard (2027-01-01)
  also reads `transfers_rollup`, `kpis.total_transfers`,
  `kpis.today_transfers`, sales `d7` / `d15` / `d30`, purchases `today` /
  `d7` / `d15` and the P&L's `to_reconcile`: drop them too.

- [ ] **Prune stale `claude/*` branches on GitHub.** ~514
      orphan branches accumulated during the multi-month Flask
      removal + SPA cutover + per-module migration arcs. All have
      been merged into `main` (or superseded). Keep only `main`
      and `pre-prod`. The harness's git proxy returns 403 on
      branch deletion (push --delete) and the GitHub MCP doesn't
      expose a `delete_branch` tool, so this can't be done from
      a Claude session — run locally with `gh api -X DELETE` or
      `git push origin --delete` in a loop. The branch list is
      reproducible with `git ls-remote --heads origin | grep -v
      -E 'main|pre-prod'`. No-op for production; tidies the
      branch picker only.

- **The Daily book's old gallons** (2026-12-28).
  `retail_store_daily_entry.fuel_gallons` is read by nothing since the
  gallons box went, and is in `WAITING`
  (`tests/Core/test_no_leftover_columns.py`), but it holds real figures of
  older days: ask the owner before dropping it. Its rows in
  `retail_store_daily_entry_original` and `RETIRED_COUNT_FIELDS`
  (`api/Modules/StoreBook/Models`) go with it.
- **Daily book `counts`** (2026-12-28). `StoreBookDayResponse.counts` and
  `StoreBookUpdateRequest.counts` serve only a page that was left open when
  the gallons box went. Remove both, with their test, in any release after
  that one has been live for a week.
