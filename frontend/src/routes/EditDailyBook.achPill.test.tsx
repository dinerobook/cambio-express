import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import EditDailyBook from "./EditDailyBook";
import { setCurrentIdentity } from "../lib/auth";
import { setLanguage } from "../i18n";
import { TEST_ADMIN } from "../test/setup";
import type { AchDayState } from "../api/batches";
import type { MTBreakdownRow } from "../api/dailybook";

// The daily book's ACH pill (owner's pick, 2026-12-14): each company
// row of the Services box shows whether that company's ACH pull for
// the day reached the bank: "In bank <date>" once reconciled or
// accepted, "ACH to check" / "ACH changed" when a person must look,
// "ACH not in bank" when it is late, nothing while it is not due.
// Money orders show their own pull on the Money orders tab. The pill
// only reads: Save sends exactly what it sent before.

const DAY = "2026-12-10";

const useDailyReport = vi.fn();
const replaceMTBreakdown = vi.fn();
const updateDailyReport = vi.fn();
const useAchDayStates = vi.fn();

vi.mock("../api/dailybook", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/dailybook")>();
  return {
    ...real,
    useDailyReport: () => useDailyReport(),
    useLineItems: () => LINES,
    useMTBreakdown: () => MT,
    useOpenSettlements: () => NOTHING_OPEN,
    replaceMTBreakdown: (...a: unknown[]) => replaceMTBreakdown(...a),
    updateDailyReport: (...a: unknown[]) => updateDailyReport(...a),
  };
});

vi.mock("../api/batches", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/batches")>();
  return {
    ...real,
    useAchDayStates: (day: string, enabled: boolean) => useAchDayStates(day, enabled),
  };
});

vi.mock("../api/account", () => ({
  useStoreInfo: () => STORE_INFO,
  useSessionStatus: () => SESSION,
}));

const LINES = { data: { items: [] } };
const NOTHING_OPEN = { data: [], isError: false };
const STORE_INFO = { data: { store: { sales_tax_rate: 0 } } };
const SESSION = { data: undefined };

const mtRow = (company: string): MTBreakdownRow => ({
  company, saved_amount: 100, saved_fees: 0, saved_federal_tax: 0,
  saved_commission: 0, auto_amount: 0, auto_fees: 0, auto_federal_tax: 0,
  auto_commission: 0, auto_count: 0, auto_total: 0, saved_total: 100,
});
const MT = {
  data: {
    rows: [mtRow("Intermex"), mtRow("Maxi"), mtRow("Barri")],
    services: [], saved_total: 0, auto_total: 0,
    money_order_companies: ["Intermex", "Maxi"],
  },
  isLoading: false, isFetching: false,
};

const state = (over: Partial<AchDayState>): AchDayState => ({
  company: "Intermex", stream: "transfers", schedule_id: 1,
  scheduled_on: "2026-12-14", bank_day: "2026-12-14", status: "reconciled",
  bank_date: "2026-12-14", difference: null, ...over,
});

function savedDay() {
  const report = new Proxy(
    { locked: false, notes: "", report_date: DAY, money_transfer: 300 },
    { get: (t, k) => (k in t ? t[k as keyof typeof t] : 0) },
  );
  return { data: report, isLoading: false, isFetching: false };
}

async function openBox() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/daily/edit?date=${DAY}`]}>
        <EditDailyBook />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await userEvent.click(screen.getByRole("button", { name: /^(Services|Servicios)/ }));
  return screen.getByRole("dialog");
}

function rowOf(dialog: HTMLElement, company: string) {
  const table = within(dialog).getAllByRole("table")[0];
  return within(table).getByText(company).closest("tr") as HTMLElement;
}

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  useDailyReport.mockReturnValue(savedDay());
  replaceMTBreakdown.mockReset().mockResolvedValue({});
  updateDailyReport.mockReset().mockResolvedValue({});
  useAchDayStates.mockReset().mockReturnValue([
    state({}),
    state({ company: "Maxi", status: "review", difference: -12.5 }),
    state({ company: "Barri", status: "waiting", bank_date: null }),
    state({ company: "Intermex", stream: "money_orders", status: "not_seen", bank_date: null }),
  ]);
});

describe("EditDailyBook — ACH pill on each company row", () => {
  it("asks for the day's pulls only while the box is open", async () => {
    await openBox();
    expect(useAchDayStates).toHaveBeenCalledWith(DAY, false);
    expect(useAchDayStates).toHaveBeenLastCalledWith(DAY, true);
  });

  it("shows In bank, to check, and nothing while not due", async () => {
    const dialog = await openBox();
    expect(rowOf(dialog, "Intermex")).toHaveTextContent("In bank Dec 14, 2026");
    const maxi = rowOf(dialog, "Maxi");
    expect(maxi).toHaveTextContent("ACH to check");
    expect(within(maxi).getByText("ACH to check").closest("span[title]"))
      .toHaveAttribute("title", "Maxi ACH of Dec 14, 2026: -$12.50");
    expect(rowOf(dialog, "Barri")).not.toHaveTextContent(/ACH|In bank/);
    // The money order pull is not a transfer pull.
    expect(rowOf(dialog, "Intermex")).not.toHaveTextContent("not in bank");
  });

  it("shows the money order pull on the Money orders tab", async () => {
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("tab", { name: /^Money orders/ }));
    expect(rowOf(dialog, "Intermex")).toHaveTextContent("ACH not in bank");
    expect(rowOf(dialog, "Maxi")).not.toHaveTextContent(/ACH|In bank/);
  });

  it("shows nothing when there are no pulls (switch off or no permission)", async () => {
    useAchDayStates.mockReturnValue([]);
    const dialog = await openBox();
    expect(within(dialog).queryByText(/In bank|ACH/)).not.toBeInTheDocument();
  });

  it("never changes what Save sends", async () => {
    const dialog = await openBox();
    await userEvent.click(within(dialog).getByRole("button", { name: /^Save/ }));
    const sent = JSON.stringify(replaceMTBreakdown.mock.calls);
    expect(sent).not.toMatch(/ach|in_bank|reconcil/i);
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    try {
      const dialog = await openBox();
      expect(within(dialog).getByText(/^En el banco/)).toBeInTheDocument();
      expect(within(dialog).getByText("ACH por revisar")).toBeInTheDocument();
    } finally {
      setLanguage("en");
    }
  });
});
