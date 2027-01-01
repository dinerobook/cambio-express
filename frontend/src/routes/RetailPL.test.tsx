import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import RetailPL from "./RetailPL";
import type { RetailPL as RetailPLData } from "../api/retailPl";
import { setLanguage } from "../i18n";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { englishLeftovers } from "../test/i18n";

// The Retail P&L (owner, 2026-12-22): the statement for any dates, and
// an automatic figure a person may change. Nothing is typed on it
// (owner, 2026-12-30): an expense is the Daily book's. A store that
// reconciles nothing sees no loss and no list of jobs.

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
    line("rec_1", "Rent", 200_000, "typed"),
    line("rec_2", "Power", 30_000, "bank", { auto_cents: 25_000 }),
  ],
  sales_cents: 1_000_000, cost_cents: 600_000, store_profit_cents: 400_000,
  fuel_profit_cents: 30_000, other_income_cents: 5_000,
  gross_profit_cents: 435_000, expenses_cents: 230_000, cash_counted: false,
  cash_over_short_cents: 0,
  net_profit_cents: 205_000,
  left_out: [
    { key: "rec_1", name: "Rent", amount_cents: 200_000, reason: "typed", bank: false },
    { key: "rec_3", name: "Water", amount_cents: 7_000, reason: "choice", bank: true },
  ],
  checks: {
    register_days_not_in_book: ["2026-11-29"], days_not_closed: [],
    cash_days_differ: [],
    fuel_days_differ: [], fuel_below_empty: [], fuel_big_sticks: [], fuel_sold_missing: [], fuel_not_set_up: [],
    pass_through_in_sales: [], no_goods_cost: false,
    bank_rows_without_category: 0,
  },
};
function routes(over: Record<string, unknown> = {}) {
  return {
    "GET /api/v2/auth/session-status": { body: { features: ["module_price_book"] } },
    "GET /api/v2/retail-pl": { body: PL },
    "PUT /api/v2/retail-pl/figures": { body: { ok: true } },
    "PUT /api/v2/retail-pl/bank-lines/rec_3": { body: { ok: true } },
    "PUT /api/v2/retail-pl/bank-lines/rec_2": { body: { ok: true } },
    ...over,
  };
}

const show = (at = NOV) => renderRoute(<RetailPL />, { path: "/retail-pl", at });
const rowOf = (text: string) =>
  within(screen.getAllByText(text).map((e) => e.closest("tr")).find(Boolean) as HTMLElement);

afterEach(() => setLanguage("en"));

const withPl = (over: object) => routes({
  "GET /api/v2/retail-pl": { body: { ...PL, ...over } },
});

