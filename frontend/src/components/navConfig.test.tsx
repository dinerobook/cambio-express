import { describe, it, expect } from "vitest";

import {
  CHECK_DESK_FLAG, CHECK_HOME, filterNavForRole, navTrail, sectionSlug, SUPPORT_LINK,
} from "./navConfig";
import { canAccessWith } from "../lib/access";
import { TEST_ADMIN } from "../test/setup";

describe("sectionSlug", () => {
  it("lowercases and hyphenates", () => {
    expect(sectionSlug("Daily")).toBe("daily");
    expect(sectionSlug("Sub Department")).toBe("sub-department");
  });

  it("strips leading/trailing separators and collapses runs", () => {
    expect(sectionSlug("  Reports & P&L  ")).toBe("reports-p-l");
  });
});

describe("filterNavForRole → section-hub resolution", () => {
  // The /hub/:key route resolves a section by matching sectionSlug on
  // the current role's filtered groups. That only works if the slugs
  // are unique per role — this is the guard against a future rename
  // that collides two sections and makes a hub ambiguous.
  for (const role of ["admin", "employee", "superadmin"]) {
    it(`produces unique section slugs for ${role}`, () => {
      const groups = filterNavForRole(role, []);
      const slugs = groups.map((g) => sectionSlug(g.title));
      expect(new Set(slugs).size).toBe(slugs.length);
    });

    it(`drops empty groups for ${role} (no blank hubs)`, () => {
      const groups = filterNavForRole(role, []);
      // Every surviving group is either a real menu (has items) or a
      // direct-link group (has `to`, e.g. Dashboard).
      // What we never want is a group with neither — a blank hub.
      for (const g of groups) {
        expect(g.items.length > 0 || !!g.to).toBe(true);
      }
    });
  }

  it("Developer shows only while a superadmin is signed in as the store", () => {
    // Owner, 2026-11-20: a store tab, seen only on an impersonation.
    const titles = (role: string, impersonating?: boolean) =>
      filterNavForRole(role, [], undefined, "backoffice", impersonating)
        .map((g) => g.title);
    for (const role of ["admin", "employee", "superadmin", "accountant"]) {
      expect(titles(role)).not.toContain("Developer");
    }
    const dev = filterNavForRole("admin", [], undefined, "backoffice", true)
      .find((g) => g.title === "Developer");
    expect(dev?.to).toBe("/developer/files");
    expect(titles("employee", true)).toContain("Developer");
    // The check cashing view: no.
    expect(filterNavForRole("admin", [], undefined, "checks", true).map((g) => g.title))
      .not.toContain("Developer");
    // Its trail reads "Developer / <file>" on the file page.
    const trail = navTrail("/developer/files/7",
      filterNavForRole("admin", [], undefined, "backoffice", true));
    expect(trail.map((c) => c.label)).toEqual(["Developer"]);
  });

  it("each business carries its own reports", () => {
    // Owner, 2026-11-19: MSB reports sit in MSB, Store reports in
    // Retail (sidebar option 2).
    const groups = filterNavForRole(
      "admin", ["reports.read", "check_cashing.read", "check_cashing_checks.read", "dashboard_overview.read"],
      ["module_day_close", "module_money_services", CHECK_DESK_FLAG],
    );
    const items = (title: string) =>
      groups.find((g) => g.title === title)?.items.map((i) => i.label);
    expect(items("MSB")).toEqual(
      expect.arrayContaining(["MSB reports", "Check cashing report"]),
    );
    expect(items("Retail")).toContain("Store reports");
    // Store reports is flag-gated — an MSB-profile store (no
    // module_day_close) sees only the MSB center.
    const msbOnly = filterNavForRole("admin", ["reports.read"], []);
    expect(msbOnly.flatMap((g) => g.items.map((i) => i.label)))
      .not.toContain("Store reports");
  });

  // Owner, 2026-12-30: "jis k pass role k ander permission hongi usko
  // dikhenga". Each row is a case of api/Modules/Dashboard/SCENARIOS.md.
  const reportsOf = (role: string, perms: string[], features?: string[]) =>
    filterNavForRole(role, perms, features)
      .find((g) => g.title === "Reports")?.items.map((i) => i.label);

  it("Reports is there for whoever holds its pages' boxes, the Admin too", () => {
    const msb = ["module_money_services"];
    for (const role of ["admin", "employee"]) {
      for (const dash of [[], ["dashboard.read"], ["dashboard.read", "dashboard_overview.read"]]) {
        expect(reportsOf(role, [...dash, "monthly.read", "reports.read"], msb))
          .toEqual(["Monthly P&L", "Data export", "Audit log"]);
        expect(reportsOf(role, [...dash, "monthly.read"], msb)).toEqual(["Monthly P&L"]);
        expect(reportsOf(role, [...dash, "reports.read"], msb)).toEqual(["Data export", "Audit log"]);
        expect(reportsOf(role, dash, msb)).toBeUndefined();
      }
    }
  });

  it("the Monthly P&L goes and comes back with money services", () => {
    const perms = ["monthly.read", "retail_pl.read", "reports.read", "dashboard_overview.read"];
    const retail = ["module_day_close", "module_price_book"];
    expect(reportsOf("admin", perms, retail)).toEqual(["Data export", "Audit log"]);
    expect(reportsOf("admin", perms, [...retail, "module_money_services"]))
      .toEqual(["Monthly P&L", "Data export", "Audit log"]);
    // The Retail P&L has a box of its own and never leaves with it.
    for (const features of [retail, [...retail, "module_money_services"]]) {
      expect(filterNavForRole("admin", perms, features)
        .find((g) => g.title === "Retail")?.items.map((i) => i.label)).toContain("Retail P&L");
    }
  });

  it("Money links the rules page so it is reachable from the nav", () => {
    const money = filterNavForRole("admin", ["bank_sync.read"])
      .find((g) => g.title === "Money");
    expect(money!.items.map((i) => i.to))
      .toEqual(["/bank", "/bank-transactions", "/bank/rules"]);
  });

  it("every role gets its groups in one order", () => {
    // Owner, 2026-12-03: People, permissions and stores sat in a
    // different place for each role. One order now: Dashboard, the
    // work, People, Money, Reports, Setup, then Account for a store
    // person or System for a platform login (owner, 2026-12-07).
    const order = ["Dashboard", "MSB", "Retail", "Customers",
      "People", "Money", "Reports", "Setup", "Account", "System"];
    const titles = (role: string, perms: string[]) =>
      filterNavForRole(role, perms).map((g) => g.title);
    const inOrder = (t: string[]) =>
      expect(t.map((x) => order.indexOf(x))).toEqual([...t.map((x) => order.indexOf(x))].sort((a, b) => a - b));
    const admin = titles("admin", [
      "daily_book.read", "day_close.read", "users.read", "bank_sync.read",
      "settings.read", "reports.read", "dashboard.read",
      "dashboard_overview.read",
    ]);
    expect(admin).toEqual(["Dashboard", "MSB", "Retail", "People", "Money", "Reports", "Setup", "Account"]);
    // The platform has no People group (owner, 2026-12-09): store
    // logins are Customers → Users, the team is System → Team.
    expect(titles("superadmin", [])).toEqual(
      ["Dashboard", "Customers", "Money", "System"],
    );
    inOrder(titles("employee", ["daily_book.read", "day_close.read"]));
    inOrder(titles("accountant", ["reports.read"]));
  });

  it("a page that is a tab of another stays reachable from the sidebar", () => {
    // Team roles is a tab of Team: a staff role with only it gets the
    // Team item pointing at that tab, never no way in.
    const system = (perms: string[]) => filterNavForRole("staff", perms)
      .find((g) => g.title === "System")!.items.map((i) => [i.label, i.to]);
    expect(system(["sa_staff_roles.read"])).toContainEqual(["Team", "/superadmin/staff/roles"]);
    expect(system(["sa_staff.read", "sa_staff_roles.read"])).toContainEqual(["Team", "/superadmin/staff"]);
  });

  it("puts store logins above Stores in Customers and the team in System", () => {
    const sa = filterNavForRole("superadmin", []);
    expect(sa.find((g) => g.title === "Customers")!.items.map((i) => i.label))
      .toEqual(["Users", "Stores"]);
    expect(sa.find((g) => g.title === "System")!.items.map((i) => i.label)[0]).toBe("Team");
    // A staff login without store logins never sees Users.
    const staff = filterNavForRole("staff", ["sa_stores.read"]);
    expect(staff.find((g) => g.title === "Customers")!.items.map((i) => i.label))
      .toEqual(["Stores"]);
  });

  it("filing a ticket is a store person's; platform logins answer them", () => {
    for (const role of ["admin", "employee"]) {
      expect(canAccessWith(
        { role, permissions: ["support_tickets.read"] }, SUPPORT_LINK.to,
      )).toBe(true);
      // Support tickets is its own box (owner, 2026-12-02).
      expect(canAccessWith({ role, permissions: [] }, SUPPORT_LINK.to)).toBe(false);
    }
    for (const role of ["superadmin", "staff"]) {
      expect(canAccessWith({ role, permissions: [] }, SUPPORT_LINK.to)).toBe(false);
    }
    // The rest of /account stays open to everyone.
    expect(canAccessWith({ role: "staff", permissions: [] }, "/account/sessions")).toBe(true);
  });

  it("a platform login gets System, not Account; Settings is in the user menu", () => {
    // Owner, 2026-12-07: a platform login's Account became System and
    // took Tickets, Audit log, Announcements and Maintenance. My activity and
    // Notifications are a store person's (owner, 2026-12-04).
    const group = (role: string, title: string, perms: string[] = []) => filterNavForRole(role, perms)
      .find((g) => g.title === title)?.items.map((i) => i.label);
    expect(group("superadmin", "System"))
      .toEqual(["Team", "Tickets", "Audit log", "Announcements", "Maintenance", "Starting categories", "Starting fields", "Products", "Banks", "Devices"]);
    expect(group("superadmin", "Customers")).toEqual(["Users", "Stores"]);
    // A tickets-only login lands in System, with nothing under Customers.
    expect(group("staff", "System", ["sa_tickets.read"])).toEqual(["Tickets", "Devices"]);
    expect(group("staff", "Customers", ["sa_tickets.read"])).toBeUndefined();
    expect(group("superadmin", "Account")).toBeUndefined();
    // Staff see only the pages their role opens, and always Devices.
    expect(group("staff", "System")).toEqual(["Devices"]);
    expect(group("staff", "System", ["sa_audit_log.read", "sa_maintenance.read"]))
      .toEqual(["Audit log", "Maintenance", "Devices"]);
    expect(group("staff", "Account")).toBeUndefined();
    const account = (role: string) => group(role, "Account")!;
    for (const role of ["admin", "employee"]) {
      expect(account(role)).toEqual(expect.arrayContaining(["My activity", "Notifications"]));
      expect(account(role)).not.toContain("Settings");
    }
  });

  it("the accountant gets no section hub link (they may not open hubs)", () => {
    expect(canAccessWith({ role: "accountant", permissions: ["reports.read"] }, "/hub/msb")).toBe(false);
    expect(canAccessWith({ role: "admin", permissions: [] }, "/hub/msb")).toBe(true);
  });

  it("People holds who signs in and their roles, for every role", () => {
    const people = (role: string, perms: string[] = []) => filterNavForRole(role, perms)
      .find((g) => g.title === "People")!.items.map((i) => i.label);
    expect(people("admin", ["users.read", "roles.read"]))
      .toEqual(expect.arrayContaining(["Employees", "Roles & access"]));
    // Roles & access is its own box (owner, 2026-12-02).
    expect(people("admin", ["users.read"])).not.toContain("Roles & access");
    expect(filterNavForRole("superadmin", []).find((g) => g.title === "People")).toBeUndefined();
  });

  it("Dashboard is its own direct-link entry above MSB and Retail", () => {
    const groups = filterNavForRole("admin", ["daily_book.read", "day_close.read", "dashboard.read"]);
    const titles = groups.map((g) => g.title);
    expect(titles.slice(0, 3)).toEqual(["Dashboard", "MSB", "Retail"]);
    const dash = groups.find((g) => g.title === "Dashboard");
    expect(dash!.to).toBe("/dashboard");
  });

  it("no sidebar link leads to the retired owner pages", () => {
    // Owner, 2026-12-04: "owner over view chiya hi nahi … a to z".
    for (const role of ["admin", "employee", "superadmin", "staff", "accountant"]) {
      const links = filterNavForRole(role, ["users.read", "reports.read", "settings.read"])
        .flatMap((g) => [g.to, ...g.items.map((i) => i.to)]);
      expect(links.filter((to) => to?.startsWith("/owner"))).toEqual([]);
    }
  });

  it("splits the store's work into MSB and Retail hubs", () => {
    const perms = [
      "transfers.read", "customers.read", "daily_book.read",
      "return_checks.read", "day_close.read", "catalog.read", "purchases.read",
    ];
    const groups = filterNavForRole("admin", perms);
    const msb = groups.find((g) => sectionSlug(g.title) === "msb");
    const retail = groups.find((g) => sectionSlug(g.title) === "retail");
    expect(msb!.items.map((i) => i.label)).toEqual(expect.arrayContaining([
      "MSB daily book", "Transfers", "Customers", "Returned checks",
    ]));
    expect(retail!.items.map((i) => i.label)).toEqual(expect.arrayContaining([
      "Daily book", "Transactions", "Price book", "Purchases",
    ]));
    // The old groups are gone.
    expect(groups.map((g) => g.title)).not.toContain("Daily");
    expect(groups.map((g) => g.title)).not.toContain("Money services");
  });

  it("the Retail pages stand in the owner's order", () => {
    // Owner, 2026-12-31: no headings among the seven, Transactions
    // beside the Daily book and Purchases before the Price book.
    const boxes = ["day_close.read", "fuel.read", "purchases.read", "catalog.read", "retail_pl.read", "reports.read"];
    const retail = (perms: string[], features: string[]) => filterNavForRole("admin", perms, features)
      .find((g) => g.title === "Retail")?.items.map((i) => i.label);
    const shop = ["module_day_close", "module_price_book"];
    expect(retail(boxes, [...shop, "fuel_book"])).toEqual([
      "Daily book", "Transactions", "Fuel", "Purchases", "Price book", "Retail P&L", "Store reports",
    ]);
    // Without pumps, and for a cashier, the rest keeps its order.
    expect(retail(boxes, shop)).toEqual([
      "Daily book", "Transactions", "Purchases", "Price book", "Retail P&L", "Store reports",
    ]);
    expect(retail(["day_close.read"], [...shop, "fuel_book"])?.slice(0, 2)).toEqual(["Daily book", "Transactions"]);
  });

  // Owner, 2026-12-30: money services and Retail are two modules; the
  // switch takes every page of its business with it, and brings them back.
  const EVERY_BOX = [
    "transfers.read", "customers.read", "daily_book.read", "reports.read",
    "return_checks.read", "batches.read", "monthly.read", "monthly.update",
    "tv_display.read", "day_close.read", "catalog.read", "retail_pl.read",
    "expenses.read", "settings.read",
  ];
  const linksOf = (features: string[], perms = EVERY_BOX) =>
    filterNavForRole("admin", perms, features).flatMap((g) => g.items.map((i) => i.to));
  const MONEY_SERVICES_PAGES = [
    "/daily", "/transfers", "/customers", "/return-checks", "/batches", "/reports",
    "/monthly", "/account/categories", "/tv-display",
  ];
  // What the server sends each kind of store (`enabled_module_flags`).
  const SHOP = ["module_day_close", "module_price_book"];
  const MSB = ["module_money_services", "tv_display"];

  it("a shop without money services has no money services page", () => {
    const shop = linksOf(SHOP);
    expect(MONEY_SERVICES_PAGES.filter((to) => shop.includes(to))).toEqual([]);
    expect(shop).toContain("/retail-pl");
    expect(filterNavForRole("admin", EVERY_BOX, SHOP).map((g) => g.title)).not.toContain("MSB");
    // Switched on, all of it is there, beside Retail.
    expect(linksOf([...SHOP, ...MSB])).toEqual(expect.arrayContaining(MONEY_SERVICES_PAGES));
    // And a money services store has no Retail.
    expect(filterNavForRole("admin", EVERY_BOX, MSB).map((g) => g.title)).not.toContain("Retail");
  });

  it("a shop that bought the TV display keeps it", () => {
    expect(linksOf([...SHOP, "tv_display"])).toContain("/tv-display");
  });

  it("the Daily book link opens the Expenses tab for who holds only that", () => {
    const link = (perms: string[]) => filterNavForRole("employee", perms, SHOP)
      .flatMap((g) => g.items).find((i) => i.label === "Daily book")?.to;
    expect(link(["day_close.read", "expenses.read"])).toBe("/store-book");
    expect(link(["day_close.read"])).toBe("/store-book");
    expect(link(["expenses.read"])).toBe("/store-book/expenses");
    expect(link(["expense_categories.update"])).toBeUndefined();
  });

  it("MSB links the check cashing app where the store has it", () => {
    const on = filterNavForRole("employee", ["check_cashing.read"], [CHECK_DESK_FLAG])
      .find((g) => g.title === "MSB");
    expect(on!.items.map((i) => i.to)).toContain(CHECK_HOME);
    const off = filterNavForRole("employee", ["check_cashing.read"], [])
      .flatMap((g) => g.items.map((i) => i.to));
    expect(off).not.toContain(CHECK_HOME);
    // No check rights → no link, even where the store has the app.
    const noRights = filterNavForRole("employee", ["daily_book.read"], [CHECK_DESK_FLAG])
      .flatMap((g) => g.items.map((i) => i.to));
    expect(noRights).not.toContain(CHECK_HOME);
  });

  it("Returned checks lives in MSB; TV display in Setup", () => {
    // TV display's route needs its own box (tv_display.read); nav
    // visibility comes from the route table, so it has to be held here.
    const groups = filterNavForRole(
      "admin", ["return_checks.read", "settings.read", "tv_display.read"],
      ["module_money_services", "tv_display"],
    );
    const ms = groups.find((g) => g.title === "MSB");
    expect(ms!.items.map((i) => i.label)).toContain("Returned checks");
    const setup = groups.find((g) => g.title === "Setup");
    expect(setup!.items.map((i) => i.label)).toContain("TV display");
  });

  it("superadmin nav carries no store-level modules", () => {
    const labels = filterNavForRole("superadmin", [])
      .flatMap((g) => g.items.map((i) => i.label));
    for (const storeOnly of [
      "MSB daily book", "Daily book", "Transactions",
      "Price book", "Purchases", "Check cashing", "MSB reports",
      "Store reports", "Departments",
    ]) {
      expect(labels).not.toContain(storeOnly);
    }
  });

  it("Departments is for store people, never the superadmin", () => {
    // Owner, 2026-11-19: superadmin passes every permission check but
    // has no store, so a store page never belongs in their sidebar.
    const setup = (role: string) => (filterNavForRole(role, ["day_close.read"])
      .find((g) => g.title === "Setup")?.items ?? []).map((i) => i.label);
    expect(setup("superadmin")).not.toContain("Departments");
    expect(setup("admin")).toContain("Departments");
    expect(setup("employee")).toContain("Departments");
  });

  it("Purchases follows the price-book flag and its box, whatever the role is called", () => {
    const on = filterNavForRole(
      "admin", ["catalog.read", "purchases.read"], ["module_price_book"],
    ).flatMap((g) => g.items.map((i) => i.label));
    expect(on).toContain("Purchases");
    const off = filterNavForRole(
      "admin", ["catalog.read", "purchases.read"], [],
    ).flatMap((g) => g.items.map((i) => i.label));
    expect(off).not.toContain("Purchases");
    // Owner, 2026-12-08: "jis ki permission duga woo dikhega bhale
    // uska k role ka naam kuch bhi ho". The box decides, not the name.
    const employee = filterNavForRole(
      "employee", ["catalog.read", "purchases.read"], ["module_price_book"],
    ).flatMap((g) => g.items.map((i) => i.label));
    expect(employee).toContain("Purchases");
    expect(employee).toContain("Price book");
    const noBox = filterNavForRole(
      "employee", [], ["module_price_book"],
    ).flatMap((g) => g.items.map((i) => i.label));
    expect(noBox).not.toContain("Purchases");
    // Price book View alone is not Purchases (vendor costs are their
    // own box, owner 2026-12-08).
    const priceBookOnly = filterNavForRole(
      "employee", ["catalog.read"], ["module_price_book"],
    ).flatMap((g) => g.items.map((i) => i.label));
    expect(priceBookOnly).toContain("Price book");
    expect(priceBookOnly).not.toContain("Purchases");
  });

  it("ACH batches is a tab of Reconcile: on the menu only without the bank", () => {
    const links = (perms: string[]) => filterNavForRole("admin", perms)
      .flatMap((g) => g.items.map((i) => i.to));
    expect(links(["batches.read"])).toContain("/batches");
    expect(links(["batches.read", "bank_sync.read"])).not.toContain("/batches");
    expect(links(["batches.read", "bank_sync.read"])).toContain("/bank-transactions");
  });

  it("every store page in the sidebar follows its box, never the role's name", () => {
    // An Employee given a box sees the page; an Admin without it
    // does not.
    const links = (role: string, perms: string[]) => filterNavForRole(role, perms)
      .flatMap((g) => [g.to, ...g.items.map((i) => i.to)]).filter(Boolean);
    for (const [to, perm] of [
      ["/batches", "batches.read"],
      ["/bank", "bank_sync.read"],
      ["/employees", "users.read"],
      ["/team/roles", "roles.read"],
      ["/reports", "reports.read"],
      ["/store-reports", "reports.read"],
      ["/tv-display", "tv_display.read"],
      ["/dashboard", "dashboard.read"],
    ]) {
      expect(links("employee", [perm]), to).toContain(to);
      expect(links("admin", []), to).not.toContain(to);
    }
  });
});

