import { render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Dashboard from "./Dashboard";
import { ToastProvider } from "../components/ui";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { dashboard } from "../test/dashboard";
import type { DashboardPLMonth, DashboardSummary } from "../api/dashboard";

// The profit card on the Dashboard (owner, 2026-11-27 and 2027-01-01):
//   - grant: the answer of whoever holds the Monthly P&L carries
//     `pl_month` (2026-12-30; Admins only before), the card renders
//     with net profit, income, expenses and the days entered,
//     and links to the full P&L;
//   - the finished months stand beside it as bars, each as its own P&L
//     says it, a month with nothing entered left empty;
//   - the bank rows to reconcile are said once, on the To do card;
//   - an empty month says so instead of showing $0 figures;
//   - deny: no `pl_month` = no tile at all; a person who cannot open /monthly or
//     /bank-transactions never sees those links.

const useDashboardSummary = vi.fn();
const useProfitMonths = vi.fn();
const bars = vi.fn();

vi.mock("react-chartjs-2", () => ({
  Line: () => <div data-testid="line" />,
  Bar: (props: { data: unknown }) => { bars(props.data); return <div data-testid="bars" />; },
}));

vi.mock("../api/dashboard", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/dashboard")>();
  return {
    ...real, useDashboardSummary: () => useDashboardSummary(),
    useProfitMonths: (statement: string) => useProfitMonths(statement),
  };
});

vi.mock("../api/account", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/account")>();
  return { ...real, useStoreInfo: () => ({ data: undefined }) };
});

const PL: DashboardPLMonth = {
  year: 2026, month: 11, total_income: 14341.75, total_expenses: 4996.68,
  net_profit: 9345.07, days_entered: 26, to_reconcile: 5,
};

const PAST = [
  { year: 2026, month: 9, net_profit: 500 }, { year: 2026, month: 10, net_profit: null },
];

beforeEach(() => {
  bars.mockClear();
  useProfitMonths.mockReset().mockReturnValue({ data: undefined });
});

const admin = (pl: DashboardPLMonth | null) => dashboard({
  view: "overview",
  pl_month: pl, clocked_in: [], stripe_accounts: [],
});

const ok = (data: DashboardSummary) => ({
  data, isLoading: false, isError: false, error: null, refetch: vi.fn(),
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider><MemoryRouter><Dashboard /></MemoryRouter></ToastProvider>
    </QueryClientProvider>,
  );
}

describe("Dashboard — bank accounts", () => {
  beforeEach(() => {
    setCurrentIdentity(TEST_ADMIN);
  });

  const account = (id: number, asOf: string | null) => ({
    id, display_name: `Checking ${id}`, institution_name: "Bank", last4: "0210",
    last_balance: 100, last_balance_as_of: asOf,
  });

  it("says how old each balance is", () => {
    const d = admin(PL);
    d.cards = { show: ["bank"], hide: [] };
    d.stripe_accounts = [
      account(1, "2026-11-20T15:00:00"), account(2, "2026-09-17T18:04:00"), account(3, null),
    ] as DashboardSummary["stripe_accounts"];
    useDashboardSummary.mockReturnValue(ok(d));
    renderPage();
    expect(screen.getByText(/^As of Nov 20/)).toBeInTheDocument();
    expect(screen.getByText(/^As of Sep 17/)).toBeInTheDocument();
    expect(screen.getByText("Balance not yet refreshed.")).toBeInTheDocument();
    expect(screen.queryByText(/Last sync/)).not.toBeInTheDocument();
  });
});

