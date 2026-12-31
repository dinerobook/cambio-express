import { STORE_LOGIN_ROLES, canAccessWith } from "../lib/access";
import { MONEY_SERVICES_MODULE } from "../lib/storeModules";
import type { NavGroup, NavItem } from "./SlimSidebar";

// Single source of truth for the SPA's primary navigation.  Both
// the slim sidebar / fly-out (SlimSidebar) and the /app/home
// tile-hub (HomeHub) read from this list — never duplicate route
// definitions or icons across components.
//
// Role-by-role nav so each persona only sees the surfaces they
// can actually use:
//
//   employee  — Dashboard + MSB + Retail + Time clock, as far as
//               the store runs each business.
//   admin     — the same + Team, Finance, Displays and Account.
//   superadmin — Platform + every other surface for support.
//
// A store's own work is split by business (owner, 2026-11-19): MSB
// (money services: the MSB daily book, transfers, returned checks,
// check cashing, their reports) and Retail (convenience store / gas
// station: the store daily book, transactions, price
// book, purchases, store reports). Each group shows only what the
// store has switched on, and vanishes when nothing in it is.
//
// The Dashboard target depends on role: store users land on
// /dashboard, superadmin on
// /superadmin/dashboard. Each variant is its own group with a
// `roles` filter so the sidebar shows exactly one Dashboard per role.