describe("module-flag gating (business-type bundles)", () => {
  const perms = [
    "transfers.read", "customers.read", "batches.read",
    "daily_book.read", "return_checks.read",
  ];

  it("hides money-services items when the module flag is off", () => {
    const groups = filterNavForRole("admin", perms, ["module_day_close"]);
    const labels = groups.flatMap((g) => g.items.map((i) => i.label));
    expect(labels).not.toContain("Transfers");
    expect(labels).not.toContain("Customers");
    expect(labels).not.toContain("ACH batches");
    // Returned checks are money services too (owner, 2026-12-30).
    expect(labels).not.toContain("Returned checks");
    expect(labels).not.toContain("MSB daily book");
  });

  it("shows them when module_money_services is on", () => {
    const groups = filterNavForRole(
      "admin", perms, ["module_money_services"],
    );
    const labels = groups.flatMap((g) => g.items.map((i) => i.label));
    expect(labels).toContain("Transfers");
    expect(labels).toContain("ACH batches");
  });

  it("gates Price book on module_price_book + catalog.read", () => {
    const withFlag = filterNavForRole(
      "admin", [...perms, "catalog.read"], ["module_price_book"],
    );
    expect(withFlag.flatMap((g) => g.items.map((i) => i.label)))
      .toContain("Price book");
    // Flag off (msb_hybrid bundle) → hidden.
    const withoutFlag = filterNavForRole(
      "admin", [...perms, "catalog.read"], [],
    );
    expect(withoutFlag.flatMap((g) => g.items.map((i) => i.label)))
      .not.toContain("Price book");
    // Flag on but no catalog permission → hidden.
    const withoutPerm = filterNavForRole(
      "admin", perms, ["module_price_book"],
    );
    expect(withoutPerm.flatMap((g) => g.items.map((i) => i.label)))
      .not.toContain("Price book");
  });

  it("shows Fuel with its switch and any of its own boxes, on the first tab they open", () => {
    const fuel = (held: string[], features = ["module_day_close", "fuel_book"]) =>
      filterNavForRole("employee", held, features)
        .flatMap((g) => g.items).find((i) => i.label === "Fuel")?.to;
    expect(fuel(["fuel.read"])).toBe("/fuel");
    expect(fuel(["fuel.read", "fuel_invoices.read"])).toBe("/fuel");
    expect(fuel(["fuel_invoices.read"])).toBe("/fuel/invoices");
    expect(fuel(["fuel_setup.update"])).toBe("/fuel/grades");
    // The switch off, or only the Daily book: no Fuel.
    expect(fuel(["fuel.read", "fuel_invoices.read"], ["module_day_close"])).toBeUndefined();
    expect(fuel(["day_close.read", "day_close.update"])).toBeUndefined();
  });

  it("keeps the trail of a Fuel page for someone who cannot open the day", () => {
    const groups = filterNavForRole("employee", ["fuel_invoices.read"], ["fuel_book"]);
    expect(navTrail("/fuel", groups).map((c) => [c.label, c.to])).toEqual([
      ["Retail", "/hub/retail"], ["Fuel", "/fuel/invoices"],
    ]);
  });

  it("shows everything while features are still loading (undefined)", () => {
    const groups = filterNavForRole("admin", perms, undefined);
    const labels = groups.flatMap((g) => g.items.map((i) => i.label));
    expect(labels).toContain("Transfers");
  });

  it("superadmin nav is identical with or without module flags", () => {
    const withFlags = filterNavForRole("superadmin", [], []);
    const without = filterNavForRole("superadmin", [], undefined);
    expect(withFlags.map((g) => g.items.map((i) => i.label)))
      .toEqual(without.map((g) => g.items.map((i) => i.label)));
  });
});

