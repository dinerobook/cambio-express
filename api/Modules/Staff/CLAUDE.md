# Staff — platform staff roles and logins

> Loaded automatically when Claude reads a file in this folder. The
> SPA side is `frontend/src/routes/SuperadminStaff.tsx`,
> `SuperadminStaffRoles.tsx`, `SuperadminStaffRoleEdit.tsx` and
> `frontend/src/api/staff.ts`. Staff and their roles are the two tabs
> of the superadmin's ONE Team page, System → Team (owner,
> 2026-12-09): Team (`/superadmin/staff`) and Team roles
> (`/superadmin/staff/roles`), one tab bar (`components/TeamTabs.tsx`),
> one sidebar item. Store logins are their own page, Customers → Users
> (`/superadmin/users`). Never a second page or sidebar item for the
> team. This is an auth change: read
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
- **The ceiling reaches logins and roles too** (audit 2026-12-17):
  - A staff user may not change (password, details, on / off) or
    delete a staff login whose role has a permission they lack
    (`may_manage`, 403): setting that person's password would hand
    them the power. The Team row shows "Role above yours" and does
    not open (`can_manage`).
  - Deleting a login moves the roles it made to the actor: refused
    (403) when one of those roles is above the actor, or any login in
    the deleted chain is. The roles deleted along the way (nobody has
    them) are named in the `staff_deleted` audit row.
  - A staff user edits a role only while everyone who has it is below
    them (`may_edit_role`, 403 otherwise; `can_edit` opens it
    read-only).
- **A login that signs in with its email keeps doing so.** Changing a
  staff email changes the username with it when the username was the
  email (checked free first, 409); an older username stays, and both
  sign it in.
- **Downward only.**
  - Delete reaches only what the actor made, or what the staff below
    them made (`may_delete`, using `created_by` /
    `tenancy_user.created_by_id`). NULL "made by" counts as the
    superadmin's.
  - Without Delete, a staff user deletes nothing.
  - Edit reaches every item, except logins.
  - On the Team tab a staff user sees and manages only the staff
    below them.
  - The Users page (Customers → Users) lists store logins only, for
    everyone.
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
- **A staff role holds platform permissions only** (owner,
  2026-12-07: "new role mein srif platform ki hi permission dikhe
  store ki nahi hata do edit mein se bhi"). The role editor has no
  tabs, and `store_grants` is refused (422).
  - A staff user signed in as a store login may do what that login
    may, the same as the superadmin. The Store tab of 2026-12-02,
    which limited them to "that login AND the tab", is gone.
  - That session ends on the next call once the staff member is
    disabled, deleted, or their role loses `sa_impersonate`
    (`_require_live_staff_impersonator`, Auth controllers).
  - A role saved back then may still hold `store:<area>` rows in
    `platform_staff_role_grant`. `role_grants` ignores them, nothing
    reads them, and the role's next save drops them.
- **No support role.** The old tickets-only `support` logins become
  staff at boot with a role holding Tickets view and reply
  (`Services/support_conversion.py`, Auth INVARIANTS). Ticket emails
  go to every staff login whose role shows Tickets.

## Not built yet
- Refusing a staff email on the store side (sign-up, adding an
  employee, a store invite).
- Giving a staff user only some stores.
