import { canAccessWith } from "../lib/access";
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
//   owner     — Owner Dashboard + Owner umbrella + Account. No
//               Finance — those are per-store surfaces the owner
//               reaches via the per-store drill-down inside the
//               Owner section.
//   superadmin — Platform + every other surface for support.
//
// A store's own work is split by business (owner, 2026-11-19): MSB
// (money services: the MSB daily book, transfers, returned checks,
// check cashing, their reports) and Retail (convenience store / gas
// station: the store daily book, register tickets, lottery, price
// book, purchases, store reports). Each group shows only what the
// store has switched on, and vanishes when nothing in it is.
//
// The Dashboard target depends on role: store users land on
// /dashboard, owners on /owner/dashboard, superadmin on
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

// The store's check cashing switch, and the flag an owner signed in
// without a store gets once any of their stores has it on (the report
// only: the desk needs a store). See "Workspaces" below.
export const CHECK_DESK_FLAG = "check_desk";
// The register's day close on the daily book (opt-in per store): the
// Chart of accounts page shows only where it is on.
export const REGISTER_DAY_FLAG = "register_day_book";
// The fuel book (opt-in per store while it is built).
export const FUEL_FLAG = "fuel_book";
export const OWNER_CHECK_REPORT_FLAG = "check_desk_report";
// The check cashing app's home: every page under it is that app.
export const CHECK_HOME = "/check-cashing";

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
    title: "Dashboard",
    roles: ["owner"],
    icon: iconDashboard(),
    to: "/owner/dashboard",
    items: [],
  },
  {
    // A direct link, like the store and owner Dashboards.
    title: "Dashboard",
    roles: ["superadmin", "staff"],
    icon: iconDashboard(),
    to: "/superadmin/dashboard",
    items: [],
  },
  {
    // MSB — everything the store does as a money services business:
    // the MSB daily book, money transfers (module_money_services:
    // transfers, the sender directory, ACH batches), returned checks
    // and check cashing (their own switches: plenty of c-stores cash
    // checks without sending transfers), and the MSB reports.
    // Store items carry roles: superadmin is the platform operator,
    // not a store, so store modules stay off their nav (they can
    // still reach any route directly for support).
    title: "MSB",
    icon: iconTransfers(),
    items: [
      {
        to: "/daily", label: "MSB daily book",
        roles: ["admin", "employee"],
        icon: iconDaily(),
        desc: "MSB cash ledger and daily close-out.",
      },
      {
        to: "/transfers", label: "Transfers",
        flag: "module_money_services",
        roles: ["admin", "employee"],
        icon: iconTransfers(),
        desc: "Log and review money transfers.",
      },
      {
        to: "/customers", label: "Customers",
        flag: "module_money_services",
        roles: ["admin", "employee"],
        icon: iconCustomers(),
        desc: "Sender and recipient records.",
      },
      {
        to: "/batches", label: "ACH batches",
        flag: "module_money_services",
        roles: ["admin"],
        icon: iconBatches(),
        desc: "Group transfers into ACH runs.",
      },
      {
        to: "/return-checks", label: "Returned checks",
        flag: "module_check_cashing",
        roles: ["admin", "employee"],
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
        roles: ["admin", "employee"],
        icon: iconCheckCashing(),
        desc: "Open the check cashing app.",
      },
      {
        // Each business carries its own reports (owner, 2026-11-19).
        // The accountant sees this one too: it is their landing page.
        to: "/reports", label: "MSB reports",
        roles: ["admin", "accountant"],
        icon: iconReports(),
        desc: "Money-services analytics and exports.",
      },
      {
        // The check cashing counter, view only and on any device (the
        // desk itself is the separate app above).
        to: "/reports/check-cashing", label: "Check cashing report",
        flag: CHECK_DESK_FLAG,
        roles: ["admin"],
        icon: iconCheckCashing(),
        desc: "Checks cashed, fees and bad checks.",
      },
    ],
  },
  {
    // Retail — the convenience store / gas station back office:
    // register closes, tickets, lottery, the price book and vendor
    // invoices, and the store reports. Every item rides a retail
    // module switch, so a pure money-services store never sees it.
    title: "Retail",
    icon: iconRegister(),
    items: [
      {
        // On screen simply "Daily book" (owner, 2026-11-23); the MSB
        // group's book stays "MSB daily book", so the two never share
        // a name.
        to: "/store-book", label: "Daily book",
        roles: ["admin", "employee"],
        flag: "module_day_close",
        icon: iconRegister(),
        desc: "Sales, tenders, deposits, and the day's over/short.",
      },
      {
        // Gallons by grade: sold (the register), delivered and the
        // closing stick (typed), the book inventory and over / short.
        to: "/fuel", label: "Fuel",
        roles: ["admin", "employee"],
        flag: FUEL_FLAG,
        icon: iconFuel(),
        desc: "Gallons sold, delivered and in the tanks.",
      },
      {
        // Ticket-level detail from the register. Same flag + read
        // right as the store daily book it belongs beside — a
        // cashier looking up a customer's ticket needs no more.
        to: "/transactions", label: "Transactions",
        roles: ["admin", "employee"],
        flag: "module_day_close",
        icon: iconReceipt(),
        desc: "Every register ticket, item by item.",
      },
      {
        to: "/lottery", label: "Lottery",
        roles: ["admin", "employee"],
        flag: "module_lottery",
        icon: iconLottery(),
        desc: "Games, packs, and day-close counts.",
      },
      {
        to: "/price-book", label: "Price book",
        roles: ["admin", "employee"],
        flag: "module_price_book",
        icon: iconPriceBook(),
        desc: "Items, prices, and vendors.",
      },
      {
        to: "/purchase-invoices", label: "Purchases",
        roles: ["admin"],
        flag: "module_price_book",
        icon: iconInvoice(),
        desc: "Vendor invoices and costs.",
      },
      {
        to: "/store-reports", label: "Store reports",
        roles: ["admin", "accountant"],
        flag: "module_day_close",
        icon: iconReports(),
        desc: "Back-office reports for the storefront.",
      },
    ],
  },
  {
    // The owner's stores (owner, 2026-12-03: one structure for every
    // role: Dashboard, the work, People, Money, Reports, Setup,
    // Account). The platform's version of this group is Customers.
    title: "Stores",
    roles: ["owner"],
    icon: iconOwner(),
    items: [
      { to: "/owner/locations", label: "All stores",      icon: iconOwner(),  desc: "Stores under your umbrella." },
      { to: "/owner/connect",   label: "Connect a store", icon: iconBanner(), desc: "Link a store via invite code." },
    ],
  },
  {
    // The platform's work: the stores it serves and what they ask.
    // A page with parts of its own shows them as route tabs (Stores,
    // Billing, Staff), never as a second sidebar item. Platform staff
    // and the tickets-only support login see the items their
    // permissions open (lib/access.ts `sa_<area>.read`);
    // filterNavForRole drops the rest.
    title: "Customers",
    roles: ["superadmin", "staff", "support"],
    icon: iconPlatform(),
    items: [
      { to: "/superadmin/stores",  label: "Stores",  alt: ["/superadmin/setup-progress"], icon: iconPlatform(), desc: "Every store, and which are stuck in setup." },
      { to: "/superadmin/tickets", label: "Tickets", icon: iconSupport(),  desc: "Support tickets from stores." },
    ],
  },
  {
    // People: who signs in and what each may do, the same group for
    // every role (owner, 2026-12-03: People and permissions sat in a
    // different place for each role). A store: its employees, their
    // roles and the time clock. An owner: users across their stores
    // and the roles there. The platform: every login, its staff and
    // the default store roles. Each item names the roles it is for;
    // filterNavForRole drops the rest, and the group when nothing is
    // left.
    title: "People",
    icon: iconHR(),
    items: [
      {
        to: "/employees", label: "Employees",
        roles: ["admin"],
        icon: iconCustomers(),
        desc: "Profile, payroll, and login for everyone here.",
      },
      {
        to: "/team/roles", label: "Roles & access",
        roles: ["admin"],
        icon: iconShield(),
        desc: "Roles, and what each one can do.",
      },
      {
        to: "/timeclock", label: "Time clock",
        roles: ["admin", "employee"],
        icon: iconClock(),
        desc: "Clock in and out of shifts.",
      },
      {
        to: "/admin/timeclock", label: "Payroll",
        roles: ["admin"],
        icon: iconReports(),
        desc: "Shift history and hours worked.",
      },
      {
        to: "/admin/timeclock/schedule", label: "Schedule",
        roles: ["admin"],
        icon: iconCalendarStar(),
        desc: "Plan upcoming employee shifts.",
      },
      {
        to: "/admin/timeclock/credentials", label: "Punch credentials",
        roles: ["admin"],
        icon: iconClock(),
        desc: "PINs employees use to punch.",
      },
      { to: "/owner/users",            label: "Users",              roles: ["owner"], icon: iconCustomers(), desc: "People across all your stores." },
      { to: "/owner/bulk-add-user",    label: "Add user to stores", roles: ["owner"], icon: iconOwner(),     desc: "Add one user to many stores." },
      { to: "/owner/bulk-permissions", label: "Store roles",        roles: ["owner"], icon: iconShield(),    desc: "Set roles across all your stores." },
      { to: "/superadmin/users",       label: "Users",              roles: ["superadmin", "staff"], icon: iconCustomers(), desc: "Every login on the platform." },
      { to: "/superadmin/staff",       label: "Staff",              roles: ["superadmin", "staff"], alt: ["/superadmin/staff/roles"], icon: iconShield(), desc: "Your team and what each may do." },
      { to: "/superadmin/permissions", label: "Default permissions", roles: ["superadmin", "staff"], icon: iconShield(),   desc: "What each store role may do, for new stores." },
    ],
  },
  {
    // Money: the bank and billing, for every role that has either.
    title: "Money",
    icon: iconBank(),
    items: [
      { to: "/bank",               label: "Bank accounts",     roles: ["admin"], icon: iconBank(),    desc: "Connect and reconcile accounts." },
      { to: "/bank-transactions",  label: "Bank transactions", roles: ["admin"], icon: iconBank(),    desc: "Categorize imported transactions." },
      { to: "/bank/rules",         label: "Bank rules",        roles: ["admin"], icon: iconRules(),   desc: "Auto-categorize and book transactions." },
      { to: "/owner/billing",      label: "Billing",           roles: ["owner"], icon: iconBilling(), desc: "Plans and costs for every store." },
      { to: "/superadmin/billing", label: "Billing",           roles: ["superadmin", "staff"], alt: ["/superadmin/discounts"], icon: iconBank(), desc: "Subscriptions, trials, deletions and discounts." },
    ],
  },
  {
    // Reports — the accountant's own menu. The MSB and store report
    // centers sit in their business's group (MSB / Retail); the
    // accountant has no dashboard (where admins open the monthly
    // P&L), so this menu carries it and the tax pack directly.
    title: "Reports",
    roles: ["accountant"],
    icon: iconReports(),
    items: [
      {
        to: "/monthly", label: "Monthly P&L",
        roles: ["accountant"],
        icon: iconRollup(),
        desc: "Profit and loss, month by month.",
      },
      {
        to: "/admin/data-export", label: "Data export",
        roles: ["accountant"],
        icon: iconAudit(),
        desc: "Year-end tax pack and CSV downloads.",
      },
    ],
  },
  {
    // Owner Reports — the cross-store analytical surfaces lifted
    // out of the Owner group so the sidebar tells the same
    // "LOOK at what happened" vs "MOVE money / configure umbrella"
    // story it does for admins.
    title: "Reports",
    roles: ["owner"],
    icon: iconReports(),
    items: [
      { to: "/owner/pl-rollup",  label: "P&L rollup", icon: iconRollup(),  desc: "Combined P&L for all stores." },
      { to: "/owner/reports", label: "Cross-store reports",    icon: iconReports(), desc: "Cross-store analytics." },
      { to: "/owner/reports/check-cashing", label: "Check cashing report", flag: OWNER_CHECK_REPORT_FLAG, icon: iconCheckCashing(), desc: "Checks cashed, fees and bad checks." },
      { to: "/owner/activity",              label: "Activity stream",       icon: iconReports(),   desc: "Recent actions across stores." },
    ],
  },
  {
    title: "Reports",
    roles: ["superadmin", "staff"],
    icon: iconReports(),
    items: [
      { to: "/superadmin/reports",       label: "Platform reports", icon: iconReports(), desc: "Platform BI and drilldowns." },
      { to: "/superadmin/audit-log",     label: "Audit log",     icon: iconAudit(),     desc: "Who did what on the platform." },
      { to: "/superadmin/email-log",     label: "Email log",     icon: iconBell(),      desc: "Outbound email delivery." },
      { to: "/superadmin/health",        label: "System health", icon: iconHealth(),    desc: "Database, Stripe, email and server checks." },
    ],
  },
  {
    // Setup: how the business is set up, apart from the person's own
    // Account. A store's departments, chart of accounts and customer
    // screens; an owner's shared defaults; the platform's settings
    // for every store.
    title: "Setup",
    // Sliders, so it never looks like Account's gear beside it.
    icon: iconToggle(),
    items: [
      // The store's own settings: store info, money services, billing,
      // referrals — the tabs of one page. Someone who may open only
      // some of them lands on the first they may open (`alt`).
      {
        to: "/settings/general", label: "Store settings",
        roles: ["admin", "employee"],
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
        roles: ["admin", "employee"],
        icon: iconPriceBook(),
        desc: "Register numbers, types, tax and age limits.",
      },
      // Which line each register department's sales go to. Only where
      // the register's day close is switched on, and only for someone
      // who may edit the book.
      {
        to: "/account/chart-of-accounts", label: "Chart of accounts",
        roles: ["admin"],
        flag: REGISTER_DAY_FLAG,
        icon: iconAccounts(),
        desc: "Which register figure fills which daily book line.",
      },
      // The customer-facing screens the store runs: the TV rate board.
      {
        to: "/tv-display", label: "TV display",
        roles: ["admin"],
        icon: iconDevice(),
        desc: "In-store rate board and pairing.",
      },
      { to: "/owner/cross-store-defaults",      label: "Cross-store defaults", roles: ["owner"], icon: iconRollup(),   desc: "Shared settings for every store." },
      { to: "/owner/settings",                  label: "Owner settings",       roles: ["owner"], icon: iconSettings(), desc: "Your owner account preferences." },
      { to: "/superadmin/announcements",        label: "Announcements",  roles: ["superadmin", "staff"], icon: iconBanner(),      desc: "Banners and emails to stores." },
      { to: "/superadmin/feature-flags",        label: "Feature flags",  roles: ["superadmin", "staff"], icon: iconToggle(),      desc: "Modules on or off, for all or one store." },
      { to: "/superadmin/bank-rule-templates",  label: "Rule templates", roles: ["superadmin", "staff"], icon: iconRules(),       desc: "Bank rules every store can use." },
      { to: "/superadmin/maintenance",          label: "Maintenance",    roles: ["superadmin", "staff"], icon: iconMaintenance(), desc: "Maintenance mode and its message." },
    ],
  },
  {
    title: "Account",
    icon: iconSettings(),
    items: [
      // Single "Settings" entry that lands on /settings (which
      // redirects to /settings/profile, the first tab).  Visible
      // to every authed role — owners + employees + admins all
      // have a Profile tab.  Used to be two items here (admin-only
      // "Settings" → /settings, everyone "Profile" → /settings/profile);
      // collapsed into one when Profile became a Settings tab.
      // The person's own settings (Profile, Security). The store's
      // settings are Setup → Store settings (owner, 2026-12-03:
      // Account is the person's own pages only).
      {
        to: "/settings/profile", label: "Settings",
        also: ["/settings/security"],
        icon: iconSettings(),
        desc: "Your profile, language, theme and password.",
      },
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
    to: "/check-cashing/settings",
    flag: CHECK_DESK_FLAG,
    items: [],
  },
];

