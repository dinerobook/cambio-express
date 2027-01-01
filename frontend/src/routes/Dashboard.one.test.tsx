import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Dashboard from "./Dashboard";
import { ToastProvider } from "../components/ui";
import { setCurrentIdentity } from "../lib/auth";
import { dashboard } from "../test/dashboard";
import { TEST_ADMIN } from "../test/setup";
import type { DashboardSummary } from "../api/dashboard";

// One Dashboard for everybody (owner, 2026-12-30): a card is there when
// the server sent it, whoever is signed in. Which card goes to whom:
// api/Modules/Dashboard/SCENARIOS.md.

const useDashboardSummary = vi.fn();

vi.mock("../api/dashboard", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/dashboard")>();
  return {
    ...real, useDashboardSummary: () => useDashboardSummary(),
    useProfitMonths: () => ({ data: undefined }),
  };
});

vi.mock("react-chartjs-2", () => ({
  Line: () => <div data-testid="line" />, Bar: () => <div data-testid="bars" />,
}));

vi.mock("../api/account", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/account")>();
  return { ...real, useStoreInfo: () => ({ data: undefined }) };
});

function show(cards: Partial<DashboardSummary>) {
  useDashboardSummary.mockReturnValue({
    data: dashboard(cards), isLoading: false, isError: false, error: null, refetch: vi.fn(),
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}><ToastProvider><MemoryRouter><Dashboard /></MemoryRouter></ToastProvider></QueryClientProvider>,
  );
}

const NO_KPIS = dashboard().kpis;

// Every card alone, with the words that say it is there.
const CARDS: [string, Partial<DashboardSummary>, RegExp[]][] = [
  ["the P&L", { pl_month: {
    year: 2026, month: 11, total_income: 10, total_expenses: 4,
    net_profit: 6, days_entered: 2, to_reconcile: null,
  } }, [/^Monthly P&L/]],
  ["the Retail P&L", { retail_pl_month: {
    year: 2026, month: 11, total_income: 10, total_expenses: 4,
    net_profit: 6, days_entered: 2, to_reconcile: null,
  } }, [/^Retail P&L/]],
  ["the day's store sales", { store_sales: { date: "2026-11-25", amount: 12 } }, [/^Store sales/]],
  ["the store's sales", { sales: {
    today: 111, yesterday: 0, month_to_date: 0, d7: 0, d15: 0, d30: 0, trend: [], hourly: null,
  } }, [/^Sales this month/]],
  ["the register", { register: {
    date: "2026-11-26", is_today: true, receipts: 6, total_rung: 252, refunds: 0,
    voided_tickets: 0, fuel_sales: 0, fuel_gallons: 0,
  } }, [/^Receipts/, /^Total rung/]],
  ["the latest receipts", { recent_receipts: [{
    id: 1, transaction_no: "77", kind: "sale", business_date: "2026-11-26", ended_at: null,
    cashier_id: "3", cashier_name: "", register_id: "1", total: 12, has_voided_line: false,
  }] }, [/^Latest receipts/]],
  ["the department sales", { top_departments: {
    date: "2026-11-26", rows: [{ name: "Grocery", amount: 600 }],
  } }, [/^Grocery/]],
  ["the purchases", { purchases: {
    today: 0, d7: 0, d15: 0, d30: 300, open_count: 1, open_total: 300,
  } }, [/^Purchases \(/, /^Purchase invoice to pay/]],
  ["the transfers by day", { transfer_days: [
    { date: "2026-11-26", company: "Maxi", count: 3, total: 600 },
  ] }, [/^Transfers, last 30 days/, /^By company/, /^Maxi/]],
  ["who is clocked in", { clocked_in: [{ name: "Dora", clock_in_at: "2026-11-26T14:00:00" }] }, [/Dora/]],
  ["the bank accounts", { stripe_accounts: [] }, [/^Bank accounts/]],
  ["the ACH count", { kpis: { ...NO_KPIS, pending_ach: 2 } }, [/^ACH batches to reconcile/]],
  ["the MSB daily book", { kpis: { ...NO_KPIS, today_report_entered: false } }, [/^Today's MSB daily book/]],
  ["the bank rows", { to_reconcile: 5 }, [/^Bank transactions to reconcile/]],
  ["the recent transfers", { recent_transfers: [] }, [/^Recent transfers/]],
  ["the recent ACH batches", { recent_batches: [] }, [/^Recent ACH batches/]],
  ["today's transfers, the list", { today_transfers: [], totals: { sent: 0, paid_out: 0, fees: 0, count: 0 } }, [/^Today's transfers/]],
];

describe("The one Dashboard", () => {
  beforeEach(() => { setCurrentIdentity({ ...TEST_ADMIN, role: "employee" }); });

  it.each(CARDS)("shows %s alone, and no other card", (_what, cards, words) => {
    show(cards);
    for (const w of words) expect(screen.getAllByText(w).length).toBeGreaterThan(0);
    const others = CARDS.flatMap(([, , ws]) => ws)
      .filter((w) => !words.some((mine) => mine.source === w.source));
    for (const w of others) expect(screen.queryByText(w)).not.toBeInTheDocument();
    expect(screen.queryByText("Nothing to show yet")).not.toBeInTheDocument();
  });

  it("shows no zero for a card that is not theirs", () => {
    // Before: "Total transfers 0", "Unreconciled ACH 0, All clear" and
    // "Pending" for someone who holds none of the three; now a To do
    // with nothing of theirs in it.
    show({ pl_month: CARDS[0][1].pl_month });
    for (const w of [/^To do/, /^All done/, /ACH/, /daily book/, /Clocked in/, /transfers/i]) {
      expect(screen.queryByText(w)).not.toBeInTheDocument();
    }
  });

  it("says so when none of the cards are theirs", () => {
    show({});
    expect(screen.getByText("Nothing to show yet")).toBeInTheDocument();
    expect(screen.getByText("The pages you can open are in the menu.")).toBeInTheDocument();
  });

  it("has one name for everybody", () => {
    for (const role of ["admin", "employee"]) {
      setCurrentIdentity({ ...TEST_ADMIN, role });
      const { unmount } = show({ view: role === "admin" ? "overview" : "day" });
      expect(screen.getByRole("heading", { level: 1, name: "Dashboard" })).toBeInTheDocument();
      unmount();
    }
  });

  it("adds what the store's modules have, from one New button", async () => {
    setCurrentIdentity(TEST_ADMIN);
    const { unmount } = show({ modules: ["module_money_services", "module_price_book"] });
    await userEvent.click(screen.getByRole("button", { name: "New" }));
    expect(screen.getAllByRole("menuitem").map((i) => i.textContent).slice(1)).toEqual([
      "New transfer", "New ACH batch", "New returned check", "New purchase invoice",
    ]);
    unmount();
    // Retail alone has one thing to add here: its page has the button.
    show({ modules: ["module_price_book"] });
    expect(screen.queryByRole("button", { name: "New" })).not.toBeInTheDocument();
  });
});
