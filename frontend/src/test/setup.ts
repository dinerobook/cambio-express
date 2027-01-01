// Test setup — loaded once before any test file runs.
//
// Adds @testing-library/jest-dom matchers (`toBeInTheDocument`,
// `toHaveTextContent`, etc.) to Vitest's `expect`.
//
// Also wires the React Testing Library auto-cleanup hook —
// RTL skips its own afterEach registration when Vitest is
// configured with `globals: false`, so we register it manually
// here.  Without this, components leak between tests and
// `screen.getByRole(...)` returns "multiple elements found"
// errors that look like real bugs.

import "@testing-library/jest-dom/vitest";

import { afterEach, beforeEach } from "vitest";
import { cleanup } from "@testing-library/react";

import { setDisplayTimezone } from "../lib/datetime";
import { setLanguage } from "../i18n";

afterEach(() => {
  cleanup();
  // The display timezone is module state (lib/datetime); a test that
  // sets one must not leak it into the next file's assertions.
  setDisplayTimezone(undefined);
  // Same for the language (i18n/index.ts): a Spanish test must not
  // leave the next file reading Spanish. English is the default.
  setLanguage("en");
  try { window.localStorage.removeItem("dinerobook.language"); } catch { /* */ }
  // Where the last test "came from" (lib/places.ts).
  try { window.sessionStorage.clear(); } catch { /* */ }
});

// Every link, tab, button and row action hides itself when the
// signed-in person cannot use it (lib/access.ts — "no access, no
// control"). Tests that render a component in isolation therefore
// need SOMEONE signed in, or every control vanishes and the test
// reads like a rendering bug. Seed a store admin who holds every
// permission; a test about a narrower role overwrites this in its
// own beforeEach (see routes/Settings.test.tsx).
const RESOURCES = [
  "transfers", "customers", "daily_book", "monthly", "batches",
  "bank_sync", "reports", "settings", "users", "time_clock",
  "return_checks", "day_close", "catalog", "roles",
];
const ACTIONS = ["create", "read", "update", "delete"];
// A store's Admin holds no Retail delete until the platform gives it
// (owner, 2026-12-10 and 2026-12-25).
const OFF = ["day_close.delete", "catalog.delete"];
export const TEST_ADMIN = {
  user_id: 1, username: "admin@test", full_name: "Test Admin",
  role: "admin", store_id: 1,
  permissions: [
    ...RESOURCES.flatMap((r) => ACTIONS.map((a) => `${r}.${a}`))
      .filter((p) => !OFF.includes(p)),
    // "Lock / unlock days" is a single switch (lib/permissions.ts
    // RESOURCE_ACTIONS), so only its one action.
    "day_lock.update",
    "bank_dismiss.update",
    "month_close.update",
    "profit_split.read", "profit_split.update",
    // The single-switch store boxes (lib/permissions.ts).
    // Departments: Add and Edit; Delete is off for a store Admin until
    // the platform gives it (owner, 2026-12-10).
    "departments.create", "departments.update",
    "chart_of_accounts.update", "fuel_setup.update",
    // The fuel book's day, and its invoices and payments (2026-12-28).
    "fuel.read", "fuel.update",
    "fuel_invoices.create", "fuel_invoices.read", "fuel_invoices.update",
    "register_connection.update", "payroll.update", "billing.update",
    "tv_display.read", "tv_display.update",
    "support_tickets.create", "support_tickets.read", "support_tickets.update",
    // The dashboard's two boxes (owner, 2026-12-08).
    "dashboard.read", "dashboard_overview.read",
    // The Retail P&L, the Daily book's Expenses tab and its names (owner,
    // 2026-12-30); both Deletes are off for a store Admin.
    "retail_pl.read", "retail_pl.update",
    "expenses.create", "expenses.read", "expenses.update", "expense_categories.update",
    // Purchase invoices, their own box (owner, 2026-12-08).
    "purchases.create", "purchases.read", "purchases.update", "purchases_verify.update",
  ],
};

beforeEach(() => {
  try {
    window.localStorage.setItem("db.identity", JSON.stringify(TEST_ADMIN));
  } catch {
    /* no storage in this environment */
  }
});

// jsdom has no ResizeObserver; Radix's popper positioning
// (Tooltip) observes the trigger for size changes. A no-op stub
// is enough — tests assert presence/content, not pixel position.
if (typeof globalThis.ResizeObserver === "undefined") {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  globalThis.ResizeObserver =
    ResizeObserverStub as unknown as typeof ResizeObserver;
}
