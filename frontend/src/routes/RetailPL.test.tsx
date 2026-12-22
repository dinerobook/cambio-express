import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import RetailPL from "./RetailPL";
import type { RetailPL as RetailPLData, RetailPLEntries } from "../api/retailPl";
import { setLanguage } from "../i18n";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { englishLeftovers } from "../test/i18n";

// The Retail P&L (owner, 2026-12-22): the statement for any dates,
// amounts typed by hand beside the bank, and an automatic figure a
// person may change. A store that reconciles nothing sees no loss and
// no list of jobs.

const NOV = "/retail-pl?from=2026-11-01&to=2026-11-30";

const line = (
  key: string, name: string, amount_cents: number,
  source: RetailPLData["sales"][number]["source"], over = {},
) => ({ key, name, amount_cents, source, count: 0, auto_cents: null, ...over });

const PL: RetailPLData = {
  d_from: "2026-11-01", d_to: "2026-11-30", days: 30, days_in_book: 30,
  sales: [line("taxable_sales", "Taxable sales", 1_000_000, "book")],
  cost: [line("invoices", "", 600_000, "invoices", { count: 2 })],
  fuel: {
    gallons: 1000, sales_cents: 300_000, no_cost_sales_cents: 0,
    no_cost_gallons: 0, cost_cents: 270_000, bought_cents: 0,
    auto_cost_cents: null, over_short_gallons: 0, over_short_cents: 0,
    profit_cents: 30_000,
    grades: [{
      name: "Regular", gallons: 1000, sales_cents: 300_000,
      cost_cents: 270_000, no_cost_gallons: 0,
    }],
  },
  other_income: [line("lottery_commission", "", 5_000, "lottery")],
  expenses: [
    line("pl_rent", "Rent", 200_000, "typed"),
    line("pl_power", "Power", 30_000, "bank", { auto_cents: 25_000 }),
  ],
  sales_cents: 1_000_000, cost_cents: 600_000, store_profit_cents: 400_000,
  fuel_profit_cents: 30_000, other_income_cents: 5_000,
  gross_profit_cents: 435_000, expenses_cents: 230_000, cash_counted: false,
  cash_over_short_cents: 0, lottery_over_short_cents: 0, over_short_cents: 0,
  net_profit_cents: 205_000,
  left_out: [
    { key: "pl_rent", name: "Rent", amount_cents: 200_000, reason: "typed", bank: false },
    { key: "pl_water", name: "Water", amount_cents: 7_000, reason: "choice", bank: true },
  ],
  checks: {
    register_days_not_in_book: ["2026-11-29"], days_not_closed: [],
    fuel_days_differ: [], fuel_below_empty: [], fuel_big_sticks: [],
    pass_through_in_sales: [], no_goods_cost: false, bank_on_monthly: false,
    bank_rows_without_category: 0,
  },
};
const ENTRIES: RetailPLEntries = {
  rows: [{
    id: 4, day: "2026-11-01", slug: "pl_rent", name: "Rent",
    amount_cents: 200_000, note: "check 101",
  }],
  options: [
    { slug: "goods", name: "", section: "cost" },
    { slug: "fuel", name: "", section: "fuel" },
    { slug: "lottery", name: "", section: "income" },
    { slug: "pl_rent", name: "Rent", section: "expense" },
  ],
};

function routes(over: Record<string, unknown> = {}) {
  return {
    "GET /api/v2/retail-pl": { body: PL },
    "GET /api/v2/retail-pl/entries": { body: ENTRIES },
    "POST /api/v2/retail-pl/entries": { status: 201, body: { ok: true } },
    "PUT /api/v2/retail-pl/entries/4": { body: { ok: true } },
    "DELETE /api/v2/retail-pl/entries/4": { body: { ok: true } },
    "PUT /api/v2/retail-pl/figures": { body: { ok: true } },
    "PUT /api/v2/retail-pl/bank-lines/pl_water": { body: { ok: true } },
    "PUT /api/v2/retail-pl/bank-lines/pl_power": { body: { ok: true } },
    ...over,
  };
}

const show = (at = NOV) => renderRoute(<RetailPL />, { path: "/retail-pl", at });
const rowOf = (text: string) =>
  within(screen.getAllByText(text).map((e) => e.closest("tr")).find(Boolean) as HTMLElement);

afterEach(() => setLanguage("en"));