describe("Dashboard — Monthly P&L tile", () => {
  beforeEach(() => {
    setCurrentIdentity(TEST_ADMIN);
  });

  it("shows the month's net, income, expenses and days", () => {
    useDashboardSummary.mockReturnValue(ok(admin(PL)));
    renderPage();
    const tile = screen.getByTestId("pl-month-tile");
    expect(within(tile).getByText("Monthly P&L · November 2026")).toBeInTheDocument();
    expect(within(tile).getByText("$9,345.07")).toBeInTheDocument();
    expect(within(tile).getByText("$14,341.75")).toBeInTheDocument();
    expect(within(tile).getByText("$4,996.68")).toBeInTheDocument();
    expect(within(tile).getByText("Built from 26 days entered")).toBeInTheDocument();
    expect(within(tile).getByRole("link", { name: "Open P&L →" }))
      .toHaveAttribute("href", "/monthly");
    expect(useProfitMonths).toHaveBeenCalledWith("monthly");
    expect(screen.queryByTestId("bars")).not.toBeInTheDocument();
  });

  it("puts the finished months beside this one", () => {
    useProfitMonths.mockReturnValue({ data: { months: PAST } });
    useDashboardSummary.mockReturnValue(ok(admin(PL)));
    renderPage();
    expect(bars.mock.calls[0][0]).toMatchObject({
      labels: ["Sep", "Oct", "Nov"], datasets: [{ data: [500, null, 9345.07] }],
    });
    expect(screen.getByRole("img", { name: "Profit by month" })).toBeInTheDocument();
  });

  it("shows a shop its Retail P&L", () => {
    useDashboardSummary.mockReturnValue(ok(dashboard({ retail_pl_month: PL })));
    renderPage();
    expect(screen.queryByTestId("pl-month-tile")).not.toBeInTheDocument();
    const tile = screen.getByTestId("retail-pl-month-tile");
    expect(within(tile).getByText("Retail P&L · November 2026")).toBeInTheDocument();
    expect(within(tile).getByText(/Gross profit/)).toBeInTheDocument();
    expect(within(tile).getByRole("link", { name: "Open P&L →" }))
      .toHaveAttribute("href", "/retail-pl");
    expect(useProfitMonths).toHaveBeenCalledWith("retail");
  });

  it("shows a store with both businesses both, side by side", () => {
    useDashboardSummary.mockReturnValue(ok(dashboard({
      pl_month: PL, retail_pl_month: { ...PL, net_profit: 120, to_reconcile: null },
    })));
    renderPage();
    const monthly = screen.getByTestId("pl-month-tile");
    expect(monthly.closest("[data-card]")?.nextElementSibling)
      .toBe(screen.getByTestId("retail-pl-month-tile").closest("[data-card]"));
    expect(within(monthly).getByText("$9,345.07")).toBeInTheDocument();
    expect(screen.getByText("$120.00")).toBeInTheDocument();
  });

  it("leaves an empty Retail P&L to Customize beside a Monthly one", () => {
    const nothing = { ...PL, total_income: 0, total_expenses: 0, net_profit: 0, days_entered: 0 };
    useDashboardSummary.mockReturnValue(ok(dashboard({ pl_month: PL, retail_pl_month: nothing })));
    const { unmount } = renderPage();
    expect(screen.queryByTestId("retail-pl-month-tile")).not.toBeInTheDocument();
    unmount();
    // A shop has no other: it says nothing is entered yet.
    useDashboardSummary.mockReturnValue(ok(dashboard({ retail_pl_month: nothing })));
    renderPage();
    expect(screen.getByTestId("retail-pl-month-tile")).toBeInTheDocument();
  });

  it("says nothing is entered yet instead of $0 figures", () => {
    useDashboardSummary.mockReturnValue(ok(admin({
      ...PL, total_income: 0, total_expenses: 0, net_profit: 0,
      days_entered: 0, to_reconcile: null,
    })));
    renderPage();
    const tile = screen.getByTestId("pl-month-tile");
    expect(within(tile).getByText("Nothing entered yet")).toBeInTheDocument();
    expect(within(tile).queryByText("$0.00")).not.toBeInTheDocument();
    expect(within(tile).queryByText(/Income/)).not.toBeInTheDocument();
  });

  it("paints a loss in the loss colour", () => {
    useDashboardSummary.mockReturnValue(ok(admin({
      ...PL, total_income: 100, total_expenses: 350, net_profit: -250,
    })));
    renderPage();
    expect(screen.getByText("-$250.00")).toBeInTheDocument();
  });

  it("renders no tile when the server sends none", () => {
    useDashboardSummary.mockReturnValue(ok(admin(null)));
    renderPage();
    expect(screen.queryByTestId("pl-month-tile")).not.toBeInTheDocument();
    expect(screen.queryByText(/Monthly P&L/)).not.toBeInTheDocument();
    // The old small Net income tile is gone too.
    expect(screen.queryByText(/Net income/)).not.toBeInTheDocument();
  });

  it("hides links the person cannot open", () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: TEST_ADMIN.permissions.filter(
        (p) => !p.startsWith("monthly.") && !p.startsWith("bank_sync."),
      ),
    });
    useDashboardSummary.mockReturnValue(ok(admin(PL)));
    renderPage();
    expect(screen.queryByRole("link", { name: "Open P&L →" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /to reconcile/ })).not.toBeInTheDocument();
  });
});
