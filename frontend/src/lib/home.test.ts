import { describe, expect, it } from "vitest";

import { homePathFor } from "./home";
import { hasBackOffice } from "./workspace";

// One answer to "where does this person go": after signing in, after
// moving to another store, and on "Go to my home page".

const RETAIL = ["module_day_close", "fuel_book", "module_price_book"];
const at = (permissions: string[], features?: string[]) =>
  homePathFor({ role: "employee", permissions }, features);

describe("homePathFor", () => {
  it("platform logins and a leftover accountant have their own homes", () => {
    expect(homePathFor({ role: "superadmin", permissions: [] })).toBe("/superadmin/dashboard");
    expect(homePathFor({ role: "staff", permissions: ["sa_users.read"] })).toBe("/superadmin/users");
    expect(homePathFor({ role: "staff", permissions: ["sa_dashboard.read", "sa_users.read"] }))
      .toBe("/superadmin/dashboard");
    expect(homePathFor({ role: "staff", permissions: [] })).toBe("/settings/profile");
    expect(homePathFor({ role: "accountant", permissions: ["reports.read"] })).toBe("/reports");
  });

  it("a store login: the dashboard, else the first page of their sidebar", () => {
    expect(homePathFor({ role: "admin", permissions: ["dashboard.read"] })).toBe("/dashboard");
    expect(at(["dashboard.read", "fuel.read"], RETAIL)).toBe("/dashboard");
    expect(at(["fuel.read", "fuel_invoices.read"], RETAIL)).toBe("/fuel");
    expect(at(["fuel_invoices.read"], RETAIL)).toBe("/fuel/invoices");
    expect(at(["fuel_setup.update"], RETAIL)).toBe("/fuel/grades");
    expect(at(["transfers.read"], ["module_money_services"])).toBe("/transfers");
    expect(at([], RETAIL)).toBe("/settings/profile");
  });

  it("never a page of a module the store has off", () => {
    expect(at(["fuel.read"], ["module_day_close"])).toBe("/settings/profile");
    expect(at(["transfers.read", "fuel.read"], RETAIL)).toBe("/fuel");
  });

  it("a leftover accountant at a shop: MSB reports is not there, so their sidebar's first page", () => {
    const accountant = {
      role: "accountant",
      permissions: ["reports.read", "monthly.read", "retail_pl.read", "expenses.read"],
    };
    // They read the expenses, not the days: the Daily book opens there.
    expect(homePathFor(accountant, RETAIL)).toBe("/store-book/expenses");
    expect(homePathFor(accountant, [...RETAIL, "module_money_services"])).toBe("/reports");
    expect(homePathFor(accountant)).toBe("/reports");
  });

  it("a Retail store's person lands on a Retail page, not on an MSB one", () => {
    const boxes = ["daily_book.read", "reports.read", "day_close.read"];
    expect(at(boxes, RETAIL)).toBe("/store-book");
    expect(at(boxes, [...RETAIL, "module_money_services"])).toBe("/daily");
  });

  it("someone with only a Setup page lands on it", () => {
    const setup = at(["chart_of_accounts.update"], [...RETAIL, "register_day_book"]);
    expect(setup).toBe("/account/chart-of-accounts");
  });

  // The switch's "Back office" goes to this home: a home inside check
  // cashing would send them back there for ever.
  it("check cashing is a home only for someone with nothing else", () => {
    const desk = [...RETAIL, "check_desk"];
    for (const [other, page] of [
      ["fuel.read", "/fuel"], ["catalog.read", "/price-book"], ["time_clock.read", "/timeclock"],
    ]) {
      const permissions = ["check_cashing.read", other];
      expect(hasBackOffice("employee", permissions, desk), other).toBe(true);
      expect(at(permissions, desk), other).toBe(page);
    }
    expect(at(["check_cashing.read"], desk)).toBe("/check-cashing");
    expect(at(["check_cashing.read"], RETAIL)).toBe("/settings/profile");
  });

  it("without the store's modules (their load failed), by the boxes alone", () => {
    expect(at(["fuel.read"])).toBe("/fuel");
  });
});