describe("Retail P&L", () => {
  it("adds up to the net profit, saying where each figure is from", async () => {
    const calls = mockFetch(routes());
    show();
    expect((await screen.findAllByText("$2,050.00")).length).toBeGreaterThan(0);
    expect(calls[0].path).toContain("from=2026-11-01&to=2026-11-30");
    expect(rowOf("Vendor invoices").getByText("-$6,000.00")).toBeInTheDocument();
    expect(rowOf("Vendor invoices").getByText("2 invoices")).toBeInTheDocument();
    expect(rowOf("Power").getByText("Bank")).toBeInTheDocument();
    expect(rowOf("Lottery commission").getByText("Lottery page")).toBeInTheDocument();
    expect(screen.getAllByText("$4,350.00").length).toBeGreaterThan(0);
  });

  it("tells a store that does not count its cash one calm sentence", async () => {
    mockFetch(routes());
    show();
    expect(await screen.findByText(/no over \/ short is counted/)).toBeInTheDocument();
    expect(screen.queryByText("Cash over / short")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Nov 29, 2026" }))
      .toHaveAttribute("href", "/store-book/day?date=2026-11-29");
  });

  it("types an amount: what for, how much, which day", async () => {
    const calls = mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    await userEvent.click(screen.getByRole("button", { name: "Add an amount" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(dialog.getByText("Pick what the money was for.")).toBeInTheDocument();
    expect(dialog.getByText("Type an amount above zero.")).toBeInTheDocument();
    await userEvent.selectOptions(dialog.getByLabelText(/What was it for/), "Goods bought for the store");
    await userEvent.type(dialog.getByLabelText(/Amount/), "1250.50");
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/retail-pl/entries")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/retail-pl/entries")[0].body).toEqual({
      slug: "goods", day: "2026-11-30", amount_cents: 125_050, note: "",
    });
  });

  it("changes a figure that filled itself, starting from it", async () => {
    const calls = mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    await userEvent.click(rowOf("Vendor invoices").getByRole("button", { name: "Change" }));
    const dialog = within(await screen.findByRole("dialog"));
    const box = dialog.getByLabelText(/^Amount/);
    expect(box).toHaveValue("6000");
    expect(dialog.queryByRole("button", { name: "Use the automatic figure" })).not.toBeInTheDocument();
    await userEvent.clear(box);
    await userEvent.type(box, "6100");
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/retail-pl/figures")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/retail-pl/figures")[0].body).toEqual({
      month: "2026-11-01", key: "invoices", amount_cents: 610_000,
    });
  });

  it("shows the automatic figure of a changed one, and goes back to it", async () => {
    const calls = mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    expect(rowOf("Power").getByText("You changed it. Automatic: $250.00")).toBeInTheDocument();
    await userEvent.click(rowOf("Power").getByRole("button", { name: "Change" }));
    await userEvent.click(await screen.findByRole("button", { name: "Use the automatic figure" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/retail-pl/figures")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/retail-pl/figures")[0].body)
      .toMatchObject({ key: "pl_power", amount_cents: null });
  });

  it("changes figures on a whole month only, and says so", async () => {
    mockFetch(routes());
    show("/retail-pl?from=2026-10-01&to=2026-11-30");
    expect(await screen.findByText(/show one whole month/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Change" })).not.toBeInTheDocument();
  });

  it("leaves a bank line out and counts one again", async () => {
    const calls = mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    await userEvent.click(rowOf("Power").getByRole("button", { name: "Leave out" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/retail-pl/bank-lines/pl_power")).toHaveLength(1));
    await userEvent.click(await screen.findByRole("button", { name: "Count Water" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/retail-pl/bank-lines/pl_water")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/retail-pl/bank-lines/pl_water")[0].body).toEqual({ counted: true });
  });

  it("deletes a typed amount after asking", async () => {
    const calls = mockFetch(routes());
    show();
    const row = within((await screen.findByText("check 101")).closest("tr") as HTMLElement);
    await userEvent.click(row.getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("Delete Rent, $2,000.00?")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsTo(calls, "DELETE /api/v2/retail-pl/entries/4")).toHaveLength(1));
  });

  it("only reads for a person without the P&L's Edit", async () => {
    signInAs({ without: ["monthly.update"] });
    mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    for (const name of ["Add an amount", "Change", "Leave out", "Delete", "Count Water"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("shows no English to a person reading Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    expect(englishLeftovers(document.body, ["rpl."])).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Agregar un monto" }));
    await screen.findByRole("dialog");
    expect(englishLeftovers(document.body, ["rpl."])).toEqual([]);
  });
});