// Slug used for the section-hub route (/hub/:key). Titles are
// unique within a single role's filtered nav, so slugifying the
// group title is a stable per-role key. Keep this the ONLY place
// the mapping is defined so the flyout header link + the hub route
// resolver never drift.
export function sectionSlug(title: string): string {
  return title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

// The store's check cashing switch. See "Workspaces" below.
export const CHECK_DESK_FLAG = "check_desk";
// The register's day close on the daily book (opt-in per store): the
// Chart of accounts page shows only where it is on.
export const REGISTER_DAY_FLAG = "register_day_book";
// The fuel book: on in every Retail store, a store's switch turns it off.
export const FUEL_FLAG = "fuel_book";
// The rate board's page: money services, or a shop that bought it
// (`enabled_module_flags` on the server answers both).
export const TV_DISPLAY_FLAG = "tv_display";
// The check cashing app's home: every page under it is that app.
export const CHECK_HOME = "/check-cashing";
export const CHECK_SETTINGS = "/check-cashing/settings";
export const CHECK_DEVICES = "/check-cashing/settings/devices";

export const NAV: NavGroup[] = [
  {
    // Dashboard as its own top-level destination (owner directive)
    // — a direct-link group like Reports used to be, so the first
    // sidebar click lands on the numbers, not a fly-out. Per-role
    // variants because the landing route differs.
    title: "Dashboard",
    roles: ["admin", "employee"],
    icon: iconDashboard(),
    to: "/dashboard",
    items: [],
  },
  {
    // A direct link, like the store Dashboard.
    title: "Dashboard",
    roles: ["superadmin", "staff"],
    icon: iconDashboard(),
    to: "/superadmin/dashboard",
    items: [],
  },
  {
    // MSB — everything the store does as a money services business:
    // the MSB daily book, money transfers, the sender directory, ACH
    // batches, returned checks and the MSB reports, all with the money
    // services module (owner, 2026-12-30: two modules); and check
    // cashing, its own switch.
    // Store items carry roles: superadmin is the platform operator,
    // not a store, so store modules stay off their nav (they can
    // still reach any route directly for support).
    title: "MSB",
    icon: iconTransfers(),
    items: [
      {
        to: "/daily", label: "MSB daily book",
        flag: MONEY_SERVICES_MODULE,
        roles: STORE_LOGIN_ROLES,
        icon: iconDaily(),
        desc: "MSB cash ledger and daily close-out.",
      },
      {
        to: "/transfers", label: "Transfers",
        flag: MONEY_SERVICES_MODULE,
        roles: STORE_LOGIN_ROLES,
        icon: iconTransfers(),
        desc: "Log and review money transfers.",
      },
      {
        to: "/customers", label: "Customers",
        flag: MONEY_SERVICES_MODULE,
        roles: STORE_LOGIN_ROLES,
        icon: iconCustomers(),
        desc: "Sender and recipient records.",
      },
      {
        to: "/return-checks", label: "Returned checks",
        flag: MONEY_SERVICES_MODULE,
        roles: STORE_LOGIN_ROLES,
        icon: iconReturnChecks(),
        desc: "Track bounced checks and recovery.",
      },
      {
        // The door into the check cashing app (owner, 2026-11-19:
        // "MSB group mein us ka link"). The app itself stays separate
        // — its pages live in CHECK_NAV, never here; this one link
        // opens it, like the top-bar switch (see "Workspaces").
        to: CHECK_HOME, label: "Check cashing",
        flag: CHECK_DESK_FLAG,
        roles: STORE_LOGIN_ROLES,
        icon: iconCheckCashing(),
        desc: "Open the check cashing app.",
      },
      {
        // Each business carries its own reports (owner, 2026-11-19).
        // The accountant sees this one too: it is their landing page
        // where the store has Money services (`lib/home.ts`).
        to: "/reports", label: "MSB reports",
        flag: MONEY_SERVICES_MODULE,
        roles: STORE_LOGIN_ROLES,
        icon: iconReports(),
        desc: "Money-services analytics and exports.",
      },
      {
        // A tab of Money → Reconcile (owner, 2026-12-23); on the menu
        // only for someone who may read batches but not the bank.
        to: "/batches", label: "ACH batches",
        hiddenWith: "bank_sync.read",
        flag: MONEY_SERVICES_MODULE,
        roles: STORE_LOGIN_ROLES,
        icon: iconBatches(),
        desc: "Every ACH batch, past and present.",
      },
      {
        // The check cashing counter, view only and on any device (the
        // desk itself is the separate app above).
        to: "/reports/check-cashing", label: "Check cashing report",
        flag: CHECK_DESK_FLAG,
        roles: STORE_LOGIN_ROLES,
        icon: iconCheckCashing(),
        desc: "Checks cashed, fees and bad checks.",
      },
    ],
  },
  {
    // Retail — the convenience store / gas station back office:
    // register closes, transactions, the price book and vendor
    // invoices, and the store reports. Every item rides a retail
    // module switch, so a pure money-services store never sees it.
    // The order is the owner's (2026-12-31), without headings.
    title: "Retail",
    icon: iconRegister(),
    items: [
      {
        // On screen simply "Daily book" (owner, 2026-11-23); the MSB
        // group's book stays "MSB daily book", so the two never share
        // a name. Someone with only the Expenses box lands on that tab.
        to: "/store-book", label: "Daily book",
        alt: ["/store-book/expenses"], also: ["/store-book"],
        roles: STORE_LOGIN_ROLES,
        flag: "module_day_close",
        icon: iconRegister(),
        desc: "Money in, money out, and the day's over/short.",
      },
      {
        // Every sale the register sent, line by line. Same flag + read
        // right as the store daily book it belongs beside — a
        // cashier looking up a customer's receipt needs no more.
        to: "/transactions", label: "Transactions",
        roles: STORE_LOGIN_ROLES,
        flag: "module_day_close",
        icon: iconReceipt(),
        desc: "Every register transaction, item by item.",
      },
      {
        // Gallons by grade: sold (the register), delivered and the
        // closing stick (typed), the book inventory and over / short.
        // Someone with only another of its boxes lands on that tab.
        to: "/fuel", label: "Fuel",
        alt: ["/fuel/invoices", "/fuel/grades"], also: ["/fuel"],
        roles: STORE_LOGIN_ROLES,
        flag: FUEL_FLAG,
        icon: iconFuel(),
        desc: "Gallons sold, delivered and in the tanks.",
      },
      {
        to: "/purchase-invoices", label: "Purchases",
        roles: STORE_LOGIN_ROLES,
        flag: "module_price_book",
        icon: iconInvoice(),
        desc: "Vendor invoices and costs.",
      },
      {
        to: "/price-book", label: "Price book",
        roles: STORE_LOGIN_ROLES,
        flag: "module_price_book",
        icon: iconPriceBook(),
        desc: "Items, prices, and vendors.",
      },
      {
        // The store's profit and loss for any dates, fuel and store
        // apart, with a box of its own.
        to: "/retail-pl", label: "Retail P&L",
        roles: STORE_LOGIN_ROLES,
        flag: "module_day_close",
        icon: iconRollup(),
        desc: "What the store and the fuel earned, after costs.",
      },
      {
        to: "/store-reports", label: "Store reports",
        roles: STORE_LOGIN_ROLES,
        flag: "module_day_close",
        icon: iconReports(),
        desc: "Back-office reports for the storefront.",
      },
    ],
  },
  {
    // The platform's work: the stores it serves. Their tickets are
    // under System (owner, 2026-12-07).
    // A page with parts of its own shows them as route tabs (Stores,
    // Billing, Staff), never as a second sidebar item. Platform staff
    // see the items their permissions open (lib/access.ts
    // `sa_<area>.read`); filterNavForRole drops the rest.
    title: "Customers",
    roles: ["superadmin", "staff"],
    icon: iconPlatform(),
    items: [
      // Users (store logins) sits above Stores (owner, 2026-12-09:
      // "user ka tab ha usko customer k ander dal do store k uper").
      { to: "/superadmin/users",   label: "Users",   icon: iconCustomers(), desc: "Every store's logins." },
      { to: "/superadmin/stores",  label: "Stores",  icon: iconPlatform(), desc: "Every store on the platform." },
    ],
  },
  {
    // People: who signs in and what each may do, the same group for
    // every role (owner, 2026-12-03: People and permissions sat in a
    // different place for each role). A store: its employees, their
    // roles and the time clock. The platform: every login, its staff and
    // the default store roles. Each item names the roles it is for;
    // filterNavForRole drops the rest, and the group when nothing is
    // left.
    title: "People",
    icon: iconHR(),
    items: [
      {
        to: "/employees", label: "Employees",
        roles: STORE_LOGIN_ROLES,
        icon: iconCustomers(),
        desc: "Profile, payroll, and login for everyone here.",
      },
      {
        to: "/team/roles", label: "Roles & access",
        roles: STORE_LOGIN_ROLES,
        icon: iconShield(),
        desc: "Roles, and what each one can do.",
      },
      {
        to: "/timeclock", label: "Time clock",
        roles: STORE_LOGIN_ROLES,
        icon: iconClock(),
        desc: "Clock in and out of shifts.",
      },
      {
        to: "/admin/timeclock", label: "Payroll",
        roles: STORE_LOGIN_ROLES,
        icon: iconReports(),
        desc: "Shift history and hours worked.",
      },
      {
        to: "/admin/timeclock/schedule", label: "Schedule",
        roles: STORE_LOGIN_ROLES,
        icon: iconCalendarStar(),
        desc: "Plan upcoming employee shifts.",
      },
      {
        to: "/admin/timeclock/credentials", label: "Punch credentials",
        roles: STORE_LOGIN_ROLES,
        icon: iconClock(),
        desc: "PINs employees use to punch.",
      },
    ],
  },
  {
    // Money: the bank and billing, for every role that has either.
    title: "Money",
    icon: iconBank(),
    items: [
      { to: "/bank",               label: "Bank accounts",     roles: STORE_LOGIN_ROLES, icon: iconBank(),    desc: "Connect and reconcile accounts." },
      // One place to reconcile every bank row (owner, 2026-12-16).
      { to: "/bank-transactions",  label: "Reconcile",         roles: STORE_LOGIN_ROLES, icon: iconBank(),    desc: "Categorize imported transactions." },
      { to: "/bank/rules",         label: "Bank & rules",      roles: STORE_LOGIN_ROLES, icon: iconRules(),   desc: "Your bank's own rules and yours." },
      { to: "/superadmin/billing", label: "Billing",           roles: ["superadmin", "staff"], alt: ["/superadmin/discounts"], icon: iconBank(), desc: "Subscriptions, trials, deletions and discounts." },
    ],
  },
  {
    // Reports: the ones that belong to the store and to neither
    // business (the MSB and store report centers sit in MSB / Retail).
    // For everyone, the Admin too, each page by its own box
    // (monthly.read, reports.read): "jis k pass role k ander
    // permission hongi usko dikhenga" (owner, 2026-12-30).
    title: "Reports",
    roles: STORE_LOGIN_ROLES,
    icon: iconReports(),
    items: [
      {
        // The money services P&L; a store with none of them has its
        // profit on the Retail P&L.
        to: "/monthly", label: "Monthly P&L",
        roles: STORE_LOGIN_ROLES,
        flag: MONEY_SERVICES_MODULE,
        icon: iconRollup(),
        desc: "Profit and loss, month by month.",
      },
      {
        to: "/admin/data-export", label: "Data export",
        roles: STORE_LOGIN_ROLES,
        icon: iconDownload(),
        desc: "Year-end tax pack and CSV downloads.",
      },
      {
        to: "/admin/audit-log", label: "Audit log",
        roles: STORE_LOGIN_ROLES,
        icon: iconAudit(),
        desc: "Who changed what at your store.",
      },
    ],
  },
  {
    // Setup: how the store is set up, apart from the person's own
    // Account: its settings, departments, chart of accounts and
    // customer screens. The platform's own pages are under System.
    title: "Setup",
    // Sliders, so it never looks like Account's gear beside it.
    icon: iconToggle(),
    items: [
      // The store's own settings: store info, money services, billing,
      // referrals — the tabs of one page. Someone who may open only
      // some of them lands on the first they may open (`alt`).
      {
        to: "/settings/general", label: "Store settings",
        roles: STORE_LOGIN_ROLES,
        alt: ["/settings/money-services", "/settings/billing", "/settings/referrals"],
        also: ["/settings/money-services", "/settings/billing", "/settings/referrals"],
        icon: iconSettings(),
        desc: "Store info, money services, billing and referrals.",
      },
      // The store's department setup. Store-scoped: access.ts gates it
      // on day_close.read, so only people who can see retail books get
      // the link, and only store people: superadmin passes every
      // permission check but has no store.
      {
        to: "/account/departments", label: "Departments",
        roles: STORE_LOGIN_ROLES,
        icon: iconPriceBook(),
        desc: "Register numbers, types, tax and age limits.",
      },
      // Every category of the Monthly P&L, built in and the store's
      // own, with their sub-categories (owner, 2026-12-16); for someone
      // who may change that P&L. Retail's names are the Chart of
      // accounts' Expense categories (owner, 2026-12-30).
      {
        to: "/account/categories", label: "Categories",
        roles: STORE_LOGIN_ROLES,
        flag: MONEY_SERVICES_MODULE,
        icon: iconRollup(),
        desc: "Income and expense categories for your P&L.",
      },
      // Which line each register department's sales go to: only where
      // the register's day close is switched on. Its Custom fields and
      // Expense categories tabs (owner, 2026-12-29/30) are for every
      // Retail store, each for who holds its box.
      {
        to: "/account/chart-of-accounts", label: "Chart of accounts",
        roles: STORE_LOGIN_ROLES,
        flag: REGISTER_DAY_FLAG,
        orWith: {
          flag: "module_day_close",
          perms: ["custom_fields.update", "expense_categories.update", "expense_categories.delete"],
        },
        icon: iconAccounts(),
        desc: "What shows on the Daily book, In or Out.",
      },
      // The customer-facing screens the store runs: the TV rate board.
      {
        to: "/tv-display", label: "TV display",
        flag: TV_DISPLAY_FLAG,
        roles: STORE_LOGIN_ROLES,
        icon: iconDevice(),
        desc: "In-store rate board and pairing.",
      },
    ],
  },
  {
    // A store person's own pages. A platform login's last group is
    // System instead (below).
    title: "Account",
    roles: ["admin", "employee", "accountant"],
    icon: iconSettings(),
    items: [
      // The person's own Settings (Profile, Security) open from the
      // top-right user menu, not from here (owner, 2026-12-04). The
      // store's settings are Setup → Store settings.
      {
        to: "/account/notifications", label: "Notifications",
        icon: iconBell(),
        desc: "Choose which emails you receive.",
      },
      {
        to: "/account/activity", label: "My activity",
        icon: iconAudit(),
        desc: "Your recent actions on the account.",
      },
      {
        to: "/account/sessions", label: "Devices",
        icon: iconDevice(),
        desc: "Signed-in devices and sessions.",
      },
      {
        // Other stores' invites to this person (owner, 2026-12-04):
        // accept or decline. The bell links here too.
        to: "/invites", label: "Invites",
        icon: iconMail(),
        desc: "Invites to work at another store.",
      },
    ],
  },
  {
    // System: the platform's own pages, last in a platform login's
    // sidebar where a store person has Account (owner, 2026-12-07:
    // "account ka tab ha usko System kardo … audit log ko
    // announcements ko aur maintenance ko move kardo"; Tickets the
    // same day, "ticket … usko bhi system mein move karo"). The
    // person's own Devices page stays with them here.
    title: "System",
    roles: ["superadmin", "staff"],
    icon: iconSystem(),
    items: [
      // The platform's own people (owner, 2026-12-09: "system k ander
      // team ka bana do tab"): Team and Team roles are the page's two
      // tabs (TeamTabs). Someone with only Team roles lands on it.
      { to: "/superadmin/staff",         label: "Team",          alt: ["/superadmin/staff/roles"], also: ["/superadmin/staff/roles"], icon: iconShield(), desc: "Your team and what each role may do." },
      { to: "/superadmin/tickets",       label: "Tickets",       icon: iconSupport(),     desc: "Support tickets from stores." },
      { to: "/superadmin/audit-log",     label: "Audit log",     icon: iconAudit(),       desc: "Who did what on the platform." },
      { to: "/superadmin/announcements", label: "Announcements", icon: iconBanner(),      desc: "Banners and emails to stores." },
      { to: "/superadmin/maintenance",   label: "Maintenance",   icon: iconMaintenance(), desc: "Maintenance mode and its message." },
      // The P&L categories a store can start with, one list per kind
      // of business (owner, 2026-12-18).
      { to: "/superadmin/category-templates", label: "Starting categories", icon: iconRollup(), desc: "P&L categories a store can start with." },
      // The Daily book lines a store can start with, basic to advanced
      // (owner, 2026-12-22).
      { to: "/superadmin/starter-lines", label: "Starting fields", icon: iconRollup(), desc: "Ready-made Daily book fields for retail stores." },
      // The products every store shares, by UPC (owner, 2026-12-25).
      { to: "/superadmin/products", label: "Products", icon: iconPriceBook(), desc: "Names and sizes every store's scan fills in." },
      { to: "/superadmin/banks", label: "Banks", icon: iconBank(), desc: "Banks a store can pick, with their rules." },
      { to: "/account/sessions",         label: "Devices",       icon: iconDevice(),      desc: "Signed-in devices and sessions." },
    ],
  },
  {
    // Only while a superadmin is signed in AS this store (owner,
    // 2026-11-20: "developer tab store k andar … tab hi dikhe jab
    // super admin … impersonate ho k login kare"): every file the
    // register sent and why one did not import, to debug the store
    // from inside it. The store's own people never see it, and the
    // server refuses its routes to them (api/Modules/Developer).
    title: "Developer",
    roles: ["admin", "employee"],
    icon: iconCode(),
    to: "/developer/files",
    items: [],
    impersonation: true,
  },
];

// ── Workspaces ───────────────────────────────────────────────
// Check cashing is a separate app inside DineroBook (owner,
// 2026-11-09): a store that has it gets a "Back office | Check
// cashing" switch in the top bar, and in check cashing view the
// whole sidebar is CHECK_NAV instead of NAV. The URL decides the
// view: every page under /check-cashing is check cashing; the
// person's own pages (profile, sessions, support) keep whichever
// view they came from. Shown only where the store's `check_desk`
// switch is on (api/Modules/CheckCashing). The back office's MSB
// group carries ONE link into it ("Check cashing", owner
// 2026-11-19); none of the app's own pages ever join NAV.
export type Workspace = "backoffice" | "checks";

export const CHECK_NAV: NavGroup[] = [
  {
    title: "Cash a check",
    icon: iconCheckCashing(),
    to: CHECK_HOME,
    end: true,
    flag: CHECK_DESK_FLAG,
    items: [],
  },
  {
    title: "Checks",
    icon: iconReceipt(),
    to: "/check-cashing/checks",
    flag: CHECK_DESK_FLAG,
    items: [],
  },
  {
    title: "Customers",
    icon: iconCustomers(),
    to: "/check-cashing/customers",
    flag: CHECK_DESK_FLAG,
    items: [],
  },
  {
    title: "Companies",
    icon: iconReceipt(),
    to: "/check-cashing/companies",
    flag: CHECK_DESK_FLAG,
    items: [],
  },
  {
    title: "Bad checks",
    icon: iconReturnChecks(),
    to: "/check-cashing/bad-checks",
    flag: CHECK_DESK_FLAG,
    items: [],
  },
  {
    title: "Compliance",
    icon: iconAudit(),
    to: "/check-cashing/compliance",
    flag: CHECK_DESK_FLAG,
    items: [],
  },
  {
    title: "Settings",
    icon: iconShield(),
    to: CHECK_SETTINGS,
    flag: CHECK_DESK_FLAG,
    items: [],
  },
  {
    // A tab of Settings; on the menu only for a cashier, who has no
    // Settings but must see whether the scanner is connected.
    title: "Devices",
    icon: iconDevice(),
    to: CHECK_DEVICES,
    hiddenWith: "check_cashing_manage.update",
    flag: CHECK_DESK_FLAG,
    items: [],
  },
];

// Pages that belong to the person, not to either app: they keep
// the view the person was in.
const PERSONAL_PREFIXES = [
  "/account", "/settings/profile", "/settings/security", "/invites",
];

/** Which app a URL belongs to; `null` for the person's own pages. */
export function workspaceForPath(path: string): Workspace | null {
  const under = (p: string) => path === p || path.startsWith(`${p}/`);
  if (under(CHECK_HOME)) return "checks";
  if (PERSONAL_PREFIXES.some(under)) return null;
  return "backoffice";
}

export const SUPPORT_LINK: NavItem = {
  to: "/account/tickets", label: "Support", icon: iconSupport(),
};

// Filter NAV down to the groups + items that the current role
// can see. A group is dropped entirely if its `roles` excludes
// this user OR if every item gets filtered out (so we don't
// render an empty icon-only button) — UNLESS it's a direct-link
// group (`to` set), which is a destination in its own right and
// legitimately carries no sub-items.
export function filterNavForRole(
  role: string,
  permissions: string[] = [],
  // Module flags ON for this store (from /auth/session-status
  // `features`). `undefined` = not loaded yet → show everything,
  // matching the shell's no-flash-while-loading posture for the
  // store gate. Superadmin always sees every module.
  features?: string[],
  // Which app's sidebar: the back office (NAV) or check cashing
  // (CHECK_NAV). See "Workspaces" above.
  workspace: Workspace = "backoffice",
  // A superadmin is signed in AS this person (`session-status.
  // impersonation`): only then does a group marked `impersonation`
  // (Developer) show. Off by default, so a caller that does not
  // know never shows it.
  impersonating = false,
): NavGroup[] {
  // Permission comes from the route table (lib/access.ts) — the same
  // answer the router guard and every link primitive give — so a
  // nav entry can never point at a page that bounces.
  const identity = { role, permissions };
  const hasModule = (f: string) =>
    role === "superadmin" || features === undefined || features.includes(f);
  const visible = (i: NavItem) => {
    if (i.roles && !i.roles.includes(role)) return false;
    if (!canAccessWith(identity, i.to)) return false;
    if (i.flag && !hasModule(i.flag)
      && !(i.orWith && hasModule(i.orWith.flag)
        && i.orWith.perms.some((p) => permissions.includes(p)))) return false;
    if (i.hiddenWith && permissions.includes(i.hiddenWith)) return false;
    return true;
  };
  // A direct-link group is a destination of its own, so it passes
  // the same checks an item does.
  const linkVisible = (g: NavGroup) =>
    !!g.to && canAccessWith(identity, g.to) && (!g.flag || hasModule(g.flag));
  return (workspace === "checks" ? CHECK_NAV : NAV)
    .filter((g) => !g.roles || g.roles.includes(role))
    .filter((g) => !g.hiddenWith || role === "superadmin" || !permissions.includes(g.hiddenWith))
    .filter((g) => !g.impersonation || impersonating)
    // An item whose page is closed to this person but one of whose
    // tabs is open points at that tab instead (`alt`).
    .map((g) => ({ ...g, items: g.items.map((i) => toOpenTab(i, identity)).filter(visible) }))
    .filter((g) => g.items.length > 0 || linkVisible(g));
}

function toOpenTab(item: NavItem, identity: { role: string; permissions: string[] }): NavItem {
  if (!item.alt || canAccessWith(identity, item.to)) return item;
  const open = item.alt.find((p) => canAccessWith(identity, p));
  return open ? { ...item, to: open } : item;
}

export interface NavCrumb {
  label: string;
  to?: string;
}

/** Where `path` sits in the sidebar: the section (linked to its
 *  hub, or to its page for a direct-link section) and the sidebar
 *  item whose route is the longest prefix of `path`. `[]` when no
 *  sidebar entry covers it. This is what `<PageCrumbs>` shows above
 *  every page title, so a page is called the same thing in the
 *  sidebar, in the trail and in its own title. */
export function navTrail(path: string, groups: NavGroup[]): NavCrumb[] {
  const covers = (to: string) => {
    const base = to.split("?")[0];
    return path === base || path.startsWith(`${base}/`);
  };
  let best: { group: NavGroup; item?: NavItem; len: number } | null = null;
  for (const group of groups) {
    if (group.to && covers(group.to)) {
      const len = group.to.split("?")[0].length;
      if (!best || len > best.len) best = { group, len };
    }
    for (const item of group.items) {
      for (const to of [item.to, ...(item.also ?? [])]) {
        if (!covers(to)) continue;
        const len = to.split("?")[0].length;
        if (!best || len > best.len) best = { group, item, len };
      }
    }
  }
  if (!best) return [];
  const { group, item } = best;
  if (!item) return [{ label: group.title, to: group.to }];
  return [
    { label: group.title, to: `/hub/${sectionSlug(group.title)}` },
    { label: item.label, to: item.to },
  ];
}

// Inline stroke SVGs per CLAUDE.md design system: stroke-width 2,
// round caps, currentColor, no fill. Match the legacy sidebar's
// look so the SPA + Jinja site feel like one product during the
// migration.

function iconDashboard() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="3" y="3" width="7" height="9" />
      <rect x="14" y="3" width="7" height="5" />
      <rect x="14" y="12" width="7" height="9" />
      <rect x="3" y="16" width="7" height="5" />
    </svg>
  );
}
function iconTransfers() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M17 4l3 3-3 3" />
      <path d="M20 7H8" />
      <path d="M7 20l-3-3 3-3" />
      <path d="M4 17h12" />
    </svg>
  );
}
function iconCustomers() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <circle cx="9"  cy="8" r="3.5" />
      <path d="M3 20c1.5-3 4-4.5 6-4.5s4.5 1.5 6 4.5" />
      <circle cx="17" cy="9" r="2.5" />
      <path d="M14 19.5c.7-1.7 2-2.7 3-2.7s2.3 1 3 2.7" />
    </svg>
  );
}
function iconDaily() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="3" y="5" width="18" height="16" rx="2" />
      <path d="M3 9h18" />
      <path d="M8 3v4" />
      <path d="M16 3v4" />
    </svg>
  );
}
function iconReports() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M4 19V5" />
      <path d="M4 19h16" />
      <path d="M8 15v-4" />
      <path d="M12 15V8" />
      <path d="M16 15v-6" />
    </svg>
  );
}
function iconBatches() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M3 5h18" />
      <path d="M3 12h18" />
      <path d="M3 19h18" />
    </svg>
  );
}
function iconBank() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M3 10l9-6 9 6" />
      <path d="M5 10v8" />
      <path d="M9 10v8" />
      <path d="M15 10v8" />
      <path d="M19 10v8" />
      <path d="M3 20h18" />
    </svg>
  );
}
function iconRules() {
  // A branching arrow: "if this, then that".
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <circle cx="6" cy="6" r="2.5" />
      <circle cx="6" cy="18" r="2.5" />
      <circle cx="18" cy="12" r="2.5" />
      <path d="M8.5 6h4a3 3 0 0 1 3 3v3" />
      <path d="M8.5 18h4a3 3 0 0 0 3-3v-3" />
    </svg>
  );
}
function iconCheckCashing() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="2" y="6" width="20" height="12" rx="2" />
      <path d="M6 10h8" />
      <path d="M6 14h5" />
      <path d="M15 14h3" />
    </svg>
  );
}

