import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import EditMonthly from "./EditMonthly";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Monthly P&L editor. Pinned here (api/Modules/Monthly/INVARIANTS.md):
//   - Every line is an open box, whatever fills it, the store's own
//     categories too; what fills it is said under the box.
//   - Only the lines the person changed are sent (`figures`), so a
//     save never freezes a figure that filled itself.
//   - A box back on its automatic figure is sent as null.
//   - The store's own line names are what the operator reads.
//   - A refused save shows the server's reason and stays on the page.

const updateMonthly = vi.fn();
const useMonthly = vi.fn();
const usePLCategories = vi.fn();

vi.mock("../api/monthly", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/monthly")>();
  return {
    ...real,
    updateMonthly: (...a: unknown[]) => updateMonthly(...a),
    useMonthly: (...a: unknown[]) => useMonthly(...a),
    usePLCategories: () => usePLCategories(),
  };
});

// A stable object: the form re-hydrates whenever `data` changes
// identity, which would wipe the operator's typing.
const detail = {
  report: {
    id: 1, store_id: 1, year: 2026, month: 9,
    taxable_sales: 1000, non_taxable: 0, boost_mobile: 25,
    other_expense_1: 7, bank_charges_total: 18.5,
    // derived columns the server owns
    cash_purchases: 300, cash_expenses: 120, check_cashing_fees: 60,
    cash_payroll: 500, return_check_gl: -5,
    total_income: 1085, total_expenses: 950, net_profit: 135,
    notes: "Sept notes",
    bank_locked: ["bank_charges_total"], daily_fed: ["cash_expenses"],
    auto_figures: [
      { line: "bank_charges_total", amount: 18.5, source: "bank" },
      { line: "cash_expenses", amount: 120, source: "daily" },
      { line: "return_check_gl", amount: -5, source: "returns" },
    ],
    own_lines: [] as string[],
    custom_lines: [] as unknown[],
  },
  labels: { other_expense_1: "Bank Fee" },
};

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname + loc.search}</div>;
}

let qc: QueryClient;

function renderPage(url = "/monthly/edit?year=2026&month=9") {
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[url]}>
          <EditMonthly />
          <Where />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

const box = (name: string) => screen.getByLabelText(new RegExp(`^\\$?\\s*${name}`));
const retype = async (name: string, value: string) => {
  await userEvent.clear(box(name));
  if (value) await userEvent.type(box(name), value);
};
const save = async () => {
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(updateMonthly).toHaveBeenCalledTimes(1));
  return updateMonthly.mock.calls[0][2];
};
const cat = (id: number, name: string, extra = {}) => ({
  id, slug: `plc_${id}`, name, section: "expense", archived: false,
  in_use: 0, parent: "", ...extra,
});
const withReport = (extra: object) => useMonthly.mockReturnValue({
  data: { ...detail, report: { ...detail.report, ...extra } },
  isLoading: false, isFetching: false, isError: false,
});

