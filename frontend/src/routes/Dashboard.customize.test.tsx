import { render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Dashboard from "./Dashboard";
import { ToastProvider } from "../components/ui";
import { setCurrentIdentity } from "../lib/auth";
import { dashboard } from "../test/dashboard";
import { mockFetch } from "../test/fetchMock";
import { TEST_ADMIN } from "../test/setup";
import type { DashboardSummary } from "../api/dashboard";

// The minimal Dashboard and a person's own choice of cards (owner,
// 2027-01-01): "give users options to add or remove widgets".

const line = vi.fn();
vi.mock("react-chartjs-2", () => ({
  Line: (props: { data: unknown }) => { line(props.data); return <div />; },
  Bar: () => <div />,
}));

const PL = {
  year: 2026, month: 11, total_income: 10, total_expenses: 4,
  net_profit: 6, days_entered: 2, to_reconcile: null,
};

// The store's numbers, every card with something in it.
const FULL: Partial<DashboardSummary> = {
  view: "overview", pl_month: PL, to_reconcile: 21,
  kpis: { total_transfers: 9, today_transfers: 2, pending_ach: 4, today_report_entered: true },
  transfer_days: [
    { date: "2026-11-01", company: "Maxi", count: 1, total: 100 },
    { date: "2026-11-25", company: "Intermex", count: 2, total: 250 },
    { date: "2026-11-26", company: "Maxi", count: 1, total: 50 },
  ],
  company_stats: [
    { company: "Intermex", count: 2, total: 250, fees: 5 },
    { company: "Maxi", count: 2, total: 150, fees: 5 },
  ],
  stripe_accounts: [], recent_transfers: [], recent_batches: [], clocked_in: [],
};

const PUT = "PUT /api/v2/dashboard/cards";

function open(cards: Partial<DashboardSummary>, save: { status?: number; body: unknown } = { body: {} }) {
  const calls = mockFetch({
    "GET /api/v2/dashboard/summary": { body: dashboard(cards) },
    "GET /api/v2/dashboard/profit-months": { body: { months: [] } },
    "GET /api/v2/admin/store-info": { status: 404, body: {} },
    [PUT]: save,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ToastProvider><MemoryRouter><Dashboard /></MemoryRouter></ToastProvider>
    </QueryClientProvider>,
  );
  return { saves: () => calls.filter((c) => c.method === "PUT").map((c) => c.body) };
}

const shown = () => [...document.querySelectorAll("[data-card]")].map((c) => c.getAttribute("data-card"));
const STANDARD = ["transfers", "companies", "todo", "profit"];

async function customize() {
  await userEvent.click(await screen.findByRole("button", { name: "Customize" }));
  return within(screen.getByRole("dialog", { name: "Your Dashboard" }));
}

describe("The minimal Dashboard", () => {
  beforeEach(() => { setCurrentIdentity(TEST_ADMIN); line.mockClear(); });

  it("starts everybody on the same four cards", async () => {
    open(FULL);
    await screen.findByText("To do");
    expect(shown()).toEqual(STANDARD);
  });

  it("keeps every card of someone without the store's numbers", async () => {
    open({ view: "day", today_transfers: [], totals: null, recent_batches: [], stripe_accounts: [] });
    await screen.findByText("Bank accounts");
    expect(shown()).toEqual(["bank", "recent_batches", "today_transfers"]);
  });

  it("lists what waits, each line on its page, and says when nothing does", async () => {
    open(FULL);
    expect(await screen.findByRole("link", { name: /21\s*Bank transactions to reconcile/ }))
      .toHaveAttribute("href", "/bank-transactions");
    expect(screen.getByRole("link", { name: /4\s*ACH batches to reconcile/ }))
      .toHaveAttribute("href", "/batches");
    // Filled in: nothing to do there.
    expect(screen.queryByText(/daily book to fill in/)).not.toBeInTheDocument();
  });

  it("says all done", async () => {
    open({ ...FULL, to_reconcile: 0, kpis: { ...dashboard().kpis, pending_ach: 0 } });
    expect(await screen.findByText("All done. Nothing is waiting for you.")).toBeInTheDocument();
  });

  it("leaves out what this person cannot open", async () => {
    setCurrentIdentity({
      ...TEST_ADMIN, permissions: TEST_ADMIN.permissions.filter((p) => !p.startsWith("bank_sync.")),
    });
    open(FULL);
    await screen.findByText("ACH batches to reconcile");
    expect(screen.queryByText("Bank transactions to reconcile")).not.toBeInTheDocument();
  });

  it("adds up the picked days on both transfer cards, empty days too", async () => {
    open(FULL);
    expect(await screen.findByText("$400.00")).toBeInTheDocument();
    expect(line.mock.lastCall?.[0].datasets[0].data).toHaveLength(30);
    await userEvent.click(screen.getByRole("button", { name: "7 days" }));
    expect(screen.getByText("Transfers, last 7 days")).toBeInTheDocument();
    expect(screen.getByText("$300.00")).toBeInTheDocument();
    expect(line.mock.lastCall?.[0].datasets[0].data).toEqual([0, 0, 0, 0, 0, 250, 50]);
    const ring = document.querySelector<HTMLElement>("[data-card=companies]")!;
    expect(within(ring).getByText("83%")).toBeInTheDocument();
    expect(within(ring).getByText("Last 7 days")).toBeInTheDocument();
  });
});

describe("Customize", () => {
  beforeEach(() => { setCurrentIdentity(TEST_ADMIN); });

  it("offers only the cards the server sent", async () => {
    open(FULL);
    const panel = await customize();
    expect(panel.getAllByRole("switch").map((c) => c.closest("label")?.textContent)).toEqual([
      "Transfers", "By company", "To do", "Monthly P&L", "Clocked in now", "Bank accounts",
      "Recent transfers", "Recent ACH batches",
    ]);
    // Nothing changed yet: nothing to take back.
    expect(panel.queryByRole("button", { name: "Back to standard" })).not.toBeInTheDocument();
  });

  it("adds a card, takes one off and goes back, saving only what differs", async () => {
    const { saves } = open(FULL);
    const panel = await customize();
    await userEvent.click(panel.getByRole("switch", { name: "Bank accounts" }));
    await waitFor(() => expect(shown()).toContain("bank"));
    await userEvent.click(panel.getByRole("switch", { name: "Transfers" }));
    await waitFor(() => expect(shown()).toEqual(["companies", "todo", "profit", "bank"]));
    await userEvent.click(panel.getByRole("switch", { name: "Bank accounts" }));
    await userEvent.click(await panel.findByRole("button", { name: "Back to standard" }));
    await waitFor(() => expect(shown()).toEqual(STANDARD));
    await waitFor(() => expect(saves()).toEqual([
      { show: ["bank"], hide: [] },
      { show: ["bank"], hide: ["transfers"] },
      { show: [], hide: ["transfers"] },
      { show: [], hide: [] },
    ]));
  });

  it("puts the card back when the save is refused, and says why", async () => {
    open(FULL, { status: 403, body: { detail: "Your trial has ended." } });
    const panel = await customize();
    await userEvent.click(panel.getByRole("switch", { name: "Transfers" }));
    expect(await screen.findByText(/Your trial has ended/)).toBeInTheDocument();
    await waitFor(() => expect(shown()).toEqual(STANDARD));
  });

  it("says how to get cards back when every one is off", async () => {
    open({ pl_month: PL, cards: { show: [], hide: ["profit"] } });
    expect(await screen.findByText("Every card is off")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Customize" })).toBeInTheDocument();
  });

  it("is not there without a card to choose", async () => {
    open({});
    await screen.findByText("Nothing to show yet");
    expect(screen.queryByRole("button", { name: "Customize" })).not.toBeInTheDocument();
  });
});
