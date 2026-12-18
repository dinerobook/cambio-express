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
const addStoreBookLine = vi.fn();
const updateStoreBookLine = vi.fn();
const deleteStoreBookLine = vi.fn();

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
  addStoreBookLine: (...a: unknown[]) => addStoreBookLine(...a),
  updateStoreBookLine: (...a: unknown[]) => updateStoreBookLine(...a),
  deleteStoreBookLine: (...a: unknown[]) => deleteStoreBookLine(...a),
}));

const LAYOUT = [
  {
    column: "sales", label: "In",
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
    column: "tenders", label: "Out",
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
    discount_line: null, refund_line: null,
    last_discount_cents: null, last_refund_cents: null,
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

/** The Lines tab's rows: every field of a layout, as the server sends. */
function linesOf(layout: typeof LAYOUT, over: Record<string, Record<string, unknown>> = {}) {
  return layout.flatMap((column) => column.sections.flatMap((section) =>
    section.fields.map((f) => ({
      key: f.key, name: f.label, section: section.key, column: column.column,
      custom: section.key === "store_lines", hidden: false, in_use: true,
      always_on: false, in_total: true, type_key: null, type_payout: false,
      code: f.key.startsWith("line:")
        ? f.label.toUpperCase().replace(/[^A-Z0-9]+/g, "_") : f.key.toUpperCase(),
      category: column.column === "tenders" ? "tender" : "revenue",
      source: "entry", formula: null, carry_from: null, used_by: null,
      ...over[f.key],
    }))));
}

// The register's payment type numbers: 1, 3 and 4 placed by the
// store, 8 never placed.
const PAYMENTS = [
  {
    code: "1", name: "", place: "cash",
    last_date: "2026-09-14", last_amount_cents: 192_681,
  },
  {
    code: "3", name: "", place: "card",
    last_date: "2026-09-14", last_amount_cents: 63_390,
  },
  {
    code: "4", name: "Debit", place: "card",
    last_date: "2026-09-14", last_amount_cents: 59_458,
  },
  {
    code: "8", name: "", place: null,
    last_date: "2026-09-14", last_amount_cents: 732,
  },
];

function page(over: Record<string, unknown> = {}) {
  return {
    layout: LAYOUT,
    lines: linesOf(LAYOUT),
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
    payment_types: PAYMENTS,
    ...over,
  };
}

function renderPage(path = "/account/chart-of-accounts") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <MemoryRouter initialEntries={[path]}>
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
  addStoreBookLine.mockReset();
  updateStoreBookLine.mockReset();
  deleteStoreBookLine.mockReset();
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
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [
      {
      department_id: 2, line: "lotto_paid_out", effect: 1,
      discount_line: null, refund_line: null,
    },
    ] });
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
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [
      {
      department_id: 2, line: "none", effect: 1,
      discount_line: null, refund_line: null,
    },
    ] });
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
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [
      {
      department_id: 3, line: "lotto_sales", effect: 1,
      discount_line: null, refund_line: null,
    },
    ] });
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

  it("sends a department's discounts and refunds to lines of their own", async () => {
    const DRINKS = dept({
      department_id: 6, name: "Drinks", pos_codes: ["30"],
      department_type: "merchandise", line: "lottery_sales", is_default: false,
      // Net 930.00: gross 1,000.00, discounts -50.00, refunds -20.00.
      last_amount_cents: 93_000,
      last_discount_cents: -5_000, last_refund_cents: -2_000,
    });
    fetchAccounts.mockResolvedValue(page({ departments: [GROCERY, DRINKS] }));
    saveStoreBookAccounts.mockResolvedValue(page({ departments: [GROCERY, DRINKS] }));
    renderPage();
    const drinks = await row("Drinks");
    const discounts = drinks.getByLabelText("Drinks: discounts go to");
    const refunds = drinks.getByLabelText("Drinks: refunds go to");
    // Left in the sales until the store says otherwise.
    expect(discounts).toHaveValue("");
    expect(refunds).toHaveValue("");
    expect(within(discounts).getAllByRole("option")[0])
      .toHaveTextContent("Leave in sales");
    expect(drinks.getByText("Discounts go to")).toBeInTheDocument();
    expect(drinks.getByText("Refunds go to")).toBeInTheDocument();
    expect(drinks.getByText("Latest close: -$50.00")).toBeInTheDocument();
    expect(drinks.getByText("Latest close: -$20.00")).toBeInTheDocument();
    // Neither apart: the sales line holds the net sale.
    expect(drinks.getByText("+$930.00")).toBeInTheDocument();

    await userEvent.selectOptions(discounts, "paid_out_expenses");
    // Discounts apart: gross less refunds.
    expect(drinks.getByText("+$980.00")).toBeInTheDocument();
    await userEvent.selectOptions(refunds, "cards");
    // Both apart: the gross.
    expect(drinks.getByText("+$1,000.00")).toBeInTheDocument();
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [{
      department_id: 6, line: "lottery_sales", effect: 1,
      discount_line: "paid_out_expenses", refund_line: "cards",
    }] });
  });

  it("puts them back in the sales, and hides them for a department on no line", async () => {
    fetchAccounts.mockResolvedValue(page({
      departments: [{
        ...GROCERY, discount_line: "paid_out_expenses", is_default: false,
      }, PHONE],
    }));
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage();
    const grocery = await row("Grocery");
    const discounts = grocery.getByLabelText("Grocery: discounts go to");
    expect(discounts).toHaveValue("paid_out_expenses");
    expect(grocery.getByText("Changed")).toBeInTheDocument();
    await userEvent.selectOptions(discounts, "");
    expect(grocery.queryByText("Changed")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ departments: [{
      department_id: 1, line: "merchandise", effect: 1,
      discount_line: null, refund_line: null,
    }] });

    const phone = await row("Phone cards");
    expect(phone.queryByLabelText("Phone cards: discounts go to")).not.toBeInTheDocument();
    expect(phone.queryByLabelText("Phone cards: refunds go to")).not.toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    renderPage();
    const paidOut = await row("Lottery Paid Out");
    expect(paidOut.getByRole("button", { name: /Restar/ }))
      .toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("heading", { name: /Catálogo de cuentas/ }))
      .toBeInTheDocument();
    expect(paidOut.getByLabelText("Lottery Paid Out: los descuentos van a"))
      .toHaveValue("");
    expect(paidOut.getAllByRole("option", { name: "Dejar en ventas" }))
      .toHaveLength(2);
    expect(englishLeftovers(document.body, ["coa."])).toEqual([]);
  });
});

