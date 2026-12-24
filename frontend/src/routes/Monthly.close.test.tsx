import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import EditMonthly from "./EditMonthly";
import Monthly from "./Monthly";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Closing a month (Monthly INVARIANTS "Closing a month"): who may, what
// the server refuses, and what a closed month shows.

const useMonthly = vi.fn();
const closeMonth = vi.fn();
const reopenMonth = vi.fn();

vi.mock("../api/monthly", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/monthly")>(),
  useMonthly: (...a: unknown[]) => useMonthly(...a),
  closeMonth: (...a: unknown[]) => closeMonth(...a),
  reopenMonth: (...a: unknown[]) => reopenMonth(...a),
  useLoggedMonths: () => ({ data: { months: [{ year: 2027, month: 1 }] } }),
  usePLCategories: () => ({ data: { rows: [] }, isLoading: false }),
}));
vi.mock("../api/bankSync", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/bankSync")>(),
  usePossibleDoubles: () => ({ data: { rows: [] } }),
}));

const REPORT = {
  id: 1, store_id: 1, year: 2027, month: 1, taxable_sales: 100, bank_charges_total: 5,
  total_income: 100, total_expenses: 5, net_profit: 95, taken_out: 0, cash_carry_forward: 0,
  notes: "", bank_locked: [], daily_fed: [], auto_figures: [], own_lines: [], custom_lines: [],
  days_entered: 31, uncounted_days: [], saved: true,
};
const CLOSED = {
  closed_at: "2027-02-01T18:00:00Z", closed_by: "Dana Reyes", tallied: true, changes: [],
};

const page = (over: Record<string, unknown>, el = <Monthly />) => {
  const data = {
    report: REPORT, labels: { bank_charges_total: "Bank fees" }, transactions_enabled: true,
    close: null, can_close: true, ...over,
  };
  useMonthly.mockReturnValue({ data, isLoading: false, isError: false, refetch: vi.fn() });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/monthly?year=2027&month=1"]}>{el}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
};
const refused = (code: string, message: string) => (
  new ApiError(409, message, { detail: { code, message } }));
const without = (perm: string) => setCurrentIdentity({
  ...TEST_ADMIN, permissions: TEST_ADMIN.permissions.filter((p) => p !== perm),
});
const button = (name: string) => screen.getByRole("button", { name });

beforeEach(() => {
  useMonthly.mockReset();
  closeMonth.mockReset().mockResolvedValue(CLOSED);
  reopenMonth.mockReset().mockResolvedValue({ reopened: true });
  setCurrentIdentity(TEST_ADMIN);
});

describe("Closing a month", () => {
  it("closes after a confirm", async () => {
    page({});
    await userEvent.click(button("Close month"));
    expect(closeMonth).not.toHaveBeenCalled();
    const box = within(screen.getByRole("dialog"));
    await userEvent.click(box.getByRole("button", { name: "Close month" }));
    expect(closeMonth).toHaveBeenCalledWith(2027, 1, false);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("says why the server refused, in the popup", async () => {
    closeMonth.mockRejectedValue(refused("does_not_tally", "This month does not tally yet."));
    page({});
    await userEvent.click(button("Close month"));
    const box = within(screen.getByRole("dialog"));
    await userEvent.click(box.getByRole("button", { name: "Close month" }));
    expect(await box.findByText("This month does not tally yet.")).toBeInTheDocument();
  });

  it("asks once more when there is no tally to go by", async () => {
    closeMonth.mockRejectedValueOnce(refused("no_tally", "x"));
    page({});
    await userEvent.click(button("Close month"));
    const box = within(screen.getByRole("dialog"));
    await userEvent.click(box.getByRole("button", { name: "Close month" }));
    await userEvent.click(await box.findByRole("button", { name: "Close without a tally" }));
    expect(closeMonth).toHaveBeenLastCalledWith(2027, 1, true);
  });

  it("is not offered while the month runs", () => {
    page({ can_close: false });
    expect(screen.queryByRole("button", { name: "Close month" })).not.toBeInTheDocument();
  });

  it("is not offered without the box", () => {
    without("month_close.update");
    page({});
    expect(screen.queryByRole("button", { name: "Close month" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Edit" })).toBeInTheDocument();
  });

  it("shows a closed month as closed, with no Edit", () => {
    page({ close: CLOSED });
    expect(screen.getByTestId("month-closed")).toHaveTextContent(/Closed.*Dana Reyes/);
    expect(screen.queryByRole("link", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Close month" })).not.toBeInTheDocument();
    expect(screen.queryByText("Live")).not.toBeInTheDocument();
    expect(screen.queryByText(/updates as you enter more/)).not.toBeInTheDocument();
    expect(screen.queryByText(/read differently/)).not.toBeInTheDocument();
  });

  it("lists what moved since", async () => {
    page({
      close: {
        ...CLOSED, tallied: false,
        changes: [{ line: "bank_charges_total", name: "", was: 5, now: 12 },
          { line: "plc_4", name: "Ice sold", was: 20, now: 0 }],
      },
    });
    expect(screen.getByTestId("month-closed")).toHaveTextContent("Closed without a tally");
    await userEvent.click(screen.getByText("2 lines would read differently now"));
    expect(screen.getByText("Bank fees: closed at $5.00, now $12.00")).toBeInTheDocument();
    expect(screen.getByText("Ice sold: closed at $20.00, now $0.00")).toBeInTheDocument();
  });

  it("reopens after a confirm, and shows a failure", async () => {
    reopenMonth.mockRejectedValueOnce(new Error("offline"));
    page({ close: CLOSED });
    await userEvent.click(button("Reopen"));
    const box = within(screen.getByRole("dialog"));
    await userEvent.click(box.getByRole("button", { name: "Reopen" }));
    expect(await box.findByText("Could not reopen the month.")).toBeInTheDocument();
    await userEvent.click(box.getByRole("button", { name: "Reopen" }));
    expect(reopenMonth).toHaveBeenLastCalledWith(2027, 1);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("offers no Reopen without the box", () => {
    without("month_close.update");
    page({ close: CLOSED });
    expect(screen.queryByRole("button", { name: "Reopen" })).not.toBeInTheDocument();
  });

  it("has no form for a closed month", () => {
    page({ close: CLOSED }, <EditMonthly />);
    expect(screen.getByText(/This month is closed/)).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    try {
      page({ close: { ...CLOSED, changes: [{ line: "over_short", name: "", was: 0, now: 1 }] } });
      expect(screen.getByTestId("month-closed")).toHaveTextContent("Cerrado");
      expect(englishLeftovers(document.body, ["close."])).toEqual([]);
    } finally {
      setLanguage("en");
    }
  });
});
