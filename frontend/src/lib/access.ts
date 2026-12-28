import { matchPath } from "react-router-dom";

import { getCurrentIdentity, type IdentityClaims } from "./auth";

/**
 * Route access — the ONE place that says who may reach each SPA
 * route.
 *
 * The rule this file exists to enforce: **no access, no control.**
 * If a person cannot open a page, they must not see the tab, link,
 * button, or row action that leads there — not an empty tab, not a
 * button that bounces them to the dashboard. That only stays true
 * when the router guard and every control that points at the route
 * read the same answer, so:
 *
 *   - `App.tsx` wraps every authed route in `<Gate>`, which looks the
 *     current path up here.
 *   - `ButtonLink`, `TabsLink` and `AppLink` (the kit's link
 *     primitives) render nothing when `canAccess(to)` is false.
 *   - `filterNavForRole` in `navConfig.tsx` uses `canAccessWith` for
 *     the sidebar and section hubs.
 *   - `Button perm=` and `RowActions` items with `perm:` hide
 *     themselves for in-page actions that are not links.
 *
 * `access.test.ts` walks `App.tsx` and fails when a route under the
 * authed shell has no entry here, so a new page cannot ship
 * unmapped.
 *
 * Semantics:
 *   - `perm`  — "resource.action"; superadmin always passes.
 *   - `roles` — exact list, NO superadmin bypass. List superadmin
 *               explicitly where they should get through. This
 *               is deliberate: some
 *               surfaces (store billing) are wrong for superadmin
 *               even though they hold every permission.
 *   - `open`  — any signed-in user.
 *   First matching entry wins, so put the more specific pattern
 *   first (`/superadmin/tickets` before `/superadmin/*`).
 */
export interface RouteAccess {
  /** React Router pattern, leading slash, no `/app` basename. */
  path: string;
  perm?: string;
  /** Open when the person holds ANY of these (the dashboard: "my
   *  day" or the store's numbers). */
  anyPerm?: string[];
  roles?: string[];
  open?: true;
}

const STORE_ROLES = ["admin", "employee"];
/** Every store login, whatever its role is called. In the sidebar a
 *  store page is offered to all of them, and its box (the `perm`
 *  below) decides who sees it (owner, 2026-12-08: "jis ki permission
 *  duga woo dikhega bhale uska k role ka naam kuch bhi ho"). It only
 *  keeps the platform's logins off the store's pages. */
export const STORE_LOGIN_ROLES = ["admin", "employee", "accountant"];
/** Who works on the platform side: the superadmin, platform staff
 *  (a staff role says what each may do) and the tickets-only
 *  support login. */
export const PLATFORM_ROLES = ["superadmin", "staff"];

/** The view-only bookkeeper role (fixed access: reports, monthly P&L
 *  and the tax pack). The server refuses every API route outside its
 *  list (`api/Core/Permissions/accountant.py`); this is the same
 *  rule for pages, so an accountant is never shown a page whose data
 *  the server would refuse. Checked BEFORE the table below, so an
 *  `open` page is still closed to them unless listed here. */
export const ACCOUNTANT_ROLE = "accountant";
export const ACCOUNTANT_PAGES: string[] = [
  "/reports",
  "/reports/*",
  "/monthly",
  "/retail-pl",
  "/admin/data-export",
  "/settings",
  "/settings/profile",
  "/settings/security",
  "/account/activity",
  "/account/sessions",
];

/** Where a signed-in person lands, and where a refused page sends
 *  them. An accountant has no dashboard: Reports is their home. */
export function homePathFor(identity: IdentityLike): string {
  if (identity?.role === "superadmin") return "/superadmin/dashboard";
  if (identity?.role === "staff") {
    // A staff login lands on the first platform page its role opens.
    return STAFF_HOMES.find((p) => canAccessWith(identity, p)) ?? "/settings/profile";
  }
  if (identity?.role === ACCOUNTANT_ROLE) return "/reports";
  // The dashboard is a box now: someone without it lands on the
  // first store page they may open.
  return STORE_HOMES.find((p) => canAccessWith(identity, p)) ?? "/settings/profile";
}

const STORE_HOMES = [
  "/dashboard", "/daily", "/store-book", "/transfers", "/customers",
  "/timeclock", "/reports", "/settings/profile",
];

const STAFF_HOMES = [
  "/superadmin/dashboard", "/superadmin/stores", "/superadmin/users",
  "/superadmin/tickets", "/superadmin/staff", "/superadmin/staff/roles",
  "/superadmin/announcements", "/superadmin/billing",
  "/superadmin/audit-log",
  "/superadmin/discounts",
  "/superadmin/maintenance",
  "/superadmin/category-templates",
  "/superadmin/starter-lines",
  "/superadmin/products",
  "/superadmin/banks",
];

