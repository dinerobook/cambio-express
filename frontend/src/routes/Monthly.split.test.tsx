import { render, screen, waitFor, within } from "@testing-library/react";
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

// The owners' shares of the month (Monthly INVARIANTS "Profit split").

const useMonthly = vi.fn();
const saveProfitOwners = vi.fn();

vi.mock("../api/monthly", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/monthly")>(),
  useMonthly: (...a: unknown[]) => useMonthly(...a),
  saveProfitOwners: (...a: unknown[]) => saveProfitOwners(...a),
  useLoggedMonths: () => ({ data: { months: [{ year: 2027, month: 1 }] } }),
}));
vi.mock("../api/bankSync", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/bankSync")>(),
  usePossibleDoubles: () => ({ data: { rows: [] } }),
}));

const REPORT = {
  id: 1, store_id: 1, year: 2027, month: 1, taxable_sales: 100.01,
  total_income: 100.01, total_expenses: 0, net_profit: 100.01, taken_out: 0,
  cash_carry_forward: 0, notes: "", bank_locked: [], daily_fed: [], auto_figures: [],
  own_lines: [], custom_lines: [], days_entered: 31, uncounted_days: [], saved: true,
};
const TWO = [{ name: "Ana", percent: 50 }, { name: "Luis", percent: 50 }];

function page(over: Record<string, unknown>) {
  const data = { report: REPORT, labels: {}, close: null, can_close: false, owners: TWO, ...over };
  useMonthly.mockReturnValue({ data, isLoading: false, isError: false, refetch: vi.fn() });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/monthly?year=2027&month=1"]}><Monthly /></MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}
const row = (name: string) => screen.getByText(name).closest("tr")!;
const without = (perm: string) => setCurrentIdentity({
  ...TEST_ADMIN, permissions: TEST_ADMIN.permissions.filter((p) => p !== perm),
});

beforeEach(() => {
  useMonthly.mockReset();
  saveProfitOwners.mockReset().mockResolvedValue({ owners: TWO });
  setCurrentIdentity(TEST_ADMIN);
});

describe("Profit split", () => {
  it("splits the net profit to the cent, or an amount typed", async () => {
    page({});
    expect(row("Ana")).toHaveTextContent("50%");
    expect(row("Ana")).toHaveTextContent("$50.01");
    expect(row("Luis")).toHaveTextContent("$50.00");
    const box = screen.getByLabelText(/Amount to split/);
    await userEvent.clear(box);
    await userEvent.type(box, "3000");
    expect(row("Ana")).toHaveTextContent("$1,500.00");
    await userEvent.click(screen.getByRole("button", { name: "Use net profit" }));
    expect(row("Ana")).toHaveTextContent("$50.01");
    expect(saveProfitOwners).not.toHaveBeenCalled();
  });

  it("saves the owners once they add up to 100%", async () => {
    page({ owners: [] });
    expect(screen.queryByLabelText("Amount to split")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Set up owners" }));
    const box = within(screen.getByRole("dialog"));
    await userEvent.type(box.getByLabelText(/Owner 1/), "Ana");
    await userEvent.clear(box.getByLabelText(/Share %/));
    await userEvent.type(box.getByLabelText(/Share %/), "60");
    expect(box.getByRole("status")).toHaveTextContent("add up to 60%, not 100%");
    expect(box.getByRole("button", { name: "Save" })).toBeDisabled();
    // A new owner starts with what is left.
    await userEvent.click(box.getByRole("button", { name: "Add owner" }));
    await userEvent.type(box.getByLabelText(/Owner 2/), "Luis");
    await userEvent.click(box.getByRole("button", { name: "Save" }));
    expect(saveProfitOwners).toHaveBeenCalledWith(
      [{ name: "Ana", percent: 60 }, { name: "Luis", percent: 40 }]);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("takes the split away with no owners, and shows the server's reason", async () => {
    saveProfitOwners.mockRejectedValueOnce(new ApiError(422, "Two owners have the same name.", null));
    page({});
    await userEvent.click(screen.getByRole("button", { name: "Owners and shares" }));
    const box = within(screen.getByRole("dialog"));
    await userEvent.click(box.getByRole("button", { name: "Save" }));
    expect(await box.findByText("Two owners have the same name.")).toBeInTheDocument();
    await userEvent.click(box.getByRole("button", { name: "Remove owner 2" }));
    await userEvent.click(box.getByRole("button", { name: "Remove owner 1" }));
    await userEvent.click(box.getByRole("button", { name: "Save" }));
    expect(saveProfitOwners).toHaveBeenLastCalledWith([]);
  });

  it("is not there for who may not see the shares", () => {
    page({ owners: null });
    expect(screen.queryByText("Profit split")).not.toBeInTheDocument();
  });

  it("offers no change without the box, nor in a closed month", () => {
    without("profit_split.update");
    page({});
    expect(row("Ana")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Owners and shares" })).not.toBeInTheDocument();
  });

  it("has nothing to set up without the box", () => {
    without("profit_split.update");
    page({ owners: [] });
    expect(screen.queryByText("Profit split")).not.toBeInTheDocument();
  });

  it("keeps a closed month's shares as they were", () => {
    page({ close: { closed_at: "2027-02-01T18:00:00Z", closed_by: "", tallied: true, changes: [] } });
    expect(row("Luis")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Owners and shares" })).not.toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    try {
      page({});
      await userEvent.click(screen.getByRole("button", { name: "Dueños y porcentajes" }));
      expect(englishLeftovers(document.body, ["split."])).toEqual([]);
    } finally {
      setLanguage("en");
    }
  });
});
