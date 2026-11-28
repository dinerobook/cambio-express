import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import StoreBookAccounts from "./StoreBookAccounts";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { englishLeftovers } from "../test/i18n";

// The chart of accounts: which daily book line each register
// department's sales go to, added or subtracted.
//   - every row says where the department goes and what its latest
//     figure becomes on that line (the page's one rule, made visible);
//   - a choice is not saved until Save, and only changed rows are sent;
//   - a department on Merchandise or on No line has no plus / minus;
//   - a store without the register feed is told so, not shown an error.

const fetchAccounts = vi.fn();
const saveStoreBookAccounts = vi.fn();

// The real hook's cache key, fed by `fetchAccounts`, so what the page
// stores after a save is what it then renders.
vi.mock("../api/storebook", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/storebook")>()),
  useStoreBookAccounts: () => useQuery({
    queryKey: ["storebook", "accounts", 1],
    queryFn: () => fetchAccounts(),
    retry: false,
  }),
  saveStoreBookAccounts: (...a: unknown[]) => saveStoreBookAccounts(...a),
}));

const LAYOUT = [
  {
    column: "sales", label: "Sales",
    sections: [
      { key: "sales", label: "Sales", fields: [
        { key: "taxable_sales", label: "Taxable" },
        { key: "non_taxable_sales", label: "Non tax" },
        { key: "gross_sales", label: "Gross sales" },
        { key: "sales_tax", label: "Sales tax" },
      ] },
      { key: "lottery", label: "Lottery", fields: [
        { key: "lottery_sales", label: "Lottery sales" },
        { key: "lotto_sales", label: "Lotto sales" },
      ] },
      { key: "fuel_sales", label: "Fuel sales", fields: [
        { key: "fuel_amount", label: "Amount", gallons_field: "fuel_gallons" },
      ] },
    ],
  },
  {
    column: "tenders", label: "Tenders",
    sections: [
      { key: "lotto_po", label: "Lotto PO", fields: [
        { key: "lotto_paid_out", label: "Lotto / lottery PO" },
      ] },
      { key: "cards", label: "Cards", fields: [{ key: "cards", label: "Cards" }] },
      { key: "paid_out", label: "Paid out", fields: [
        { key: "paid_out_expenses", label: "Expenses" },
        { key: "paid_out_purchases", label: "Purchases" },
      ] },
    ],
  },
];

function dept(over: Record<string, unknown>) {
  return {
    department_id: 0, name: "", pos_codes: [], department_type: "merchandise",
    is_active: true, line: "merchandise", effect: 1,
    default_line: "merchandise", default_effect: 1, is_default: true,
    last_amount_cents: null,
    ...over,
  };
}

const GROCERY = dept({
  department_id: 1, name: "Grocery", pos_codes: ["28"], last_amount_cents: 50_000,
});
const PAID_OUT = dept({
  department_id: 2, name: "Lottery Paid Out", pos_codes: ["6"],
  department_type: "lottery_cash", line: "lotto_paid_out", effect: -1,
  default_line: "lotto_paid_out", default_effect: -1,
  last_amount_cents: -12_000,
});
const LOTTO = dept({
  department_id: 3, name: "Lotto Paid In", pos_codes: ["36"],
  department_type: "lotto_sell", line: "lotto_sales",
  default_line: "lotto_sales", last_amount_cents: 8_000,
});
const PHONE = dept({
  department_id: 4, name: "Phone cards", pos_codes: ["50", "51"],
  department_type: "service", line: "none", default_line: "none",
  last_amount_cents: 1_500,
});
const FUEL = dept({
  department_id: 5, name: "Fuel 1", pos_codes: ["1024"],
  department_type: "fuel", line: "fuel_amount", default_line: "fuel_amount",
});

function page(over: Record<string, unknown> = {}) {
  return {
    layout: LAYOUT,
    targets: [
      "taxable_sales", "non_taxable_sales", "sales_tax", "lottery_sales",
      "lotto_sales", "fuel_amount", "lotto_paid_out", "cards",
      "paid_out_expenses", "paid_out_purchases",
    ],
    departments: [GROCERY, PAID_OUT, LOTTO, PHONE, FUEL],
    fixed: [
      { line: "sales_tax", source: "tax_collected", detail: "" },
      { line: "cards", source: "payment_types", detail: "3, 4" },
    ],
    last_close: {
      date: "2026-09-14", ready: true, problem: "",
      values: { sales_tax: 4_100, cards: 55_000 }, counts: {},
    },
    ...over,
  };
}

function renderPage() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <MemoryRouter initialEntries={["/store-book/accounts"]}>
      <QueryClientProvider client={qc}>
        <ToastProvider>
          <StoreBookAccounts />
        </ToastProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