describe("navTrail", () => {
  const admin = filterNavForRole("admin", TEST_ADMIN.permissions);

  it("returns the section and item for a sidebar route", () => {
    expect(navTrail("/employees", admin)).toEqual([
      { label: "People", to: "/hub/people" },
      { label: "Employees", to: "/employees" },
    ]);
  });

  it("covers the pages under a sidebar route", () => {
    expect(navTrail("/employees/4/edit", admin).map((c) => c.label))
      .toEqual(["People", "Employees"]);
  });

  it("puts the Team and Team roles tabs under System → Team, store logins under Customers", () => {
    const sa = filterNavForRole("superadmin", []);
    for (const path of ["/superadmin/staff", "/superadmin/staff/roles", "/superadmin/staff/roles/3"]) {
      expect(navTrail(path, sa).map((c) => c.label)).toEqual(["System", "Team"]);
    }
    expect(navTrail("/superadmin/users", sa).map((c) => c.label)).toEqual(["Customers", "Users"]);
  });

  it("returns a direct-link section on its own", () => {
    expect(navTrail("/dashboard", admin)).toEqual([
      { label: "Dashboard", to: "/dashboard" },
    ]);
    expect(navTrail("/superadmin/dashboard", filterNavForRole("superadmin", [])))
      .toEqual([{ label: "Dashboard", to: "/superadmin/dashboard" }]);
  });

  it("returns nothing for a route the sidebar does not cover", () => {
    expect(navTrail("/nowhere", admin)).toEqual([]);
  });
});

