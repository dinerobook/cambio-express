# SPA — design system and front-end rules

> Loaded automatically when Claude reads a file under `frontend/`. The
> root `CLAUDE.md` keeps the one-line invariants; this file is the
> detail. UI rules in full: `docs/design-system/UI-STANDARDS.md`.

## Before you push
```bash
npm ci                                   # node_modules is absent in a fresh session
npm run lint -- --max-warnings 0
npm run build                            # tsc -b + vite build — the type check CI runs
npx vitest run                           # CI runs it too, in 4 shards (spa-tests job)
rm -rf dist                              # never commit the build
```
CI runs all three: lint and build in the `checks` job, Vitest in the
`spa-tests` job (`--shard=N/4`). To rerun one failing shard locally:
`npx vitest run --shard=2/4`.
`npx tsc --noEmit` against the root tsconfig checks almost nothing (it
is a solution file of project references) and passes on work CI
rejects; `tsc -b` inside `npm run build` also compiles the `*.test.tsx`
files, whose hand-built fixtures break when an exported type changes.

## Files that belong to a money module
Read that module's `INVARIANTS.md` before editing these:
- DailyBook: `src/routes/EditDailyBook.tsx`, `src/api/dailybook.ts`
- Transfers: `src/routes/NewTransfer.tsx`, `src/routes/EditTransfer.tsx`,
  `src/components/TransferForm.tsx`, `src/lib/transferForm.ts`
- Monthly: `src/routes/EditMonthly.tsx`, `src/api/monthly.ts`
- BankSync: `src/api/bankSync.ts`, `src/routes/BankTransactions.tsx`,
  `src/routes/BankRules.tsx`, `src/routes/BankMatching.tsx`,
  `src/components/BankRuleForm.tsx`
- CheckCashing: `src/api/checkCashing.ts`, `src/routes/CheckCustomers.tsx`,
  `src/routes/CheckCustomerForm.tsx`, `src/routes/CheckCompanies.tsx`,
  `src/routes/CheckCompanyForm.tsx`, `src/routes/CheckCashingSettings.tsx`,
  `src/routes/CashCheck.tsx`, `src/components/CheckCashingFields.tsx`,
  `src/components/CheckActivity.tsx`, `src/components/DeskPage.tsx`,
  `src/components/CheckPictures.tsx`,
  `src/components/CheckScanBar.tsx`, `src/lib/scanner.ts`, `src/lib/micr.ts`,
  `src/routes/BadChecks.tsx`, `src/components/BadCheck.tsx`,
  `src/routes/CheckChecks.tsx`, `src/routes/CashedChecksReport.tsx`,
  `src/components/CheckTotals.tsx`, `src/components/CheckPartyList.tsx`,
  `src/routes/CheckCompliance.tsx`, `src/components/CtrDetails.tsx`,
  `src/lib/useDeskScreen.ts`

## Design system — READ BEFORE TOUCHING ANY UI
**Source of truth: [`docs/design-system/`](../docs/design-system/).**
Any visual/UX change — new page, new component, restyle — starts there.
The bundle was exported from `claude.ai/design` and captures the
**dark-first, Robinhood-inspired** direction (near-black surfaces,
single neon-green `#3fff00` accent, Space Grotesk + Inter + JetBrains
Mono, inline stroke SVG nav icons). `docs/design-system/project/` is that
export: its kits are reference, its engineering notes are not.

Styling lives in:
- `static/design-tokens.css` — dark+neon tokens (`--db-*`) + legacy
  aliases, linked by `index.html` and the public TV board. New tokens go
  here, with a comment.
- `src/components/ui/ui.css` + co-located `*.module.css` — the kit's
  styles and per-route layouts.

Non-negotiables:
- **Reuse before you build — MANDATORY.** Check for an existing shared
  component BEFORE writing a new one ([UI-STANDARDS.md
  §6](../docs/design-system/UI-STANDARDS.md)). Read
  `src/components/ui/index.tsx` (the kit's export list is the
  inventory), grep for the CONCEPT rather than the name you'd have
  picked, and look at the nearest page that already does the same job.
  **Two copies is the extraction threshold**: if you are about to write
  something a second time, extract it and move the existing caller onto
  it in the SAME PR — extracting for the new page alone doubles the
  maintenance instead of halving it. The same rule holds on the backend
  (`PLAN_CATALOG` exists because plan prices had been duplicated into
  three modules and two had drifted).
