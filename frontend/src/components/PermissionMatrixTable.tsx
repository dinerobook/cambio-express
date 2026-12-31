import { actionsFor } from "../lib/permissions";
import { STORE_MODULE_GROUPS } from "../lib/storeModules";
import { Checkbox } from "./ui";
import { t, useT, type MessageKey } from "../i18n";
import styles from "./PermissionMatrixTable.module.css";

// Single source of truth for permission-matrix labels — every
// route that renders the resources × actions grid goes through
// these (SuperadminStoreDrill, AdminUserForm, RoleEdit, RolesAccess,
// the staff role editor). The tables hold
// translator keys (UI-STANDARDS §10); screens show the words through
// `resourceLabel()` / `actionLabel()` / `actionShort()`, and an
// unknown resource or action shows as stored.
/* eslint-disable react-refresh/only-export-components -- the label
   maps are the component's default labelers; exporting them here
   keeps one import path for the matrix + its vocabulary.  Fast-
   refresh skip on this single file is acceptable. */
export const RESOURCE_LABELS: Record<string, MessageKey> = {
  transfers: "perm.resTransfers",
  customers: "perm.resCustomers",
  daily_book: "perm.resDailyBook",
  monthly: "perm.resMonthly",
  batches: "perm.resBatches",
  bank_sync: "perm.resBankSync",
  reports: "perm.resReports",
  settings: "perm.resSettings",
  // Both rows live under the sidebar's Team menu; the labels say
  // so, so taking one away doesn't read as "removes Team" while
  // the other still shows it.
  users: "perm.resUsers",
  time_clock: "perm.resTimeClock",
  return_checks: "perm.resReturnChecks",
  day_close: "perm.resDayClose",
  catalog: "perm.resCatalog",
  purchases: "perm.resPurchases",
  // One switch: say an invoice is right, so that its goods count.
  purchases_verify: "perm.resPurchasesVerify",
  // One switch for both daily books' Lock / Unlock buttons. Only
  // bites alongside Edit on that book.
  day_lock: "perm.resDayLock",
  // One switch: mark bank transactions as already handled.
  bank_dismiss: "perm.resBankDismiss",
  // One switch: close a month of the P&L, and reopen it.
  month_close: "perm.resMonthClose",
  // The owners and their shares, on the Monthly P&L.
  profit_split: "perm.resProfitSplit",
  check_cashing: "perm.resCheckCashing",
  // The checks already cashed: the list, correcting one, deleting one.
  check_cashing_checks: "perm.resCheckCashingChecks",
  // One switch: fees, block / trust and the module's settings.
  check_cashing_manage: "perm.resCheckCashingManage",
  // Every store capability its own box (owner, 2026-12-02).
  departments: "perm.resDepartments",
  chart_of_accounts: "perm.resChartOfAccounts",
  // The Daily book's own fields, on a tab of that page.
  custom_fields: "perm.resCustomFields",
  // The Fuel page's day, its invoices and payments, its grades.
  fuel: "perm.resFuel",
  fuel_invoices: "perm.resFuelInvoices",
  fuel_setup: "perm.resFuelSetup",
  // What the store pays, on a tab of the Daily book, and its names
  // (owner, 2026-12-30); the Retail P&L that counts them.
  expenses: "perm.resExpenses",
  expense_categories: "perm.resExpenseCategories",
  retail_pl: "perm.resRetailPl",
  register_connection: "perm.resRegisterConnection",
  tv_display: "perm.resTvDisplay",
  // Store settings → Money services: companies, transfer tax, receipt.
  money_services: "perm.resMoneyServices",
  roles: "perm.resRoles",
  payroll: "perm.resPayroll",
  billing: "perm.resBilling",
  support_tickets: "perm.resSupportTickets",
  dashboard: "perm.resDashboard",
  dashboard_overview: "perm.resDashboardOverview",
  // Platform staff areas (api/Modules/Staff): every superadmin
  // feature, on the staff role editor only.
  sa_dashboard: "perm.sa_dashboard",
  sa_stores: "perm.sa_stores",
  sa_store_trial: "perm.sa_store_trial",
  sa_store_bulk: "perm.sa_store_bulk",
  sa_store_plan: "perm.sa_store_plan",
  sa_store_credit: "perm.sa_store_credit",
  sa_store_freeze: "perm.sa_store_freeze",
  sa_store_active: "perm.sa_store_active",
  sa_store_retention: "perm.sa_store_retention",
  sa_store_email: "perm.sa_store_email",
  sa_store_permissions: "perm.sa_store_permissions",
  sa_users: "perm.sa_users",
  sa_user_active: "perm.sa_user_active",
  sa_user_2fa: "perm.sa_user_2fa",
  sa_user_password: "perm.sa_user_password",
  sa_user_sessions: "perm.sa_user_sessions",
  sa_staff: "perm.sa_staff",
  sa_staff_roles: "perm.sa_staff_roles",
  sa_developer: "perm.sa_developer",
  sa_impersonate: "perm.sa_impersonate",
  sa_feature_flags: "perm.sa_feature_flags",
  sa_discounts: "perm.sa_discounts",
  sa_announcements: "perm.sa_announcements",
  sa_announce_email: "perm.sa_announce_email",
  sa_maintenance: "perm.sa_maintenance",
  sa_category_templates: "perm.sa_category_templates",
  sa_starter_lines: "perm.sa_starter_lines",
  sa_products: "perm.sa_products",
  sa_banks: "perm.sa_banks",
  sa_advanced_code: "perm.sa_advanced_code",
  sa_billing: "perm.sa_billing",
  sa_reports_export: "perm.sa_reports_export",
  sa_audit_log: "perm.sa_audit_log",
  sa_tickets: "perm.sa_tickets",
  sa_ticket_takeover: "perm.sa_ticket_takeover",
};