function iconReturnChecks() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="3" y="6" width="18" height="12" rx="2" />
      <path d="M7 10h6" />
      <path d="M7 14h4" />
      <path d="M17 9l3 3-3 3" />
    </svg>
  );
}
function iconRollup() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M4 4v16h16" />
      <path d="M8 16l3-4 3 2 4-6" />
    </svg>
  );
}
function iconPlatform() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="3"  y="3"  width="7" height="7" rx="1.5" />
      <rect x="14" y="3"  width="7" height="7" rx="1.5" />
      <rect x="3"  y="14" width="7" height="7" rx="1.5" />
      <rect x="14" y="14" width="7" height="7" rx="1.5" />
    </svg>
  );
}
function iconAudit() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <path d="M14 2v6h6" />
      <path d="M9 13h6" />
      <path d="M9 17h4" />
    </svg>
  );
}
function iconDownload() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
      <path d="M7 10l5 5 5-5" />
      <path d="M12 15V3" />
    </svg>
  );
}
function iconBanner() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M3 11l18-5v12l-18-5z" />
      <path d="M11.6 16.8a3 3 0 1 1-5.8-1.6" />
    </svg>
  );
}
function iconBell() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" />
      <path d="M13.7 21a2 2 0 0 1-3.4 0" />
    </svg>
  );
}
function iconDevice() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="2" y="4" width="20" height="14" rx="2" />
      <path d="M8 21h8" />
      <path d="M12 18v3" />
    </svg>
  );
}