describe("Chart of accounts in the sidebar", () => {
  const labels = (perms: string[], features: string[]) =>
    filterNavForRole("admin", perms, features)
      .flatMap((g) => g.items.map((i) => i.label));

  it("shows only where the register feed is switched on", () => {
    const perms = ["day_close.read", "chart_of_accounts.update"];
    expect(labels(perms, ["module_day_close"]))
      .not.toContain("Chart of accounts");
    expect(labels(perms, ["module_day_close", "register_day_book"]))
      .toContain("Chart of accounts");
  });

  it("with the Custom fields box it shows in every Retail store, only there", () => {
    const perms = ["day_close.read", "custom_fields.update"];
    expect(labels(perms, ["module_day_close"])).toContain("Chart of accounts");
    expect(labels(perms, ["module_day_close", "register_day_book"])).toContain("Chart of accounts");
    // An MSB store.
    expect(labels(perms, ["module_money_services"])).not.toContain("Chart of accounts");
    // Its Delete alone opens nothing.
    expect(labels(["day_close.read", "custom_fields.delete"], ["module_day_close"]))
      .not.toContain("Chart of accounts");
  });

  it("with an Expense categories box too: that tab needs no register", () => {
    for (const box of ["expense_categories.update", "expense_categories.delete"]) {
      expect(labels([box], ["module_day_close"])).toContain("Chart of accounts");
      expect(labels([box], ["module_money_services"])).not.toContain("Chart of accounts");
    }
  });

  it("sits in Setup beside Departments, not in Retail", () => {
    const groups = filterNavForRole(
      "admin", ["day_close.read", "chart_of_accounts.update"],
      ["module_day_close", "register_day_book"],
    );
    const setup = groups.find((g) => g.title === "Setup");
    const retail = groups.find((g) => g.title === "Retail");
    const setupLinks = setup?.items.map((i) => i.to) ?? [];
    expect(setupLinks).toContain("/account/chart-of-accounts");
    expect(setupLinks.indexOf("/account/chart-of-accounts"))
      .toBe(setupLinks.indexOf("/account/departments") + 1);
    expect(retail?.items.map((i) => i.label)).not.toContain("Chart of accounts");
  });

  it("is setup: someone who can only read the book does not get it", () => {
    expect(labels(["day_close.read"], ["module_day_close", "register_day_book"]))
      .not.toContain("Chart of accounts");
  });
});

describe("Reconcile in the sidebar", () => {
  it("is Reconcile for every store, with no switch", () => {
    const label = filterNavForRole("admin", ["bank_sync.read"], [])
      .flatMap((g) => g.items)
      .find((i) => i.to === "/bank-transactions")?.label;
    expect(label).toBe("Reconcile");
  });
});