describe("EditMonthly", () => {
  beforeEach(() => {
    qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    updateMonthly.mockReset();
    updateMonthly.mockResolvedValue(detail);
    usePLCategories.mockReturnValue({ data: { enabled: true, rows: [] }, isLoading: false });
    useMonthly.mockReset();
    useMonthly.mockReturnValue({
      data: detail, isLoading: false, isFetching: false, isError: false,
    });
  });

  // Retired (owner, 2026-12-23): the fee is on the returned check.
  it.each([
    [{ return_check_hold_fees: 0 }, false],
    [{ return_check_hold_fees: 12 }, true],
    [{ return_check_hold_fees: 0, own_lines: ["return_check_hold_fees"] }, true],
  ])("return check hold fees box with %j: shown %s", async (extra, shown) => {
    withReport(extra);
    renderPage();
    expect(await screen.findByLabelText(/Boost Mobile/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/Return check hold fees/) != null).toBe(shown);
  });

  it("sends only the lines the person changed", async () => {
    renderPage();
    await retype("Taxable sales", "1234.50");
    expect(await save()).toEqual({
      notes: "Sept notes", figures: { taxable_sales: 1234.5 },
    });
    expect(updateMonthly.mock.calls[0].slice(0, 2)).toEqual([2026, 9]);
    // Saved -> toast, then back to the report.
    expect(await screen.findByText("Monthly P&L saved.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/monthly?year=2026&month=9"));
  });

  it("sends nothing when a line was typed and put back", async () => {
    renderPage();
    await retype("Taxable sales", "5");
    await retype("Taxable sales", "1000");
    expect((await save()).figures).toEqual({});
  });

  it("invalidates the cached month so the P&L page shows the new numbers", async () => {
    // The P&L page's cached copy of September, as it was before the edit.
    qc.setQueryData(["monthly", "report", 1, 2026, 9], detail);
    qc.setQueryData(["monthly", "months", 1], []);
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.getByTestId("where"))
      .toHaveTextContent("/monthly?year=2026&month=9"));
    expect(qc.getQueryState(["monthly", "report", 1, 2026, 9])?.isInvalidated)
      .toBe(true);
    expect(qc.getQueryState(["monthly", "months", 1])?.isInvalidated)
      .toBe(true);
  });

  it("does not invalidate anything when the save is refused", async () => {
    qc.setQueryData(["monthly", "report", 1, 2026, 9], detail);
    updateMonthly.mockRejectedValue(new ApiError(500, "Boom", null));
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Boom");
    expect(qc.getQueryState(["monthly", "report", 1, 2026, 9])?.isInvalidated)
      .toBe(false);
  });

  it("shows an error with Retry, not a zero form, when the month fails to load", async () => {
    const refetch = vi.fn();
    useMonthly.mockReturnValue({
      data: undefined, isLoading: false, isFetching: false, isError: true,
      refetch,
    });
    renderPage();
    expect(screen.getByRole("alert"))
      .toHaveTextContent("Could not load this month's P&L.");
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
    expect(updateMonthly).not.toHaveBeenCalled();
  });

  it("sends notes edits", async () => {
    renderPage();
    const notes = screen.getByDisplayValue("Sept notes");
    await userEvent.clear(notes);
    await userEvent.type(notes, "Reconciled");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateMonthly).toHaveBeenCalled());
    expect(updateMonthly.mock.calls[0][2].notes).toBe("Reconciled");
  });

  it("keeps a line the bank fills open, and the typed figure is sent", async () => {
    renderPage();
    expect(box("Bank charges")).toHaveValue("18.50");
    expect(box("Bank charges")).toBeEnabled();
    expect(screen.getByText("From the bank: $18.50")).toBeInTheDocument();
    await retype("Bank charges", "20");
    expect((await save()).figures).toEqual({ bank_charges_total: 20 });
  });

  it("opens the daily books' own lines and the returned checks too", async () => {
    renderPage();
    expect(screen.getByText("From the daily book: $120.00")).toBeInTheDocument();
    expect(screen.getByText("From returned checks: -$5.00")).toBeInTheDocument();
    await retype("Cash expenses", "150.25");
    await retype("Returned check", "-9");
    await retype("Over / short", "-12.5");
    expect((await save()).figures).toEqual({
      cash_expenses: 150.25, return_check_gl: -9, over_short: -12.5,
    });
  });

  it("sends 0 for a line cleared over an automatic figure", async () => {
    renderPage();
    await retype("Bank charges", "");
    expect((await save()).figures).toEqual({ bank_charges_total: 0 });
  });

  it("sends a cleared line as 0: the server knows it says nothing", async () => {
    renderPage();
    await retype("Boost Mobile", "");
    expect((await save()).figures).toEqual({ boost_mobile: 0 });
  });

  it("goes back to the automatic figure with Use", async () => {
    withReport({
      bank_charges_total: 25, bank_locked: [], own_lines: ["bank_charges_total"],
    });
    renderPage();
    expect(box("Bank charges")).toHaveValue("25.00");
    await userEvent.click(screen.getByRole("button", { name: /^Use: From the bank/ }));
    expect(box("Bank charges")).toHaveValue("18.50");
    expect((await save()).figures).toEqual({ bank_charges_total: null });
  });

  it("lists the store's own categories, with or without a figure", async () => {
    withReport({
      custom_lines: [
        { id: 4, slug: "plc_4", name: "Security", section: "expense", amount: 80, parent: "", parent_name: "" },
        { id: 9, slug: "plc_9", name: "Old one", section: "expense", amount: 3, parent: "", parent_name: "" },
      ],
      auto_figures: [{ line: "plc_4", amount: 80, source: "bank" }],
    });
    usePLCategories.mockReturnValue({
      data: {
        enabled: true,
        rows: [
          cat(4, "Security"), cat(5, "Water", { parent: "other_taxes" }),
          cat(6, "ATM income", { section: "income" }),
          cat(7, "Gone", { archived: true }), cat(9, "Old one", { archived: true }),
        ],
      },
      isLoading: false,
    });
    renderPage();
    expect(box("Security")).toHaveValue("80.00");
    expect(screen.getByText("From the bank: $80.00")).toBeInTheDocument();
    expect(screen.getByText("Part of Taxes and licenses")).toBeInTheDocument();
    // An archived category shows only while the month has a figure on it.
    expect(box("Old one")).toHaveValue("3.00");
    expect(screen.queryByLabelText(/Gone/)).not.toBeInTheDocument();
    await retype("Water", "45");
    await retype("ATM income", "60");
    expect((await save()).figures).toEqual({ plc_5: 45, plc_6: 60 });
  });

  it("labels lines with the store's own names", () => {
    renderPage();
    expect(screen.getByLabelText(/^\$?\s*Bank Fee/)).toHaveValue("7.00");
    expect(screen.queryByLabelText(/Other expense 1/)).not.toBeInTheDocument();
    // An unrenamed line keeps the shipped name.
    expect(screen.getByLabelText(/^\$?\s*Money order rent/)).toBeInTheDocument();
  });

  it("offers a retired line only where there is money on it or a name", () => {
    useMonthly.mockReturnValue({
      data: {
        report: { ...detail.report, boost_mobile: 12, bill_payment_charge: 0 },
        labels: { other_income_2: "ATM" },
      },
      isLoading: false, isFetching: false, isError: false,
    });
    renderPage();
    expect(screen.getByLabelText(/^\$?\s*Boost Mobile/)).toHaveValue("12.00");
    expect(screen.getByLabelText(/^\$?\s*ATM/)).toBeInTheDocument();
    for (const gone of [/Bill payments/, /Phone top-ups/, /Other income 1/, /Other expense 2/]) {
      expect(screen.queryByLabelText(gone)).not.toBeInTheDocument();
    }
  });

  it("starts a month with no row empty", async () => {
    useMonthly.mockReturnValue({
      data: { report: null, labels: {} },
      isLoading: false, isFetching: false, isError: false,
    });
    renderPage();
    expect(screen.getByLabelText(/^\$?\s*Taxable sales/)).toHaveValue("");
    expect((await save()).figures).toEqual({});
  });

  it("shows the server's reason when a save is refused", async () => {
    updateMonthly.mockRejectedValue(new ApiError(422, "Month is closed.", null));
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Month is closed.");
    expect(screen.getByTestId("where")).toHaveTextContent("/monthly/edit");
  });

  it("asks before discarding edits on Cancel", async () => {
    renderPage();
    await userEvent.type(screen.getByLabelText(/^\$?\s*Taxable sales/), "5");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("Discard unsaved changes?")).toBeInTheDocument();
    expect(screen.getByTestId("where")).toHaveTextContent("/monthly/edit");
  });

  it("asks for a month when the URL has none", () => {
    renderPage("/monthly/edit");
    expect(screen.getByText("No month picked")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the monthly P&L" }))
      .toHaveAttribute("href", "/monthly");
    // ...and no request for month 0 of year 0 goes out.
    expect(useMonthly).toHaveBeenCalledWith(undefined, undefined);
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("offers no form without a store", () => {
    setCurrentIdentity({ ...TEST_ADMIN, role: "superadmin", store_id: null });
    renderPage();
    expect(screen.getByText(/Sign in as a store admin/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });
});

describe("EditMonthly in Spanish", () => {
  beforeEach(() => {
    qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    updateMonthly.mockReset();
    updateMonthly.mockResolvedValue(detail);
    usePLCategories.mockReturnValue({ data: { enabled: true, rows: [] }, isLoading: false });
    useMonthly.mockReset();
    useMonthly.mockReturnValue({
      data: detail, isLoading: false, isFetching: false, isError: false,
    });
  });

  it("labels the form in Spanish and keeps the store's own names", async () => {
    // A Spanish store's own name ("Bank Fee" would read as English).
    useMonthly.mockReturnValue({
      data: { ...detail, labels: { other_expense_1: "Cargo del banco" } },
      isLoading: false, isFetching: false, isError: false,
    });
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: "Editar P&L mensual" })).toBeInTheDocument();
    expect(screen.getByLabelText(/^\$?\s*Ventas gravables/)).toHaveValue("1,000.00");
    expect(screen.getByLabelText(/^\$?\s*Cargo del banco/)).toHaveValue("7.00");
    expect(screen.getByText("Del banco: $18.50")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Retirado" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cámbieles el nombre" }))
      .toHaveAttribute("href", "/account/categories");
    expect(englishLeftovers(document.body, ["pl."])).toEqual([]);

    await userEvent.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(updateMonthly).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("P&L mensual guardado.")).toBeInTheDocument();
  });
});