- **One control per data type** (UI-STANDARDS): booleans are `<Switch>`
  (settings) or `<Checkbox>` (form fields / selection) — never Yes/No
  dropdowns or radio pairs; save-success is a toast; fetch errors are
  `<ErrorState>` with retry; money renders via `fmtMoney2`, dates via
  `formatDate` / `formatTimestamp`; pill tones carry one meaning each
  (active=accent, inactive=neutral, pending=warning, failed=negative).
  A new pattern goes into UI-STANDARDS.md in the same PR.
- **Unsaved changes — one guard on every form** (UI-STANDARDS §2). A
  form that stores typed data through a Save button uses
  `useUnsavedGuard` (+ `useDirtyBaseline` for useState forms) and
  `<FormActions guard={guard}>`: the "Unsaved changes" pill and a bar
  pinned to the window bottom while dirty, the "Leave without saving?"
  prompt on sidebar / breadcrumb / back / Cancel (one router blocker,
  `src/components/UnsavedChangesHost.tsx` — it needs the data router in
  `main.tsx`; keep `createBrowserRouter`), and the browser's prompt on
  refresh / close. Navigate after a save with `guard.proceed(...)`.
  Never write your own `beforeunload`, pill or leave dialog.
- **Write app-wide consistency changes down.** A PR that makes something
  consistent across the software adds the rule to
  `docs/design-system/UI-STANDARDS.md` (and a bullet in the root
  `CLAUDE.md` when every change must respect it) in the same PR, naming
  the shared component and what it replaces (UI-STANDARDS §9).
- **No access, no control** (UI-STANDARDS §8). A person who cannot open
  a page must not see the tab, link, button or row action that leads
  there. Route access lives in ONE table, `src/lib/access.ts`; `<Gate>`
  guards every authed route from it and `ButtonLink` / `TabsLink` /
  `AppLink` hide themselves from it. In-page actions declare
  `perm="resource.action"` (`Button`, `RowActions`). Never gate UI on
  `identity.role` — a custom access role can grant or withhold any
  right. `access.test.ts` fails when a route in `App.tsx` has no entry.
- **One name per page, sentence case, trail from the sidebar**
  (UI-STANDARDS §7b). Every label is sentence case ("Edit employee").
  A sidebar page is titled exactly its `NAV` label, a report page its
  report-center card. Every shell page renders `<PageCrumbs />` (built
  from `NAV`, never a hand-typed `<Breadcrumbs>`). Popup button rows are
  `<ModalActions>`; destructive confirms ask a question and use
  `confirmTone="danger"`; counts go through `tn(key, n, fmtNumber)`; a
  role shows as `<RolePill>` / `roleLabel()` — the store admin role is
  "Admin", never "Super Admin" — and a role's grid is the shared
  `<PermissionMatrixTable grouped available=…>` saved through the
  roles routes, never a page's own load / save loop.
  `src/lib/consistencyGuards.test.ts` enforces all of it.
- **The bell is the one "something to do" alert** (UI-STANDARDS §11,
  root invariant 24). Work waiting for someone is a bell item: a server
  source plus its row in `src/lib/bellItems.ts`, rendered by
  `src/components/NotificationBell.tsx`. Never a new top-bar banner,
  chip or badge for the same job. Count circles are the kit
  `CountBadge` (drawn on top, so its button never changes size).
- **Dark by default; light is opt-in.** `data-theme` flips between
  `"dark"` (default) and `"light"` (per-user, `User.theme_preference`).
  The light palette darkens the neon accent so links and active nav stay
  readable on white. New surfaces must work in BOTH themes — use
  semantic tokens (`--db-surface`, `--db-text`, `--db-border`) so values
  flip with the theme; no hardcoded hex for backgrounds / text. The toggle
  is `ThemeToggle.tsx`; the per-device cache + before-paint restore live
  in `src/lib/theme.ts` + `index.html`.
- **One saturated color.** Neon green `#3fff00` — CTAs, positive values,
  active nav indicators, primary chart strokes. Second accents are jewel
  tones (`--db-co-intermex/maxi/barri`) or state
  (`--db-info/warning/negative`). **Never** introduce another brand
  color.
- **Token hierarchy.** Prefer `--db-*` tokens. Something missing from
  the palette goes into `static/design-tokens.css` with a comment, never
  inline hex.
- **Three fonts only.** Space Grotesk (display), Inter (body), JetBrains
  Mono (money / dates / IDs).
