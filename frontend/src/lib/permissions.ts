import { getCurrentIdentity } from "./auth";
import { hasPermissionWith } from "./access";
import { roleLabel } from "../api/roles";

/**
 * Check if the current user has a specific granular permission.
 * Returns true if the permission is in the JWT perms claim,
 * or if the user is superadmin (always has everything).
 *
 * For "can they open this page" questions, prefer `canAccess(to)`
 * from `./access` — it reads the same route table the router and
 * the link primitives use, so a control and its destination cannot
 * disagree.
 */
export function hasPermission(resource: string, action: string): boolean {
  return hasPermissionWith(getCurrentIdentity(), resource, action);
}

/**
 * Resources that are one on/off switch rather than an area with
 * create / view / edit / delete — the twin of the server's
 * `RBAC_RESOURCE_ACTIONS`. `day_lock` ("Lock / unlock days") is
 * stored as its `update` action; the grid shows that one box and
 * nothing else on the row.
 */
export const RESOURCE_ACTIONS: Record<string, string[]> = {
  // The dashboard (owner, 2026-12-08): "my day" and the store's
  // numbers, each one View box.
  dashboard: ["read"],
  dashboard_overview: ["read"],
  // The Retail Daily book, the price book: only the boxes
  // that do something there (2026-12-24). Every Retail delete is a box
  // of its own, off for a store until the platform turns it on (owner,
  // 2026-12-25; ADMIN_OFF_BY_DEFAULT on the server).
  day_close: ["read", "update"],
  catalog: ["read", "update", "delete"],
  purchases: ["create", "read", "update", "delete"],
  // "Save and verify" on a purchase invoice, on top of Add / Edit:
  // Admin by default (owner, 2026-12-26).
  purchases_verify: ["update"],
  day_lock: ["update"],
  // "Dismiss bank transactions" (already handled): Admin by default.
  bank_dismiss: ["update"],
  // "Close and reopen a month" of the P&L: Admin by default.
  month_close: ["update"],
  // The owners' shares of the profit: Admin by default.
  profit_split: ["read", "update"],
  // Check cashing: no delete (a check is voided, never deleted).
  // "Manage check cashing" — fees, block / trust, settings — is one
  // switch, Admin by default.
  check_cashing: ["create", "read", "update", "delete"],
  check_cashing_checks: ["read", "update", "delete"],
  check_cashing_manage: ["update"],
  // Every store capability its own box (owner, 2026-12-02); the
  // server's RBAC_RESOURCE_ACTIONS. Roles & access has all four.
  // Departments: Add (and import), Edit, Delete (owner, 2026-12-10);
  // the list itself is read with Day close.
  departments: ["create", "update", "delete"],
  chart_of_accounts: ["update", "delete"],
  // The Daily book's own fields (Chart of accounts → Custom fields):
  // both off for every store until the platform turns them on (owner,
  // 2026-12-29).
  custom_fields: ["update", "delete"],
  // The Fuel page's day; its invoices and payments (what the fuel
  // cost); its grades (owner, 2026-12-28).
  fuel: ["read", "update"],
  fuel_invoices: ["create", "read", "update", "delete"],
  fuel_setup: ["update", "delete"],
  // The Retail P&L: read it, change a month's figure on it. What the
  // store pays is the Daily book's Expenses tab (its own row, all four
  // boxes) and its names (owner, 2026-12-30).
  retail_pl: ["read", "update"],
  expense_categories: ["update", "delete"],
  register_connection: ["update"],
  tv_display: ["read", "update"],
  // Store settings → Money services (2026-12-14): View and Edit.
  money_services: ["read", "update"],
  payroll: ["update"],
  billing: ["update"],
  support_tickets: ["create", "read", "update"],
  // ── Platform staff areas (api/Modules/Staff/Services/areas.py
  // STAFF_AREAS; tests/Modules/Staff/test_staff_spa_mirror.py keeps
  // the two the same). A page with all four actions is not listed.
  sa_dashboard: ["read"],
  sa_stores: ["read", "create", "update"],
  sa_store_trial: ["update"],
  sa_store_bulk: ["update"],
  sa_store_plan: ["update"],
  sa_store_credit: ["update"],
  sa_store_freeze: ["update"],
  sa_store_active: ["update"],
  sa_store_retention: ["update"],
  sa_store_email: ["update"],
  sa_store_permissions: ["read", "update"],
  sa_feature_flags: ["update"],
  sa_users: ["read", "update"],
  sa_user_active: ["update"],
  sa_user_2fa: ["update"],
  sa_user_password: ["update"],
  sa_user_sessions: ["update"],
  sa_discounts: ["read", "update"],
  sa_announce_email: ["update"],
  sa_maintenance: ["read", "update"],
  sa_advanced_code: ["read", "update"],
  sa_billing: ["read"],
  sa_reports_export: ["update"],
  sa_audit_log: ["read"],
  sa_tickets: ["read", "update"],
  sa_ticket_takeover: ["update"],
  sa_developer: ["read"],
  // "Sign in as a store user": one switch, the grid's last box.
  sa_impersonate: ["update"],
};