function iconMail() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="2" y="4" width="20" height="16" rx="2" />
      <path d="m22 7-10 6L2 7" />
    </svg>
  );
}

function iconCode() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <polyline points="16 18 22 12 16 6" />
      <polyline points="8 6 2 12 8 18" />
    </svg>
  );
}

function iconSettings() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.6 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.6a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09A1.65 1.65 0 0 0 15 4.6a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.36.16.66.43.85.78.19.34.31.74.32 1.13V12c0 .39-.12.79-.32 1.13-.19.34-.49.61-.85.78z" />
    </svg>
  );
}

// A server stack: the platform itself.
function iconSystem() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="2" y="3" width="20" height="8" rx="2" />
      <rect x="2" y="13" width="20" height="8" rx="2" />
      <path d="M6 7h.01" />
      <path d="M6 17h.01" />
    </svg>
  );
}
function iconMaintenance() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z" />
    </svg>
  );
}
function iconToggle() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="1" y="5" width="22" height="14" rx="7" />
      <circle cx="16" cy="12" r="3" />
    </svg>
  );
}
function iconShield() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
    </svg>
  );
}
function iconReceipt() {
  // A paper receipt: torn bottom edge + two lines of print.
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M5 3h14v18l-2.3-1.6L14.4 21l-2.4-1.6L9.6 21l-2.3-1.6L5 21z" />
      <path d="M9 8h6" />
      <path d="M9 12h6" />
    </svg>
  );
}
function iconAccounts() {
  // Two sources joining one line: a department put on a book line.
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <circle cx="5" cy="6" r="2" />
      <circle cx="5" cy="18" r="2" />
      <path d="M7 6h4a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3H7" />
      <path d="M14 12h6" />
      <path d="M17.5 9.5 20 12l-2.5 2.5" />
    </svg>
  );
}