- **Component reuse.** Check
  `docs/design-system/project/ui_kits/{marketing,admin_app,auth}/` for
  the closest pattern; the kit-to-code mapping is in
  `docs/design-system/README.md`. Code-level primitives in
  `src/components/ui/index.tsx`: `PageShell`, `PageHeader`, `Section`,
  `Card`, `Field`, `Input`, `Select`, `Textarea`, `Button`, `ButtonLink`,
  `Alert`, `Pill`, `Pager`, `ModalActions`, `Table`, `DataTable`,
  `EmptyState`, `ErrorState`, `KpiCard`, `KpiGrid`, `FormActions`,
  `RowActions`. Reach for these before writing inline styles.
- **Lists export through the table** (UI-STANDARDS §7 "Export").
  A list that needs a CSV passes `exportCsv` to its `<DataTable>`
  with a `csv` value on each data column and the page's own
  request as `fetchPage` (one `fetchXPage` in `src/api/`, shared
  with its `useQuery` hook) or `allRows`. The kit owns the button,
  the paging walk, store-time dates, plain-number money, formula
  defusing and the `reports.read` gate.
- **Per-row actions** use `<RowActions>`: inline buttons on desktop
  (three or more: one button and a "⋯" menu, destructive last), a
  bottom-sheet menu on narrow viewports (`@media (max-width: 36rem)`).
  The sheet renders through `createPortal` so `position: fixed` pins to
  the viewport (the `.ds-page` entry animation otherwise traps it in the
  page flow). Use it wherever a row has 2+ actions;
  `src/routes/AdminTimeClock.tsx` is the canonical example.
- **Inline styles vs CSS Modules.** Kit primitives first; anything left
  (page-specific layout) goes in a co-located `<Route>.module.css`, not
  `style={{ ... }}` constants. Canonical example:
  `src/routes/AdminUserForm.tsx` + `AdminUserForm.module.css`. Forms use
  `<Field error=... hint=... required>` for field-level validation, help
  and the required mark (never a `*` typed into a label); server-level
  errors render through `<Alert tone="error">`. The anatomy, the states
  and why the hint sits outside the `<label>`: UI-STANDARDS §1 "Fields".
- **Forms.** `react-hook-form` + `zod` is the standard stack. One
  `useForm()` per page, schema co-located with the route. Plain inputs
  use `register("field")`; custom components wrap in `<Controller>`;
  `useWatch({ control, name })` for fields the rest of the form
  shouldn't re-render against. Canonical example:
  `src/components/TransferForm.tsx` (schema in `src/lib/transferForm.ts`).
  A page that both creates and edits one thing renders ONE shared form
  component (New transfer and Edit transfer both render `TransferForm`);
  the page keeps only its title, trail, where the values come from and
  the save call.
- **The UI never leaves a user stuck.** Nothing overflows its box at any
  window size (UI-STANDARDS §3 "Pills", §7: a pill is the kit `<Pill>`
  whose `.ds-pill` box wraps inside its parent; a table fills its card
  and scrolls in `.ds-table-scroll`, never a global `table { display:
  block }`; an auto-fit grid column is `minmax(min(X, 100%), 1fr)` —
  `src/lib/consistencyGuards.test.ts` checks all three); popups
  scroll; pickers are never cut off — a failure there is a bug in the
  shared component. On desktop, navigation
  controls must not move when buttons beside them appear or change. A
  field that does not apply disappears rather than showing $0.
- **One way to open and close** (root invariant 1). Anything that opens
  in place is the kit `<Accordion>` / `<Disclosure>` /
  `<DataTable expandable>`, the kit `<Caret>` on the left
  (UI-STANDARDS §5 "Open and close").
- **Emoji is retired from nav.** Use inline stroke SVGs matching the set
  (`stroke-width:2; stroke-linecap:round; fill:none; currentColor`).
  Emoji survives only in status / eyebrow prefixes (`⏳ ✅ 🔴 📣`) and
  the landing hero's `$` mark.
- **Motion is part of the design system.** Every interactive surface
  transitions between states: cards lift on hover, buttons scale-press,
  inputs glow on focus, tab content slides in, page navigations fade up,
  and everything that opens also closes (`ds-popover`, or `ds-scrim` with
  `ref={leaves}`). One set of speeds, in `ui.css`: never type a speed or
  a curve. A small control that travels (switch, tabs) rides
  `--ds-spring`, a colour never does. UI-STANDARDS §5 "Motion".
  - New dropdown / modal / tab / popover: reuse `Modal` /
    `ConfirmDialog` / `ConfirmDelete` (movement in `ui.css`), `TabsBar` +
    `TabsLink` / `TabsButton`, `DateInput`'s popover, `RowActions`'
    sheet, `Toast`. `UserMenu.tsx` is the dropdown example.
  - Honor `prefers-reduced-motion: reduce` (the global rule in `src/styles.css`);
    no inline `style={{ transition: … }}` that bypasses it.
  - Don't toggle `display: none` ↔ `block` without a bridging class,
    don't add animations >250 ms on workflow paths, and don't animate
    layout properties (height / width / margin) above the reading
    position.

