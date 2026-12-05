# Staff — platform staff roles and logins

> Loaded automatically when Claude reads a file in this folder. The
> SPA side is `frontend/src/routes/SuperadminStaff.tsx`,
> `SuperadminStaffRoles.tsx`, `SuperadminStaffRoleEdit.tsx` and
> `frontend/src/api/staff.ts`. Staff and their roles are two tabs of
> the superadmin's ONE Users page (owner, 2026-12-05): Stores
> (`/superadmin/users`, store logins only), Team (`/superadmin/staff`)
> and Team roles (`/superadmin/staff/roles`), one tab bar
> (`components/UsersTabs.tsx`), one sidebar item. Never a second page
> or sidebar item for the team. This is an auth change: read
> `api/Modules/Auth/INVARIANTS.md` before touching it, and give a PR
> here an explicit auth review header.

Platform staff are people who work for the superadmin (owner,
2026-11-30). A staff login is a `tenancy_user` row with
`role = "staff"`, no store, and a `staff_role_id`; a **staff role**
(`platform_staff_role` + `platform_staff_role_grant`) is a name and
the superadmin features it allows.

## The permission list
`Services/areas.py` `STAFF_AREAS`: every superadmin feature as an
area with its actions. A page has View / Create / Edit / Delete; a
single power (impersonate, freeze, reset 2FA, ...) is one `update`
switch. Keys start `sa_`. A session carries them as `sa_stores.read`
strings (`permissions_for("staff")`), which is how the SPA's
`canDo` / access table read them.

**A new superadmin feature** adds, in the same PR:
1. its area in `STAFF_AREAS` (and `STAFF_AREA_GROUPS`);
2. `require_platform(db, claims, area, action)` on its route; never
   `role == "superadmin"`;
3. its row in `RESOURCE_ACTIONS` (`frontend/src/lib/permissions.ts`)
   unless it has all four actions, its label and group in
   `PermissionMatrixTable.tsx`, and its words in English and Spanish
   (`tests/Modules/Staff/test_staff_spa_mirror.py` checks the copies);
4. its page row in `frontend/src/lib/access.ts` with that permission.

`test_every_superadmin_route_is_gated` (in `tests/Modules/Staff/test_staff.py`)
fails when a `/superadmin` route answers a staff login with no
permissions.

## The rules
- **ONE superadmin.** It holds every permission. Nobody in the app
  changes or deletes it; every user action refuses a superadmin
  target.
- **Live.** `require_platform` reads the role's grants from the
  database on every call. Taking a permission away bites on the next
  request; a disabled login is signed out by the live-principal
  check.
- **Ceiling.** A staff user who may make roles or logins gives only
  what they hold (`ceiling`). Editing a role, they change only the
  boxes they hold; its other boxes stay as they are, whatever is
  sent. Nobody edits the role they are in.
- **Downward only.**
  - Delete reaches only what the actor made, or what the staff below
    them made (`may_delete`, using `created_by` /
    `tenancy_user.created_by_id`). NULL "made by" counts as the
    superadmin's.
  - Without Delete, a staff user deletes nothing.
  - Edit reaches every item, except logins.
  - On the Team tab a staff user sees and manages only the staff
    below them.
  - The Stores tab lists store logins only, for everyone.
- **Nobody deletes themselves.** Deleting a staff login deletes the
  staff below it, down the chain. Each is marked `deleted_at`, signed
  out, and has its username and email freed; the row stays so the
  audit log keeps its name. What they made moves to whoever deleted
  them. Stores and their data are never touched.
- **A role in use is never deleted.**
- **Staff sign in with a password only** (no 2FA, owner's call),
  and their sign-in hard-expires after 7 days
  (`refresh_ttl_for_role`). Invariant 13 still covers the superadmin.
- **A staff email is never another login's** (`_assert_free_login`).
  A staff person who owns a store signs in there with a different
  email.
- **Impersonation.**
  - One switch, `sa_impersonate` ("Sign in as a store user"), the
    grid's last box. There is no view-only sign-in, for anyone
    (owner, 2026-12-02).
  - A staff user signs in only as store logins.
  - The token carries `impersonator_role`, and audit rows say
    "(via staff <name>)".
- **Two tabs on a staff role** (owner, 2026-12-02): **Platform** (the
  `sa_*` areas) and **Store** (every store permission, the store
  grid's list, `store_areas()`).
  - The Store tab is what a member may do while signed in as a store
    login. They get only what that login may do AND what the tab
    allows ("common"), never more than the tab.
  - Enforced on every call in `has_permission`
    (`api/Modules/Auth/Services/principal.py`) through
    `impersonation_store_limit`, read live: unticking a box bites on
    the next request. The token, session-status and switch-store
    lists go through `limit_store_permissions` so the SPA shows the
    same.
  - Store boxes are rows in `platform_staff_role_grant` with the area
    prefixed `store:` (`store:daily_book` / `read`); they never reach
    a staff login's own session.
  - The ceiling covers both tabs. A PUT without `store_grants` keeps
    the Store tab as it is.
  - The superadmin's own sign-in has no Store limit.
- **No support role.** The old tickets-only `support` logins become
  staff at boot with a role holding Tickets view and reply
  (`Services/support_conversion.py`, Auth INVARIANTS). Ticket emails
  go to every staff login whose role shows Tickets.

## Not built yet
- Refusing a staff email on the store side (sign-up, adding an
  employee, an owner invite).
- Giving a staff user only some stores.
