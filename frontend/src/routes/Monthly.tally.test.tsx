import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Monthly from "./Monthly";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// The month-end tally (Monthly INVARIANTS "Month-end tally"): one
// answer on top, the two counts, and what is on one side only with a
// link to where it is fixed.

const useTally = vi.fn();
const useMonthly = vi.fn();

vi.mock("../api/monthly", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/monthly")>(),
  useTally: (...a: unknown[]) => useTally(...a),
  useMonthly: (...a: unknown[]) => useMonthly(...a),
  useLoggedMonths: () => ({ data: { months: [{ year: 2027, month: 1 }] } }),
}));
vi.mock("../api/bankSync", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/bankSync")>(),
  usePossibleDoubles: () => ({ data: { rows: [] } }),
}));

const ok = (data: unknown) => ({ data, isLoading: false, isError: false, refetch: vi.fn() });

const TALLY = {
  started: true, opening_day: "2027-01-01", as_of: "2027-01-31", final: true, tallies: true,
  places: [
    { key: "cash", opening: 42000, closing: 39500 },
    { key: "bank", opening: 118000, closing: 127760 },
    { key: "companies", opening: -31000, closing: -33000 },
  ],
  opening: 129000, closing: 134260, net_profit: 10260, taken_out: 5000,
  gap: 0, reasons: [], unexplained: 0, unknown: [], slow: [],
};
const reason = (over: Record<string, unknown>) => (
  { key: "ignored", amount: 1, day: null, text: "", transaction_id: null, ...over });

function show(over: Record<string, unknown> = {}, url = "/monthly?year=2027&month=1&tab=tally") {
  useTally.mockReturnValue(ok({ ...TALLY, ...over }));
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <MemoryRouter initialEntries={[url]}><Monthly /></MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  useTally.mockReset();
  useMonthly.mockReset().mockReturnValue(ok({
    report: null, labels: {}, transactions_enabled: true,
  }));
  setCurrentIdentity(TEST_ADMIN);
});

describe("Month-end tally", () => {
  it("opens from its tab on the P&L", async () => {
    show({}, "/monthly?year=2027&month=1");
    expect(useTally).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("tab", { name: "Tally" }));
    expect(useTally).toHaveBeenCalledWith(2027, 1);
    expect(screen.getByTestId("tally-verdict")).toHaveTextContent("Tallies to the cent");
    await userEvent.click(screen.getByRole("tab", { name: "Statement" }));
    expect(screen.queryByTestId("tally-verdict")).not.toBeInTheDocument();
  });

  it("is not offered to someone who cannot read bank rows", () => {
    setCurrentIdentity({
      ...TEST_ADMIN, permissions: TEST_ADMIN.permissions.filter((p) => p !== "bank_sync.read"),
    });
    show();
    expect(screen.queryByRole("tab", { name: "Tally" })).not.toBeInTheDocument();
    expect(useTally).not.toHaveBeenCalled();
  });

  it("shows the two counts side by side", () => {
    show();
    const [money, pl] = screen.getAllByRole("table");
    const cash = within(money).getByText("Cash, store and office").closest("tr")!;
    expect(cash).toHaveTextContent("$42,000.00");
    expect(cash).toHaveTextContent("-$2,500.00");
    const own = within(money).getByText("The business's own money").closest("tr")!;
    expect(own).toHaveTextContent("+$5,260.00");
    expect(within(pl).getByText("Should have changed by").closest("tr")).toHaveTextContent("$5,260.00");
    expect(screen.queryByText("Money on one side only")).not.toBeInTheDocument();
  });

  it("names what does not tally, with where to fix it", () => {
    show({
      tallies: false, gap: -441, unexplained: -0.5,
      reasons: [
        reason({ key: "needs_answer", amount: -400, day: "2027-01-12", text: "WITHDRAWAL", transaction_id: 7 }),
        reason({ key: "other_cash_out", amount: -50.5, day: "2027-01-14", text: "No idea" }),
        reason({ key: "typed_on_pl", amount: 10, text: "Software" }),
        reason({ key: "typed_total", amount: 0.01, day: "2027-01-15", text: "from_bank" }),
      ],
    });
    expect(screen.getByTestId("tally-verdict")).toHaveTextContent("-$441.00 to explain");
    const bank = screen.getByRole("link", { name: "Bank row to answer" });
    expect(bank).toHaveAttribute(
      "href", "/bank-transactions?posted_from=2027-01-12&posted_to=2027-01-12&q=WITHDRAWAL");
    expect(bank.closest("tr")).toHaveTextContent("-$400.00");
    expect(screen.getByRole("link", { name: "Other cash out" }))
      .toHaveAttribute("href", "/daily/edit?date=2027-01-14");
    expect(screen.getByText("Typed on the P&L").closest("tr")).toHaveTextContent("+$10.00");
    expect(screen.getByText("Typed on the P&L").closest("a")).toBeNull();
    // A column's own name is never shown.
    expect(screen.queryByText(/from_bank/)).not.toBeInTheDocument();
    expect(screen.getByText("Not found yet").closest("tr")).toHaveTextContent("-$0.50");
  });

  it("gives no verdict while a figure is missing", () => {
    show({
      tallies: null, final: false, as_of: "2027-01-09",
      unknown: [{ key: "no_calendar", text: "Maxi" }, { key: "no_balance", text: "Checking" }],
    });
    expect(screen.getByTestId("tally-verdict")).toHaveTextContent("Can't say yet");
    expect(screen.getByText("Maxi has no ACH calendar, so what you owe it is not known.")).toBeInTheDocument();
    expect(screen.getByText("No bank balance saved yet for Checking.")).toBeInTheDocument();
    expect(screen.getByText(/the last day somebody counted the cash/)).toBeInTheDocument();
  });

  it("lists money on its way for too long", () => {
    show({ slow: [reason({ key: "from_bank", amount: -5000, day: "2027-01-10" })] });
    expect(screen.getByRole("heading", { name: /On its way too long/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cash from the bank with no withdrawal" }))
      .toHaveAttribute("href", "/daily/edit?date=2027-01-10");
  });

  it("says when the first tally is", () => {
    show({ started: false, as_of: null, tallies: null, places: [] },
      "/monthly?year=2026&month=12&tab=tally");
    expect(screen.getByText("The first tally is January 2027.")).toBeInTheDocument();
    expect(screen.queryByTestId("tally-verdict")).not.toBeInTheDocument();
  });

  it("shows a retry when it fails", async () => {
    show();
    const refetch = vi.fn();
    useTally.mockReturnValue({
      data: undefined, isLoading: false, isError: true,
      error: new ApiError(500, "boom", null), refetch,
    });
    await userEvent.click(screen.getByRole("tab", { name: "Statement" }));
    await userEvent.click(screen.getByRole("tab", { name: "Tally" }));
    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(refetch).toHaveBeenCalled();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    try {
      show({ tallies: false, gap: 1, reasons: [reason({ key: "ignored", day: "2027-01-02" })] });
      expect(screen.getByTestId("tally-verdict")).toHaveTextContent("+$1.00 por explicar");
      expect(englishLeftovers(document.body, ["tally."])).toEqual([]);
    } finally {
      setLanguage("en");
    }
  });
});
