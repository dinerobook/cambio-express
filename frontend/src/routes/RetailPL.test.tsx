import { cleanup, screen, waitFor, within } from "@testing-library/react";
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
    auto_cost_cents: null, has_invoices: true,
    over_short_gallons: 0, over_short_cents: 0, profit_cents: 30_000,
    grades: [{
      name: "Regular", gallons: 1000, sales_cents: 300_000,
      cost_cents: 270_000, no_cost_gallons: 0,
    }],
  },
  other_income: [line("lottery_estimate", "", 5_000, "estimate")],
  expenses: [
    line("pl_rent", "Rent", 200_000, "typed"),
    line("pl_power", "Power", 30_000, "bank", { auto_cents: 25_000 }),
  ],
  sales_cents: 1_000_000, cost_cents: 600_000, store_profit_cents: 400_000,
  fuel_profit_cents: 30_000, other_income_cents: 5_000,
  gross_profit_cents: 435_000, expenses_cents: 230_000, cash_counted: false,
  cash_over_short_cents: 0,
  net_profit_cents: 205_000,
  left_out: [
    { key: "pl_rent", name: "Rent", amount_cents: 200_000, reason: "typed", bank: false },
    { key: "pl_water", name: "Water", amount_cents: 7_000, reason: "choice", bank: true },
  ],
  checks: {
    register_days_not_in_book: ["2026-11-29"], days_not_closed: [],
    cash_days_differ: [],
    fuel_days_differ: [], fuel_below_empty: [], fuel_big_sticks: [], fuel_sold_missing: [], fuel_not_set_up: [],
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
    "GET /api/v2/auth/session-status": { body: { features: ["module_price_book"] } },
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
    expect(callsTo(calls, "GET /api/v2/retail-pl")[0].path).toContain("from=2026-11-01&to=2026-11-30");
    expect(rowOf("Vendor invoices").getByText("-$6,000.00")).toBeInTheDocument();
    expect(rowOf("Vendor invoices").getByText("2 invoices")).toBeInTheDocument();
    expect(rowOf("Power").getByText("Bank")).toBeInTheDocument();
    expect(rowOf("Lottery commission").getByText("Estimate")).toBeInTheDocument();
    expect(screen.getAllByText("$4,350.00").length).toBeGreaterThan(0);
  });

  it("says a commission worked out from the percent is an estimate", async () => {
    // Owner, 2026-12-23: the percent on the department, until the
    // statement's figure is typed.
    const estimated: RetailPLData = {
      ...PL,
      other_income: [
        line("lottery_estimate", "", 5_000, "estimate"),
        line("commission_estimate", "", 700, "estimate"),
      ],
    };
    mockFetch(routes({ "GET /api/v2/retail-pl": { body: estimated } }));
    const { unmount } = show();
    await screen.findAllByText("$2,050.00");
    expect(rowOf("Lottery commission").getByText("Estimate")).toBeInTheDocument();
    expect(rowOf("Lottery commission").getByRole("button", { name: "Change" })).toBeInTheDocument();
    expect(rowOf("Commission on other sales").getByText("$7.00")).toBeInTheDocument();
    expect(screen.getByText(/^The lottery commission is an estimate/)).toBeInTheDocument();
    expect(screen.getByText(/^The commission on other sales is an estimate/)).toBeInTheDocument();
    unmount();
    // Replaced by the real figure: listed, with the reason.
    mockFetch(routes({
      "GET /api/v2/retail-pl": {
        body: {
          ...PL,
          other_income: [line("line:9", "Lottery commission", 5_000, "book")],
          left_out: [{
            key: "lottery_estimate", name: "", amount_cents: 5_000,
            reason: "real_commission", bank: false,
          }],
        },
      },
    }));
    setLanguage("es");
    show();
    expect(await screen.findByText(/Ya está la comisión real/)).toBeInTheDocument();
    expect(screen.queryByText(/estimado con el porcentaje/)).toBeNull();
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
    await userEvent.click(screen.getByRole("button", { name: "+ Add amount" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Add amount" }));
    expect(dialog.getByText("Pick what the money was for.")).toBeInTheDocument();
    expect(dialog.getByText("Type an amount above zero.")).toBeInTheDocument();
    await userEvent.selectOptions(dialog.getByLabelText(/What was it for/), "Goods bought for the store");
    await userEvent.type(dialog.getByLabelText(/Amount/), "1250.50");
    await userEvent.click(dialog.getByRole("button", { name: "Add amount" }));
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
    expect(dialog.getByText("Change Vendor invoices, November 2026")).toBeInTheDocument();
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

  it("asks before an emptied box is saved as 0.00", async () => {
    const calls = mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    await userEvent.click(rowOf("Vendor invoices").getByRole("button", { name: "Change" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.clear(dialog.getByLabelText(/^Amount/));
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(callsTo(calls, "PUT /api/v2/retail-pl/figures")).toHaveLength(0);
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/retail-pl/figures")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/retail-pl/figures")[0].body)
      .toMatchObject({ key: "invoices", amount_cents: 0 });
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
    signInAs({ also: ["retail_pl.delete"] });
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
    for (const name of ["+ Add amount", "Change", "Leave out", "Delete", "Count Water"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  const withPl = (over: object) => routes({
    "GET /api/v2/retail-pl": { body: { ...PL, ...over } },
  });

  it("types a name the store does not have yet, like Rent", async () => {
    const calls = mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    await userEvent.click(screen.getByRole("button", { name: "+ Add amount" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.selectOptions(
      dialog.getByLabelText(/What was it for/), "Rent, payroll or something else…",
    );
    await userEvent.type(dialog.getByLabelText(/Amount/), "900");
    await userEvent.click(dialog.getByRole("button", { name: "Add amount" }));
    expect(dialog.getByText("Type a name.")).toBeInTheDocument();
    await userEvent.type(dialog.getByLabelText(/Its name/), " Payroll ");
    await userEvent.click(dialog.getByRole("button", { name: "Add amount" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/retail-pl/entries")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/retail-pl/entries")[0].body).toEqual({
      slug: "new_expense", new_name: "Payroll", day: "2026-11-30",
      amount_cents: 90_000, note: "",
    });
  });

  it("takes no minus on a cost: the page's minus is only how it counts", async () => {
    mockFetch(withPl({
      cost: [line("invoices", "", 610_000, "invoices", { auto_cents: 600_000 })],
    }));
    show();
    await screen.findAllByText("$2,050.00");
    // The automatic figure carries the same sign as the line above it.
    expect(rowOf("Vendor invoices").getByText("You changed it. Automatic: -$6,000.00"))
      .toBeInTheDocument();
    await userEvent.click(rowOf("Vendor invoices").getByRole("button", { name: "Change" }));
    const box = within(await screen.findByRole("dialog")).getByLabelText(/^Amount/);
    await userEvent.clear(box);
    await userEvent.type(box, "-6100");
    expect(box).toHaveValue("6100");
  });

  it("says only what is possible about fuel with no cost", async () => {
    const fuel = { ...PL.fuel, no_cost_sales_cents: 50_000 };
    mockFetch(withPl({ fuel }));
    const first = show();
    expect(await screen.findByText(/press “Change the fuel cost”/)).toBeInTheDocument();
    first.unmount();
    mockFetch(withPl({ fuel }));
    const second = show("/retail-pl?from=2026-10-01&to=2026-11-30");
    expect(await screen.findByText("Not counted as profit. Add its invoice in Fuel → Invoices."))
      .toBeInTheDocument();
    second.unmount();
    mockFetch(withPl({ fuel: { ...fuel, has_invoices: false } }));
    show();
    expect(await screen.findByText(/Type the fuel bill with “\+ Add amount”/)).toBeInTheDocument();
  });

  it("keeps the line of a fuel cost changed to nothing", async () => {
    mockFetch(withPl({ fuel: { ...PL.fuel, cost_cents: 0, auto_cost_cents: 270_000 } }));
    show();
    await screen.findAllByText("$2,050.00");
    const row = rowOf("Cost of the fuel sold");
    expect(row.getByText("$0.00")).toBeInTheDocument();
    expect(row.getByText("You changed it. Automatic: -$2,700.00")).toBeInTheDocument();
  });

  it("cannot leave out a changed line with no bank money behind it", async () => {
    mockFetch(withPl({
      expenses: [line("pl_power", "Power", 30_000, "bank", { auto_cents: 0 })],
    }));
    show();
    await screen.findAllByText("$2,050.00");
    expect(rowOf("Power").getByRole("button", { name: "Change" })).toBeInTheDocument();
    expect(rowOf("Power").queryByRole("button", { name: "Leave out" })).not.toBeInTheDocument();
  });

  it("keeps a changed line whose invoices all went to another line", async () => {
    mockFetch(withPl({
      cost: [line("invoices", "", 200_000, "invoices", { auto_cents: 0 })],
    }));
    show();
    await screen.findAllByText("$2,050.00");
    const row = rowOf("Vendor invoices");
    expect(row.getByText("-$2,000.00")).toBeInTheDocument();
    expect(row.getByText("You changed it. Automatic: $0.00")).toBeInTheDocument();
    await userEvent.click(row.getByRole("button", { name: "Change" }));
    expect(within(await screen.findByRole("dialog"))
      .getByRole("button", { name: "Use the automatic figure" })).toBeInTheDocument();
  });

  it("asks for a shorter period instead of failing to load", async () => {
    const calls = mockFetch(routes());
    show("/retail-pl?from=2025-01-01&to=2026-11-30");
    expect(await screen.findByText("Pick at most 366 days")).toBeInTheDocument();
    expect(callsTo(calls, "GET /api/v2/retail-pl")).toHaveLength(0);
  });

  it("gives a person who only reads whole sentences and no advice", async () => {
    signInAs({ without: ["monthly.update", "bank_sync.read", "store_book.read"] });
    mockFetch(routes({
      "GET /api/v2/retail-pl": { body: {
        ...PL, expenses: [],
        checks: { ...PL.checks, no_goods_cost: true, bank_rows_without_category: 2 },
      } },
      "GET /api/v2/retail-pl/entries": { body: { ...ENTRIES, rows: [] } },
    }));
    show("/retail-pl?from=2026-10-01&to=2026-11-30");
    expect(await screen.findByText("No expenses yet.")).toBeInTheDocument();
    expect(await screen.findByText("Nothing typed for these days.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Add amount|show one whole month/);
    expect(screen.getByText(/Nov 29, 2026/)).toBeInTheDocument();
    expect(screen.getByText(/pick one in/).textContent).toMatch(/Reconcile/);
  });

  it("names a day whose cash invoices are not what its Daily book holds", async () => {
    const checks = { ...PL.checks, cash_days_differ: [
      { day: "2026-11-12", name: "", gallons: 0, amount_cents: 10_000 },
      { day: "2026-11-13", name: "", gallons: 0, amount_cents: -500 },
    ] };
    mockFetch(withPl({ checks }));
    show();
    const note = (await screen.findByText(/On 2 days the Daily book’s Cash purchases is not/)).closest("li")!;
    expect(note.textContent).toMatch(/uses the invoices as they are now/);
    expect(within(note).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([
      expect.stringMatching(/store-book\/day.*2026-11-12/), expect.stringMatching(/store-book\/day.*2026-11-13/),
    ]);
    cleanup();
    setLanguage("es");
    mockFetch(withPl({ checks: { ...checks, cash_days_differ: [checks.cash_days_differ[0]] } }));
    show();
    expect(await screen.findByText(/En 1 día, Compras en efectivo del Libro diario/)).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["rpl."])).toEqual([]);
  });

  it("names the lines we ship in the person's language", async () => {
    setLanguage("es");
    mockFetch(withPl({
      expenses: [line("bank_charges", "Bank charges", 1_000, "bank")],
      checks: { ...PL.checks, pass_through_in_sales: [{ key: "taxable_sales", name: "Taxable" }] },
    }));
    show();
    await screen.findAllByText("$2,050.00");
    expect(document.body.textContent).not.toMatch(/Bank charges|Taxable/);
  });

  it.each([
    ["the store's own field, with the box", "line:7", true, "?tab=fields"],
    ["the store's own field, without the box", "line:7", false, ""],
    ["a built-in one", "taxable_sales", true, ""],
  ])("money passed on that counts as sales: %s", async (_what, key, box, tab) => {
    signInAs({ also: [
      "chart_of_accounts.update", ...(box ? ["custom_fields.update"] : []),
    ] });
    mockFetch(withPl({
      checks: { ...PL.checks, pass_through_in_sales: [{ key, name: "Lotto" }] },
    }));
    show();
    expect(await screen.findByRole("link", { name: "Chart of accounts" }))
      .toHaveAttribute("href", `/account/chart-of-accounts${tab}`);
  });

  it("shows no English to a person reading Spanish", async () => {
    setLanguage("es");
    mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    expect(englishLeftovers(document.body, ["rpl."])).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "+ Agregar monto" }));
    await screen.findByRole("dialog");
    expect(englishLeftovers(document.body, ["rpl."])).toEqual([]);
  });
});
