// A person's home page: where signing in, moving to another store and
// "Go to my home page" all put them. One answer, so the three agree.

import { CHECK_HOME, workspaceForPath } from "../components/navConfig";
import { ACCOUNTANT_ROLE, canAccessWith, findAccess, type IdentityLike } from "./access";
import { MONEY_SERVICES_MODULE } from "./storeModules";
import { checksAvailable, sidebarPages } from "./workspace";

/** Go here after signing in or moving to another store: `<Gate>` sends
 *  whoever does not hold the dashboard on to their own home, once the
 *  store's modules are known. */
export const STORE_HOME = "/dashboard";
const PROFILE = "/settings/profile";

/** The dashboard for whoever holds it, else the first page of their
 *  own sidebar. `features` are the store's modules (`session-status`):
 *  a page of a module the store has off is nobody's home. Check
 *  cashing is a home only for someone with nothing in the back office,
 *  or the "Back office" switch would send them straight back to it. */
export function homePathFor(identity: IdentityLike, features?: string[]): string {
  if (identity?.role === "superadmin") return "/superadmin/dashboard";
  if (identity?.role === "staff") {
    // A staff login lands on the first platform page its role opens.
    return STAFF_HOMES.find((p) => canAccessWith(identity, p)) ?? PROFILE;
  }
  // A leftover accountant login has no dashboard: MSB reports is its
  // home, or in a store without Money services what its sidebar holds.
  if (identity?.role === ACCOUNTANT_ROLE
    && features?.includes(MONEY_SERVICES_MODULE) !== false) return "/reports";
  if (!identity || canAccessWith(identity, STORE_HOME)) return STORE_HOME;
  const { role } = identity;
  const permissions = identity.permissions ?? [];
  const pages = sidebarPages(role, permissions, features);
  const work = pages.find((to) => workspaceForPath(to) === "backoffice");
  if (work) return work;
  if (checksAvailable(role, permissions, features)) return CHECK_HOME;
  // Setup pages live under /account (Chart of accounts, Departments),
  // beside the person's own, which ask for no box.
  return pages.find((to) => workspaceForPath(to) === null && needsBox(to)) ?? PROFILE;
}

function needsBox(path: string): boolean {
  const rule = findAccess(path);
  return !!(rule?.perm || rule?.anyPerm);
}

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
