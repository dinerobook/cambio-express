import type { MessageKey } from "../i18n";

// A store's work in four parts (and its emails), the way its sidebar groups it
// (owner, 2026-12-04): MSB (money services), Retail (convenience
// store / gas station), Money (bank and P&L, used by both) and Store
// (people, settings and reports, for every store). Each part names
// its permission areas (`resources`, api/Core/Permissions) and its
// modules, add-ons and flags (`features`, the keys of
// GET /superadmin/stores/{id}/features). Every permission grid reads
// its sections from here, and the superadmin store page shows one
// tab per part with that part's switches and permissions together.

/** The switch that gives a store its MSB work: the MSB group of the
 *  sidebar and Store settings → Money services. */
export const MONEY_SERVICES_MODULE = "module_money_services";

/** The switch that gives a store its returned checks: the Returned
 *  checks page, the check-cashing lines of the MSB daily book and the
 *  default returned check fee on Store settings → Money services. */
export const RETURNED_CHECKS_MODULE = "module_check_cashing";

export type StoreModuleKey = "msb" | "retail" | "money" | "store" | "emails";

export interface StoreModuleGroup {
  key: StoreModuleKey;
  title: MessageKey;
  resources: string[];
  features: string[];
}

export const STORE_MODULE_GROUPS: StoreModuleGroup[] = [
  {
    key: "msb",
    title: "perm.groupMsb",
    resources: [
      "transfers", "customers", "batches", "return_checks",
      "daily_book", "day_lock", "check_cashing", "check_cashing_manage",
      "money_services", "tv_display",
    ],
    features: [
      "module_money_services", "ach_auto_reconcile",
      "module_check_cashing", "check_desk",
      "addon_tv_display", "transfer_receipt",
    ],
  },
  {
    key: "retail",
    title: "perm.groupRetail",
    resources: [
      "day_close", "lottery", "catalog", "purchases", "departments",
      "chart_of_accounts", "fuel_setup", "register_connection",
    ],
    features: [
      "module_day_close", "module_lottery", "module_price_book",
      "register_day_book", "fuel_book",
    ],
  },
  {
    key: "money",
    title: "perm.groupFinance",
    resources: ["bank_sync", "bank_dismiss", "monthly"],
    features: [
      "bank_sync", "bank_matching", "pl_transactions", "reconcile_one_place",
    ],
  },
  {
    key: "store",
    title: "perm.groupStore",
    resources: [
      "users", "roles", "time_clock", "payroll", "settings", "billing",
      "support_tickets", "reports", "dashboard", "dashboard_overview",
    ],
    features: ["notification_bell"],
  },
  {
    // Every email a store gets, one switch each (owner, 2026-12-11:
    // "module ki terha card mein dal k switch laga do"). No
    // permission area of its own.
    key: "emails",
    title: "perm.groupEmails",
    resources: [],
    features: [
      "email_daily_summary", "email_locked_day_digest",
      "email_missed_shifts", "email_trial_reminders",
      "email_ticket_updates", "email_announcements",
    ],
  },
];

/** The part a store permission area or feature key belongs to. One
 *  no part names shows under Store, so nothing is ever hidden; every
 *  switch the server declares must still be listed above (guard:
 *  tests/Core/test_store_module_groups.py). */
export function storeModuleOf(
  kind: "resources" | "features", key: string,
): StoreModuleKey {
  return STORE_MODULE_GROUPS.find((g) => g[kind].includes(key))?.key ?? "store";
}
