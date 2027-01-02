# DineroBook — Engineering Context

> Read automatically at the start of every session. Every rule here is
> binding; the goal is **no quiet regressions**. Keep this file short
> (its test fails at 20,000 bytes): detail lives next to the code it
> governs, in `CLAUDE.md` files that Claude Code loads by itself the
> moment it reads a file in that folder.
>
> | Folder | Its `CLAUDE.md` holds |
> |---|---|
> | [`api/`](api/CLAUDE.md) | module map, `api/Core` helpers, the detail behind the backend invariants below, mypy ratchet, templates |
> | `api/Modules/{Auth,BankSync,CheckCashing,DailyBook,Monthly,Transfers}/` | that module's `INVARIANTS.md` (imported by its `CLAUDE.md`, so in view once a file in that module is read) |
> | [`api/Modules/Customers/`](api/Modules/Customers/CLAUDE.md) | the Transfers invariants (customer upsert) |
> | [`api/Modules/Batches/`](api/Modules/Batches/CLAUDE.md) | ACH batches and the ACH auto-reconcile (`ach_auto_reconcile`, on for every store): per-company pull calendar set once, pulls matched to the bank on every sync and answered on their bank row in Money → Reconcile (small difference in one click onto "ACH differences", never by itself), a typed batch matched to its pull, never a second one, the daily book only READ, its pill display only |
> | [`api/Modules/ReturnChecks/`](api/Modules/ReturnChecks/CLAUDE.md) | returned checks: batches, the company / customer grouping rule, only a cash payback moves the drawer, the bank row that took a check back is linked and counts once |
> | [`api/Modules/Notifications/`](api/Modules/Notifications/CLAUDE.md) | the top-bar bell: how items are built, how to add one; every store email has its own switch (`email_*`, Modules → Emails, on by default) |
> | [`api/Modules/StoreBook/`](api/Modules/StoreBook/CLAUDE.md) | the store daily book: its lines, the register's day close on them (opt-in, never over a typed number), and the chart of accounts that says which line each register department goes to, every line an account with a code, and formulas worked out on read (never stored); one date for a register day (its majority date) on every page that shows register data but Transactions, where each has its own |
> | [`api/Modules/Catalog/`](api/Modules/Catalog/CLAUDE.md) | the price book: product vs store item, price groups, purchases (an invoice adds to the stock and says its costs once, when it is verified), cost by date, stock |
> | [`api/Modules/Fuel/`](api/Modules/Fuel/CLAUDE.md) | the fuel book (on in every Retail store; `fuel_book` switches it off): gallons sold by grade from the register, delivered from the day's invoices unless typed, the closing stick typed, over / short; a blend (Plus) has no tank |
> | [`api/Modules/Staff/`](api/Modules/Staff/CLAUDE.md) | platform staff: the superadmin makes staff roles from every superadmin feature (`STAFF_AREAS`) and staff logins; every `/superadmin` route asks `require_platform(area, action)`, never `role == "superadmin"`; one untouchable superadmin, a staff user gives only what they hold, delete reaches downward only; a staff role holds platform permissions only, and a staff user signed in as a store login may do what that login may; the team is the ONE superadmin Team page under System (tabs Team · Team roles), store logins are Customers → Users, and there is no support role (those logins are staff) |
> | [`api/Modules/RetailPL/`](api/Modules/RetailPL/CLAUDE.md) | the Retail P&L and the expenses typed on the Daily book's Expenses tab, never on the P&L: where each figure comes from, why no money counts twice, Retail's own expense names |
> | [`api/Modules/PosImport/`](api/Modules/PosImport/CLAUDE.md) | the register's files: stored first, then booked; late and training transactions, unreadable files |
> | [`frontend/`](frontend/CLAUDE.md) | design system, UI standards, OpenAPI types, the SPA checks CI runs |
> | [`alembic/`](alembic/CLAUDE.md) | migrations and table naming |
> | [`desktop/windows/`](desktop/windows/README.md) | the Check Desk Windows app (check cashing window + Excella scanner): its own logo and sign-in, refused without check cashing; MagTek's library is only ever called on its own thread, and nothing waits for it without a limit |
> | [`desktop/windows/`](desktop/windows/CLAUDE.md) | DineroBook Processor, the Windows service that sends Passport's BOOutbox files (and its BOInBox files, when that is switched on), and DineroBook Manager: what every change keeps, such as never a typed name or password, and deleting from BOOutbox only when the "Delete files from the register" switch is on, and Advanced settings only with the superadmin's code; the whole description is `desktop/windows/Processor/README.md` |
>
> `tests/test_instruction_files.py` fails when a key rule disappears
> from these files or a path they name stops existing. A new rule goes
> in the file nearest the code it governs, plus a one-liner here when
> every change must respect it.
>
> **New account / picking up in-flight work?** Read [`HANDOFF.md`](HANDOFF.md)
> too: what is shipped, the roadmap and the new-account checklist.