export const ACTION_LABELS: Record<string, MessageKey> = {
  create: "perm.actCreate", read: "perm.actRead",
  update: "perm.actUpdate", delete: "perm.actDelete",
};

/** One letter per action for the compact "Access by area" chips.
 *  Its own key, because the first letters collide in Spanish
 *  (Editar / Eliminar). */
const ACTION_SHORT: Record<string, MessageKey> = {
  create: "perm.actCreateShort", read: "perm.actReadShort",
  update: "perm.actUpdateShort", delete: "perm.actDeleteShort",
};

export function resourceLabel(resource: string): string {
  return Object.hasOwn(RESOURCE_LABELS, resource)
    ? t(RESOURCE_LABELS[resource]) : resource;
}

export function actionLabel(action: string): string {
  return Object.hasOwn(ACTION_LABELS, action) ? t(ACTION_LABELS[action]) : action;
}

export function actionShort(action: string): string {
  return Object.hasOwn(ACTION_SHORT, action)
    ? t(ACTION_SHORT[action]) : action.charAt(0).toUpperCase();
}

/** Areas grouped the way the sidebar groups their pages, so a
 *  long grid reads in sections instead of one undivided list: a
 *  store's areas by module (MSB, Retail, Money, Store —
 *  lib/storeModules.ts), then the platform staff areas. A resource
 *  missing here still renders, under "Other". `title` is a
 *  translator key. */
export const RESOURCE_GROUPS: { title: MessageKey; resources: string[] }[] = [
  ...STORE_MODULE_GROUPS
    .filter(({ resources }) => resources.length > 0)
    .map(({ title, resources }) => ({ title, resources })),
  // Platform staff areas, in the server's order (STAFF_AREA_GROUPS).
  {
    title: "perm.groupSaStores",
    resources: [
      "sa_dashboard",
      "sa_stores",
      "sa_store_trial",
      "sa_store_bulk",
      "sa_store_plan",
      "sa_store_credit",
      "sa_store_freeze",
      "sa_store_active",
      "sa_store_retention",
      "sa_store_email",
      "sa_store_permissions",
      "sa_feature_flags",
    ],
  },
  {
    title: "perm.groupSaPeople",
    resources: [
      "sa_users",
      "sa_user_active",
      "sa_user_2fa",
      "sa_user_password",
      "sa_user_sessions",
      "sa_staff",
      "sa_staff_roles",
    ],
  },
  {
    title: "perm.groupSaPlatform",
    resources: [
      "sa_discounts",
      "sa_announcements",
      "sa_announce_email",
      "sa_maintenance",
      "sa_category_templates",
      "sa_starter_lines",
      "sa_products",
      "sa_banks",
      "sa_advanced_code",
    ],
  },
  {
    title: "perm.groupSaInsight",
    resources: [
      "sa_billing",
      "sa_reports_export",
      "sa_audit_log",
    ],
  },
  {
    title: "perm.groupSaTickets",
    resources: [
      "sa_tickets",
      "sa_ticket_takeover",
    ],
  },
  // Last on purpose (owner, 2026-12-02): "Sign in as a store user"
  // is the grid's final box. The Developer tab opens only inside
  // such a session, so it sits just before it.
  {
    title: "perm.groupSaSignInAs",
    resources: [
      "sa_developer",
      "sa_impersonate",
    ],
  },
];

/** Split `resources` into RESOURCE_GROUPS order, dropping empty
 *  groups and keeping anything unmapped visible under "Other".
 *  `key` is stable across languages; `title` is in the person's. */