// A store's own logins: the pages that work on the store a person
// signed in to (billing, payroll), never a platform login's.
const STORE_LOGINS = ["admin", "employee"];

export const ROUTE_ACCESS: RouteAccess[] = [
  // ── Landing + hubs ─────────────────────────────────────────
  // "My day" or the store's numbers (dashboard / dashboard_overview).
  { path: "/dashboard", anyPerm: ["dashboard.read", "dashboard_overview.read"] },
  { path: "/hub/:key", open: true },

  // ── Money services ─────────────────────────────────────────
  { path: "/transfers", perm: "transfers.read" },
  { path: "/transfers/new", perm: "transfers.create" },
  { path: "/transfers/:id", perm: "transfers.read" },
  { path: "/transfers/:id/edit", perm: "transfers.update" },
  { path: "/transfers/:id/receipt", perm: "transfers.read" },
  { path: "/customers", perm: "customers.read" },
  { path: "/batches", perm: "batches.read" },
  { path: "/batches/new", perm: "batches.create" },
  { path: "/batches/:id/edit", perm: "batches.update" },
  { path: "/return-checks", perm: "return_checks.read" },
  { path: "/return-checks/:id/edit", perm: "return_checks.update" },
  { path: "/return-checks/batches", perm: "return_checks.read" },
  { path: "/return-checks/batches/new", perm: "return_checks.create" },
  { path: "/return-checks/batches/:id", perm: "return_checks.read" },
  { path: "/return-checks/companies", perm: "return_checks.read" },
  { path: "/return-checks/customers", perm: "return_checks.read" },

  // ── Check cashing (its own app; navConfig "Workspaces") ────
  { path: "/check-cashing", perm: "check_cashing.read" },
  { path: "/check-cashing/checks", perm: "check_cashing.read" },
  { path: "/check-cashing/customers", perm: "check_cashing.read" },
  { path: "/check-cashing/customers/new", perm: "check_cashing.create" },
  { path: "/check-cashing/customers/:id", perm: "check_cashing.read" },
  { path: "/check-cashing/companies", perm: "check_cashing.read" },
  { path: "/check-cashing/companies/new", perm: "check_cashing.create" },
  { path: "/check-cashing/companies/:id", perm: "check_cashing.read" },
  { path: "/check-cashing/bad-checks", perm: "check_cashing.read" },
  { path: "/check-cashing/compliance", perm: "check_cashing_manage.update" },
  { path: "/check-cashing/settings", perm: "check_cashing_manage.update" },
  { path: "/check-cashing/settings/devices", perm: "check_cashing.read" },

  // ── MSB books ──────────────────────────────────────────────
  { path: "/daily", perm: "daily_book.read" },
  { path: "/daily/edit", perm: "daily_book.update" },
  { path: "/monthly", perm: "monthly.read" },
  { path: "/monthly/edit", perm: "monthly.update" },
  { path: "/account/categories", perm: "monthly.update" },
  // Old address of Setup → Categories (a redirect).
  { path: "/monthly/categories", perm: "monthly.update" },

  // ── Store (retail) books ───────────────────────────────────
  { path: "/store-book", perm: "day_close.read" },
  { path: "/store-book/day", perm: "day_close.read" },
  // Setup: who may edit the book may say where a department goes.
  { path: "/account/chart-of-accounts", perm: "chart_of_accounts.update" },
  // Its old address, which only redirects to the one above.
  { path: "/store-book/accounts", perm: "chart_of_accounts.update" },
  // The fuel book sits beside the daily book: the same rights.
  { path: "/fuel", perm: "day_close.read" },
  { path: "/fuel/grades", perm: "day_close.read" },
  { path: "/fuel/invoices", perm: "day_close.read" },
  { path: "/fuel/payments", perm: "day_close.read" },
  { path: "/transactions", perm: "day_close.read" },
  { path: "/transactions/items", perm: "day_close.read" },
  { path: "/transactions/:id", perm: "day_close.read" },
  { path: "/price-book", perm: "catalog.read" },
  { path: "/price-book/new", perm: "catalog.update" },
  { path: "/price-book/count", perm: "catalog.update" },
  { path: "/price-book/categories/:id", perm: "catalog.read" },
  { path: "/price-book/groups/:id", perm: "catalog.read" },
  { path: "/price-book/:id", perm: "catalog.update" },
  { path: "/account/departments", perm: "day_close.read" },
  // Developer: store people's roles here, but the sidebar shows it
  // only while a superadmin is signed in AS them (impersonation),
  // the page sends anyone else home, and the server refuses its
  // routes to everyone but that superadmin (api/Modules/Developer).
  { path: "/developer/files", roles: ["admin", "employee"] },
  { path: "/developer/files/boinbox", roles: ["admin", "employee"] },
  { path: "/developer/files/boinbox/:id", roles: ["admin", "employee"] },
  { path: "/developer/files/:id", roles: ["admin", "employee"] },
  // Purchase invoices are their own box (vendor costs), not the
  // price book's.
  { path: "/purchase-invoices", perm: "purchases.read" },
  { path: "/purchase-invoices/new", perm: "purchases.create" },
  // To look at one; changing it takes the Edit box (the page asks).
  { path: "/purchase-invoices/:id", perm: "purchases.read" },
  { path: "/retail-pl", perm: "monthly.read" },

  // ── Reports ────────────────────────────────────────────────
  // A report: Reports AND check cashing View, as the server asks.
  { path: "/reports/check-cashing", perm: "reports.read", anyPerm: ["check_cashing.read"] },
  { path: "/reports", perm: "reports.read" },
  { path: "/reports/*", perm: "reports.read" },
  { path: "/store-reports", perm: "reports.read" },
  { path: "/store-reports/*", perm: "reports.read" },
  { path: "/admin/data-export", perm: "reports.read" },
  // The audit log is the store's own activity record, not a report
  // for the accountant: every role holding reports.read but them.
  { path: "/admin/audit-log", perm: "reports.read", roles: ["admin", "employee", "superadmin"] },

  // ── Finance ────────────────────────────────────────────────
  { path: "/bank", perm: "bank_sync.read" },
  { path: "/bank/rules", perm: "bank_sync.read" },
  { path: "/bank-transactions", perm: "bank_sync.read" },

  // ── Team ───────────────────────────────────────────────────
  // Punching in is every employee's; the payroll / schedule /
  // credential surfaces are management-only even though they share
  // the time_clock.read right (employees hold it to punch).
  { path: "/timeclock", perm: "time_clock.read" },
  { path: "/admin/timeclock", perm: "payroll.update", roles: STORE_LOGINS },
  { path: "/admin/timeclock/*", perm: "payroll.update", roles: STORE_LOGINS },
  { path: "/employees", perm: "users.read" },
  { path: "/employees/:id/edit", perm: "users.update" },
  { path: "/admin/users/:uid/edit", perm: "users.update" },
  { path: "/team/roles", perm: "roles.read" },
  { path: "/team/roles/by-area", perm: "roles.read" },
  { path: "/team/roles/:roleId", perm: "roles.read" },

  // ── Displays ───────────────────────────────────────────────
  { path: "/tv-display", perm: "tv_display.read" },
  { path: "/tv-display/*", perm: "tv_display.read" },

  // ── Settings + billing ─────────────────────────────────────
  // Profile and Security are personal — everyone has them. General
  // is the store's own info (superadmin has no store). Billing is
  // the store admin's alone, a superadmin never.
  { path: "/settings", open: true },
  { path: "/settings/profile", open: true },
  { path: "/settings/security", open: true },
  { path: "/settings/general", perm: "settings.read", roles: STORE_ROLES },
  { path: "/settings/money-services", perm: "money_services.read", roles: STORE_LOGINS },
  { path: "/settings/billing", perm: "billing.update", roles: STORE_LOGINS },
  { path: "/settings/referrals", perm: "billing.update", roles: STORE_LOGINS },
  { path: "/subscribe", perm: "billing.update", roles: STORE_LOGINS },
  { path: "/subscribe/success", perm: "billing.update", roles: STORE_LOGINS },
  // Filing a ticket is a store person's; platform logins answer them
  // on Customers → Tickets, so the footer Support link hides for them.
  { path: "/account/tickets", perm: "support_tickets.read", roles: ["admin", "employee"] },
  // My activity lists the person's own store work (transfers, daily
  // books, batches) and Notifications its store emails (trial, daily
  // summary, locked days). A platform login does none of it (owner,
  // 2026-12-04: "iska superadmin se kya lena dena"): its actions are on
  // Reports → Audit log.
  { path: "/account/activity", roles: ["admin", "employee", "accountant"] },
  { path: "/account/notifications", roles: ["admin", "employee"] },
  // Another store's invite to this person: their own business, so
  // every store login opens it (no box).
  { path: "/invites", roles: ["admin", "employee", "accountant"] },
  { path: "/account/*", open: true },

  // ── Platform ───────────────────────────────────────────────
  // The superadmin opens every page (it holds every permission). A
  // platform staff login opens a page its staff role shows
  // (api/Modules/Staff: `sa_<area>.<action>`); a support login is
  // staff with Tickets only (the server gives it those two).
  { path: "/superadmin/tickets", perm: "sa_tickets.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/dashboard", perm: "sa_dashboard.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/stores", perm: "sa_stores.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/stores/:id/drill", perm: "sa_stores.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/users", perm: "sa_users.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/staff", perm: "sa_staff.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/staff/roles", perm: "sa_staff_roles.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/staff/roles/new", perm: "sa_staff_roles.create", roles: PLATFORM_ROLES },
  { path: "/superadmin/staff/roles/:roleId", perm: "sa_staff_roles.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/announcements", perm: "sa_announcements.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/billing", perm: "sa_billing.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/audit-log", perm: "sa_audit_log.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/discounts", perm: "sa_discounts.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/maintenance", perm: "sa_maintenance.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/category-templates", perm: "sa_category_templates.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/starter-lines", perm: "sa_starter_lines.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/products", perm: "sa_products.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/banks", perm: "sa_banks.read", roles: PLATFORM_ROLES },
  { path: "/superadmin/*", roles: ["superadmin"] },
];