function iconFuel() {
  // A fuel pump: the body, its window, and the hose to the nozzle.
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M4 21V5a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v16" />
      <path d="M3 21h12" />
      <path d="M7 7h4v3H7z" />
      <path d="M14 10h2a2 2 0 0 1 2 2v5a1.5 1.5 0 0 0 3 0V9l-3-3" />
    </svg>
  );
}

function iconRegister() {
  // A cash register / till: drawer base + keypad top.
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="3" y="13" width="18" height="7" rx="1" />
      <path d="M6 13V8a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v5" />
      <path d="M12 7V4" />
      <path d="M9 4h6" />
      <path d="M7 17h4" />
      <path d="M16 17h1" />
    </svg>
  );
}
function iconInvoice() {
  // A receipt with a ragged bottom edge — the paper invoice.
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M5 3h14v18l-2.5-1.5L14 21l-2-1.5L10 21l-2.5-1.5L5 21z" />
      <path d="M9 8h6" />
      <path d="M9 12h6" />
    </svg>
  );
}
function iconPriceBook() {
  // A price tag with bars — items + prices.
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M20.6 13.4L11 3H4v7l9.6 10.4a2 2 0 0 0 2.8 0l4.2-4.2a2 2 0 0 0 0-2.8z" />
      <path d="M7.5 6.5h.01" />
    </svg>
  );
}

function iconSupport() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <circle cx="12" cy="12" r="10" />
      <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" />
      <path d="M12 17h.01" />
    </svg>
  );
}
function iconClock() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <circle cx="12" cy="12" r="10" />
      <polyline points="12 6 12 12 16 14" />
    </svg>
  );
}

function iconCalendarStar() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="3" y="5" width="18" height="16" rx="2" />
      <path d="M3 9h18" />
      <path d="M8 3v4" />
      <path d="M16 3v4" />
      <polyline points="9 14 12 17 16 13" />
    </svg>
  );
}

// Briefcase — universal HR / employer / payroll glyph.  Distinct
// from iconCustomers (two-person group) so the slim sidebar reads
// cleanly.
function iconHR() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="2" y="7" width="20" height="13" rx="2" />
      <path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
      <path d="M2 13h20" />
    </svg>
  );
}