// Pages that belong to the person, not to either app: they keep
// the view the person was in.
const PERSONAL_PREFIXES = [
  "/account", "/settings/profile", "/settings/security",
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
    if (i.flag && !hasModule(i.flag)) return false;
    return true;
  };
  // A direct-link group is a destination of its own, so it passes
  // the same checks an item does.
  const linkVisible = (g: NavGroup) =>
    !!g.to && canAccessWith(identity, g.to) && (!g.flag || hasModule(g.flag));
  return (workspace === "checks" ? CHECK_NAV : NAV)
    .filter((g) => !g.roles || g.roles.includes(role))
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
function iconOwner() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <circle cx="9" cy="6" r="3" />
      <path d="M3 21v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2" />
      <path d="M16 3l2 2 4-4" />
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
function iconBilling() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <rect x="2" y="5" width="20" height="14" rx="2" />
      <path d="M2 10h20" />
      <path d="M6 15h4" />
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
function iconHealth() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M22 12h-4l-3 9L9 3l-3 9H2" />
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
  // A price tag with a barcode — items + prices.
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M20.6 13.4L11 3H4v7l9.6 10.4a2 2 0 0 0 2.8 0l4.2-4.2a2 2 0 0 0 0-2.8z" />
      <path d="M7.5 6.5h.01" />
    </svg>
  );
}
function iconLottery() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round">
      <path d="M3 9V7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2a2 2 0 0 0 0 6v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-6z" />
      <path d="M13 5v2" />
      <path d="M13 11v2" />
      <path d="M13 17v2" />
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
// from iconOwner (single person with check) + iconCustomers
// (two-person group) so the slim sidebar reads cleanly.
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