/** Normalise a link target to the form the table is keyed on:
 *  no `/app` basename, no query string or hash, leading slash. */
export function normalisePath(to: string): string {
  let p = to.split(/[?#]/, 1)[0] || "/";
  if (p.startsWith("/app/")) p = p.slice(4);
  else if (p === "/app") p = "/";
  if (!p.startsWith("/")) p = "/" + p;
  return p;
}

export function findAccess(to: string): RouteAccess | undefined {
  const path = normalisePath(to);
  return ROUTE_ACCESS.find((r) => matchPath({ path: r.path, end: true }, path));
}

export type IdentityLike = Pick<IdentityClaims, "role" | "permissions"> | null;

export function hasPermissionWith(
  identity: IdentityLike, resource: string, action: string,
): boolean {
  if (!identity) return false;
  if (identity.role === "superadmin") return true;
  return identity.permissions.includes(`${resource}.${action}`);
}

/** Pure form — the sidebar filter and tests pass an identity in. */
export function canAccessWith(identity: IdentityLike, to: string): boolean {
  const rule = findAccess(to);
  // Unlisted targets are not gated here (public pages, external
  // paths). The App.tsx coverage test is what keeps authed routes
  // from being unlisted by accident.
  if (!rule) return true;
  if (!identity) return false;
  if (identity.role === ACCOUNTANT_ROLE) {
    const path = normalisePath(to);
    const listed = ACCOUNTANT_PAGES.some(
      (p) => matchPath({ path: p, end: true }, path) !== null,
    );
    if (!listed) return false;
  }
  if (rule.open) return true;
  if (rule.roles && !rule.roles.includes(identity.role)) return false;
  if (rule.perm) {
    const [resource, action] = rule.perm.split(".", 2);
    if (!hasPermissionWith(identity, resource, action)) return false;
  }
  if (rule.anyPerm && !rule.anyPerm.some((p) => {
    const [resource, action] = p.split(".", 2);
    return hasPermissionWith(identity, resource, action);
  })) return false;
  return true;
}

/** Can the signed-in person open `to`? Reads the current identity. */
export function canAccess(to: string): boolean {
  return canAccessWith(getCurrentIdentity(), to);
}

/** "resource.action" form of `hasPermission`, for `perm=` props. */
export function canDo(perm: string): boolean {
  const [resource, action] = perm.split(".", 2);
  return hasPermissionWith(getCurrentIdentity(), resource, action);
}

/** Is this `href` an in-app path the table should gate? External
 *  URLs, API downloads and static files are not routes. */
export function isAppPath(href: string): boolean {
  return (
    href.startsWith("/")
    && !href.startsWith("//")
    && !href.startsWith("/api/")
    && !href.startsWith("/static/")
  );
}

/** A platform login (superadmin, staff) with no store, on a page that
 *  shows one store's data: there is nothing to show until they sign
 *  in as a store, so <Gate> says so instead of letting the page fail
 *  to load. A store page is any listed page outside /superadmin that
 *  is neither open to everyone nor listed for a platform role. */
export function isStorePageForPlatform(
  identity: (IdentityLike & { store_id?: number | null }) | null,
  to: string,
): boolean {
  if (!identity || !PLATFORM_ROLES.includes(identity.role)) return false;
  if (identity.store_id != null) return false;
  const path = normalisePath(to);
  if (path === "/superadmin" || path.startsWith("/superadmin/")) return false;
  const rule = findAccess(path);
  if (!rule || rule.open) return false;
  if (rule.roles?.some((r) => PLATFORM_ROLES.includes(r))) return false;
  return true;
}