// ── The store's own lines ──────────────────────────────────────

// A layout with one line the store added in Sales ("Club Citgo") and
// one in Tenders ("EBT"), as the server sends it.
const OWN_LAYOUT = LAYOUT.map((column) => ({
  ...column,
  sections: [
    ...column.sections,
    ...(column.column === "sales"
      ? [{ key: "store_lines", label: "Your lines", fields: [{ key: "line:7", label: "Club Citgo" }] }]
      : [{ key: "store_lines", label: "Your lines", fields: [{ key: "line:8", label: "EBT" }] }]),
  ],
}));
const OWN = page({
  layout: OWN_LAYOUT,
  lines: linesOf(OWN_LAYOUT, {
    "line:7": { in_use: false },
    "line:8": { in_use: true },
    "cards": { hidden: true },
  }),
  targets: [...page().targets, "line:7", "line:8"],
});

describe("Chart of accounts: the store's own lines", () => {
  it("offers the store's own lines to a department, by their own name", async () => {
    fetchAccounts.mockResolvedValue(OWN);
    renderPage();
    const select = (await row("Grocery"))
      .getByLabelText("Daily book line for Grocery");
    const options = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(options).toContain("Club Citgo");
    expect(options).toContain("EBT");
    // A hidden line is not offered to a department that is not on it.
    expect(options).not.toContain("Cards");
  });

  it("still shows a hidden line where it is the department's choice", async () => {
    fetchAccounts.mockResolvedValue({
      ...OWN,
      departments: [{ ...GROCERY, line: "cards", is_default: false }],
    });
    renderPage();
    const select = (await row("Grocery"))
      .getByLabelText("Daily book line for Grocery");
    expect(select).toHaveValue("cards");
    expect(within(select).getByRole("option", { name: "Cards (off)" })).toBeInTheDocument();
  });

  it("opens the Lines tab from the address and lists every line by column", async () => {
    fetchAccounts.mockResolvedValue(OWN);
    renderPage("/account/chart-of-accounts?tab=lines");
    expect(await screen.findByRole("tab", { name: "Lines", selected: true })).toBeInTheDocument();
    expect(screen.getByText("Club Citgo")).toBeInTheDocument();
    expect(screen.getAllByText("Yours")).toHaveLength(2);
    // Cards is hidden: marked, and its switch off.
    expect(screen.getByRole("switch", { name: "Cards on the daily book" }))
      .not.toBeChecked();
    expect(screen.getByText("Off")).toBeInTheDocument();
    // Tenders: four lines plus EBT, Cards hidden. Sales: seven plus Club Citgo.
    expect(screen.getByText("4 of 5 on")).toBeInTheDocument();
    expect(screen.getByText("8 of 8 on")).toBeInTheDocument();
  });

  it("marks the lines a store cannot switch off, the ones out of the total and a type's line", async () => {
    fetchAccounts.mockResolvedValue({
      ...OWN,
      lines: linesOf(OWN_LAYOUT, {
        "line:7": { in_use: true, type_key: "lottery_cash" },
        "taxable_sales": { always_on: true },
        "sales_tax": { in_total: false },
      }),
    });
    renderPage("/account/chart-of-accounts?tab=lines");
    expect(await screen.findByText("For Lottery paid out")).toBeInTheDocument();
    // A type's line is not tagged as typed by hand.
    expect(screen.getAllByText("Yours")).toHaveLength(1);
    expect(screen.getByText("Always on")).toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: "Taxable on the daily book" }))
      .not.toBeInTheDocument();
    expect(screen.getByText("Not in the total")).toBeInTheDocument();
    // Deposit & balance and Hidden have no line: they are still
    // shown, and say so.
    expect(screen.getAllByText("No lines in this column yet.")).toHaveLength(2);
    expect(screen.getByRole("heading", { name: "Hidden (P&L only)" })).toBeInTheDocument();
    // Every line shows its code.
    expect(screen.getByText("TAXABLE_SALES")).toBeInTheDocument();
  });

  async function openAdd() {
    renderPage("/account/chart-of-accounts?tab=lines");
    await screen.findByRole("tab", { name: "Lines", selected: true });
    await userEvent.click(screen.getByRole("button", { name: "Add line" }));
    return within(await screen.findByRole("dialog"));
  }

  it("adds a line with its name, column and account", async () => {
    addStoreBookLine.mockResolvedValue(OWN);
    const dialog = await openAdd();
    const add = dialog.getByRole("button", { name: "Add line" });
    expect(add).toBeDisabled();
    await userEvent.type(dialog.getByLabelText(/^Name/), "  Club Citgo ");
    // The code the server will make, shown before it is typed.
    expect(dialog.getByLabelText(/^Code/)).toHaveAttribute("placeholder", "CLUB_CITGO");
    await userEvent.selectOptions(dialog.getByLabelText("Column"), "tenders");
    // The category follows the column until somebody picks one.
    expect(dialog.getByLabelText(/^Category/)).toHaveValue("tender");
    await userEvent.click(add);
    await waitFor(() => expect(addStoreBookLine).toHaveBeenCalledWith({
      name: "Club Citgo", column: "tenders", code: undefined, category: "tender",
      in_total: true, source: "entry", formula: undefined, carry_from: undefined,
    }));
    expect(await screen.findByText("Club Citgo added to the daily book.")).toBeInTheDocument();
  });

  it("builds a formula from the lines, signs and settings", async () => {
    addStoreBookLine.mockResolvedValue(OWN);
    const dialog = await openAdd();
    await userEvent.type(dialog.getByLabelText(/^Name/), "Total merchandise");
    await userEvent.selectOptions(
      dialog.getByLabelText("Where its figure comes from"), "formula",
    );
    await userEvent.click(dialog.getByRole("checkbox", { name: /Count in the column total/ }));
    await userEvent.selectOptions(dialog.getByLabelText("Put in a line"), "TAXABLE_SALES");
    await userEvent.click(dialog.getByRole("button", { name: "Put + in the formula" }));
    await userEvent.selectOptions(dialog.getByLabelText("Put in a line"), "NON_TAXABLE_SALES");
    expect(dialog.getByLabelText(/^Formula/)).toHaveValue("TAXABLE_SALES + NON_TAXABLE_SALES");
    await userEvent.click(dialog.getByRole("button", { name: "Add line" }));
    await waitFor(() => expect(addStoreBookLine).toHaveBeenCalledWith(expect.objectContaining({
      name: "Total merchandise", source: "formula", in_total: false,
      formula: "TAXABLE_SALES + NON_TAXABLE_SALES",
    })));
  });

  it("says why a line could not be added", async () => {
    addStoreBookLine.mockRejectedValue(
      new ApiError(422, "Total: no line has the code NOPE.", {}),
    );
    const dialog = await openAdd();
    await userEvent.type(dialog.getByLabelText(/^Name/), "Total");
    await userEvent.click(dialog.getByRole("button", { name: "Add line" }));
    expect(await dialog.findByText("Total: no line has the code NOPE.")).toBeInTheDocument();
  });

  it("hides and shows a line at once", async () => {
    fetchAccounts.mockResolvedValue(OWN);
    updateStoreBookLine.mockResolvedValue(OWN);
    renderPage("/account/chart-of-accounts?tab=lines");
    await userEvent.click(await screen.findByRole("switch", {
      name: "Lottery sales on the daily book",
    }));
    await waitFor(() =>
      expect(updateStoreBookLine).toHaveBeenCalledWith("lottery_sales", { hidden: true }));
    expect(await screen.findByText("Lottery sales is off the daily book."))
      .toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: "Cards on the daily book" }));
    await waitFor(() =>
      expect(updateStoreBookLine).toHaveBeenCalledWith("cards", { hidden: false }));
  });

  // UI-STANDARDS §7: the row opens its form; no Edit item beside it.
  it("opens the store's own line from its row; a built-in one does not open", async () => {
    fetchAccounts.mockResolvedValue(OWN);
    updateStoreBookLine.mockResolvedValue(OWN);
    renderPage("/account/chart-of-accounts?tab=lines");
    await screen.findByText("Club Citgo");
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    // Each column is a kit table with a blank header over the row's
    // other jobs.
    expect(screen.getAllByRole("columnheader", { name: "Line" }).length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole("button", { name: "Open Club Citgo" }));
    const dialog = await screen.findByRole("dialog");
    const box = within(dialog).getByLabelText(/^Name/);
    expect(box).toHaveValue("Club Citgo");
    await userEvent.clear(box);
    await userEvent.type(box, "Club Citgo points");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(updateStoreBookLine).toHaveBeenCalledWith("line:7", expect.objectContaining({
        name: "Club Citgo points", code: undefined, source: "entry",
      })));
    expect(await screen.findByText("Club Citgo points saved.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open Lottery sales" })).not.toBeInTheDocument();
    // Clicking a built-in row opens nothing; its switch still works alone.
    await userEvent.click(screen.getByText("Lottery sales"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("marks a worked-out line and keeps a line a formula uses", async () => {
    fetchAccounts.mockResolvedValue({
      ...OWN,
      lines: linesOf(OWN_LAYOUT, {
        "line:7": {
          in_use: false, source: "formula", formula: "CARDS * 2",
          used_by: "Commission",
        },
      }),
    });
    renderPage("/account/chart-of-accounts?tab=lines");
    const club = within(
      (await screen.findByText("Club Citgo")).closest("tr") as HTMLElement,
    );
    expect(club.getByText("Formula")).toBeInTheDocument();
    // Unused, but a formula names it: no Delete, and it says why.
    expect(club.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    expect(club.getByText("In use — switch it off instead")).toBeInTheDocument();
  });

  it("deletes only an unused line of the store's own, after asking", async () => {
    fetchAccounts.mockResolvedValue(OWN);
    deleteStoreBookLine.mockResolvedValue(page());
    renderPage("/account/chart-of-accounts?tab=lines");
    // EBT holds something: no Delete, only hiding.
    // Its name and its code are both "EBT".
    const ebt = within((await screen.findAllByText("EBT"))[0].closest("tr") as HTMLElement);
    expect(ebt.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    // The Delete is not just gone: the row says what to do instead.
    expect(ebt.getByText("In use — switch it off instead")).toBeInTheDocument();
    const club = within(screen.getByText("Club Citgo").closest("tr") as HTMLElement);
    expect(club.queryByText("In use — switch it off instead")).not.toBeInTheDocument();
    // Built-in lines are never deleted, so they say nothing of it.
    expect(screen.getAllByText("In use — switch it off instead")).toHaveLength(1);
    await userEvent.click(club.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Delete Club Citgo\?/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteStoreBookLine).toHaveBeenCalledWith("line:7"));
    expect(await screen.findByText("Line deleted.")).toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    fetchAccounts.mockResolvedValue(OWN);
    renderPage("/account/chart-of-accounts?tab=lines");
    expect(await screen.findByRole("tab", { name: "Líneas", selected: true })).toBeInTheDocument();
    expect(screen.getAllByText("Tuya")).toHaveLength(2);
    expect(englishLeftovers(document.body, ["coa."])).toEqual([]);
  });
  it("payment types: says where each number goes and saves the changes", async () => {
    saveStoreBookAccounts.mockResolvedValue(page());
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByRole("tab", { name: "Payment types", selected: true })).toBeInTheDocument();
    // A number never placed says so; a placed one does not.
    const three = within(screen.getByText("3").closest("tr") as HTMLElement);
    expect(three.queryByText("Not placed")).not.toBeInTheDocument();
    const eight = within(screen.getByText("8").closest("tr") as HTMLElement);
    expect(eight.getByText("Not placed")).toBeInTheDocument();
    expect(eight.getByText("$7.32")).toBeInTheDocument();
    expect(screen.getByLabelText("Name for payment type 4")).toHaveValue("Debit");

    await userEvent.selectOptions(screen.getByLabelText("Where payment type 8 goes"), "card");
    await userEvent.type(screen.getByLabelText("Name for payment type 8"), "EBT");
    await userEvent.selectOptions(screen.getByLabelText("Where payment type 3 goes"), "none");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreBookAccounts).toHaveBeenCalledTimes(1));
    expect(saveStoreBookAccounts.mock.calls[0][0]).toEqual({ payment_types: [
      { code: "3", place: "none", name: "" },
      { code: "8", place: "card", name: "EBT" },
    ] });
    expect(await screen.findByText("Payment types saved.")).toBeInTheDocument();
  });

  // A tab switch used to drop what was typed (2026-12-17).
  it("payment types: keeps what was changed across a tab switch", async () => {
    renderPage("/account/chart-of-accounts?tab=payments");
    await userEvent.selectOptions(
      await screen.findByLabelText("Where payment type 8 goes"), "card",
    );
    await userEvent.type(screen.getByLabelText("Name for payment type 8"), "EBT");
    await userEvent.click(screen.getByRole("tab", { name: "Lines" }));
    await screen.findByRole("tab", { name: "Lines", selected: true });
    await userEvent.click(screen.getByRole("tab", { name: "Payment types" }));
    expect(await screen.findByLabelText("Where payment type 8 goes")).toHaveValue("card");
    expect(screen.getByLabelText("Name for payment type 8")).toHaveValue("EBT");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("payment types: a name alone cannot save a number with no place", async () => {
    renderPage("/account/chart-of-accounts?tab=payments");
    await userEvent.type(await screen.findByLabelText("Name for payment type 8"), "EBT");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Choose where payment type 8 goes.")).toBeInTheDocument();
    expect(saveStoreBookAccounts).not.toHaveBeenCalled();
  });

  it("payment types: empty until the register sends a day close", async () => {
    fetchAccounts.mockResolvedValue(page({ payment_types: [] }));
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByText("No payment types yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });

  it("payment types read in Spanish", async () => {
    setLanguage("es");
    renderPage("/account/chart-of-accounts?tab=payments");
    expect(await screen.findByRole("tab", { name: "Formas de pago", selected: true })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["pay.", "coa."])).toEqual([]);
  });
});