export function groupResources(
  resources: string[],
): { key: string; title: string; resources: string[] }[] {
  const known = new Set(RESOURCE_GROUPS.flatMap((g) => g.resources));
  const out: { key: string; title: string; resources: string[] }[] = RESOURCE_GROUPS
    .map((g) => ({
      key: g.title,
      title: t(g.title),
      resources: g.resources.filter((r) => resources.includes(r)),
    }))
    .filter((g) => g.resources.length > 0);
  const other = resources.filter((r) => !known.has(r));
  if (other.length) out.push({ key: "other", title: t("perm.groupOther"), resources: other });
  return out;
}
/* eslint-enable react-refresh/only-export-components */

/** Resources × actions checkbox grid — THE permission matrix.
 *  A single-switch resource (`RESOURCE_ACTIONS`, e.g. "Lock /
 *  unlock days") shows only its one box; its other cells are empty.
 *  One shared rendering for every permissions surface (see
 *  UI-STANDARDS.md §5). The component owns the overflow wrapper,
 *  the table markup and the cell checkboxes; callers supply the
 *  axes plus `checked` / `onToggle` accessors scoped to whatever
 *  entity (role, user) the surrounding card represents.
 */
export function PermissionMatrixTable({
  resources,
  actions,
  checked,
  onToggle,
  disabled = false,
  resourceLabel: labelResource = resourceLabel,
  actionLabel: labelAction = actionLabel,
  resourceHeader,
  ariaContext,
  grouped = false,
  available,
}: {
  resources: string[];
  actions: string[];
  /** Is the (resource, action) cell checked? */
  checked: (resource: string, action: string) => boolean;
  onToggle: (resource: string, action: string) => void;
  disabled?: boolean;
  resourceLabel?: (resource: string) => string;
  actionLabel?: (action: string) => string;
  /** First-column header text (default "Resource"). */
  resourceHeader?: string;
  /** Appended to each cell's aria-label, e.g. the role the
   *  surrounding card edits: `View — Reports (admin)`. */
  ariaContext?: string;
  /** One card per RESOURCE_GROUPS part (MSB, Retail, Money, Store,
   *  the platform's staff groups), each with its own header row. */
  grouped?: boolean;
  /** Leave a cell empty when this says no: a box the editor may not
   *  hand out (a staff user sees only the permissions they hold). */
  available?: (resource: string, action: string) => boolean;
}) {
  useT(); // re-render on a language switch
  const context = ariaContext ? ` (${ariaContext})` : "";
  const head = (
    <thead>
      <tr>
        <th>{resourceHeader ?? t("perm.resource")}</th>
        {actions.map((a) => <th key={a}>{labelAction(a)}</th>)}
      </tr>
    </thead>
  );
  const rows = (list: string[]) => list.map((resource) => (
    <tr key={resource}>
      <td>{labelResource(resource)}</td>
      {actions.map((action) => (
        <td key={action}>
          {actionsFor(resource, actions).includes(action)
            && (!available || available(resource, action)) && (
            <div className={styles.checkCell}>
              <Checkbox
                checked={checked(resource, action)}
                onChange={() => onToggle(resource, action)}
                disabled={disabled}
                aria-label={`${labelAction(action)} — ${labelResource(resource)}${context}`}
              />
            </div>
          )}
        </td>
      ))}
    </tr>
  ));
  if (!grouped) {
    return (
      <div className="ds-table-scroll">
        <table className={styles.matrix}>
          {head}
          <tbody>{rows(resources)}</tbody>
        </table>
      </div>
    );
  }
  // One card per part (MSB, Retail, Money, Store…; owner,
  // 2026-12-04: "MSB ka card alag ho aur retail ka card alag"), each
  // with its own header row and how many of its boxes are ticked.
  return (
    <div className={styles.groups}>
      {groupResources(resources).map((section) => {
        const boxes = section.resources.flatMap((r) =>
          actionsFor(r, actions)
            .filter((a) => !available || available(r, a))
            .map((a) => [r, a] as const));
        const on = boxes.filter(([r, a]) => checked(r, a)).length;
        return (
          <section
            key={section.key}
            className={styles.group}
            aria-label={section.title}
          >
            <header className={styles.groupHead}>
              <h3 className={styles.groupTitle}>{section.title}</h3>
              <span className={styles.groupCount}>
                {t("perm.groupTicked", { on: String(on), total: String(boxes.length) })}
              </span>
            </header>
            <div className="ds-table-scroll">
              <table className={styles.matrix}>
                {head}
                <tbody>{rows(section.resources)}</tbody>
              </table>
            </div>
          </section>
        );
      })}
    </div>
  );
}