/** The list row of one department. */
async function row(name: string) {
  const cell = await screen.findByText(name);
  return within(cell.closest("li") as HTMLElement);
}

beforeEach(() => {
  fetchAccounts.mockReset().mockResolvedValue(page());
  saveStoreBookAccounts.mockReset();
});
afterEach(() => setLanguage("en"));

describe("Chart of accounts", () => {
  it("shows where each department goes and what that puts on the line", async () => {
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    expect(paidOut.getByText("No. 6 · Lottery paid out")).toBeInTheDocument();
    expect(
      paidOut.getByLabelText("Daily book line for Lottery Paid Out"),
    ).toHaveValue("lotto_paid_out");
    // The register sent -120.00; subtracted, the line holds +120.00.
    expect(paidOut.getByText("-$120.00")).toBeInTheDocument();
    expect(paidOut.getByText("+$120.00")).toBeInTheDocument();
    expect(paidOut.getByRole("button", { name: /Subtract/ }))
      .toHaveAttribute("aria-pressed", "true");
    expect(paidOut.getByRole("button", { name: /Add/ }))
      .toHaveAttribute("aria-pressed", "false");

    // Merchandise stays in the tax report split: no plus or minus.
    const grocery = await row("Grocery");
    expect(grocery.getByText("By the tax report")).toBeInTheDocument();
    expect(grocery.queryByRole("button", { name: /Subtract/ })).not.toBeInTheDocument();

    const phone = await row("Phone cards");
    expect(phone.getByText("No. 50, 51 · Other service")).toBeInTheDocument();
    expect(phone.getByText("Not on the sheet")).toBeInTheDocument();

    // Sold nothing on the latest close: no figure to show.
    const fuel = await row("Fuel 1");
    expect(fuel.queryByText(/\$/)).not.toBeInTheDocument();
  });

  it("names a line by its section when its own name says little", async () => {
    renderPage();
    const select = (await row("Grocery"))
      .getByLabelText("Daily book line for Grocery");
    const options = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual([
      "Sales · Taxable", "Sales · Non tax", "Sales tax",
      "Lottery sales", "Lottery · Lotto sales", "Fuel sales",
      "Lotto / lottery PO", "Cards", "Paid out · Expenses",
      "Paid out · Purchases",
      "Merchandise (tax report)", "No line",
    ]);
    // Gross sales is on the sheet but never a place for a department.
    expect(options).not.toContain("Gross sales");
  });

  it("turns the figure around, marks the row and saves only that row", async () => {
    saveStoreBookAccounts.mockResolvedValue(page({
      departments: [
        GROCERY, { ...PAID_OUT, effect: 1, is_default: false }, LOTTO, PHONE, FUEL,
      ],
    }));
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();

    await userEvent.click(paidOut.getByRole("button", { name: /Add/ }));
    // Added, the register's minus stays a minus on the line.
    expect(paidOut.getAllByText("-$120.00")).toHaveLength(2);
    expect(paidOut.getByText("Changed")).toBeInTheDocument();
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual([
      { department_id: 2, line: "lotto_paid_out", effect: 1 },
    ]);
    expect(await screen.findByText("Chart of accounts saved.")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByText("Unsaved changes")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  });

  it("a department put on no line has no plus or minus and is sent as plain", async () => {
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    await userEvent.selectOptions(
      paidOut.getByLabelText("Daily book line for Lottery Paid Out"), "none",
    );
    expect(paidOut.getByText("Not on the sheet")).toBeInTheDocument();
    expect(paidOut.queryByRole("button", { name: /Subtract/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual([
      { department_id: 2, line: "none", effect: 1 },
    ]);
  });

  it("a new line starts on add, and on the type's own minus when it is its line", async () => {
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    const select = paidOut.getByLabelText("Daily book line for Lottery Paid Out");
    await userEvent.selectOptions(select, "cards");
    expect(paidOut.getByRole("button", { name: /Add/ }))
      .toHaveAttribute("aria-pressed", "true");
    await userEvent.selectOptions(select, "lotto_paid_out");
    expect(paidOut.getByRole("button", { name: /Subtract/ }))
      .toHaveAttribute("aria-pressed", "true");
    // Back where it was saved: nothing to save.
    expect(screen.queryByText("Unsaved changes")).not.toBeInTheDocument();
  });

  it("Reset puts a changed department back on what its type says", async () => {
    fetchAccounts.mockResolvedValue(page({
      departments: [
        GROCERY, PAID_OUT,
        { ...LOTTO, line: "lottery_sales", is_default: false },
        PHONE, FUEL,
      ],
    }));
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage();
    const lotto = await row("Lotto Paid In");
    expect(lotto.getByText("Changed")).toBeInTheDocument();
    await userEvent.click(lotto.getByRole("button", {
      name: "Put Lotto Paid In back on what its type says",
    }));
    expect(lotto.getByLabelText("Daily book line for Lotto Paid In"))
      .toHaveValue("lotto_sales");
    expect(lotto.queryByText("Changed")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual([
      { department_id: 3, line: "lotto_sales", effect: 1 },
    ]);
  });

  it("Discard drops what was not saved", async () => {
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    await userEvent.click(paidOut.getByRole("button", { name: /Add/ }));
    await userEvent.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(paidOut.getByRole("button", { name: /Subtract/ }))
      .toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByText("Unsaved changes")).not.toBeInTheDocument();
    expect(saveStoreBookAccounts).not.toHaveBeenCalled();
  });

  it("keeps the choices and says why when the save fails", async () => {
    saveStoreBookAccounts.mockRejectedValue(
      new ApiError(422, "Unknown daily book line 'x'.", {}),
    );
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    await userEvent.click(paidOut.getByRole("button", { name: /Add/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Unknown daily book line 'x'.")).toBeInTheDocument();
    expect(paidOut.getByRole("button", { name: /Add/ }))
      .toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("search and Show narrow the list", async () => {
    renderPage();
    await row("Grocery");
    await userEvent.type(screen.getByLabelText("Search departments"), "lott");
    expect(screen.queryByText("Grocery")).not.toBeInTheDocument();
    expect(screen.getByText("Lottery Paid Out")).toBeInTheDocument();
    expect(screen.getByText("Lotto Paid In")).toBeInTheDocument();
    // A register number finds its department too.
    await userEvent.clear(screen.getByLabelText("Search departments"));
    await userEvent.type(screen.getByLabelText("Search departments"), "1024");
    expect(screen.getByText("Fuel 1")).toBeInTheDocument();
    expect(screen.queryByText("Lottery Paid Out")).not.toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("Search departments"));

    await userEvent.selectOptions(screen.getByLabelText("Show"), "none");
    expect(screen.getByText("Phone cards")).toBeInTheDocument();
    expect(screen.queryByText("Grocery")).not.toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText("Show"), "changed");
    expect(screen.getByText("No department matches.")).toBeInTheDocument();
  });

  it("lists what the register fills itself, with the latest figures", async () => {
    renderPage();
    const fixed = within(
      (await screen.findByText("Filled by the register itself"))
        .closest("section") as HTMLElement,
    );
    expect(fixed.getByText("Payment types 3, 4")).toBeInTheDocument();
    expect(fixed.getByText("$550.00")).toBeInTheDocument();
    expect(fixed.getByText("Tax the register collected")).toBeInTheDocument();
    expect(fixed.getByText("$41.00")).toBeInTheDocument();
  });

  it("says when the latest close cannot be worked out with these choices", async () => {
    fetchAccounts.mockResolvedValue(page({
      last_close: {
        date: "2026-09-14", ready: false, problem: "tax_split",
        values: {}, counts: {},
      },
    }));
    renderPage();
    expect(await screen.findByText(/the latest close cannot be worked out/))
      .toBeInTheDocument();
  });

  it("works before the first day close arrives", async () => {
    fetchAccounts.mockResolvedValue(page({
      last_close: null,
      departments: [{ ...PAID_OUT, last_amount_cents: null }],
    }));
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    expect(screen.getByText(/No day close has arrived/)).toBeInTheDocument();
    expect(paidOut.queryByText(/\$/)).not.toBeInTheDocument();
    expect(paidOut.getByRole("button", { name: /Subtract/ }))
      .toHaveAttribute("aria-pressed", "true");
  });

  it("points at Departments when none has a register number", async () => {
    fetchAccounts.mockResolvedValue(page({ departments: [] }));
    renderPage();
    expect(await screen.findByText("No department has a register number yet"))
      .toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open departments" }))
      .toHaveAttribute("href", "/account/departments");
    expect(screen.queryByRole("button", { name: "Save changes" }))
      .not.toBeInTheDocument();
  });

  it("tells a store without the register feed so, not an error", async () => {
    fetchAccounts.mockRejectedValue(new ApiError(404, "Not on", {}));
    renderPage();
    expect(await screen.findByText("Not switched on for this store"))
      .toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("offers Retry when the page cannot load", async () => {
    fetchAccounts.mockRejectedValue(new ApiError(500, "boom", {}));
    renderPage();
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    expect(paidOut.getByRole("button", { name: /Restar/ }))
      .toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("heading", { name: /Catálogo de cuentas/ }))
      .toBeInTheDocument();
    expect(englishLeftovers(document.body, ["coa."])).toEqual([]);
  });
});