## Sidebar (root invariant 2)
The nav is ONE table, `NAV` in `src/components/navConfig.tsx`, with
one group order for every role (UI-STANDARDS §8 "Every role's sidebar
has one structure"): Dashboard · the work (MSB · Retail for a store,
Customers for the platform) · People · Money ·
Reports · Setup · Account. What a group holds is read from `NAV`, not
from a list here: People is a store's people and its roles page;
Setup holds store setup; Account is the person's own pages only. A
platform login's last group is System instead of Account; the
platform's own team and its roles are System → Team, and every
store's logins are Customers → Users (`api/Modules/Staff/CLAUDE.md`).
A store's work is grouped by business: MSB (money services) and Retail
(convenience store / gas station), each with its own reports
(UI-STANDARDS §8); Reports holds the store's own (Monthly P&L, Data
export, Audit log). A page of one business carries that business's
switch in `NAV` (`MONEY_SERVICES_MODULE`, `module_day_close`; owner,
2026-12-30). A menu row, like a Dashboard card, shows to whoever
holds its box, the Admin too (owner, 2026-12-30;
`api/Modules/Dashboard/SCENARIOS.md`). A new page belongs to
exactly one group: add the link there and the route's access row in
`src/lib/access.ts`. `filterNavForRole` hides items the person cannot
open and groups left empty.
**Developer** (a direct link after Account, `impersonation: true`) shows
only while a superadmin or a staff login is signed in AS the store
(`session-status.impersonation`, passed to `filterNavForRole` by the
shell): the register's files and their raw XML, for debugging. Its pages
send anyone else home, and the server refuses its routes to everyone but
an active superadmin, or an active staff login whose role has the
Developer box (`sa_developer.read`), on an impersonation token
(`api/Modules/Developer`).
It only reads, but one action: Files → "Delete files" deletes the
store's files over a range of booked days (a superadmin only, never a
day not booked yet or the open day; the server re-checks and audits).
**A separate app inside DineroBook** (today only check cashing) is not
a group in `NAV`: it has its own table (`CHECK_NAV`) and the top-bar
"Back office | Check cashing" switch (`WorkspaceSwitch`) swaps the
whole sidebar. The URL decides the view (`workspaceForPath`: everything
under `/check-cashing`; personal pages keep the last view), the switch
shows only where the store has the app and the person also has back
office rights (`lib/workspace.ts`), and someone with only check rights
always lands in it. Its pages are titled by their `CHECK_NAV` title
and their trail starts with the app's name. Never put a separate
app's pages back into `NAV`: the MSB group carries ONE link that opens
the app ("Check cashing"), and nothing else of it. Check cashing is a
desk program, every page a `DeskPage`: the rules are UI-STANDARDS §8
"Check cashing is a desk program" and `api/Modules/CheckCashing/CLAUDE.md`.
Accountant is an ordinary store role (owner, 2026-12-08): its holders
are `employee` logins and see what its boxes open (the reports, each
business's P&L, the Retail expenses, Data export, Audit log; no dashboard box, so they land on the first
page of their own sidebar, `homePathFor` in `lib/home.ts`). `ACCOUNTANT_PAGES` stays only for a
leftover `role="accountant"` login. A login's page has ONE Role
picker: Admin, the store's roles, or access for this one person.
Nobody makes a login there: a person is added on Employees, and "Can
sign in" invites them (UI-STANDARDS §2, owner 2026-12-09). Moving between
stores is the ONE shared Switch Store popup (`SwitchStoreModal`) for
accountants and store members alike; the accountant's chip shows only
once their sign-in is linked to two or more stores, and a store
admin's or employee's once they work at two or more stores (Auth
INVARIANTS "Store members"). There is no owner role and no owner
page (owner, 2026-12-04).
Such a person picks a store right after signing in unless the device
remembers one. Never build a
second store picker.

