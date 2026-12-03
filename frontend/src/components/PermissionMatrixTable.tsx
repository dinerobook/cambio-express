import { Fragment, type ReactNode } from "react";

import { actionsFor } from "../lib/permissions";
import { Checkbox } from "./ui";
import { t, useT, type MessageKey } from "../i18n";
import styles from "./PermissionMatrixTable.module.css";

// Single source of truth for permission-matrix labels — every
// route that renders the resources × actions grid goes through
// these (StorePermissions, OwnerStorePermissions,
// SuperadminPermissions, SuperadminStoreDrill, AdminUserForm,
// OwnerBulkPermissions, RoleEdit, RolesAccess). The tables hold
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
  lottery: "perm.resLottery",
  day_close: "perm.resDayClose",
  catalog: "perm.resCatalog",
  // One switch for both daily books' Lock / Unlock buttons. Only
  // bites alongside Edit on that book.
  day_lock: "perm.resDayLock",
  // One switch: mark bank transactions as already handled.
  bank_dismiss: "perm.resBankDismiss",
  check_cashing: "perm.resCheckCashing",
  // One switch: fees, block / trust and the module's settings.
  check_cashing_manage: "perm.resCheckCashingManage",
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
  sa_owner_links: "perm.sa_owner_links",
  sa_store_permissions: "perm.sa_store_permissions",
  sa_setup_progress: "perm.sa_setup_progress",
  sa_users: "perm.sa_users",
  sa_user_active: "perm.sa_user_active",
  sa_user_2fa: "perm.sa_user_2fa",
  sa_user_password: "perm.sa_user_password",
  sa_user_sessions: "perm.sa_user_sessions",
  sa_staff: "perm.sa_staff",
  sa_staff_roles: "perm.sa_staff_roles",
  sa_developer: "perm.sa_developer",
  sa_impersonate: "perm.sa_impersonate",
  sa_permissions: "perm.sa_permissions",
  sa_feature_flags: "perm.sa_feature_flags",
  sa_discounts: "perm.sa_discounts",
  sa_announcements: "perm.sa_announcements",
  sa_announce_email: "perm.sa_announce_email",
  sa_maintenance: "perm.sa_maintenance",
  sa_bank_templates: "perm.sa_bank_templates",
  sa_billing: "perm.sa_billing",
  sa_reports: "perm.sa_reports",
  sa_reports_export: "perm.sa_reports_export",
  sa_audit_log: "perm.sa_audit_log",
  sa_email_log: "perm.sa_email_log",
  sa_health: "perm.sa_health",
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
 *  long grid reads in sections instead of one undivided list.
 *  A resource missing here still renders, under "Other". `title`
 *  is a translator key. */
export const RESOURCE_GROUPS: { title: MessageKey; resources: string[] }[] = [
  {
    title: "perm.groupMoneyServices",
    resources: ["transfers", "customers", "batches", "return_checks"],
  },
  {
    title: "perm.groupBooks",
    resources: [
      "daily_book", "day_close", "day_lock", "monthly", "lottery", "catalog",
    ],
  },
  {
    title: "perm.groupCheckCashing",
    resources: ["check_cashing", "check_cashing_manage"],
  },
  { title: "perm.groupFinance", resources: ["bank_sync", "bank_dismiss", "reports"] },
  { title: "perm.groupTeam", resources: ["users", "time_clock"] },
  { title: "perm.groupStore", resources: ["settings"] },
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
      "sa_owner_links",
      "sa_store_permissions",
      "sa_setup_progress",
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
      "sa_permissions",
      "sa_feature_flags",
      "sa_discounts",
      "sa_announcements",
      "sa_announce_email",
      "sa_maintenance",
      "sa_bank_templates",
    ],
  },
  {
    title: "perm.groupSaInsight",
    resources: [
      "sa_billing",
      "sa_reports",
      "sa_reports_export",
      "sa_audit_log",
      "sa_email_log",
      "sa_health",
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
  trailingColumn,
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
  /** Optional extra column after the action columns (e.g. the
   *  per-resource "all actions" checkbox on SuperadminPermissions).
   *  The rendered node is centered inside the cell. */
  trailingColumn?: {
    header: ReactNode;
    render: (resource: string) => ReactNode;
  };
  /** Insert a section header row before each RESOURCE_GROUPS
   *  group (Money services, Books…). */
  grouped?: boolean;
  /** Leave a cell empty when this says no: a box the editor may not
   *  hand out (a staff user sees only the permissions they hold). */
  available?: (resource: string, action: string) => boolean;
}) {
  useT(); // re-render on a language switch
  const context = ariaContext ? ` (${ariaContext})` : "";
  const span = 1 + actions.length + (trailingColumn ? 1 : 0);
  const sections = grouped
    ? groupResources(resources)
    : [{ key: "all", title: "", resources }];
  return (
    <div className="ds-table-scroll">
      <table className={styles.matrix}>
        <thead>
          <tr>
            <th>{resourceHeader ?? t("perm.resource")}</th>
            {actions.map((a) => <th key={a}>{labelAction(a)}</th>)}
            {trailingColumn && <th>{trailingColumn.header}</th>}
          </tr>
        </thead>
        <tbody>
          {sections.map((section) => (
            <Fragment key={section.key}>
              {section.title && (
                <tr className={styles.groupRow}>
                  <td colSpan={span}>{section.title}</td>
                </tr>
              )}
              {section.resources.map((resource) => (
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
                  {trailingColumn && (
                    <td>
                      <div className={styles.checkCell}>
                        {trailingColumn.render(resource)}
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}