/** The actions `resource` has, in the order `actions` lists them. */
export function actionsFor(resource: string, actions: string[]): string[] {
  const only = RESOURCE_ACTIONS[resource];
  return only ? actions.filter((a) => only.includes(a)) : actions;
}

/**
 * Flip one cell of a permission-matrix row, keeping the row
 * coherent: any write (create / update / delete) needs View, so
 * ticking a write ticks View and unticking View clears the writes.
 * Without this, "Edit but not View" opened a page's editor while
 * the page's own list / calendar bounced to the dashboard. The
 * server applies the same rule (`_with_implied_read`), so the
 * boxes show what is enforced. A single-switch resource
 * (`RESOURCE_ACTIONS` without "read") has no View, so nothing is
 * implied there.
 * Every matrix editor goes through this — never flip a cell by hand.
 */
export function toggleMatrixCell(
  row: Record<string, boolean> | undefined,
  action: string,
  resource = "",
): Record<string, boolean> {
  const next = { ...(row ?? {}) };
  const on = !next[action];
  next[action] = on;
  // A switch (no View of its own) implies nothing; an area that has
  // View keeps the rule even when it lacks some writes.
  const only = RESOURCE_ACTIONS[resource];
  if (only && !only.includes("read")) return next;
  if (action === "read" && !on) {
    for (const a of Object.keys(next)) next[a] = false;
  } else if (action !== "read" && on) {
    next.read = true;
  }
  return next;
}

/** A box lookup: may this (resource, action) be given here?
 *  Nobody at a store is given more than the store's Admin holds
 *  (owner, 2026-12-06: "role banate waqt srif admin ke hi
 *  permission dikhen gay"); the Admin follows the store's modules.
 *  `undefined` while the list has not loaded: show everything. */
export type BoxFilter = (resource: string, action: string) => boolean;

/** Build the lookup from the server's `"resource.action"` list
 *  (`GET /admin/roles` → `admin_grants`) or from the Admin row of a
 *  role grid. */
export function adminBoxes(
  from: readonly string[] | Record<string, Record<string, boolean>> | undefined,
): BoxFilter | undefined {
  if (from == null) return undefined;
  if (Array.isArray(from)) {
    const held = new Set(from);
    return (r, a) => held.has(`${r}.${a}`);
  }
  const row = from as Record<string, Record<string, boolean>>;
  return (r, a) => Boolean(row[r]?.[a]);
}

/** The areas with at least one box the filter allows, in order. */
export function areasWithBoxes(
  resources: string[], actions: string[], allowed: BoxFilter | undefined,
): string[] {
  if (!allowed) return resources;
  return resources.filter((r) => actionsFor(r, actions).some((a) => allowed(r, a)));
}

/** `matrix` with every box the filter refuses switched off — what a
 *  NEW role may be saved with (an edited one keeps what it had). */
export function onlyAllowed(
  matrix: Record<string, Record<string, boolean>>,
  allowed: BoxFilter | undefined,
): Record<string, Record<string, boolean>> {
  if (!allowed) return matrix;
  const out: Record<string, Record<string, boolean>> = {};
  for (const [r, row] of Object.entries(matrix)) {
    out[r] = {};
    for (const [a, on] of Object.entries(row ?? {})) out[r][a] = on && allowed(r, a);
  }
  return out;
}

/** Human label for a login's account type, named by `roleLabel`
 *  like everywhere else (a store admin is "Admin" — owner,
 *  2026-10-21). An accountant is the view-only bookkeeper. Anything
 *  else is an employee login. */
export function accountTypeLabel(role: string | null | undefined): string {
  return roleLabel(
    role === "admin" || role === "accountant"
      ? role : "employee",
  );
}