## Lists (root invariant 14)
Every paginated table searches as you type — **never** a "type then
click Search" form. Use `useUrlFilterState`
(`src/lib/useUrlFilterState.ts`): filters live in the URL (shareable,
back / forward restore them), the free-text box debounces at **300 ms**
with a **2-char minimum**, any filter change resets to page 1, selects
and date pickers apply immediately. The list endpoint takes the filters
as query params and returns the `api.Core.Pagination` envelope. The
table is the kit `<DataTable>` (row count, rows per page, server sort,
keyboard rows, phone cards — UI-STANDARDS §7). Reference:
`src/routes/Transfers.tsx`. Search and filters are the table's own
props (`controls`, `search`, `filters`, `actions`), drawn as one row with
a Filters button; never a page's own filter row (UI-STANDARDS §7
"Filters are built into the table"). A list that is not paged needs
nothing for search: the table searches what its rows show (`search={false}`
turns it off, and a guard names who may); `sortBy` makes a column sortable
(UI-STANDARDS §7 "Search is part of the table").

**Going back keeps the person's place** (UI-STANDARDS §7b "Going back"):
`PageCrumbs` draws the Back button by itself; a Cancel or a delete that
returns to a list navigates to `leftAt("/the-list")`
(`src/lib/places.ts`), never the plain path.

**A page that loads or fails keeps its trail and title**: return
`<PageState title current>` (`src/components/PageState.tsx`), never a bare
`<PageShell>` around `<Loading />` or `<ErrorState>` (UI-STANDARDS §7b).

## Language — English and Spanish (root invariant 23)
Each person picks English or Español in Settings → Profile; English is
the default and never changes. In a screen listed in `COVERED_FILES`
(`src/i18n/coverage.test.ts`) every visible word comes from
`const t = useT()` → `t("area.what")`: English in `src/i18n/en.ts`,
Spanish in `src/i18n/es.ts` (typed against the English, so a missing
Spanish string fails `npm run build`). Fill values with `{name}`
placeholders, never by gluing translated pieces. Sidebar labels go
through `navWord()` (`src/i18n/navWords.ts`), server sentences through
`apiErrorMessage` (`src/i18n/serverMessages.ts`), dates through the
shared formatters (store timezone unchanged, money stays $1,234.56).
Moving a screen into Spanish: translate it, add a Spanish render test
with `englishLeftovers()` (`src/test/i18n.ts`), add it to
`COVERED_FILES`. Names people typed are never translated. Counts go
through `tn()` (plural rules), config tables hold `MessageKey` labels
rendered with `t()`, month headings use `formatMonthYear()`. Stored
values (a transfer's service or status) stay English in the data and
show through `serviceLabel()` / `statusLabel()`; zod messages are keys
shown with `tIfKey()`; table columns are built during render so they
follow a language switch. A sentence with bold or a link inside uses
`tNodes()`, never glued pieces. Roles, permission areas and shift
statuses have label helpers too (`roleLabel()`, `resourceLabel()`,
`timeClockStatusLabel()`, `auditActionLabel()`, `auditTargetLabel()`,
`booksStatusLabel()`, `postOffsetLabel()`, `monthlyLineName()`). A
report page hands `ReportDrilldown` keys, not words (`title`,
`resultUnit`, each KPI and column `label`), and it says them. Call
the helpers during render, never in a
module-level constant. Full rules and the glossary: UI-STANDARDS §10.

## What's new — an entry with every release
A PR that changes something a store notices adds one entry at the top of
`WHATS_NEW` (`src/lib/whatsNew.ts`, steps at the top of the file) with its
English and Spanish words: what the person can do now and where, never a
fix nobody saw. Rules: UI-STANDARDS §12.

## OpenAPI → TypeScript types
The SPA reads request / response shapes from `src/api/openapi.d.ts`,
generated from the FastAPI app's OpenAPI spec. **Never edit it by
hand.** Regenerate after any Pydantic schema or route change:
```bash
npm run generate-types   # scripts.dump_openapi → openapi.json → openapi.d.ts
```
Both files are checked in. Consume them with
```typescript
import type { components } from "./openapi";
type AnnouncementRow = components["schemas"]["AnnouncementRow"];
```
Never hand-write an interface the server already describes:
`src/api/generatedTypes.test.ts` fails when an `export interface` in
`src/api/` shares its name with a generated schema. The few kept by
hand (fields Pydantic defaults make optional, a narrower literal union)
are listed there with their reason. Shapes the server has no schema
do not exist any more: every JSON route documents its answer
(api/CLAUDE.md → "Every JSON answer documents its shape"), so a new
route's SPA type is always the generated one, in `src/api/` and in
route files alike. `announcements.ts` is
the canonical example.
