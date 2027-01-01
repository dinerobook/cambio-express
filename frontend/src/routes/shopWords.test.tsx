import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { HelpCenter } from "../components/HelpCenter";
import { setLanguage } from "../i18n";
import { mockFetch } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import AccountActivity from "./AccountActivity";
import AdminAuditLog from "./AdminAuditLog";
import AdminDataExport from "./AdminDataExport";
import Bank from "./Bank";
import BankRules from "./BankRules";
import { SettingsGeneral } from "./Settings";

// Money services and Retail are two modules (owner, 2026-12-30): the
// pages both have speak to a shop in its own words, and to a store with
// Money services as they always did.

const SHOP = ["module_day_close", "module_price_book", "fuel_book", "bank_sync"];
const EMPTY = {
  rows: [], total: 0, page: 1, per_page: 50, total_pages: 1,
  target_filter: "", action_filter: "",
};
const routes = (features: string[]) => ({
  "GET /api/v2/auth/session-status": { body: { features } },
  "GET /api/v2/auth/activity": { body: EMPTY },
  "GET /api/v2/admin/audit-log": {
    body: { ...EMPTY, user_filter: "", store_users: [] },
  },
  "GET /api/v2/admin/tax-export/years": { body: { years: [2025], default_year: 2025 } },
  "GET /api/v2/bank/accounts": {
    body: {
      rows: [{
        id: 1, institution_name: "First Bank", category: "checking", label: "First Bank ••1234",
        nickname: "", last4: "1234", last_balance: 10, last_balance_as_of: null, enabled: true,
      }],
      total: 1,
    },
  },
  "GET /api/v2/bank/rules": { body: { rows: [], total: 0 } },
  "GET /api/v2/bank/categories": { body: { groups: [], past: [] } },
  "GET /api/v2/bank/builtin-rules": {
    body: {
      bank_key: "other", bank_name: "Another bank", picked: false, since: "",
      transfer_words: [], rules: [{ words: "REMOTE DEPOSIT FEE", msb_only: true, on: true }],
    },
  },
  "GET /api/v2/admin/store-info": {
    body: {
      referral_code: null,
      store: {
        id: 1, name: "Corner", slug: "c", email: "", phone: "", address: "", plan: "basic",
        federal_tax_rate: 0, sales_tax_rate: 0, is_active: true, timezone: "America/Chicago",
        timezone_choices: ["America/Chicago"], store_hours: [], enforce_business_hours: false,
        legal_name: "", ein: "", business_address: "", mt_companies: [],
      },
    },
  },
});

/** Everything a person can read there: the page, its (i) tips, the
 *  hints in empty boxes and what a list offers. */
const readable = () => {
  // A tapped tip stays open: tap them all, then read the whole page.
  const tips = screen.queryAllByRole("button", { name: /^More info/ });
  tips.forEach((tip) => fireEvent.click(tip));
  expect(screen.queryAllByRole("tooltip")).toHaveLength(tips.length);
  return [
    document.body.textContent ?? "",
    ...[...document.querySelectorAll("input")].map((i) => i.placeholder),
  ].join("\n");
};

const PAGES: [string, ReactElement, RegExp][] = [
  ["My activity", <AccountActivity key="a" />, /What you add, change or delete/],
  ["Audit log", <AdminAuditLog key="l" />, /No activity yet/],
  ["Data export", <AdminDataExport key="d" />, /Audit log/],
  ["Bank accounts", <Bank key="b" />, /First Bank/],
  ["Bank & rules", <BankRules key="r" />, /REMOTE DEPOSIT FEE/],
  ["Store settings", <SettingsGeneral key="s" />, /Monday/],
];
const THEIRS = /\bMSB\b|transfer|ACH batch|money services|remittance/i;

beforeEach(() => signInAs());
afterEach(() => setLanguage("en"));

describe("a shop without Money services reads none of their words", () => {
  it.each(PAGES)("%s", async (_, page, there) => {
    mockFetch(routes(SHOP));
    const shop = renderRoute(page);
    await waitFor(() => {
      expect(readable()).toMatch(there);
      expect(readable()).not.toMatch(THEIRS);
    });
    shop.unmount();
    // With Money services on, the page says what it always said.
    mockFetch(routes([...SHOP, "module_money_services"]));
    renderRoute(page);
    await waitFor(() => expect(readable()).toMatch(there));
    expect(readable()).toMatch(THEIRS);
  });

  it("Help", async () => {
    const ask = async (features: string[], words: string) => {
      mockFetch(routes(features));
      const page = renderRoute(<HelpCenter />);
      await userEvent.click(screen.getByRole("button", { name: "Help" }));
      await userEvent.type(screen.getByRole("searchbox"), words);
      return page;
    };
    const shop = await ask(SHOP, "expense");
    expect(await screen.findByText("Add an expense")).toBeInTheDocument();
    await waitFor(() => expect(readable()).not.toMatch(THEIRS));
    await userEvent.clear(screen.getByRole("searchbox"));
    expect(readable()).not.toMatch(THEIRS);
    await userEvent.type(screen.getByRole("searchbox"), "transfer");
    expect(await screen.findByText(/No matches/)).toBeInTheDocument();
    shop.unmount();
    // And a money services store is not told about a page it has not got.
    await ask(["module_money_services"], "transfer");
    expect(await screen.findByText("Log a new transfer")).toBeInTheDocument();
    await userEvent.clear(screen.getByRole("searchbox"));
    await userEvent.type(screen.getByRole("searchbox"), "expense");
    await waitFor(() => expect(screen.queryByText("Add an expense")).not.toBeInTheDocument());
  });
});