describe("Retail P&L", () => {
  it("adds up to the net profit, saying where each figure is from", async () => {
    const calls = mockFetch(routes());
    show();
    expect((await screen.findAllByText("$2,050.00")).length).toBeGreaterThan(0);
    expect(callsTo(calls, "GET /api/v2/retail-pl")[0].path).toContain("from=2026-11-01&to=2026-11-30");
    expect(rowOf("Vendor invoices").getByText("-$6,000.00")).toBeInTheDocument();
    expect(rowOf("Vendor invoices").getByText("2 invoices")).toBeInTheDocument();
    expect(rowOf("Power").getByText("Bank")).toBeInTheDocument();
    expect(rowOf("Lottery Commission").getByText("Estimate")).toBeInTheDocument();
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
    expect(rowOf("Lottery Commission").getByText("Estimate")).toBeInTheDocument();
    expect(rowOf("Lottery Commission").getByRole("button", { name: "Change" })).toBeInTheDocument();
    expect(rowOf("Commission on other sales").getByText("$7.00")).toBeInTheDocument();
    expect(screen.getByText(/^The lottery commission is an estimate/)).toBeInTheDocument();
    expect(screen.getByText(/^The commission on other sales is an estimate/)).toBeInTheDocument();
    unmount();
    // Replaced by the real figure: listed, with the reason.
    mockFetch(routes({
      "GET /api/v2/retail-pl": {
        body: {
          ...PL,
          other_income: [line("line:9", "Lottery Commission", 5_000, "book")],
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

  it("has no place to type an amount", async () => {
    const calls = mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    expect(screen.queryByRole("button", { name: /Add/ })).not.toBeInTheDocument();
    expect(screen.queryByText("Typed by hand")).not.toBeInTheDocument();
    // What was typed says where, and leads there: that month, that name.
    const rent = rowOf("Rent");
    expect(rent.getByText("Expenses tab")).toBeInTheDocument();
    expect(rent.queryByRole("button")).not.toBeInTheDocument();
    expect(rent.getByRole("link", { name: "Open Rent on the Expenses tab" }))
      .toHaveAttribute("href", "/store-book/expenses?year=2026&month=11&category=rec_1");
    expect(calls.map((c) => c.path).filter((path) => path.includes("/entries"))).toEqual([]);
  });

  it("opens other income without the expenses' filter, and nothing on two months", async () => {
    const other = { other_income: [line("rec_7", "ATM commission", 2_000, "typed")] };
    mockFetch(withPl(other));
    const { unmount } = show();
    await screen.findAllByText("$2,050.00");
    expect(rowOf("ATM commission").getByRole("link"))
      .toHaveAttribute("href", "/store-book/expenses?year=2026&month=11");
    unmount();
    mockFetch(withPl(other));
    show("/retail-pl?from=2026-10-01&to=2026-11-30");
    await screen.findAllByText("$2,050.00");
    expect(rowOf("ATM commission").queryByRole("link")).not.toBeInTheDocument();
    cleanup();
    // Someone who may not open that tab is not sent there.
    signInAs({ without: ["expenses.read"] });
    mockFetch(withPl(other));
    show();
    await screen.findAllByText("$2,050.00");
    expect(rowOf("ATM commission").getByText("Expenses tab")).toBeInTheDocument();
    expect(rowOf("ATM commission").queryByRole("link")).not.toBeInTheDocument();
  });

  it("opens a line of two sources to change one", async () => {
    const calls = mockFetch(withPl({
      expenses: [
        line("line:5", "Rent", 50_000, "book", { auto_cents: 40_000 }),
        line("rec_2", "Power", 30_000, "bank"),
        line("rec_1", "Rent", 200_000, "typed"),
      ],
      left_out: [],
    }));
    show();
    await screen.findAllByText("$2,050.00");
    // One Rent, their sum, both places said.
    expect(screen.getAllByText("Rent")).toHaveLength(1);
    const rent = rowOf("Rent");
    expect(rent.getByText("$2,500.00")).toBeInTheDocument();
    expect(rent.getByText("Daily book")).toBeInTheDocument();
    expect(rent.getByText("Expenses tab")).toBeInTheDocument();
    expect(rent.getByText("You changed part of it.")).toBeInTheDocument();
    const opener = rent.getByRole("button", { name: "Rent" });
    expect(opener).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(opener);
    expect(opener).toHaveAttribute("aria-expanded", "true");
    // The part of the Daily book says it was changed; the other opens
    // where it was typed.
    const book = within(screen.getByText("$500.00").closest("tr") as HTMLElement);
    expect(book.getByText("You changed it. Automatic: $400.00")).toBeInTheDocument();
    expect(within(screen.getByText("$2,000.00").closest("tr") as HTMLElement)
      .getByRole("link", { name: "Open Rent on the Expenses tab" })).toBeInTheDocument();
    await userEvent.click(book.getByRole("button", { name: "Change" }));
    await userEvent.click(await screen.findByRole("button", { name: "Use the automatic figure" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/retail-pl/figures")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/retail-pl/figures")[0].body)
      .toMatchObject({ key: "line:5", amount_cents: null });
    await userEvent.click(opener);
    expect(screen.queryByText("$500.00")).not.toBeInTheDocument();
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
      .toMatchObject({ key: "rec_2", amount_cents: null });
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
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/retail-pl/bank-lines/rec_2")).toHaveLength(1));
    await userEvent.click(await screen.findByRole("button", { name: "Count Water" }));
    await waitFor(() => expect(callsTo(calls, "PUT /api/v2/retail-pl/bank-lines/rec_3")).toHaveLength(1));
    expect(callsTo(calls, "PUT /api/v2/retail-pl/bank-lines/rec_3")[0].body).toEqual({ counted: true });
  });

  it("only reads for a person without the P&L's Edit", async () => {
    signInAs({ without: ["retail_pl.update"] });
    mockFetch(routes());
    show();
    await screen.findAllByText("$2,050.00");
    for (const name of ["Change", "Leave out", "Count Water"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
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
    const note = await screen.findByText(/Add the fuel bill on/);
    // The way there, as beside the other two sentences that name it.
    expect(within(note).getByRole("link", { name: "the Expenses tab" }))
      .toHaveAttribute("href", expect.stringMatching(/^\/store-book\/expenses/));
    cleanup();
    signInAs({ without: ["expenses.create"] });
    mockFetch(withPl({ fuel: { ...fuel, has_invoices: false } }));
    show();
    expect(await screen.findByText("Not counted as profit: its cost is not known yet.")).toBeInTheDocument();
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
      expenses: [line("rec_2", "Power", 30_000, "bank", { auto_cents: 0 })],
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
    signInAs({ without: ["retail_pl.update", "expenses.create", "bank_sync.read", "store_book.read"] });
    mockFetch(routes({
      "GET /api/v2/retail-pl": { body: {
        ...PL, expenses: [],
        checks: { ...PL.checks, no_goods_cost: true, bank_rows_without_category: 2 },
      } },
    }));
    show("/retail-pl?from=2026-10-01&to=2026-11-30");
    expect(await screen.findByText("No expenses yet.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/Expenses tab|show one whole month/);
    expect(screen.getByText(/Nov 29, 2026/)).toBeInTheDocument();
    expect(screen.getByText(/pick one in/).textContent).toMatch(/Reconcile/);
  });

  it("sends a store with nothing yet to the Expenses tab", async () => {
    mockFetch(withPl({
      expenses: [], checks: { ...PL.checks, no_goods_cost: true },
    }));
    show();
    const none = await screen.findByText(/^No expenses yet/);
    expect(within(none).getByRole("link", { name: "the Expenses tab" }))
      .toHaveAttribute("href", "/store-book/expenses?year=2026&month=11");
    expect(await screen.findByText(/Add vendor invoices in Purchases/)).toBeInTheDocument();
  });

  it("says why an amount on a name of nobody's, or bank charges of both businesses, do not count", async () => {
    mockFetch(withPl({ left_out: [
      { key: "rec_99", name: "", amount_cents: 500, reason: "no_name", bank: false },
      { key: "bank_charges", name: "", amount_cents: 1_700, reason: "monthly_pl", bank: false },
    ] }));
    show();
    const said = async (name: string) =>
      (await screen.findByText(name)).closest("li")?.textContent;
    expect(await said("No Category")).toMatch(/Its category is not one of the store’s\..*\$5\.00/);
    expect(await said("Bank Charges"))
      .toMatch(/This store’s bank charges are on the Monthly P&L\..*\$17\.00/);
  });

  it("names money left on a money services category", async () => {
    mockFetch(withPl({ left_out: [{
      key: "pl_insurance", name: "Insurance", amount_cents: 9_900,
      reason: "money_services", bank: false,
    }] }));
    show();
    expect(await screen.findByText(/they are switched off/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Count/ })).not.toBeInTheDocument();
  });

  it("names a day whose cash invoices are not what its Daily book holds", async () => {
    const checks = { ...PL.checks, cash_days_differ: [
      { day: "2026-11-12", name: "", gallons: 0, amount_cents: 10_000 },
      { day: "2026-11-13", name: "", gallons: 0, amount_cents: -500 },
    ] };
    mockFetch(withPl({ checks }));
    show();
    const note = (await screen.findByText(/On 2 days the Daily book’s Cash Purchases is not/)).closest("li")!;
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
    expect(englishLeftovers(document.body, ["rpl.", "exp."])).toEqual([]);
  });
});
