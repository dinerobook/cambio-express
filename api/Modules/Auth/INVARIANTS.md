# Auth — Invariants

> **Read this before editing anything in `api/Modules/Auth/`,
> `api/Core/PasswordHash.py`, or any frontend file under
> `frontend/src/api/auth.ts` / `frontend/src/lib/auth.ts` /
> `frontend/src/routes/Login*.tsx`.**
>
> Auth is the highest-risk surface in the codebase. A regression
> here is not a P&L drift you can correct on Monday — it's an
> open door. Casual edits to "simplify" the login flow can
> silently turn a mandatory-2FA role into a 1-factor account, or
> let a pending-token-holder access a JWT-gated endpoint, or
> leak "user exists but disabled" via a different error string.
>
> Every rule below is enforced by tests in
> `tests/Modules/Auth/`. Breaking one of these invariants will
> break a test. If you find yourself needing to break a rule,
> the change deserves its own design discussion + a separate
> PR — don't sneak it in as a "small fix".


## What this module is

Owns user authentication end-to-end:

- Password login (per-store + cross-store)
- 2FA (TOTP enrollment + verification + recovery codes)
- (Passkey registration for a login was removed on 2026-12-09: no
  sign-in used it. `auth_passkey` is kept, unused; see "Passkey
  carve-out — forward invariant" below.)
- Password reset (email + token + Render-shell recovery for
  superadmin)
- JWT issuance + verification
- Session activity tracking
- Profile + notification preferences

The DB is the trust boundary. Password hashes, TOTP secrets,
recovery-code hashes, and passkey public keys all live in DB
columns; we treat the rest of the stack as untrusted input.


## Data model

| Table | What it holds |
|---|---|
| `tenancy_user` | `username`, `password_hash` (scrypt), `role`, `store_id`, `is_active`, `totp_secret` (base32 plaintext), `totp_enrolled_at`, `full_name`, `email`, `phone`, `address` (optional, 2026-12-06), `theme_preference`, notification preferences |
| `auth_recovery_code` | One row per unused / used recovery code. `code_hash` = sha256 of normalised raw code; `used_at` = NULL until consumed. |
| `auth_passkey` | `(user_id, credential_id, public_key, sign_count, aaguid, name)`. `credential_id` is unique across the table. |
| `auth_password_reset_token` | `token_hash` = sha256(raw token), 1-hour expiry, single-use (`used_at` set after consumption). |
| `auth_login_event` | Audit row per login attempt: timestamp, user_id (when known), username (raw input), succeeded, ip, user_agent. |
| `tenancy_store_member` | A further store a person works in: `user_id`, `store_id`, `role` there (`admin` / `employee`), the saved role there (`store_role_id`), `added_by`. Their own store stays on `tenancy_user.store_id` (see "Store members"). |
| `tenancy_store_invite` | A store's invite to one email: `email` (lower-cased), `role` / `store_role_id`, `token_hash` = sha256 of the link's token, `invited_user_id` (the one login with that email when it was made), 3-day `expires_at` (`INVITE_DAYS`), ended by exactly one of `accepted_at` / `declined_at` / `cancelled_at` (see "Store invites"). |
| `auth_trusted_browser` | A browser remembered on the 2FA step: `user_id`, `secret_hash` = sha256 of the cookie's secret, `stamp` (password + 2FA fingerprint), `expires_at` (30 days), `last_used_at`. |


## The role / permissions matrix

Permissions live in **Casbin** (migrated from custom tables in
PR #761; legacy tables dropped in PR #763). The single source
of truth has two layers:

1. **`api/Core/Permissions/__init__.py`** holds the constants —
   `RBAC_RESOURCES`, `RBAC_ACTIONS`, `RBAC_DEFAULTS` (per-role
   defaults seeded into Casbin on first boot), and
   `LEGACY_ROLE_PERMISSIONS` (coarse-grained legacy claims
   still emitted in JWTs for backward compat):

   ```python
   "superadmin": ["platform.admin", "store.admin", "store.employee"]
   "admin":      ["store.admin", "store.employee"]
   "employee":   ["store.employee"]
   ```

2. **`casbin_rule` table** holds the live, editable policy
   rows — `(role, domain, resource, action)`. The domain is
   ``"global"`` for default rules and ``str(store_id)`` for
   per-store overrides. Superadmin / admin edit these
   via the per-store-permissions UI; live enforcement reads them
   on every request (no JWT-staleness anymore).

   **One in-memory copy per web worker, several workers in prod.**
   Writers change rows one at a time (`add_policy` /
   `remove_filtered_policy`, persisted by the adapter's auto-save)
   through `_enforcer_for_write()`, which reloads first, and
   **never call `save_policy()`** — that rewrites the whole table
   from the calling worker's memory and erased every edit another
   worker had made since this one last loaded (the 2026-10-08
   "Employee role keeps going back to the default" bug). Readers
   reload once their copy is older than `PERMISSIONS_RELOAD_SECONDS`
   (default 2 s), so a write on one worker is enforced on all of
   them within that window. `tests/Core/test_permissions_multiworker.py`
   pins both rules.

Resolution order (R-1 added the per-USER layer on top):
1. **Per-user overlay** — rows whose subject is `user:<id>` in
   the store's domain (written by `set_user_permissions`, read
   in `resolve_user_grants(user_id, role, store_id)`). Same
   per-resource mention semantics as the store layer: user rows
   govern only the resources they mention (`__none__` = all
   actions off); unmentioned resources fall through to the
   role's resolved grants. **This is a SECURITY boundary**, and
   the only per-person one: the old per-person module list
   (`module_access`, which only hid nav) went on 2026-12-09.
   The "custom access" user (e.g. HR + money services but no
   financials) is expressed here.
2. Per-store role rules (domain matches) → **per-resource
   overlay**: they govern only the resources they mention. A
   save writes every CURRENT resource explicitly — grant rows,
   or a `__none__` marker row when all of a resource's actions
   are off — so "explicitly off" is distinguishable from
   "resource didn't exist when this matrix was saved".
3. Global rules (domain = "global") → fallback for resources the
   store overlay never mentions. **This is what lets a NEW
   platform resource (day_close, catalog…) reach stores
   whose matrix predates it** — the old wholesale-replacement
   semantics froze such stores out of every later resource (the
   "admin can't see new modules" bug). The global layer is itself
   a per-resource overlay with the same `__none__` markers, so
   "the superadmin turned this off for everyone" is stored as
   such; all-off is all-off, never "unseeded".
4. `RBAC_DEFAULTS` hardcoded → only for a resource NO global row
   mentions: the unseeded database, and a resource added to the
   platform after the last global save.

A principal with no store scope resolves against the global
rows. `resolve_grants(role,
store_id, user_id)` is the ONE resolver; `check_permission` and
`permissions_for` are thin wrappers over it.

**One writer.** Every matrix save becomes the complete row set for
one subject in one domain, and `_replace_subject_rows` swaps old
for new inside ONE database transaction (DELETE, INSERT, COMMIT;
Postgres takes an advisory lock per subject so two saves of the
same role cannot interleave). Nothing goes through the enforcer's
row-by-row `add_policy` / `remove_filtered_policy`, whose
autocommit let a reader on another worker see NO override between
the delete and the inserts (a restricted admin becoming a full
admin for a moment) and whose in-memory short-circuits let two
writers leave a union behind. A writer may join the caller's
SQLAlchemy session (`session=db`): the rows then commit together
with the audit entry, the role rows and the revoked sessions, and
a once-only `after_commit` hook reloads this worker's copy. Saved
roles propagate to every member that way (`apply_to_members`),
so a failure before the commit changes nobody. The data-retention
purge drops a store's rows the same way, inside the purge
transaction. `tests/Core/test_permissions_writer.py` pins it.

**One route path.** Every matrix route (Admin `store-permissions`) is typed by
`api/Core/Permissions/matrix_update.py` and runs through
`apply_matrix_update` / `apply_matrix_reset` on the request's own
session: body shape is a 422 before the route runs, a role the
caller may not edit or an unknown resource / action is refused
before the first write (never dropped silently), and the audit
row, the rows and the revoked sessions commit together. A matrix
body replaces each named role's grid WHOLE; the cell-by-cell
`changes` body is gone (it bypassed the ceiling checks and
half-applied). Sessions end through ONE helper,
`revoke_refresh_tokens(db, user_id=… | store_id=…, role=…)` —
no route writes `RefreshToken.revoked_at` itself. Impersonation
tokens bake the person's own overlay (`user_id=`), the same as
login. `tests/Core/test_matrix_update.py` pins all of it.

**The Admin follows the store's modules** (owner, 2026-12-04: a store
with MSB and no Retail gives its Admin the MSB permissions plus the
ones of no module). `_resolve_grants("admin", store_id)` answers from
`api/Core/Permissions/admin_modules.py`: every action of every area
whose module (`RESOURCE_MODULE`) is on for the store, plus every area
of no module (users, settings, reports, time clock, locking days).
Store and global rows for `admin` are ignored; the
superadmin's store and platform grids show the Admin view only
(editing or resetting it is a 403 from `matrix_update`), and the
platform grid lists the Employee only. A store's switches are cached
for `ADMIN_MODULES_CACHE_SECONDS` (2 s, 0 in the tests) and every
path that changes them (`FeatureFlags` writes, the business type on
the superadmin store edit) calls `forget_store_modules`. A per-user
overlay on an Admin still applies. Tests:
`tests/Core/test_admin_follows_modules.py`.

**The platform edits a store's Admin role** (owner, 2026-12-10:
"admin ka bolo ya owner ka role bolo toh woo super admin edit kar
sake"). Two exceptions to the rule above, both in `admin_modules`:
- a box in `ADMIN_OFF_BY_DEFAULT` is off for every store's Admin
  until the platform turns it on: **every Retail Delete** (owner,
  2026-12-10 "add aur edit ki permission dengay bs delete ki nahi",
  2026-12-25 for all of Retail: "delete ki permission ho but store
  walay ko nahi deve, uncheck rahe"): `departments`,
  `chart_of_accounts` (a payment type), `custom_fields` (a Daily book
  field),
  `fuel_setup` (a grade), `fuel_invoices` (a fuel invoice, an own card
  fee), `purchases` (an invoice), `expenses` (an expense or other
  income), `expense_categories` (one of its names),
  `catalog` (an item, a vendor). A new
  Retail delete gets its own box here, never Edit. Undoing a fuel
  payment is a correction and stays with Edit. `catalog` and
  `purchases` had a Delete before
  2026-12-24 that did nothing: `CLEARED_ACTIONS` (`split_resources.py`)
  took those old ticks off once. **`custom_fields.update` is the one
  that is no Delete** (owner, 2026-12-29: the platform turns it on while
  it sets a store up, then off): nobody held it when it came, not even
  who made such lines with `chart_of_accounts.update` before;
- the store page's Roles tab → Admin (`GET` / `PUT
  /superadmin/stores/{id}/admin-role`, `sa_store_permissions`,
  audited `update_store_admin_role`) turns any box of an open area on
  or off for that store. Only what differs from the default is kept,
  in `Store.admin_boxes`; a box of an area whose module is off is
  never held, whatever is saved, and comes back with the module. No
  store login, its Admin included, reads or writes it. Because a role
  grid offers only the Admin's boxes, a box the Admin lacks is a box
  no role at that store can be given. **One that starts off
  (`ADMIN_OFF_BY_DEFAULT`) also opens nothing for who was given it
  before**: `resolve_grants` answers it only while the store's Admin
  holds it (`_while_the_admin_holds`; owner, 2026-12-29: on while a
  store is set up, then off). What is saved stays, and works again when
  the platform turns the Admin's box on; the Roles pages draw and count a
  role less what its Admin lacks (`onlyAllowed`). Tests:
  `tests/Modules/DayClose/test_department_delete.py`,
  `tests/Core/test_retail_delete_box.py`.

**Money services switched off close their boxes for everybody at the
store**, not for its Admin alone (owner, 2026-12-30: two modules): their
routes ask the box and not the switch, so `resolve_grants` takes those
boxes away while it is off (`closed_money_services`), the way it does
one its Admin lacks. The role keeps what it says, and it works again with
the switch. When the switches cannot be read, none of them is shut.
Test: `test_an_employees_msb_boxes_follow_money_services`
(`tests/Modules/RetailPL/test_expense_boxes.py`).

**Seed once.** `api.Core.Boot.seed_new_resources` adds a later
resource's default rows ONCE per database and records it in
`platform_setting` (`casbin_seeded:<resource>`); a superadmin's
explicit off is never undone by a deploy. `ensure_resource_defaults`
also skips any role whose global rows already mention the resource.

**Any write implies read.** A resource with create / update /
delete granted at any layer also resolves `read`
(`_with_implied_read`), and every matrix save stores the read row
(`_normalized_matrix`). The SPA's list / calendar pages gate on
`.read` and their editors on the write, so "Edit without View"
opened the MSB day editor while its own "back to calendar" bounced
to the dashboard. Every matrix editor in the SPA flips cells
through `toggleMatrixCell` (`frontend/src/lib/permissions.ts`),
which applies the same rule, so the boxes show what is enforced.

Per-user overlay contract (R-1):
- `principal.has_permission` threads `claims["sub"]` into
  `check_permission(..., user_id=…)`, so overlays are enforced
  LIVE on every request — not only baked into the token.
- JWT baking passes `user_id` at login, refresh, and signup
  (`permissions_for(role, store_id=…, user_id=…)`), so a
  restricted user's `perms` claim never exceeds their overlay.
- Every overlay write (`PUT`/`DELETE /admin/users/{id}/
  permissions`) must: 404 opaquely cross-store, refuse
  self-edit, write an audit entry, and call
  `invalidate_sessions_for_user` so tokens carrying the old
  perms die immediately.
- That revoke also kills the ACCESS token: `get_principal`
  refuses a token whose session has no live refresh row (see
  "Live principal" below), so the person is bounced to a fresh
  login that bakes the new perms. `GET /auth/session-status`
  still carries the principal's live `permissions` (same
  resolution as `permissions_for`) and the shell adopts it on load
  (`syncPermissions`), for changes that do not revoke (a
  store-role edit for a role the person is not in, say).
- Dashboard cards are permission-gated per resource (`_summary` in
  the Dashboard controller) — an overlay that denies e.g.
  `day_close.read` removes the numbers from the landing payload
  itself, not just the UI.

Legacy compatibility: a lone `__override_active__` sentinel row
(the old all-off save format) still means zero access; old
partial snapshots have no markers, so their switched-off
resources fall back to global once and re-freeze on next save.

**Fault policy (fail closed).** `_get_enforcer` keeps serving the
last good copy through a failed periodic reload, so a lookup that
still raises means something is genuinely wrong, and the answer
is NO (`permissions_for` returns the legacy markers only;
`check_permission` is False). Only a process that has NEVER
loaded a policy (database unreachable since boot) answers from
`RBAC_DEFAULTS`, so the platform is not dead on arrival. The old
rule returned the role's defaults on any exception, which handed
a restricted admin the whole store for the duration of a fault.
`tests/Core/test_permissions_fallback.py` pins both halves.

Unknown roles get `[]` — defensive against future role tiers
that aren't in the matrix yet, and because a blank subject would
match every row in a filtered lookup.

`api.Core.Permissions.require_permission` no longer exists: it
ignored per-user overlays and shadowed the real one in
`Auth/Services/principal`. Controllers import that one.

**Changing the defaults or adding new resources/actions is a
security-sensitive change.** Open a PR that's explicit about
what's moving and why.

**Single-switch resources.** `RBAC_RESOURCE_ACTIONS` names a
resource that is one on/off switch rather than an area (today
`day_lock` → `["update"]`, "Lock / unlock days", and
`bank_dismiss` → `["update"]`, "Dismiss bank transactions" —
Admin only by default; `month_close` → `["update"]`, "Close and reopen
a month" of the P&L — Admin only by default; `check_cashing_manage` → `["update"]`, "Manage
check cashing" (store fee settings, a customer's or company's
status and own fee) — Admin only by default; the cashier's area
`check_cashing` is customers, companies and cashing, and
`check_cashing_checks` → `["read", "update", "delete"]`, "Cashed
checks", the lists of checks and correcting or deleting one: employees
get View only, 2026-12-30). `actions_for`
is the one lookup: the writer, the implied-read rule, the rank
ceiling (`matrix_grants`) and saved roles all ignore an action a
resource does not have, so a switch never grows a phantom View row.
A new resource also goes in `LATER_RESOURCES` (`api/Core/Boot.py`)
so existing databases get its default rows once.

**Every store capability is its own box** (owner, 2026-12-02; the
nine confirmed 2026-12-04). Nothing a store does rides on a broader
area or on the login's role:

| Box | Actions | Gates | Came from |
|---|---|---|---|
| `departments` | create, update, delete | add and import (create), edit (update), delete departments | Day close Edit |
| `chart_of_accounts` | update, delete | Chart of accounts: Departments and Payment types | Day close Edit |
| `custom_fields` | update, delete | Chart of accounts: Custom fields (the Daily book's own lines) | Chart of accounts Edit (nobody keeps it), 2026-12-29 |
| `fuel_setup` | update, delete | fuel grades | Day close Edit |
| `fuel` | read, update | the Fuel page's day: gallons, deliveries, sticks | Daily book (View → View, Edit → Edit), 2026-12-28 |
| `fuel_invoices` | all four | fuel invoices, payments and card fees, and the cost per gallon on the day | Daily book Edit → View, Add, Edit (View alone does not carry over, as for Purchases; nobody keeps the Delete), 2026-12-28 |
| `retail_pl` | read, update | the Retail P&L; change a month's figure on it | Monthly P&L (View → View, Edit → Edit), 2026-12-30 |
| `expenses` | all four | the Retail Daily book's Expenses tab: expenses and other income | Monthly P&L (View → View, Edit → Add and Edit); Delete from `retail_pl`'s old Delete (a typed amount's), 2026-12-30 |
| `expense_categories` | update, delete | Chart of accounts: Expense categories, the names an expense or a bank row can have | Monthly P&L Edit → Edit (nobody keeps the Delete), 2026-12-30 |
| `register_connection` | update | connect code, upload keys | Day close Edit |
| `tv_display` | read, update | the TV display pages | Store settings |
| `money_services` | read, update | Store settings → Money services (companies and what each handles, transfer countries, federal tax rate, transfer receipt); the store-info PUT asks `money_services.update` when it changes one of those fields | Store settings (View → View, Edit → Edit) |
| `roles` | all four | saved roles, the built-in Employee row | Users (View → View, Edit → the rest) |
| `payroll` | update | payroll history, edits, planned shifts, paystubs, passkeys | Time clock Edit |
| `billing` | update | subscription, add-ons, referral code | role admin |
| `support_tickets` | create, read, update | file / follow / reply (create, read), status (update) | everyone; status was role admin |
| `dashboard` | read | "my day" on the Dashboard: today's register, today's transfers | every employee (role name) |
| `dashboard_overview` | read | the store's numbers on the Dashboard: totals of sales, transfers, who is clocked in | role admin |
| `purchases` | create, read, update, delete | purchase invoices (vendor costs) | Price book Add / Edit (View alone does not carry over: the owner closed vendor costs to cashiers, 2026-12-08) |
| `purchases_verify` | update | verify a purchase invoice, on top of `purchases` Add / Edit: its goods, costs and money count from then on. It adds the invoice's new items to the price book too, without the Price book's Edit | new (2026-12-26): the Admin's until ticked for others |

**Access comes from the boxes, never from the role's name** (owner,
2026-12-08: "jis ki permission duga woo dikhega bhale uska k role ka
naam kuch bhi ho. warna faida kya"). No store route, page, sidebar
link or email alert asks `role == "admin"` / `"employee"` to decide
who may see or do something:
- there is ONE Dashboard (owner, 2026-12-30): `dashboard` or
  `dashboard_overview` opens it, and each card inside asks its own box
  (Monthly P&L: `monthly.read`, Retail P&L: `retail_pl.read`, batches:
  `batches.read`, purchases:
  `purchases.read`, bank: `bank_sync.read`), whichever of the two the
  person holds; a total made of what every employee reads (transfers,
  Daily book, time clock) asks `dashboard_overview` too. The table:
  `api/Modules/Dashboard/SCENARIOS.md`;
- the Reports group is in the sidebar of whoever holds a page of it
  (`monthly.read`, `reports.read`), the Admin too (2026-12-30);
- the Employee row is edited, and reset to the defaults, by whoever
  holds Roles & access Edit, capped at what they hold and at the
  store's Admin;
- referrals go with Billing, the TV display with its box, the report
  list and the check cashing report with `reports.read`;
- each store email alert needs its box (trial: Billing; locked days:
  Daily book Edit + Lock / unlock; daily summary: Reports; missed
  shifts: Payroll) and that toggle on (`store_email_recipients`,
  `Auth/Services/notifications.py`), whatever the person's role
  (owner, 2026-12-11: "admin + store walay ka kardo switch on honga
  toh jayega"). The default Employee role holds none of these boxes,
  so an employee gets an alert once the store gives them its box;
- in the SPA a store page is offered to every store login and its
  `perm` decides (`STORE_LOGIN_ROLES`, `lib/access.ts`). Signing in
  opens the dashboard; a role without that box goes on to its home
  page (`lib/home.ts`), not to a 403 (2026-12-28).

Role names remain only where they are identity, not access: the
store Admin's boxes follow its modules, the last-Admin rule, the
rank ceiling, the accountant's fixed set (until it becomes a role),
and keeping platform logins off store pages. Pinned by
`tests/Core/test_everything_on_a_box.py`.

- `split_resources.split_store_boxes` copied each old area's access
  into its new box ONCE per database (marker
  `casbin_split:store_boxes`), for every Casbin subject (global,
  store rows, `user:<id>` rows) and saved store role. Where a row set mentions the old area without the
  needed action, the new box is written `__none__`, never left
  unmentioned, so a login whose own rows turned the old area off
  does not pick the box up from the role below. A later area is a wave
  of its own (`LATER_WAVES`, `ACTION_WAVES`), which also carries what
  the platform turned off on a store's Admin (`split_admin_boxes`).
- The store's saved-roles LIST stays readable with Users View too:
  whoever gives people a role picks it there.
- The built-in Employee row is edited only by a store Admin holding
  `roles.update` (never the row a caller is in).
- The Admin's Retail setup boxes follow their switch
  (`admin_modules.RESOURCE_MODULE`): Departments, Register connection,
  Chart of accounts, Custom fields (once it is turned on), Expenses,
  Expense categories and the Retail P&L with Day close, the three Fuel
  areas with `fuel_book`. The Monthly P&L's three (`monthly`,
  `month_close`, `profit_split`) and Returned checks follow
  `module_money_services` (owner, 2026-12-30). The Chart of accounts'
  own routes also need `register_day_book`, checked BEFORE the box, so a
  store without it answers 404 ("turn it on"), never a confusing 403.
- There is no store-side "sign in as an employee", ever (owner,
  2026-12-04); only the platform's Sign in as exists.
- Pinned by `tests/Core/test_store_permission_boxes.py`.

### The rank rule — who may change whom

`users.*` and `settings.update` are a privilege-escalation
surface: whoever can edit a login or a matrix can hand out
access. `api/Core/Permissions/ranks.py` is the one place the
limit lives, and every team / access route in the Admin
controller calls it through `_require_can_manage`,
`_require_assignable_role` and `_require_within_ceiling`
before it writes:

- Ranks: `employee` < `admin` < `superadmin`. There is no owner
  rank (no owner role, owner 2026-12-04): a store's Admins are
  peers, the way a store's partners are.
- You may manage people at or below your own rank, never above
  (`PATCH /admin/users/{id}` for role / password / active flag /
  name, the overlay routes, saved-role assignment). An employee
  with the Team permission therefore cannot touch admins. Peer
  admins may manage each other (a store runs on that).
- **Every store keeps an Admin** (owner, 2026-12-04). The store side
  can never change the role of, or switch off, the store's only
  active Admin (own admin logins plus member Admins,
  `members.store_admin_ids`): `PATCH /admin/users/{id}` answers 409
  and the roster's `is_last_admin` hides those controls. The
  superadmin's store page does not take Admin from the only Admin
  either (owner, 2026-12-09: "ek admin hona zaruri ha"): its role
  picker (`PUT /superadmin/stores/{id}/users/{uid}/role`, Admin or a
  saved role) and its member change answer 409 "A store must keep at
  least one Admin"; make someone else Admin first. Removing one of
  several Admins writes a "removed Admin" line in the activity log.
- **A saved role still given to someone is never deleted** (409
  naming them, `RoleInUseError`); the page lists who has it instead
  of offering Delete.
- You may assign roles at or below your own rank only
  (`assignable_roles`), so an employee can never create or
  promote an admin.
- You may not grant access you do not hold yourself. Admin rank
  and above are unbounded at their store; an employee-rank actor
  is capped at their own effective grants (`resolve_user_grants`)
  for a colleague's overlay, a saved role they create or edit, a
  role they assign, clearing an overlay (which hands the role's
  grants back), and the built-in Employee matrix on
  `/admin/store-permissions`. The 403 names the extra grants.
- **Only the store Admin's boxes** (owner, 2026-12-06: "role banate
  waqt srif admin ke hi permission dikhen gay"). Nobody at a store
  is given a box the store's Admin does not hold
  (`admin_modules.admin_grants`, which follows the store's
  modules): a saved role created or edited (by the store or on the
  superadmin's store page), the Employee row, a person's own grid, a
  new login's grid. `ranks.grants_beyond_admin` answers it; the 403
  names the boxes. What the role or person ALREADY had is `kept`
  and stays, so a module switched off and on again loses nothing
  (a new login keeps what its role's row gives). Assigning a saved
  role or clearing a grid writes nothing new, so it is not checked.
  The editors offer only these boxes: `GET /admin/roles` carries
  `admin_grants`, and the store grid's Admin row is the same list.
  Pinned by `tests/Modules/Admin/test_roles_admin_boxes.py`.
- **A store's roles from its page** (owner, 2026-12-08: "role jo
  banegay woo store ka jo page ha us mein banegay"). The superadmin's
  store page has two tabs: Modules (one card per module switch) and
  Team, where the superadmin makes, edits and deletes the store's
  saved roles and gives one to an Employee
  (`/superadmin/stores/{id}/roles`, `/superadmin/stores/{id}/users/
  {uid}/role`; staff area `sa_store_permissions`). The same services
  as the store's own Roles & access (`Admin/Services/roles.py`), the
  same Admin-box rule, every change audited and the people it touches
  signed out. Only an Employee whose own store this is wears one: the
  Admin holds every box of the store's modules and an Accountant's
  access is fixed (422). The store page has no permission grid of its
  own any more, and the Users page no "Change role" (owner,
  2026-12-08). Pinned by
  `tests/Modules/Superadmin/test_store_roles_from_store_page.py`.
- The Employees page is a route to the same logins: linking,
  unlinking, and an e-mail / phone edit that moves the linked
  login's identifier all require
  `can_manage` on that login (`_require_can_manage_login`). A
  saved role owns its members' overlays, so editing or deleting
  one requires `can_manage` on every member
  (`_require_can_manage_role_members`).
- The roster reports `can_manage` per row and `assignable_roles`
  per response; the SPA hides the controls from them (UI-STANDARDS
  §8). Self-edits are the self-edit guards' business (no self
  demotion / deactivation, no self overlay), not rank.
- A matrix body is validated in full (every role editable, every
  value an object, within the ceiling) BEFORE the first Casbin
  write. A rejected
  body persists nothing, audits nothing, signs nobody out.

Tests: `tests/Modules/Admin/test_rank_rule.py`.

### Live principal — a token is only as good as its row

`get_principal` decodes the JWT and then, on every request, runs
`_require_live_principal` (one PK read plus one indexed read):

- the user row must exist and be active;
- the token's `role` must equal the row's role; a token for one of
  the person's further stores must match their member row there
  ("Store members");
- the token's store must not be disabled (see "Disabled stores"
  below — the superadmin and impersonation tokens are exempt);
- when the token carries `sid`, at least one refresh row of that
  session must be alive. A session with no rows at all is left
  alone (only the signing secret mints those).

Any of them failing is a 401, so a demotion, deactivation,
password reset (`PATCH /admin/users/{id}` revokes the person's
refresh rows for all three), an overlay or saved-role change,
`/auth/sessions/*` revokes, logout and the superadmin
"revoke sessions" button all bite on the next API call, not at
token expiry. Name and module-access edits keep the session.
Never make `get_principal` DB-free again.

Tests: `tests/Modules/Auth/test_principal_liveness.py`.

### Impersonation — a superadmin signed in AS a customer

`POST /superadmin/impersonate/{user_id}` mints the person's own
token (live role, store, permission overlay — the same resolution
login does), with a one-hour TTL, no `sid`, and two extra claims:
`impersonated_by` (the superadmin's user id) and
`impersonator_name`. The SPA authenticates with the httpOnly
access cookie, so the route SETS that cookie (the JSON `token` is
for API callers and tests); the superadmin's refresh cookie is
never touched. Rules the flow keeps:

- a superadmin is never a target (403); a disabled login is
  refused with a 409 that says to enable it first, because the
  live-principal check would 401 every call;
- `GET /auth/session-status` carries `impersonation`
  (`{by_user_id, by_name}` or null) — the shell's banner and
  "Exit impersonation" read the server's answer, never local
  state;
- every operator audit row written on an impersonation token
  (`api.Core.Audit.audit_operator`) keeps the customer's
  `user_id` and suffixes the actor name with
  `(via superadmin <name>)`;
- `POST /superadmin/impersonate/stop` runs on the impersonation
  token (gate = the `impersonated_by` claim, 400 without it),
  audits `impersonation_ended` against the superadmin or the staff
  login who started it (audit 2026-12-17: a staff session used to
  get a 400, no audit row, cookie left) and clears the access
  cookie; the SPA then calls `/auth/refresh`, which re-mints the
  platform login from their untouched refresh cookie, and returns to
  the page "Sign in as" was started from (`lib/impersonation.ts`).
  The strip's button says "Back to my login".
- the store gate still applies: a frozen or lapsed store shows
  the superadmin exactly the screen its users see.

**One kind of session.** There is no view-only sign-in, for the
superadmin or for staff (owner, 2026-12-02): the route takes no body,
and nothing refuses writes on an impersonation token beyond what the
person's own permissions refuse. `/auth/switch-store` on an
impersonation token (an impersonated person entering another of
their stores) carries
`impersonated_by`, `impersonator_name` and `impersonator_role` onto
the derived token and never outlives the impersonation token's `exp`.

Tests: `tests/Modules/Superadmin/test_impersonation.py`.

### Disabled stores — the superadmin "Disable store" switch

`POST /superadmin/stores/{id}/toggle-active` and the bulk
`disable` / `enable` actions flip `Store.is_active`. A disabled
store is closed to its own people; the one rule lives in
`api/Modules/Auth/Services/store_access.py` and every path asks it:

- **Disabled means `is_active` is literally False.** The column is
  nullable with no server default, so a NULL row counts as active
  (and the first toggle of a NULL row disables it).
- **Login** (`/auth/login`, `/auth/login-cross-store`, the TOTP /
  recovery / enroll-confirm finishers — all through
  `_issue_full_login` / `_maybe_pending_2fa`) refuses any
  store-scoped user who is not the `superadmin` with
  `StoreDisabledError` → **403** `"This store has been disabled.
  Contact support."`. It fires only AFTER the password (and
  `is_active` on the user) checked out — a wrong password at a
  disabled store is still the opaque 401. 403, not 401, because
  the SPA treats a 401 as "try a silent refresh". On cross-store
  login a disabled store's account drops out of the
  `store_ambiguous` choice; only when every matching account is
  locked out does the person get the 403.
- **Live sessions end:** `_require_live_principal` 401s a token
  whose `store_id` names a disabled store, and `/auth/refresh`
  refuses (401, cookies cleared) without revoking the refresh
  chain.
- `/auth/switch-store` into a disabled store is **403** with the
  same message; a switched token for a store that is then disabled
  401s like any other store session.
- **Site-agent keys** (`POST /posimport/agent/upload`, the `pak_…`
  key) carry no JWT, so neither `_require_live_principal` nor the
  subscription gate sees them. The route asks
  `agent_store_block` (`api/Modules/PosImport/Services/agent.py`)
  after the key checks out: a disabled store is **403** with the
  message above (`reason: "store_disabled"`), a frozen or lapsed
  store **402** with `write_block_reason`'s reason, and nothing is
  staged or booked. Tests:
  `tests/Modules/PosImport/test_agent_store_gates.py`.
- **Exempt:** the superadmin, store-less platform logins, and any
  token carrying `impersonated_by` — support can still look.
- **Re-enabling restores access with no other step:** nothing is
  revoked, so an unexpired token or refresh chain works again.

Tests: `tests/Modules/Auth/test_disabled_store.py`.


## The 2FA gate — `needs_totp` is THE single role check

```python
# api/Modules/Auth/Services/totp.py
_TOTP_REQUIRED_ROLES = ("superadmin",)

def needs_totp(user: User | None) -> bool:
    return bool(user and user.role in _TOTP_REQUIRED_ROLES)
```

**Every login path consults this predicate.** Do NOT scatter
role checks ("if user.role == 'superadmin' …") through the
login routes — funnel everything through `needs_totp`. If you
need to extend 2FA to another role (e.g. admin), change THIS
tuple and only this tuple.

The current set is `("superadmin",)` — pinned by
`test_totp_required_roles_is_superadmin_only` in
`test_auth_invariants.py`.

**Platform staff are deliberately NOT in this tuple** (product
decision, Aug 2026 for the old support role, kept for staff):
staff logins are password-only, and the trade-off is a HARD 7-day
login window — `refresh_ttl_for_role("staff")` issues the refresh
chain with
a 7-day TTL, and `reuse()` never extends `expires_at`, so the
session dies 7 days after login no matter how active it is
(everyone else gets the 14-day default). See
`api/Modules/Auth/Services/refresh.py`.


## No `support` role — those logins are staff

There was a tickets-only `support` platform role, made by
`POST /superadmin/platform-users`. Since the owner's one-Users-page
call (2026-12-05) it is gone: the route is removed, and every
`role == "support"` login becomes staff at boot
(`api/Modules/Staff/Services/support_conversion.py`), with a staff
role holding exactly Tickets view and reply (`sa_tickets` read +
update). Name, email, password and on / off are kept, open sessions
end, and one superadmin audit row (`convert_support_to_staff`) per
login says what changed. Ticket emails go to the superadmin and every
staff login whose role shows Tickets (`platform_recipients`). Pinned
by `tests/Modules/Support/test_support_role.py`.


## The `staff` platform role — what its staff role allows

A store-less platform login made on Superadmin → System → Team
(`api/Modules/Staff/CLAUDE.md` holds the detail). It is the only
role besides the superadmin that passes a `/superadmin` route, and
only through `require_platform(db, claims, area, action)`. That gate
reads its staff role's grants from the database on every call, so
there is no Casbin row and nothing baked in the token that matters.

- **Never a target.** Every user action on Customers → Users
  (enable/disable, reset 2FA, password, end
  sessions, impersonate) refuses a superadmin target, and that page
  lists store logins only, for everyone. Staff logins are managed on
  System → Team, downward only (the staff the caller made, and those
  below).
- **Ceiling.** A staff user hands out only the grants they hold.
  Editing a role keeps the boxes they do not hold. Nobody edits
  their own role or deletes their own login. The ceiling also guards
  the logins and roles themselves (2026-12-17): a staff user never
  changes or deletes a login whose role holds more than they do
  (setting its password would take that power), never becomes the
  maker of such a role through a delete, and edits a role only while
  everyone who has it is below them (Staff `CLAUDE.md`).
- **No 2FA** (`needs_totp` is unchanged; the owner's call). Their
  refresh chain hard-expires after 7 days, like support.
- **Impersonation by staff.** It needs the one switch
  `sa_impersonate`. While signed in, the staff user may do what the
  login may, like the superadmin (owner, 2026-12-07: a staff role
  holds platform permissions only; the Store tab that narrowed this
  is gone). The session lives only while the staff member may still
  sign in as one: `_require_live_staff_impersonator` (in
  `_require_live_principal`) checks on every call that they are an
  active staff login whose role holds `sa_impersonate`, so disabling,
  deleting or narrowing them ends it at once (401). The token carries
  `impersonator_role: "staff"` (kept on switch-store), and audit rows
  say "(via staff X)". The Developer tab admits a staff impersonator
  only with `sa_developer.read`.
- Tests: `tests/Modules/Staff/test_staff.py`.


## Built-in roles: Superadmin and Admin only (2026-12-08)

The owner: "built in jo hongay woo ek toh platform ka super admin
honga aur store ka admin" and "superadmin aur admin ko chor k sare
role CRUD ho sakte ha". Code: `Admin/Services/starter_roles.py`;
tests: `tests/Modules/Admin/test_employee_accountant_roles.py`.

- **Every store has an Employee and an Accountant role**, ordinary
  saved roles (`StoreRole`): edited and deleted like any other once
  nobody holds them. A new store gets both (`seed_starter_roles`,
  from signup and the superadmin's Add store).
- **The one-time move** (boot, marker `store_roles:employee_accountant`):
  Employee = what the store's Employee row gave; Accountant =
  `reports.read` + `monthly.read`, and since 2026-12-30 what came out
  of the Monthly P&L's View (`retail_pl.read`, `expenses.read`). Every
  employee who followed the row gets Employee; every `accountant` login becomes an `employee`
  login holding Accountant. Custom access stays as it was. Nobody's
  boxes change and no session is revoked: an accountant's old token
  gets one 401 and the silent refresh mints the new role. A store
  role already called Employee / Accountant that gives something
  else is left alone and the new one is "... (standard)".
- **`User.role` is now only `admin` or `employee`** for a store login
  (`VALID_ROLES`, `ASSIGNABLE_ROLES`). A new `employee` login needs a
  store role or its own grid (422 "Choose a role."). Made an Admin,
  the person's role and grid go (the Admin follows the modules).
- **Rank by box.** An employee-rank actor manages only people whose
  boxes are all boxes they hold (`ranks.target_beyond_reach`, in
  `_require_can_manage` / `_can_manage`): otherwise Users Edit could
  reset a bookkeeper's password and read Reports. This replaces the
  accountant's Admin-rank rule for every role.
- **The Employee row** (store-permissions `employee`) still answers
  for an employee login with no role and no grid, but no screen
  offers it any more; Roles & access lists such people under
  "People without a role".

## The `accountant` store role — leftover logins only

Kept until no `role="accountant"` login is left (the move above
converts them at boot). The store's bookkeeper or CPA (idea D1, 2026-11-04). A normal
per-store `User` row with `role="accountant"`; several stores =
one login per store (each store's admin adds it),
the sign-in store picker chooses, and the in-app switch moves
between them ("Linked accountant logins" below). No table, no new token kind.
Pinned by `tests/Core/test_accountant_role.py` (grant, deny on
EVERY route, revoke, store isolation, rank rule) and
`frontend/src/lib/accountant.test.tsx`.

- **Lock 1 — fixed grants.** `FIXED_ROLE_GRANTS["accountant"]` =
  `reports.read`, `monthly.read`, `retail_pl.read` and
  `expenses.read` (the tax pack is behind
  `reports.read`). `resolve_grants`, `_resolve_grants` and
  `resolve_user_grants` answer a fixed role BEFORE reading Casbin,
  so no store override and no per-user overlay can widen it. The
  role is in no matrix editor's `editable_roles`; the Admin routes
  refuse custom access or a saved role for it (422), and moving
  someone TO accountant clears their overlay and saved role.
- **Lock 2 — the route list.** `get_principal` runs every
  accountant request through `require_accountant_route`
  (`api/Core/Permissions/accountant.py`): the matched route
  TEMPLATE must be on `ACCOUNTANT_ROUTES` (or a GET under
  `/reports/`), otherwise 403 before the route body runs. A route
  added later is refused to accountants until someone lists it.
  Never widen the list to a write beyond their own account.
- **Rank.** An accountant is managed at ADMIN rank
  (`MANAGED_AT_RANK` in `ranks.py`): only an admin or the
  superadmin adds, edits or removes one, so an employee with the
  Team permission cannot reset their password and use it. As an
  actor an accountant ranks below everyone and manages no one.
- **Scope.** `authorize_store_ids` treats an accountant like an
  employee: the token's store only.

### Linked store logins — the in-app store switch

One sign-in, every store the person's password opens, switched from
the top bar without signing out (2026-11-05, for accountants). Since
Accountant is an ordinary role (2026-12-08) it links a store's
non-Admin logins (`LINKED_ROLES` = employee, plus leftover
accountant), whatever role they hold. Code:
`Services/linked_logins.py`; tests:
`tests/Modules/Auth/test_accountant_store_switch.py`. No table, no
column, no new token kind: a link is a refresh row.

- **Proof is the password, at sign-in.** When an accountant signs in
  through `/auth/login` (the picker's second step), every OTHER
  active `role="accountant"` login that the same identifier AND
  password open, at a store that is not disabled, gets a refresh row
  with the SAME `session_id` (`linked_accountant_ids` +
  `link_session`, from `_to_login_response`). An identifier match
  alone never links: a store admin can create an accountant login
  with anybody's e-mail, and must not reach another store with it.
- **Non-Admin logins only.** An Admin links nothing: it lists and
  enters only its own store and the stores it is a member of ("Store
  members" below). A non-Admin login lists both its member stores and
  its linked logins' stores; anything else is a 404.
- **The switch** (`/auth/switch-store` to a linked store, which
  needs `sid`; a member store goes the member way first) mints a
  token for the TARGET login itself (its own
  id, role, store and fixed grants), sets the
  access cookie AND moves the refresh cookie onto that login's row,
  so a silent refresh keeps the chosen store. The target must be an
  active non-Admin login at an active store with a live row in
  this session; anything else is the same opaque 404. Each switch
  writes a `linked_switch_store` operator-audit row at the store
  entered. `/auth/my-stores` lists the linked stores, the
  current one marked; one row means nothing to switch to.
- **Each store keeps its own say.** A link is that store's login's
  refresh row, so its admin ends it the usual ways (deactivate,
  change role, reset password, revoke sessions) and the other
  stores are untouched. Impersonation tokens carry no `sid` and
  switch nowhere.
- **One sign-in ends together.** `/auth/logout` revokes every row
  of the session (`refresh.revoke_session_chain`); Account →
  Devices "sign out" and "sign out other devices" end the chosen
  sessions at every linked store (`sessions._revoke_linked_rows`),
  only once the caller has shown the session is theirs. A session
  id spans several users ONLY through this link.

### Store invites — email + role, the person accepts

The owner (2026-12-04): "Bhai subka email honga AUR invite email se
hi honga"; "agar already existing user ha toh bell AUR link dono
jaye". Code: `Services/invites.py`, `Controllers/invites.py` (the
person's side), `Admin/Controllers/invites.py` (the store's side);
tests: `tests/Modules/Auth/test_store_invites.py`.

- **Who invites.** Users Add at the store (`POST /admin/invites`,
  rate limited). The role is the store's Admin or one of its saved
  roles, never a one-person grid; Admin only from Admin rank, a
  saved role only within the inviter's own boxes (the same
  `_require_assignable_role` / `_require_within_ceiling` as
  `POST /admin/users`). Someone already working at the store is a
  409. A new invite to the same email replaces the open one, so
  "Invite again" replaces a lost or expired link.
- **An invite for one person's record** (owner, 2026-12-09: "User aur
  employee dono ek hi ha"): Add employee with "Can sign in", or the
  person's Sign-in tab, sends the invite with `store_employee_id`
  (that store's record, with no login yet; else 404 / 409). The
  sign-up link starts its form from the record (the look-up answers
  its name, phone and address, to whoever holds the token), and the
  login it makes is linked to that record and becomes its source for
  name, email, phone and address. A login from another store who
  accepts is a member and that record is their line here: nothing is
  written on their login ("One person, one line"). "Invite again"
  keeps the record. An invite that names nobody, sent to the email of
  a person on the list with no login, is that person's invite.
- **The platform invites too** (owner, 2026-12-09: "user bana sake
  store page k ander ... role aur email invitation"): the superadmin,
  or staff with `sa_users` Edit, from the store's page
  (`/superadmin/stores/{id}/invites`, list / send / cancel, rate
  limited, superadmin-audited). Same invite, same rules: the store's
  Admin or one of its saved roles, nobody types a password. Such an
  invite says it is from "DineroBook" (`inviter_label`), on the
  store's list, the person's Invites page and the email.
- **The store never learns whether the email has a login:** the
  answer is the same either way.
- **The token** is `secrets.token_urlsafe(32)`, stored only as its
  sha256, single use, 3 days (`INVITE_DAYS`; owner, 2026-12-09). It
  goes only into the invite email, never into a log (a failed send logs the
  path), and travels to the server in a POST body. Every invite
  email links to `/app/join?token=…`: the token is the proof that
  the person reads that mailbox.
- **A login's email is not proof.** Nothing verifies it (anyone
  can type any address on their profile), so nothing that skips
  the token matches an invite by email alone. The bell item (a
  personal source, shown wherever the person is signed in, even
  where that store's bell is off, never dismissed), `/app/invites`
  and `/auth/invites/{id}/accept|decline` show and answer an invite
  only for the ONE login the email belonged to when it was made
  (`invited_user_id`), while its email still is that address. No
  login, or more than one, with the address: only the link accepts.
- **An email with a login** signs in on the link's page and accepts
  (`POST /auth/invites/accept-link`: the token, and the signed-in
  login's email must be the invite's, 403 otherwise). Anyone else
  gets 404 for an id, and a "Sign in as" session may look but not
  answer (403). Accepting makes a member row with the role ("Store
  members"); the person's own store and session are untouched,
  and the store joins `/auth/my-stores`.
- **Any other email** makes its login on the same page.
  `POST /auth/invites/look-up` and `POST /auth/invites/join` are
  PUBLIC and rate limited; join takes the five fields every new
  login has (the email is the invite's) and makes the login in the
  inviting store with the role, then signs it in the way sign-up
  does (no 2FA: a store login). An email that has a login by then
  is a 409 (sign in and accept instead).
- **An invite ends** by exactly one of accept, decline, cancel
  (the store, or deleting its saved role) and is dead after 3
  days (`INVITE_DAYS`); an ended invite answers 410 with the reason. Every send,
  cancel, accept and decline is an operator-audit row at the
  inviting store.
- **Retention.** `StoreInvite` is in the purge list, before
  `StoreRole`.

### One person, one line

The owner (2026-12-28): "banda ek hi bar banega, admin bhi ek terha ka
employee hi ha". Everybody who works at a store is on its Employees page
once: Admins, employees, people with no login and people from other
stores. Code: `Admin/Services/employees.py`, and `people_at_start.py`
for the logins from before; every case and its test:
`api/Modules/Admin/SCENARIOS.md`.

- **The line is a `StoreEmployee` row, at most one per login and store**
  (unique `(store_id, user_id)`), and the login hangs on it. Every path
  that makes a login or lets a person into a store calls
  `ensure_record_for_login`: sign-up, the superadmin's Add store,
  `POST /admin/users`, joining and accepting an invite. A new path that
  makes a login calls it too. Boot gives every older login its line
  (`give_every_login_a_record`) and writes every join in the store's log.
- **Nobody is guessed at.** At the start a login takes a line that was
  there only when it is surely that person's (`_surely_theirs`): the
  invite was for it, or ONE login and ONE line of the store have that
  full name, or that email with names that can be one person's. Two
  that could be it, on either side, are left for the Admin to join. A
  new login asks the same of the lines (`line_waiting_for`); a login
  that is unlinked always gets a line of its own.
- **A phone signs one person in at a store.** A colleague's is refused
  (one that is on the page from before is saved, and signs nobody else
  in); two who share one from before are not opened by it.
- **An email is one person's at a store.** Adding or changing a person
  to an email that is somebody else's there is a 409 with
  `field_errors.email` and `employee_id`, so the page opens that
  person. It answers for this store's people only: that the email
  belongs to a login somewhere else is never said.
- **A person from another store** is on the list with
  `from_other_store`. Their login, email and password are theirs: this
  store changes their role here or takes them off, nothing else.
- **Nothing with history is deleted.** Joining two lines, or a login
  that goes, removes a line only when `has_nothing_on_it`; otherwise
  the join is refused (422), or the person stays without a login.
- **A person above the caller is not theirs to change, in any field**:
  the switches and the pay too, since every Admin has a line.
- **`payroll_enabled`** is the switch on Edit employee, Payroll tab. A
  login's line starts with it off. Off: the pay boxes do not show, what
  was typed is kept, and nothing new is taken for the person: no clock
  in, no planned shift, no entry on Payroll (`require_on_payroll`,
  TimeClock Services; owner, 2026-12-28: Time clock and Schedule too).
  What is there stays: an open shift is finished, a planned one and old
  hours can be corrected.
- Signing in after picking the store takes the same names the first step
  takes: the username, the email or the phone
  (`authenticate_password`, tried in that order inside that store). The
  refusal stays the one opaque sentence.

### Every new login has the same five fields

The owner (2026-12-06): "users jo ban rae Kahi per bhi sub ki form
field same rakho AUR address ko option rakhna. email toh lazmi
required ho." Code: `Services/new_login.py` (`clean_new_login`),
`Requests/new_login.py` (`NewLoginBody`); tests:
`tests/Modules/Auth/test_new_login_fields.py`.

- **Where.** `POST /admin/users` (a store Admin's user form),
  `POST /superadmin/staff`, `POST /superadmin/stores` (its first
  Admin, `admin_*`) and `POST /auth/signup` all take full name, email,
  phone, address and password, and check them in one place.
- **Rules.** Full name and email required; the email must be valid
  and used by no other login, as its email or its sign-in name (409);
  phone optional but a real number when given; address optional,
  as its US parts (owner, 2026-12-07: line 1 `address`,
  `address_line2`, `city`, `state` on the USPS list, `zip_code` of 5
  digits or ZIP+4; `api/Core/Address.py`, a refusal names the part);
  password 8 or more.
- **The email is the sign-in name.** A new login's `username` is its
  email: there is no username box. A store login can also sign in
  with its phone. Phone-only logins can no longer be MADE; the ones
  already live keep signing in with their phone.
- A refusal names its field (`field_errors`, or `field` / `message`
  on sign-up and Add store, where the Admin's fields are `admin_*`).

### Store members — one login, more than one store

The owner (2026-12-04): a person who works at store A can work at
store B too, with one login and a role at each. Code:
`Services/members.py`, model `StoreMember` (`tenancy_store_member`);
tests: `tests/Modules/Auth/test_store_members.py`.

- **Own store unchanged.** A person's own store stays on
  `User.store_id` with `User.role`. A one-store login has no member
  row and signs in, refreshes and is checked exactly as before.
- **Further stores are rows.** Each `(user_id, store_id)` row carries
  the role the person has THERE: `admin` or `employee`. Only an
  active store login whose own role is `admin` or `employee` can hold
  one; accountants keep their linked logins, platform logins have
  no store. Every former owner login is one too (see "No owner
  role" below).
- **Who adds one.** The person, by accepting an invite ("Store
  invites" below), sent by the store or, from the store's page, by
  the platform (owner, 2026-12-09). The superadmin never adds anyone
  directly (owner, 2026-12-06: "super admin k Ander store k Liya user
  bana rae woo nahi banani"). The platform (`sa_users` read) only
  lists them (`/superadmin/stores/{id}/members`: the store page's
  People count and who holds a role); the store page has no card
  for them and changes nobody (owner, 2026-12-10: "hata do card aur
  uska code"). At the store a member is a line on Employees like
  anyone else ("One person, one line"); the store changes their role or
  removes them there (`PATCH` / `DELETE /admin/members/{uid}`, Users
  Edit, audited, the rank rule judged by what the person holds THERE,
  never the store's last Admin).
- **The role there.** An Admin member follows the store's modules
  (no saved role, no grid). An employee member holds one of the
  store's saved roles (`StoreMember.store_role_id`), written as
  their overlay in that store's domain only
  (`members.give_member_role`, the ONE writer, behind the store's
  `/admin/members/{uid}`: it takes Admin or a saved role, never a
  bare `employee`, and ends the person's sessions). Such a member counts as holding
  the role: it cannot be deleted while they hold it, an edit
  rewrites their overlay and signs them out, and the role editor's
  rank check covers them (`roles.member_holders`). Removing a
  member, or making them Admin, clears their grid there.
- **The switch.** `/auth/my-stores` lists the own store (`is_home`)
  and every further store that is not disabled.
  `/auth/switch-store` mints a token for the SAME user at the chosen
  store with `role_at_store` (their role there) and their permission
  overlay in that store's domain; impersonation claims carry over and
  never outlive the impersonation token. Every switch writes a
  `member_switch_store` operator-audit row at the store entered. Any
  store not on the person's list is the same opaque 404; a disabled
  one is 403.
- **Live.** `_require_live_principal` checks a token whose `store_id`
  is not the person's own store against the member row: no row, or a
  different role there, is a 401 on the next call. So removing a
  person from a store, or changing their role there, ends that
  store's session at once; their own store is untouched.
- **Refresh** re-mints the own store; the SPA re-enters the store the
  device remembered (`db.owner_active_store`, a key name kept so no
  device forgets its store). The server persists no switch state.
- **A closed own store is not a lock-out** (owner, 2026-12-04: a
  store whose subscription ended is disabled and just drops off the
  person's list). Sign-in and refresh land on `sign_in_store`: the own
  store when open, else the first open member store with the role
  held there; only with no open store left is the person refused
  (`user_locked_out_by_store` asks the same helper).
- **Retention.** Purging a store drops its member rows, and a purged
  store's own people stop working at other stores
  (`_purge_user_scoped_rows`).

## The login flow — what's actually wired today

The SPA's login flow lives entirely in the FastAPI routes under
`/api/v2/auth/login*`. There is NO Flask login surface anymore;
the legacy `/login/passkey/finish` referenced in older
documentation does NOT exist in the codebase today (see
"Passkey carve-out" below for the forward invariant).

### The shapes returned by `authenticate_password`

```python
LoginResult         # → 200, payload includes access_token (JWT)
LoginPendingResult  # → 200, payload includes pending_token + 2FA fields
                    #         (NOT a real access token — purpose-bound)
```

Plus three exception types:

```python
AuthenticationError          # → 401, opaque "Invalid username or password"
TotpEnrollmentRequired       # → 200 with enroll_required=True
                             #    (subtype of LoginPendingResult path —
                             #    superadmin with no totp_secret yet)
CheckDeskRefused             # → 403 with the reason, Check Desk only
```

### Opaque-error-message rule (anti-enumeration)

`AuthenticationError` is raised with the SAME message for ALL
of these failure modes:

- Unknown username
- Wrong password
- Disabled user (`is_active=False`)

The one deliberate exception is a **disabled store** (see
"Disabled stores"): once the password has checked out, the person
is told the store is disabled (403). Nothing is enumerated — they
already proved they hold the credentials.

**Never split the message** to indicate which condition failed.
Doing so leaks account existence + status, defeating the
opacity. Pinned by `test_auth_errors_are_opaque`.

### Signing in to Check Desk

The Check Desk Windows app (check cashing only) signs in through the
same two routes with `app: "check_desk"` (owner, 2026-12-26: "if check
cashing module is off for a store login should not go through").
`Services/desk_login.py` decides, **after the password checked out and
before any token is made**:

- the person needs an open store with check cashing on (`check_desk`)
  where they hold `check_cashing.read`; they land there, their own
  store first, then the stores they are a member of;
- otherwise a 403 that says which it is: not available for this store,
  or no access for this login. A platform login is refused too, before
  its 2FA step. No token, no cookie, no `LoginEvent`;
- one password that opens several logins: only those with check cashing
  are offered (`store_ambiguous`), and one left is no question;
- `GET /auth/my-stores?app=check_desk` lists only such stores.

It spares people a window with nothing in it and is no lock: `app` is
the page's own word, and what check cashing answers is decided on every
request (CheckCashing INVARIANTS). Never read `app` to GIVE something.
Pinned by `tests/Modules/Auth/test_check_desk_login.py`.

### The pending-token contract

`LoginPendingResult.pending_token` is a JWT issued by
`issue_pending_2fa_token(user.id)`:

- `purpose: "totp-pending"` claim
- 5-minute expiry
- Can ONLY be presented to `/auth/login/totp`,
  `/auth/login/recovery`, or `/auth/login/totp/enroll/*`
- `enroll: true` is set ONLY when the user was unenrolled at
  password time. `/auth/login/totp/enroll/*` refuse a token
  without it (opaque 401), and start / finish also refuse once
  `is_enrolled(user)`. Otherwise an enrolled superadmin's pending
  token — password only — could `confirm` its way to a full token
  with no code, read the live secret from `start`, or wipe the
  recovery codes through `finish` (bug hunt 2026-10-13).
- Cannot be used as a full access token (purpose claim
  prevents it — JWT verifier rejects)

The full access token, by contrast:

- `purpose: "access"` (implicit / no purpose claim — different
  from pending)
- Cannot be presented to `/auth/login/totp` as the pending
  token slot — purpose mismatch rejects.

Pinned by `test_login_totp_rejects_access_token_used_as_pending`
and `test_pending_token_rejected_by_authed_endpoint` in
`test_login_totp_flow.py`.

### Cross-store login

`/auth/login` signs in at the store it is given;
`/auth/login-cross-store` finds the store itself. **Every role signs in
there, employees included** (the old "use your store's sign-in page"
refusal is gone: there is one sign-in page). The password is checked
against every login the name could be, never only the first one found;
when it opens logins of several stores the answer is the choice
between them (`store_ambiguous`). Pinned by `test_cross_store_login_*`
in `test_auth_controllers.py`.


### No owner role — every owner is an Admin

The owner (2026-12-04): "mujhe owner over view chiya hi nahi … a to z",
"jo Malik honga uska role admin honga owner word use nahi honga". There
is no `owner` role, no Owner overview, no owner sign-up and no owner
store switch. Code: `Services/owner_conversion.py`; tests:
`tests/Modules/Auth/test_owner_conversion.py`.

- **Whoever signs a store up is its Admin** (`create_store_and_admin`),
  and the superadmin's Add store makes an Admin too; no route writes
  `role="owner"` or a new owner link.
- **Live owners became Admins at boot** (`convert_owners_to_admins`,
  called from `init_db`, a no-op once none is left): Admin of their
  own store (`User.store_id`, else the lowest linked store) and an
  Admin member of every other linked store;
  `store_role_id` and any per-user overlay cleared; an owner linked to
  nothing is switched off. One `convert_owner_to_admin` superadmin
  audit row per login names what changed, so it can be undone by hand.
- **A token minted before the change** for `role=owner` 401s on its
  next call ("account type changed") and the silent refresh signs the
  person in as Admin; an old switched token (`role=admin` plus an
  `owner_id` claim) is checked like any store token and the claim is
  ignored.
- **The owner links stay** (`tenancy_store_owner_link`,
  `tenancy_owner_connect_code`, `audit_owner_log`: no table is
  dropped). They still decide which stores share customers and
  check-cashing records (Customers invariant 5, CheckCashing
  INVARIANTS); nothing creates a new one.


### New sign-in alert — every full sign-in, never in the way

`_to_login_response` (the one place every full sign-in mints its
refresh chain: password, cross-store, TOTP, recovery code, enrolment
confirm) calls `_alert_if_new_device` after the commit. It enqueues
`Notifications.Services.new_sign_in.send_new_sign_in_alert` and
swallows every failure: the person is already signed in, and an
alert must never turn into a failed sign-in. Signup, store switching,
refresh and "Sign in as" do not alert (same device or no history).

- "New device" = no earlier refresh row on the account with the same
  browser + platform ("Chrome on Windows"), never the raw User-Agent
  (a browser update is not a new device). The first sign-in ever
  never alerts.
- `User.notify_new_sign_in` / `_push` are nullable: NULL = never
  chosen = off. The owner chose (2026-10-22) that nobody gets the
  alert until they switch it on themselves on the Notifications page;
  don't turn it on for a role by default without asking.
- The address recorded on the refresh row (shown on Account → Devices
  and in the alert) comes from `_client_ip_address`, which uses the
  rate limiter's `client_ip`: the entry Render's proxy appended to
  X-Forwarded-For, never one the client wrote.

## TOTP enrollment + verification

For roles where `needs_totp(user)` is True:

1. **First login** → `LoginPendingResult(enroll_required=True)`.
   SPA renders the QR/secret page.
2. `/auth/login/totp/enroll/start` mints `tenancy_user.totp_secret`
   (base32, 32 chars from `pyotp.random_base32()`). Idempotent
   — refreshes return the same secret until the user finishes
   enrollment. The mint is one conditional UPDATE (`WHERE
   totp_secret IS NULL`, first writer wins), and the answer is
   built from the stored value re-read afterwards, so two calls
   racing for a fresh user (a double click, React StrictMode
   running the effect twice) both show the QR that `finish`
   verifies against. Never a plain ORM assignment: the later
   commit overwrote the earlier secret, the QR on screen stopped
   matching, and every code failed at `finish`. Pinned by
   `test_enroll_start_keeps_a_secret_minted_by_a_concurrent_call`.
3. `/auth/login/totp/enroll/finish` verifies the user's first
   6-digit code, sets `tenancy_user.totp_enrolled_at`, mints **10
   one-shot recovery codes** (`generate_recovery_codes`).
   The plaintext codes are returned to the SPA exactly once
   — they're never retrievable later.
4. `/auth/login/totp/enroll/confirm` flips the pending token
   for a real access token after the user confirms they've
   saved the codes.

**Subsequent logins**: pending token → `/auth/login/totp` with
the 6-digit code → real access token.

**Remembered browser** (owner, 2026-11-21: signing out and in again
asked for the code every time). `/auth/login/totp` and
`/auth/login/recovery` take `remember_browser`; when it is true and the
code checks out, `Services/remembered_browser.py` stores a
`TrustedBrowser` row and sets the `db_trusted_browser` cookie
(httpOnly, `SameSite=Strict`, path `/api/v2/auth`, 30 days). The next
`/auth/login` or `/auth/login-cross-store` from that browser, once the
password has checked out and a pending token was minted, goes through
`finalize_2fa_with_remembered_browser` (`Services/login.py`) and
answers with full access instead of `requires_totp`. The rules, pinned
by `tests/Modules/Auth/test_remembered_browser.py`:

- the password is always asked; the browser only stands in for the
  code ("something you have");
- only the browser holding the secret (the DB keeps its sha256), only
  for the person it was remembered for;
- never for a pending token minted for enrolment (`enroll` claim);
- `REMEMBER_DAYS` (30) from the code; use does not extend it;
- `stamp` = sha256 of the password hash and the 2FA secret: a password
  change or a 2FA reset (`--reset-2fa`, re-enrolment) forgets every
  remembered browser; a stale row is deleted when it is presented;
- signing out does not forget the browser — that is the point.

**Lost the codes**: `/auth/login/recovery` with one of the 10
codes. The code is consumed (`used_at` set) on success — they
are single-use.

### Recovery codes

- `RECOVERY_CODES_PER_USER = 10` (constant in `totp.py`)
- Stored as `sha256(normalised(raw))` — normalisation strips
  whitespace, hyphens, and uppercases. Pasting `abcd-efgh` or
  `ABCDEFGH` or ` abcd efgh ` all match the same stored hash.
- Single-use: `consume_recovery_code` sets `used_at` and the
  filter excludes used rows. Pinned by
  `test_login_recovery_code_is_single_use`.
- Re-enrollment wipes all existing codes for the user before
  minting fresh ones (`generate_recovery_codes` deletes
  first). The user is expected to discard the old printed
  sheet.

### TOTP verification window

`TOTP_VALID_WINDOW = 1` — accepts the current 30-second step
plus the immediate prev / next step (±30s). Forgives slow
phone clocks + network latency without enabling brute-force.

### Superadmin TOTP escape hatch

If a superadmin loses their authenticator AND their recovery
codes, the email-based reset is deliberately disabled (see
"Password reset" below). Recovery is the Render shell command:

```bash
python -m scripts.reset_superadmin                 # password only
python -m scripts.reset_superadmin --reset-2fa     # password + wipe TOTP
```

(The legacy `flask reset-superadmin` CLI was removed with Flask in
PR #550 — `scripts/reset_superadmin.py` is the standalone replacement.)

The `--reset-2fa` flag clears `totp_secret` + `totp_enrolled_at`
so the next login goes through enrollment again.


## Passkey carve-out — forward invariant

> ⚠️ **The passkey-bypasses-TOTP-at-login rule documented in
> CLAUDE.md invariant #13 describes a FORWARD invariant for a
> flow that does NOT exist in the codebase today.** The legacy
> Flask `/login/passkey/finish` endpoint was removed when Flask
> was removed (PR #550); a SPA equivalent has not been built.
> When/if that endpoint lands, it MUST follow the rules below.

### What is active today

A login has no passkeys: Settings → Security let people register one
until 2026-12-09, but no sign-in ever used it, so the page and its
routes are gone. The `auth_passkey` table stays: Account → your data
still lists the ones registered before. The TimeClock
module has its own passkey assertion flow for cashier clock-in /
clock-out, which is a separate surface and does NOT bridge to user
authentication.

If registration comes back with a passkey login, a role that needs TOTP
must have enrolled TOTP before it adds a passkey, so the person always
has a second factor when the passkey device is lost.

### Forward invariant — when passkey login lands

If a passkey-LOGIN flow is ever added to the FastAPI side, it
MUST follow these rules:

1. **Passkey verification is phishing-resistant MFA by
   construction.** A successful WebAuthn assertion satisfies
   the same security goal as TOTP — device-bound +
   user-presence-proven + rpId-bound. Stacking TOTP on top of
   passkey adds friction without adding security.
2. The single rule: **full-auth promotion (issuing an access
   token) requires EITHER a TOTP factor verified OR a passkey
   assertion verified.** A remembered browser counts as the TOTP
   factor: a code typed on that browser within the last 30 days,
   with the password and 2FA secret unchanged since (see
   "Remembered browser" above). No third condition. No
   alternative path that sets `user_id` (or its JWT equivalent)
   without one of these.
3. `sign_count` from the authenticator must be greater than or
   equal to the stored value. Equal accepts clones poorly;
   strictly greater is the textbook rule. We deliberately
   accept equal because some real authenticators are buggy
   and don't increment monotonically — clones would still get
   caught by the next login.
4. The rpId at verification time must equal the rpId at
   registration time. **Changing `WEBAUTHN_RP_ID` invalidates
   every existing passkey** — they're bound to the rpId that
   was active at registration.

### `WEBAUTHN_RP_ID` configuration

- Prod: `dinerobook.com` (set via env var on Render)
- Dev: falls back to `request.host` with the port stripped
  (`localhost:5000` → `localhost`)

The fallback exists ONLY so `localhost` works out of the box.
Production MUST set the env var explicitly — if it ever falls
back in prod, every user gets a fresh enrollment prompt
because the rpId silently switched.


## Password reset

- `/auth/password-reset/request` — accepts an email, **always
  responds with "Check your email"** whether the account
  exists or not (anti-enumeration). When the account exists
  and is reset-eligible, a token email is sent.
- `/auth/password-reset/confirm` — accepts the raw token +
  new password. The DB stores `sha256(raw)` — the raw token
  never hits the DB or the logs (except on SMTP fallback,
  where ONLY the URL is logged for debugging).
- Tokens are 1-hour, single-use (`used_at` set after
  consumption).
- A successful reset revokes every refresh row of the user
  (`revoke_refresh_tokens(user_id=…)`), so whoever held the old
  password is out on their next call. A self-service
  `/auth/change-password` revokes every OTHER session
  (`keep_session_id=` the caller's `sid`) and keeps the current
  one.
- **Superadmin is deliberately excluded.** An attacker who
  compromises the superadmin mailbox would bypass 2FA via the
  email reset. Recovery goes through
  `python -m scripts.reset_superadmin` on the Render shell instead.


## Rate limiting

Every auth endpoint (`/login*` including `/login/totp/enroll/*`,
`/forgot-password`, `/reset-password`, `/change-password`,
`/signup`) is bucketed by slowapi. The shared
singleton is `slow_limiter` in `api/Core/RateLimit.py`. See
CLAUDE.md invariant #15 for storage backend + test-disable
semantics.

Loosening limits is safer than tightening — the integration
tests and Stripe webhook retries both burn rate budget.


## What's safe to change

- Adding a new permission to an existing role's defaults in
  `RBAC_DEFAULTS` (after a security review) — note that the
  change only affects new stores / users who haven't customized
  their override matrix; existing per-store overrides keep
  their explicit grant set.
- Adding new account-management endpoints behind
  `get_principal` (e.g. update full_name) — `require_permission`
  (Casbin-backed) handles authorization.
- Changing the recovery-code formatting / display.
- Adding a passkey-LOGIN flow — see "Forward invariant" above
  for the rules it must follow.

What needs a security discussion FIRST:

- Adding a new role to `_TOTP_REQUIRED_ROLES`.
- Removing the opaque-error-message rule.
- Splitting login by `is_active` vs unknown-user vs
  bad-password (any of these leaks account existence).
- Changing the `purpose` claim semantics on the pending vs
  access tokens.
- Adding a new auth path that issues an access token (must
  follow the existing 2FA gate + same opaque-error contract).
- Touching the password-reset email gating (superadmin
  exclusion + always-200 response).
- Changing `WEBAUTHN_RP_ID` or `TOTP_VALID_WINDOW`.
- Renaming or removing any column on `User` / `RecoveryCode`
  / `Passkey` — there's no migration path that doesn't lose
  data here.


## Test surface

`tests/Modules/Auth/` covers:

- `test_login_service.py` — `authenticate_password`,
  `authenticate_password_cross_store`, the permissions matrix.
- `test_login_totp_flow.py` — pending-token issuance,
  enroll-start / enroll-finish / enroll-confirm,
  TOTP verify, recovery-code verify, single-use enforcement,
  the access-token-vs-pending-token purpose separation.
- `test_totp_service.py` — `needs_totp` per role,
  `is_enrolled`, `verify_totp_token`, recovery-code minting +
  hashing + consumption.
- `test_passkey_endpoints.py` — list / delete CRUD,
  cross-user isolation, no-leak of credential_id / public_key.
- `test_passkey_service.py` — `rp_id` / `origin` /
  `exclude_credentials` / `is_eligible`.
- `test_password_reset_service.py` — token hashing, expiry,
  single-use.
- `test_store_members.py` — one login, more than one store: the
  superadmin member routes, the switch, the live member check,
  retention.
- `test_owner_conversion.py` — no owner role: owners became Admins
  of each store they own, once; sign-up and Add store make Admins.
- `test_principal_liveness.py` — the live-principal check in
  `get_principal`: deactivation, demotion, password reset and
  every session revoke refuse the old access token at once.
- `test_disabled_store.py` — the superadmin "Disable store"
  switch: staff login refused (403) and restored on enable, live
  tokens + refresh refused, superadmin + impersonation unaffected,
  bulk path.
- `tests/Core/test_accountant_role.py` — the accountant role: the
  fixed grants, the route list walked over every route, revoke,
  store isolation, the rank rule.
- `tests/Modules/Admin/test_last_admin.py` — every store keeps an
  Admin (only the superadmin removes the last one), "removed Admin"
  in the log, a closed own store signs in at an open member store.
- `tests/Modules/Admin/test_rank_rule.py` — the rank rule: admin
  rows out of an employee's reach, the Team permission is not a
  store takeover, rejected matrix bodies write nothing.
- `tests/Core/test_matrix_update.py` — the one matrix-route path:
  non-editable roles refused on every route, empty / malformed /
  legacy bodies are 422 and unaudited, a save rolls back whole
  with its audit row, global edits sign the role out platform-wide,
  impersonation honours overlays, `revoke_refresh_tokens` scopes.
- `tests/Modules/Superadmin/test_impersonation.py` — the cookie,
  the claims, the audit trace, the stop route.
- `tests/Modules/Superadmin/test_user_controls.py` — superadmin
  password reset / disable / role change end the sessions.
- `tests/Modules/Superadmin/test_route_contracts.py` — walks the
  `/superadmin` + `/feature-flags` routers: role gate on every
  route, no untyped bodies, an audit call in every mutation.
- `test_password_change_service.py` — current-password verify,
  new-password hashing.
- `test_jwt_issuer.py` — claims shape, expiry, decode.
- `test_auth_repository.py` — `find_user_by_username_in_store`.
- `test_sessions_endpoint.py` + `test_sessions_service.py` —
  active-session listing + revocation.
- `test_auth_invariants.py` — focused regression sweep
  pinning the rules in this doc that weren't otherwise tested
  end-to-end (role tuple, opaque errors, permissions matrix).

Before changing this module, run:

```bash
pytest tests/Modules/Auth/ -v
```

If any test fails, you've broken an invariant. Either:
1. Your change is wrong — fix it.
2. The invariant has genuinely changed (security-sensitive) —
   update the test AND this document AND open a PR that's
   EXPLICIT about the contract change. Auth changes deserve
   an explicit review header in the PR description.