## What this is
A multi-tenant bookkeeping SaaS for money-service businesses (MSBs —
small shops that send remittances via Intermex / Maxi / Barri and keep
a daily cash ledger + monthly P&L), pivoting toward a back office for
convenience stores and gas stations. Each **Store** has admins +
employees (a store's owner is an Admin; there is no owner role); one
login can work at several stores, with a role at each; the
platform runs under one **Superadmin**.

**It is live with paying customers. Every merge to `main` deploys
straight to production** — nothing may break sign-in or daily use.

## Stack
- FastAPI / Starlette on ASGI; `asgi.py` is the single entry point
  (Flask is gone). Routes live in `api/Modules/<domain>/Controllers/`.
- SQLAlchemy, SQLite in tests/dev, Postgres in prod. **Alembic is the
  sole source of schema truth** (`alembic/CLAUDE.md`).
- React 19 SPA (Vite) under `frontend/` is the whole UI. Jinja2 survives
  only for `templates/offline.html`, `templates/tv_display_public.html`
  and `templates/emails/`.
- Stripe (Checkout, Billing Portal, webhooks, Financial Connections).
- Casbin RBAC, live enforcement, one transactional writer — see
  `api/Modules/Auth/INVARIANTS.md` before touching permissions.
- pytest for Python; Vitest + Testing Library for the SPA.

## Production deploy target (single source of truth)
- **Web service**: `dinerobook` on Render → `https://dinerobook.com`
  (the `dinerobook.onrender.com` hostname is no longer canonical).
- **Database**: `dinerobook-db` on Render (`fromDatabase:` in `render.yaml`).
- The older `cashnet` service / `cambio-db` database are decommissioned.
  Never add references to them, never point env vars at them, never run
  migrations against them. A new service must be declared in
  `render.yaml` and auto-deploy from `main`.

## Before you commit
```bash
pytest tests/ -q                     # ~7,700 tests
python -m mypy                       # strict ratchet (api/CLAUDE.md)
cd frontend && npm run lint -- --max-warnings 0 && npm run build && npx vitest run
```
All three must be clean. CI runs every one of them plus the browser
tests (`tests/smoke/`) in parallel jobs; the last job, "Syntax + Import
+ Tests", is the one main requires and is green only when all are. A
new CI job joins its `needs`, and no check may be `continue-on-error`.
To rerun one red API share: `pytest --ignore=tests/smoke --shard=2/6`.
`npm run build` (not `tsc --noEmit`) is the type check CI runs; delete
`frontend/dist` afterwards. Running the app locally, seed logins and the cron scripts: `api/CLAUDE.md`.

## Git & PR workflow
- Develop on the branch the session names; never push to `main`.
  Sync from `main` first. One squashed PR per theme; ask the owner
  before merging ("merge when green" / "Yes" is the approval).
- Commit messages explain *why*; PR descriptions carry a test plan;
  auth changes get a review header there. A change a store notices
  adds its What's new entry (`frontend/src/lib/whatsNew.ts`).
- Never bypass hooks (`--no-verify`, `--no-gpg-sign`) unless asked.
- DB changes are additive and backwards compatible; new behaviour is
  opt-in. Say so in the PR when something can't meet that.

## Critical invariants — don't break these
Numbered because code and tests cite them ("invariant 19"). The detail
is in the file named after the arrow.

1. **Design system is the source of truth** — dark by default, neon
   `#3fff00` the only accent, Space Grotesk + Inter + JetBrains Mono,
   semantic `--db-*` tokens, reuse the kit before building. Nothing
   overflows its box, and anything that opens in place is the kit's
   one pattern (UI-STANDARDS §5 "Open and close"). Every Retail page
   does a thing one way: UPC, "+ Add ..." (§7b "Retail").
   → `frontend/CLAUDE.md`, `docs/design-system/UI-STANDARDS.md`
2. **Sidebar** is ONE table, `NAV` in
   `frontend/src/components/navConfig.tsx`; a new page joins exactly
   one group and gets its access row in `frontend/src/lib/access.ts`.
   Every role gets one group order and sees only what they may open; a
   store's work is grouped by business: MSB and Retail, two modules that
   share only the bank, the people and the sign-in. The Developer
   group needs a superadmin, or staff with its box, signed in as the store.
   A separate app (check cashing) has its own table (`CHECK_NAV`)
   behind the top-bar "Back office | Check cashing" switch (plus one
   link in MSB); it is a desk program: every page a `DeskPage` (full
   window, no page scrolling, desktop only, one activated computer
   per store). → `frontend/CLAUDE.md` "Sidebar"
3. **Trial state machine** — `Store.plan ∈ {trial, basic, pro,
   inactive}`; after the trial only writes are refused, except under
   `WRITE_EXEMPT_PREFIXES` (`api/Core/Subscription.py`). → `api/CLAUDE.md`
4. **Data retention** — every per-store model goes in
   `STORE_OWNED_MODELS` and `_store_owned_models()`
   (`api/Modules/Billing/Services/retention.py`) so
   `purge_expired_stores()` cascades. → `api/CLAUDE.md`
5. **Customer upsert** — `Customers.Services.upsert()` is the only path
   that creates or updates `Customer` rows from the transfer form,
   shared across linked stores (`sibling_store_ids`). → `api/CLAUDE.md`,
   `api/Modules/Transfers/INVARIANTS.md`
6. **Feature flags** — `store_feature_enabled()` resolves per-store →
   business type (modules; fuel follows its module) → global default → fail-open; declare
   defaults in `DEFAULT_FEATURE_FLAGS`; a module still being built
   (check cashing, `check_desk`) is opt-in instead and connects to
   nothing else until finished. An upgrade that became how the app
   works is permanent (`PERMANENT_FLAG_KEYS`): always on, no switch.
   → `api/CLAUDE.md`
7. **Audit log** — every superadmin mutation calls `audit_superadmin`
   (`audit_operator` audits a store login's), from `api.Core.Audit`.
8. **Stripe checkout** keeps `allow_promotion_codes=True` — discount
   redemption depends on it.
9. **Fee vs federal tax** — `Transfer.total_collected = send_amount +
   fee + federal_tax`; `ACHBatch.transfers_total = Σ (send_amount +
   federal_tax)`. → `api/Modules/Transfers/INVARIANTS.md`
10. **Password reset** — tokens stored as `sha256(raw)`, single-use,
    1-hour expiry; `/forgot-password` never reveals whether an account
    exists; superadmin is excluded from the email flow.
    → `api/Modules/Auth/CLAUDE.md`
11. **`db.get(Model, id)`** (`db.session.get` in tests) — never
    `Model.query.get(id)`.
12. **Referrals** — one `ReferralCode` per store, credits applied once
    in the `checkout.session.completed` webhook. → `api/CLAUDE.md`
13. **2FA (TOTP) is mandatory for superadmin** — only the 2FA finalize
    steps may turn a pending sign-in into full access; `needs_totp()`
    (`api/Modules/Auth/Services/totp.py`) is the single role gate; a
    browser remembered on the 2FA step skips the code for 30 days,
    after the password, never instead of it; a passkey login (not
    built yet) is the one future carve-out. `LOCAL_2FA_OFF=1` skips it
    on a developer's computer only, never on a deployed server.
    → `api/Modules/Auth/CLAUDE.md`
14. **Every paginated table live-searches** through
    `useUrlFilterState` (300 ms, 2-char minimum, filters in the URL)
    on the kit `<DataTable>`; CSV export is its opt-in `exportCsv`
    (every matching row, store time, `reports.read`), never a page's
    own button. → `frontend/CLAUDE.md` "Lists" (search), UI-STANDARDS §7
15. **Rate limiting** on every auth, password-reset and webhook route,
    keyed by `client_ip` (rightmost `X-Forwarded-For`). → `api/CLAUDE.md`
16. **Slow work goes through `api.Core.Jobs.enqueue(...)`** with
    primitive args and top-level worker functions. → `api/CLAUDE.md`
17. **CSRF** — the sign-in cookie is `SameSite=Lax`, so **no GET route
    may change state**. → `api/CLAUDE.md`
18. **The rank rule and the live principal** — every route that changes
    another person's role, password, active flag or access goes through
    `api/Core/Permissions/ranks.py`; `get_principal` checks the DB on
    every request. The only built-in roles are the platform's
    Superadmin and the store's Admin; Employee, Accountant and every
    other store role are ordinary saved roles (made, edited, deleted
    when unassigned), and an employee given Users manages only people
    within their own boxes. A leftover `accountant` login keeps its
    route list (`api/Core/Permissions/accountant.py`) until none is
    left.
    Every store capability is its own permission box, never a role
    check or a broader area, and nobody at a store is given a box
    the store's Admin does not hold (Auth INVARIANTS). Access comes
    from the boxes, never from the role's name: no store route, page
    or sidebar link asks `role == "admin"` to decide (an email alert
    goes to whoever at the store holds its box and has its switch
    on, Admin or not).
    → `api/Modules/Auth/CLAUDE.md`
19. **A store id from the client is a request, not a scope** — run it
    through `authorize_store_id(s)` (`api.Core.StoreScope`).
    → `api/CLAUDE.md`
20. **Every route needs a signed-in caller** unless it is on the
    `PUBLIC` list in `tests/Core/test_route_auth.py` (with a rate limit).
21. **Number fields refuse NaN and Infinity** —
    `ConfigDict(allow_inf_nan=False)` on every request model with a
    `float`. → `api/CLAUDE.md`
22. **Security headers leave with every response** —
    `with_page_security_headers` in `asgi.py`. → `api/CLAUDE.md`
23. **English is the default; Spanish is per person** — a screen in
    `COVERED_FILES` reads every word through `useT()` / `t()`
    (`frontend/src/i18n/`), never typed English; a new English string
    needs its Spanish twin or the build fails. → `frontend/CLAUDE.md`,
    UI-STANDARDS §10
24. **The bell is the one "something to do" alert** — a new reminder is
    a read-only bell source with a permission (`SOURCES`, `BellKind`)
    plus its `BELL_ITEMS` row, never a new top-bar banner; items are
    worked out live, only dismissals (one store day) are stored. An
    item about the person (a store invite) is a `PERSONAL_SOURCES`
    entry: no box, shown in whichever store they are in, never dismissed.
    → `api/Modules/Notifications/CLAUDE.md`, UI-STANDARDS §11
25. **Add opens a popup, not a page** — in every portal, Add is a
    `<Modal>` on the page that lists the thing; only forms with line
    items, running money entry, a whole permission grid or a
    desk-app screen keep a `/new` page (the table in
    UI-STANDARDS; the guard in `consistencyGuards.test.ts`). An old
    `/new` link redirects with `?add=1`. Editing stays on the record's
    page when it has tabs or history, with the same fields component.
    → UI-STANDARDS §2 "Popup or page"
26. **Reconciling is optional, typing is never locked** (owner,
    2026-12-22) — every feature works fully for a store with no bank
    feed and no counts; an automatic figure fills its box but the box
    stays open, a person's figure wins, and the same money typed and
    fed counts once. The Retail P&L counts no loss on a day nobody
    counted; the Retail Daily book shows that day's over / short, green
    or red (owner, 2026-12-24). → `api/Modules/RetailPL/CLAUDE.md`, UI-STANDARDS §1

Money modules carry an `INVARIANTS.md` (Auth, BankSync, CheckCashing,
DailyBook, Monthly, Transfers). It loads with that module's `CLAUDE.md`; the SPA
files that count as part of a module are listed in `frontend/CLAUDE.md`.

## What NOT to do
- ❌ Write a component, hook, helper or CSS block without first checking
  whether one exists (`frontend/src/components/ui/index.tsx`, grep the
  concept — UI-STANDARDS §6). Two copies is the extraction threshold.
- ❌ Extract a shared component for a NEW page while leaving the existing
  copy in place — move every caller onto it in the same PR.
- ❌ Make a login with fields of its own: every form that creates one
  renders `<LoginFields>` (name, email required, phone, address,
  password) and the route checks `clean_new_login` (Auth INVARIANTS
  "Every new login has the same five fields").
- ❌ Put an MSB setting anywhere but Store settings → Money services
  (or copy one another page owns: link it from "Also set up
  elsewhere"; UI-STANDARDS §2).
- ❌ Ask for an address in one free-text box: a store's and a login's
  address is the US standard, line 1, line 2, city, state, ZIP
  (`<AddressFields>`, `api/Core/Address.py`; UI-STANDARDS §2).
- ❌ Make something consistent across the app without writing the rule
  into `docs/design-system/UI-STANDARDS.md` (and here when binding) in
  the same PR.
- ❌ Inline-style hex colors — use a `--db-*` token.
- ❌ Drop columns or tables from a running DB without a backfill step.
- ❌ Remove a thing and leave its tables, columns, CSS, words or tests
  behind (owner, 2026-12-28; how: `alembic/CLAUDE.md`).
- ❌ Import application code in a migration.
- ❌ Skip audit logging on a superadmin / admin mutation.
- ❌ Add a new `Store.plan` value without updating `get_trial_status`
  and `store_has_paid_plan` (`api/Modules/Billing/Services/`).
- ❌ Add inline SQL in a Controller when a Repository helper exists (or
  could exist).
- ❌ Hand-write a store-scope 403, a `strptime` date parse or a report
  period in a controller (`resolve_store_scope`, `parse_iso_day`,
  `resolve_period`), or call `datetime.utcnow()` (use `utc_now()`).
- ❌ Leak the raw password-reset token to the DB or logs.
- ❌ Query Casbin tables directly — use the `api.Core.Permissions` API.
- ❌ Skip, disable or quarantine a test to get green.

## Deferred work
`BACKLOG.md`. Items under **Before going live** are gates for public
launch; the rest can land on any cadence.

## PR monitoring — auto-subscribe, auto-fix CI, address comments
For every PR you open (or find open) on a branch you're working on in
this repo, **automatically call `subscribe_pr_activity`** without asking
(a session with no tool of that name uses the PR monitoring it has).

When PR activity events arrive:
- **CI failures:** read the failing job's logs, push a fix commit to the
  same branch, and report what you changed. A failure that is flaky or
  outside the PR's scope: leave it and say so (no test skipped or disabled).
- **Review comments:** for each unresolved thread, either push a fix and
  reply briefly, or reply with why the suggestion doesn't apply. Ask the
  owner only when a comment is genuinely ambiguous or needs a large
  refactor.
- Never skip hooks or force-push to address CI failures — fix the
  underlying problem.
- Stay on the PR's branch; never push unrelated changes.

When there is no open PR for the current branch and the user is done
with a set of changes, offer to open one so CI can run.
