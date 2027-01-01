import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import PurchaseInvoiceForm from "./PurchaseInvoiceForm";
import type { InvoiceDetail, InvoiceLineRow, PriceBookItem } from "../api/catalog";
import { callsTo, mockFetch, type MockRequest } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { ITEM, scanOf } from "../test/priceBookItem";
import { pause, startKeyClock } from "../test/keyClock";
import { invoiceDetail, invoiceLine } from "../test/purchaseInvoice";
import { renderRouteWithGuard, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";

// The retail price, decided on the line of a purchase invoice
// (owner, 2026-12-29). Each test is a row of
// api/Modules/Catalog/SCENARIOS.md, "The retail price on a line":
//   - Price and margin say each other; another cost moves the margin.
//   - What the item made before stands beside what it makes now, with the
//     price that keeps it.
//   - A price is of the item and of its group, on every line, and goes
//     in the price book when the invoice is verified, never by itself.
//   - Who may not change prices reads them.

const API = "/api/v2/catalog";
const COLA = "Cola 12oz";
/** Bought at $1.60 before, sold at $2.00: 20%. */
const AT_20 = { item_cost: 1.6, item_price: 2, item_case_cost: 38.4 };
/** Now at $43.20 a case of 24, so $1.80 each: 10%. */
const DEARER = invoiceLine({ ...AT_20, unit_cost: 43.2, line_total: 86.4 });
const NO_ITEM = {
  item_id: null, item_name: "", item_pos_code: "", item_case_size: null,
  item_case_cost: null, item_cost: null, item_price: null,
};
const NEW_ITEM = { ...NO_ITEM, new_code: "070000000012" };
const GROUP = { item_price_group_id: 5, item_price_group_name: "20 oz soda" };

let calls: MockRequest[] = [];
/** What the search under the scan box lists. */
let listed: PriceBookItem[] = [];

function open(
  lines: Partial<InvoiceLineRow>[], over: Partial<InvoiceDetail> = {}, saved: object = {},
) {
  const invoice = invoiceDetail({
    lines: lines.map((l, i) => ({ ...DEARER, id: i + 1, ...l })),
    paper_total: null, ...over,
  });
  const scanned: PriceBookItem = { ...ITEM, cost: 1.6, price: 2, case_cost: 38.4 };
  calls = mockFetch({
    [`GET ${API}/invoices/5`]: { body: { invoice } },
    [`PUT ${API}/invoices/5`]: {
      body: {
        invoice, items_cost_updated: 0, prices_to_check: 0, prices_changed: 0,
        prices_at_register: 0,
        verified_now: false, ...saved,
      },
    },
    [`GET ${API}/vendors`]: {
      body: { vendors: [{ id: 3, name: "Coca-Cola Bottling" }, { id: 4, name: "Frio" }] },
    },
    [`GET ${API}/price-groups`]: {
      body: { price_groups: [{ id: 5, name: "20 oz soda", item_count: 12, price: 2 }] },
    },
    [`GET ${API}/products/lookup`]: { body: scanOf({ item: scanned }) },
    [`GET ${API}/items`]: {
      body: {
        rows: listed, page: 1, per_page: 8, total: listed.length, total_pages: 1,
      },
    },
    "GET /api/v2/dayclose/departments": {
      body: { departments: [{ id: 2, name: "Drinks", pos_codes: [] }] },
    },
  });
  return renderRouteWithGuard(<PurchaseInvoiceForm />, {
    path: "/purchase-invoices/:id", at: "/purchase-invoices/5",
  });
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const box = (label: string, name = COLA) =>
  screen.getByLabelText<HTMLInputElement>(`${name}: ${label}`);
const noBox = (label: string, name = COLA) => screen.queryByLabelText(`${name}: ${label}`);
/** A line, from top to bottom. */
const line = (nth = 0) => document.querySelectorAll<HTMLElement>("form ol > li")[nth];
const ready = () => screen.findByText("UPC 012345678905");
const typed = (el: HTMLElement, value: string) => {
  fireEvent.focus(el);
  fireEvent.change(el, { target: { value } });
  fireEvent.blur(el);
};
/** The Retail price of every line. */
const priceNow = () => screen.getAllByLabelText<HTMLInputElement>(/: Retail price$/)
  .map((el) => el.value);
/** The lines as the page sends them. */
async function save(): Promise<Record<string, unknown>[]> {
  await userEvent.click(button("Save"));
  await waitFor(() => expect(callsTo(calls, `PUT ${API}/invoices/5`)).toHaveLength(1));
  return (callsTo(calls, `PUT ${API}/invoices/5`)[0].body as { lines: Record<string, unknown>[] }).lines;
}

beforeEach(() => {
  vi.setSystemTime(new Date("2026-10-02T18:00:00Z"));
  setLanguage("en");
  signInAs();
  startKeyClock();
  listed = [];
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe("InvoicePrices: one row", () => {
  /** The boxes beside each other, by their names. */
  const row = (label: string, name?: string) => {
    const boxes = box(label, name).closest("[class*=_boxes]");
    return [...boxes!.querySelectorAll(".ds-field__label")].map((el) => el.textContent);
  };

  it("what it cost, its price and its margin, with no words between them", async () => {
    open([{}, {
      item_id: 11, item_name: "Gum", item_pos_code: "070000000012",
      buy_unit: "each", units_per_case: null,
    }]);
    await ready();
    expect(row("Total cost")).toEqual([
      "Quantity", "Bought by", "Units in a case", "Case cost", "Case discount",
      "Total cost", "Retail price", "Margin %",
    ]);
    expect(row("Total cost", "Gum")).toEqual([
      "Quantity", "Bought by", "Unit cost", "Discount", "Total cost", "Retail price", "Margin %",
    ]);
    expect(line()).not.toHaveTextContent(/customer pays/i);
  });

  it("a new item has its department there too", async () => {
    open([{ ...NEW_ITEM, description: "Gum" }]);
    await screen.findByText("UPC 070000000012");
    expect(row("Total cost", "Gum")).toEqual([
      "Quantity", "Bought by", "Units in a case", "Case cost", "Case discount",
      "Total cost", "Retail price", "Margin %", "Department",
    ]);
  });
});

describe("InvoicePrices: the boxes", () => {
  it("the price and the margin say each other", async () => {
    open([{}]);
    await ready();
    expect(box("Retail price")).toHaveValue("2.00");
    expect(box("Margin %")).toHaveValue("10.00");
    typed(box("Retail price"), "2.25");
    expect(box("Margin %")).toHaveValue("20.00");
    expect(line()).toHaveTextContent("Profit on one $0.45");
    typed(box("Margin %"), "40");
    expect(box("Retail price")).toHaveValue("3.00");
    expect(line()).toHaveTextContent("Profit on one $1.20");
    expect(line()).toHaveTextContent("New price, was $2.00. The item gets it when you verify.");
    expect(await save()).toMatchObject([{ new_price: 3, unit_cost: 43.2 }]);
  });

  it("a price nobody touched is not sent", async () => {
    open([{}]);
    await ready();
    expect(line()).not.toHaveTextContent("New price");
    typed(screen.getByLabelText(`How many of ${COLA}`), "3");
    expect(await save()).toMatchObject([{ quantity: 3, new_price: null }]);
  });

  it("another cost moves the margin, never the price", async () => {
    open([{}]);
    await ready();
    typed(box("Retail price"), "2.40");
    typed(box("Case discount"), "7.20"); // one is $1.50
    expect(line()).toHaveTextContent("Unit cost after the discount $1.50");
    expect(box("Retail price")).toHaveValue("2.40");
    expect(box("Margin %")).toHaveValue("37.50");
    expect(box("Total cost")).toHaveValue("72.00");
    expect(await save()).toMatchObject([
      { new_price: 2.4, unit_cost: 43.2, discount: 7.2, line_total: 72 },
    ]);
  });

  it("typed back, it is no new price", async () => {
    open([{}]);
    await ready();
    typed(box("Retail price"), "2.40");
    expect(line()).toHaveTextContent("New price, was $2.00");
    typed(box("Retail price"), "2");
    expect(line()).not.toHaveTextContent("New price");
    typed(screen.getByLabelText(`How many of ${COLA}`), "3");
    expect(await save()).toMatchObject([{ new_price: null }]);
  });

  it("an emptied price is the one it has", async () => {
    open([{}]);
    await ready();
    const price = box("Retail price");
    fireEvent.focus(price);
    fireEvent.change(price, { target: { value: "" } });
    // Empty while somebody types another; the old one once they leave.
    expect(price).toHaveValue("");
    fireEvent.blur(price);
    expect(box("Retail price")).toHaveValue("2.00");
    expect(line()).not.toHaveTextContent("New price");
  });

  it("without a cost there is no margin to type", async () => {
    open([{ unit_cost: 0, line_total: 0 }]);
    await ready();
    expect(box("Margin %")).toBeDisabled();
    expect(box("Margin %")).toHaveAccessibleDescription("Type the unit cost first.");
    expect(line()).not.toHaveTextContent("Profit on one");
    typed(box("Retail price"), "2.40"); // the price can be typed all the same
    typed(box("Case cost"), "43.20");
    expect(box("Margin %")).toBeEnabled();
    expect(box("Margin %")).toHaveValue("25.00");
  });

  it("an emptied margin gives the price back, a 0 is a margin", async () => {
    open([{}]);
    await ready();
    const margin = box("Margin %");
    fireEvent.focus(margin);
    for (const value of ["1", ""]) fireEvent.change(margin, { target: { value } });
    expect(margin).toHaveValue("");
    expect(box("Retail price")).toHaveValue("2.00"); // not $1.80, what it costs
    fireEvent.blur(margin);
    expect(box("Margin %")).toHaveValue("10.00");
    expect(line()).not.toHaveTextContent("New price");
    typed(box("Margin %"), "0");
    expect(box("Retail price")).toHaveValue("1.80");
    expect(box("Margin %")).toHaveValue("0.00");
    // Emptied after another price was typed, that one is the price.
    typed(box("Retail price"), "2.40");
    typed(box("Margin %"), "");
    expect(box("Retail price")).toHaveValue("2.40");
  });

  it("a new item with no price yet can be sold at what it costs", async () => {
    open([{ ...NEW_ITEM, description: "Spark 16oz", unit_cost: 36, line_total: 72 }]);
    await screen.findByText("UPC 070000000012");
    typed(box("Margin %", "Spark 16oz"), "0");
    expect(box("Retail price", "Spark 16oz")).toHaveValue("1.50");
    typed(box("Margin %", "Spark 16oz"), "");
    expect(box("Retail price", "Spark 16oz")).toHaveValue("1.50");
  });

  it("the margin typed again gives the price it had", async () => {
    // 33.19% of $70.14 alone would be $104.98.
    open([{
      buy_unit: "each", units_per_case: null, item_price: 104.99, item_cost: 70.14,
      unit_cost: 70.14, line_total: 140.28,
    }]);
    await ready();
    const margin = box("Margin %");
    fireEvent.focus(margin);
    fireEvent.change(margin, { target: { value: "40" } });
    expect(box("Retail price")).toHaveValue("116.90");
    fireEvent.change(margin, { target: { value: "33.19" } });
    expect(box("Retail price")).toHaveValue("104.99");
  });

  it.each([
    ["Retail price", "the end"], ["Retail price", "all of it"],
    ["Margin %", "the end"], ["Margin %", "all of it"],
  ])(
    "a scan with the cursor in %s, on %s, leaves every price alone", async (label, where) => {
      vi.useRealTimers();
      // The margin of $104.99 is 33.19%, and 33.19% of $70.14 is $104.98.
      const carton = {
        ...GROUP, buy_unit: "each" as const, units_per_case: null, item_price: 104.99,
        item_cost: 70.14, unit_cost: 70.14, line_total: 140.28,
      };
      // The register raised the other one of the group alone.
      open([carton, { ...carton, item_id: 10, item_name: "Gold carton", item_pos_code: "012345678912", item_price: 109.99 }]);
      await screen.findByText("UPC 012345678912");
      const first = priceNow();
      const user = userEvent.setup({ delay: null });
      await user.click(box(label, "Gold carton"));
      if (where === "all of it") box(label, "Gold carton").select();
      pause();
      await user.keyboard("012345678905{Enter}");
      await waitFor(() => expect(screen.getByLabelText(`How many of ${COLA}`)).toHaveValue("3"));
      expect(priceNow()).toEqual(first);
      expect(document.body).not.toHaveTextContent("New price");
    },
  );
});

describe("InvoicePrices: a group the register gave two prices", () => {
  // The register sold the cola at $2.19, so the price book has it; the
  // others of its group follow when they are sold.
  const two = () => open([
    { ...GROUP, item_price: 2.19 },
    { ...GROUP, item_id: 10, item_name: "Lemon 20oz", item_pos_code: "012345678912", item_price: 1.99 },
  ]);
  const both = () => [box("Retail price").value, box("Retail price", "Lemon 20oz").value];

  it.each([
    ["the price typed back", "Retail price", ["2.4", "2.19"]],
    ["an emptied price", "Retail price", ["2.4", ""]],
    ["an emptied margin", "Margin %", ["40", ""]],
  ])("%s is no new price, on no line", async (_how, label, keys) => {
    two();
    await ready();
    fireEvent.focus(box(label));
    for (const value of keys) fireEvent.change(box(label), { target: { value } });
    fireEvent.blur(box(label));
    expect(both()).toEqual(["2.19", "1.99"]);
    expect(document.body).not.toHaveTextContent("New price");
    expect((await save()).map((l) => l.new_price)).toEqual([null, null]);
  });

  it.each([
    ["the price typed back", "Retail price", ["2", "2.", "2.1", "2.19"]],
    ["an emptied margin", "Margin %", ["4", "40", ""]],
  ])("%s by keys leaves the new price of the group", async (_how, label, keys) => {
    two();
    await ready();
    typed(box("Retail price", "Lemon 20oz"), "2.19");
    fireEvent.focus(box(label));
    for (const value of keys) fireEvent.change(box(label), { target: { value } });
    fireEvent.blur(box(label));
    expect(both()).toEqual(["2.19", "2.19"]);
    // Emptied, or its own price typed anew: nobody has a new one.
    typed(box("Retail price"), "");
    expect(both()).toEqual(["2.19", "1.99"]);
  });

  it("the price of one of them typed on the other is the group's", async () => {
    two();
    await ready();
    typed(box("Retail price", "Lemon 20oz"), "2.19");
    expect(both()).toEqual(["2.19", "2.19"]);
    // Taken off and back again, it is as it was.
    await userEvent.click(button(/Lemon 20oz.*Remove|Remove.*Lemon 20oz/));
    await userEvent.click(button("Undo"));
    expect(both()).toEqual(["2.19", "2.19"]);
    // Only the lemon says it has a new one.
    expect(screen.getAllByText(/New price, was/)).toHaveLength(1);
    expect(document.body).toHaveTextContent(
      "Every item of “20 oz soda” gets this price when you verify.");
    expect((await save()).map((l) => l.new_price)).toEqual([2.19, 2.19]);
  });

  it("saved for the group, then sold at it: the others still get it", async () => {
    open([{ ...GROUP, item_price: 2.49, new_price: 2.49 }]);
    await ready();
    expect(line()).toHaveTextContent("Every item of “20 oz soda” gets this price when you verify.");
    expect(line()).not.toHaveTextContent("New price");
    typed(screen.getByLabelText(`How many of ${COLA}`), "3");
    expect(await save()).toMatchObject([{ new_price: 2.49 }]);
  });

  it("opened again, the price saved on the one is there on both", async () => {
    open([
      { ...GROUP, item_price: 2.19 },
      { ...GROUP, item_id: 10, item_name: "Lemon 20oz", item_pos_code: "012345678912", item_price: 1.99, new_price: 2.49 },
    ]);
    await ready();
    expect(both()).toEqual(["2.49", "2.49"]);
  });

  it("a scan with the cursor in the price of the one leaves the other's new one", async () => {
    vi.useRealTimers();
    two();
    await ready();
    typed(box("Retail price", "Lemon 20oz"), "2.19");
    const user = userEvent.setup({ delay: null });
    await user.click(box("Retail price"));
    pause();
    await user.keyboard("012345678905{Enter}");
    await waitFor(() => expect(screen.getByLabelText(`How many of ${COLA}`)).toHaveValue("3"));
    expect(both()).toEqual(["2.19", "2.19"]);
  });

  it("goods that came in after all have the price of their item", async () => {
    open([
      { ...GROUP, item_price: 2.19, is_return: true },
      { ...GROUP, item_id: 10, item_name: "Lemon 20oz", item_pos_code: "012345678912", item_price: 1.99 },
    ]);
    await ready();
    await userEvent.click(button("Change to received"));
    expect(both()).toEqual(["2.19", "1.99"]);
    expect((await save()).map((l) => l.new_price)).toEqual([null, null]);
  });
});

describe("InvoicePrices: whose line it is", () => {
  it("every item says its UPC", async () => {
    open([{}, { item_id: 10, item_name: "Milk", item_pos_code: "041383090219" }, {
      ...NEW_ITEM, description: "Spark 16oz",
    }]);
    await ready();
    const codes = screen.getAllByText(/^UPC \d+$/).map((el) => el.textContent);
    expect(codes.sort()).toEqual(["UPC 012345678905", "UPC 041383090219", "UPC 070000000012"]);
    // The name of one the store has goes to its page.
    expect(screen.getByRole("link", { name: "Milk" })).toHaveAttribute("href", "/price-book/10");
    expect(screen.queryByRole("link", { name: "Spark 16oz" })).toBeNull();
  });

  it("a new item has its department, price and margin on its line", async () => {
    open([{ ...NEW_ITEM, description: "Spark 16oz", unit_cost: 36, line_total: 72 }]); // $1.50 each
    await screen.findByText("UPC 070000000012");
    typed(box("Margin %", "Spark 16oz"), "40");
    expect(box("Retail price", "Spark 16oz")).toHaveValue("2.50");
    const department = within(line()).getByLabelText(/^Department/);
    fireEvent.change(department, { target: { value: "2" } });
    expect(line()).toHaveTextContent("Profit on one $1.00");
    // Nothing it made before, so nothing it "was".
    expect(line()).not.toHaveTextContent(/New price|To keep|was /);
    // The popup says the same.
    await userEvent.click(button("Spark 16oz: change"));
    const popup = within(await screen.findByRole("dialog"));
    expect(popup.getByLabelText(/^Retail price/)).toHaveValue("2.50");
    expect(popup.getByLabelText(/^Margin %/)).toHaveValue("40.00");
    await userEvent.click(popup.getByRole("button", { name: "Done" }));
    expect(await save()).toMatchObject([{ new_price: 2.5, new_department_id: 2 }]);
  });

  it.each([
    ["typed with Enter", false], ["with Enter on its list", true],
  ])("the vendor's number %s is that item, never a new one", async (_how, onList) => {
    vi.useRealTimers();
    listed = onList ? [{ ...ITEM, item_number: "7712" }] : [];
    open([{ item_id: 10, item_name: "Milk", item_pos_code: "041383090219" }]);
    await screen.findByText("UPC 041383090219");
    const user = userEvent.setup({ delay: null });
    await user.type(screen.getByLabelText("Scan an item, or type its UPC or name"), "7712");
    if (onList) await screen.findByRole("option", { name: /Vendor's item number: 7712/ });
    await user.keyboard("{Enter}");
    await ready();
    expect(screen.queryByText("New item")).toBeNull();
    const [asked] = callsTo(calls, `GET ${API}/products/lookup`);
    expect(asked.url.searchParams.get("code")).toBe("7712");
    expect(asked.url.searchParams.get("by_hand")).toBe("true");
    // The number is one of this invoice's vendor.
    expect(asked.url.searchParams.get("vendor_id")).toBe("3");
  });

  it("another vendor picked, the same number is asked for again", async () => {
    vi.useRealTimers();
    open([{ item_id: 10, item_name: "Milk", item_pos_code: "041383090219" }]);
    await screen.findByText("UPC 041383090219");
    const user = userEvent.setup({ delay: null });
    const find = screen.getByLabelText("Scan an item, or type its UPC or name");
    await user.type(find, "7712{Enter}");
    await ready();
    await user.selectOptions(screen.getByLabelText(/^Vendor/), "4");
    await user.type(find, "7712{Enter}");
    await waitFor(() => expect(callsTo(calls, `GET ${API}/products/lookup`).map(
      (c) => c.url.searchParams.get("vendor_id"))).toEqual(["3", "4"]));
  });
});

describe("InvoicePrices: beside what it made before", () => {
  it("a cost that went up offers the price that keeps the margin", async () => {
    open([{}]);
    await ready();
    expect(line()).toHaveTextContent("▲ went up, was $1.60");
    expect(line()).toHaveTextContent("Margin was 20%");
    expect(line()).toHaveTextContent("Profit on one $0.20");
    expect(line()).toHaveTextContent("To keep 20%");
    await userEvent.click(button(`${COLA}: Use $2.29`));
    expect(box("Retail price")).toHaveValue("2.29");
    expect(box("Margin %")).toHaveValue("21.40");
    // It is done: nothing more is offered.
    expect(screen.queryByRole("button", { name: /Use \$/ })).toBeNull();
    expect(await save()).toMatchObject([{ new_price: 2.29 }]);
  });

  it("the item's margin goal is what the price offered reaches", async () => {
    open([{ item_margin_goal: 40 }]);
    await ready();
    expect(line()).toHaveTextContent("To reach 40%");
    expect(button(`${COLA}: Use $3.09`)).toBeInTheDocument(); // 1.80 / 0.6 = 3.00
  });

  it("a cost that went down says so, and the price can follow", async () => {
    open([{ unit_cost: 36, line_total: 72 }]); // $1.50 each
    await ready();
    expect(line()).toHaveTextContent("▼ went down, was $1.60");
    expect(line()).toHaveTextContent("Margin was 20%");
    expect(box("Margin %")).toHaveValue("25.00");
    expect(line()).not.toHaveTextContent("To keep");
    typed(box("Retail price"), "1.89");
    expect(await save()).toMatchObject([{ new_price: 1.89 }]);
  });

  it("the same cost as before says neither", async () => {
    open([{ unit_cost: 38.4, line_total: 76.8 }]);
    await ready();
    expect(line()).not.toHaveTextContent(/went|was \d/);
  });

  it("under the cost it says what is lost", async () => {
    open([{}]);
    await ready();
    typed(box("Retail price"), "1.50");
    expect(line()).toHaveTextContent("You lose $0.30 on each one");
    expect(box("Margin %")).toHaveValue("-20.00");
    expect(await save()).toMatchObject([{ new_price: 1.5 }]);
  });
});

describe("InvoicePrices: whose price it is", () => {
  it("a free case makes the paid one cheaper, and its margin says so", async () => {
    // One case at $43.20 and one free: $0.90 each, not $1.80.
    open([{ quantity: 1, line_total: 43.2 },
      { quantity: 1, unit_cost: 43.2, discount: 43.2, line_total: 0 }]);
    await screen.findAllByText("UPC 012345678905");
    for (const nth of [0, 1]) {
      expect(line(nth)).toHaveTextContent("Unit cost over all its lines $0.90");
      expect(within(line(nth)).getByLabelText(/: Margin %$/)).toHaveValue("55.00");
      expect(line(nth)).not.toHaveTextContent(/The item's cost stays|To keep/);
    }
  });

  it("a price group is one price, on all its lines", async () => {
    open([
      { ...GROUP },
      { ...GROUP, item_id: 10, item_name: "Lemon 20oz", item_pos_code: "012345678912" },
      { item_id: 11, item_name: "Milk", item_pos_code: "041383090219", item_price: 3.49 },
      // The same item again, bought at another cost.
      { ...GROUP, buy_unit: "each", units_per_case: null, unit_cost: 1.7, line_total: 3.4 },
    ]);
    await screen.findByText("UPC 041383090219");
    typed(box("Retail price", "Lemon 20oz"), "2.49");
    const prices = [0, 1, 2, 3].map((i) => (
      within(line(i)).getByLabelText<HTMLInputElement>(/: Retail price$/).value));
    expect([...prices].sort()).toEqual(["2.49", "2.49", "2.49", "3.49"]);
    expect(await screen.findAllByText(
      "New price, was $2.00. All 12 items of “20 oz soda” get it when you verify.",
    )).toHaveLength(3);
    const sent = await save();
    expect(sent.map((l) => [l.item_id, l.new_price])).toEqual(
      expect.arrayContaining([[9, 2.49], [10, 2.49], [11, null], [9, 2.49]]),
    );
  });

  it("an item the cashier prices has no price box", async () => {
    open([{ item_price: null }]);
    await ready();
    expect(noBox("Retail price")).toBeNull();
    expect(noBox("Margin %")).toBeNull();
    expect(line()).toHaveTextContent("The cashier types the price");
  });

  it("goods sent back have no price box", async () => {
    open([{ is_return: true, new_price: 2.29 }]);
    await ready();
    expect(noBox("Retail price")).toBeNull();
    expect(line()).not.toHaveTextContent("Retail price");
    // It came in after all: the box is there again.
    await userEvent.click(button("Change to received"));
    expect(box("Retail price")).toBeInTheDocument();
  });

  it("a charge has no price and no discount", async () => {
    open([
      { ...NO_ITEM, description: "Delivery", buy_unit: "each", units_per_case: null, quantity: 1, unit_cost: 5, line_total: 5 },
      { ...NO_ITEM, description: "Bags", store_use: true, units_per_case: null, quantity: 1, unit_cost: 20, line_total: 20 },
    ]);
    await waitFor(() => expect(line(1)).toBeDefined());
    for (const name of ["Delivery", "Bags"]) {
      for (const label of ["Retail price", "Margin %", "Case discount", "Discount"]) {
        expect(noBox(label, name)).toBeNull();
      }
    }
    expect(screen.queryByRole("group", { name: "What this invoice costs and sells for" })).toBeNull();
  });

  it("who may not change prices reads them", async () => {
    signInAs({ without: ["catalog.update"] });
    open([{}, { ...NEW_ITEM, description: "Spark 16oz", new_department_id: 2 }]);
    await ready();
    expect(noBox("Retail price")).toBeNull();
    const cola = screen.getByText(COLA).closest("li")!;
    expect(cola).toHaveTextContent("Retail price $2.00");
    expect(cola).toHaveTextContent("Margin 10%");
    expect(within(cola).queryByRole("button", { name: /Use \$/ })).toBeNull();
    // A new item has no price yet: whoever enters it says it.
    typed(box("Retail price", "Spark 16oz"), "2.49");
    const sent = await save();
    expect(sent.map((l) => l.new_price)).toEqual(expect.arrayContaining([null, 2.49]));
  });

  it("a carton and its single are priced beside the cost they share", async () => {
    // A roll of 10 at $60.00, and 10 cans at $7.00: the roll is $65.00.
    const each = { buy_unit: "each" as const, units_per_case: null };
    open([
      { ...each, item_id: 13, item_name: "Roll", item_pack_of_item_id: 12, item_pack_units: 10,
        item_cost: 70, item_price: 62, quantity: 1, unit_cost: 60, line_total: 60 },
      { ...each, item_id: 12, item_name: "Can", item_pos_code: "2", item_cost: 7, item_price: 9,
        quantity: 10, unit_cost: 7, line_total: 70 },
    ]);
    await ready();
    expect(line()).toHaveTextContent("Unit cost over all its lines $65.00");
    expect(line()).toHaveTextContent("You lose $3.00");
    expect(line(1)).toHaveTextContent("Unit cost over all its lines $6.50");
  });

  it("goods that came in after all have the price of their group", async () => {
    open([
      { ...GROUP, is_return: true, unit_cost: 43.2 },
      { ...GROUP, item_id: 10, item_name: "Lemon 20oz", item_pos_code: "012345678912" },
      { ...GROUP, item_id: 11, item_name: "Lime 20oz", item_pos_code: "041383090219", is_return: true },
    ]);
    await ready();
    typed(box("Retail price", "Lemon 20oz"), "2.49");
    await userEvent.click(within(line()).getByRole("button", { name: "Change to received" }));
    expect(priceNow()).toEqual(["2.49", "2.49"]);
    expect((await save()).map((l) => [l.item_id, l.new_price]))
      .toEqual(expect.arrayContaining([[9, 2.49], [10, 2.49], [11, null]]));
  });

  it.each<[string, string[], number, () => Promise<void>]>([
    ["by its own button", ["back", "in"], 0, async () => {
      await userEvent.click(button("Change to received"));
    }],
    ["from what the paper says", ["back", "in"], 172.8, async () => {
      await userEvent.click(button("Change it"));
    }],
    ["with all the others", ["back", "back"], -172.8, async () => {
      await userEvent.click(button("Save and verify"));
      await userEvent.click(await screen.findByRole("button", { name: "No, it came in" }));
    }],
  ])("a price typed before it went back is not a second one of the group: %s", async (
    _how, [, other], paper, turn,
  ) => {
    open([
      { ...GROUP, is_return: true, new_price: other === "in" ? 2.29 : null },
      {
        ...GROUP, item_id: 10, item_name: "Lemon 20oz", item_pos_code: "012345678912",
        is_return: other === "back", new_price: other === "back" ? 2.29 : null,
      },
    ], { paper_total: paper || null });
    await ready();
    await turn();
    await waitFor(() => expect(priceNow()).toHaveLength(2));
    expect(new Set(priceNow()).size).toBe(1);
  });

  it.each([["2.49", "2.49"], ["2.29", "2.29"], ["2.00", "2.00"]])(
    "taken off, the price now %s and Undo: one price for the group", async (now, both) => {
      open([
        { ...GROUP, new_price: 2.29 },
        { ...GROUP, item_id: 10, item_name: "Lemon 20oz", item_pos_code: "012345678912", new_price: 2.29 },
      ]);
      await ready();
      await userEvent.click(button(/Lemon 20oz.*Remove|Remove.*Lemon 20oz/));
      typed(box("Retail price"), now);
      await userEvent.click(button("Undo"));
      expect(priceNow()).toEqual([both, both]);
    },
  );

  it("taken off and scanned again, one in the stock is still read, not asked", async () => {
    vi.useRealTimers();
    open([{ in_stock: true }], { was_verified: true });
    await ready();
    const user = userEvent.setup({ delay: null });
    await user.click(button(/Remove/));
    await user.type(
      screen.getByLabelText("Scan an item, or type its UPC or name"), "012345678905{Enter}");
    await ready();
    expect(noBox("Retail price")).toBeNull();
    expect(line()).toHaveTextContent("Retail price $2.00");
  });

  it.each([
    ["in the stock already", { in_stock: true }],
    ["sent back", { is_return: true }],
  ])("a scan with the cursor on one %s leaves the new price of its group", async (_what, over) => {
    vi.useRealTimers();
    open([
      { ...GROUP, ...over },
      { ...GROUP, item_id: 10, item_name: "Lemon 20oz", item_pos_code: "012345678912", new_price: 2.29 },
    ], { was_verified: true });
    await ready();
    typed(box("Retail price", "Lemon 20oz"), "2.49");
    const user = userEvent.setup({ delay: null });
    await user.click(screen.getByLabelText(`How many of ${COLA}`));
    pause();
    await user.keyboard("041383090219{Enter}");
    await waitFor(() => expect(callsTo(calls, `GET ${API}/products/lookup`)).toHaveLength(1));
    expect(box("Retail price", "Lemon 20oz")).toHaveValue("2.49");
    typed(box("Retail price", "Lemon 20oz"), "");
    expect(box("Retail price", "Lemon 20oz")).toHaveValue("2.00");
  });

  it("one in the stock keeps its own price beside a new one of its group", async () => {
    open([
      { ...GROUP, in_stock: true },
      { ...GROUP, item_id: 10, item_name: "Lemon 20oz", item_pos_code: "012345678912", new_price: 2.49 },
    ], { was_verified: true });
    await ready();
    expect(line()).toHaveTextContent("Retail price $2.00");
    // 48 at $2.00 and 48 at $2.49.
    expect(document.body).toHaveTextContent(/Total retail\s*\$215\.52/);
    typed(box("Retail price", "Lemon 20oz"), "");
    expect(document.body).toHaveTextContent(/Total retail\s*\$192\.00/);
  });

  it("one that is in the stock already is read, not asked", async () => {
    open([{ in_stock: true }], { was_verified: true });
    await ready();
    expect(noBox("Retail price")).toBeNull();
    expect(line()).toHaveTextContent("Retail price $2.00");
    expect(line()).not.toHaveTextContent(/went up|To keep/);
  });
});

describe("InvoicePrices: the whole invoice", () => {
  const sums = () => screen.getByRole("group", { name: "What this invoice costs and sells for" });

  it("the foot says the cost, the retail and the margin", async () => {
    open([{}]); // 48 at $1.80, sold at $2.00
    await ready();
    expect(sums()).toHaveTextContent(/Total cost.*\$86\.40.*Total retail.*\$96\.00.*Margin of the invoice.*10\.0%/);
    typed(box("Retail price"), "2.25");
    expect(sums()).toHaveTextContent(/\$108\.00.*20\.0%/);
    await userEvent.click(button("+ Add delivery, deposit or other charge"));
    typed(screen.getByLabelText(/: Cost$/), "5");
    expect(sums()).toHaveTextContent("Only the items you sell.");
    expect(sums()).toHaveTextContent(/\$86\.40.*\$108\.00/);
  });

  it.each([
    ["has sold it: they are listed", 1], ["never had it: nothing to open", 0],
  ])("after Verify it says which prices to type at the register, which %s", async (_how, listedThere) => {
    open([{}], { paper_total: 86.4 }, {
      prices_changed: 1, prices_at_register: listedThere, verified_now: true,
    });
    await ready();
    typed(box("Retail price"), "2.29");
    await userEvent.click(button("Save and verify"));
    expect(await screen.findByText(/1 item has a new price\. Change it at the register too\./))
      .toBeInTheDocument();
    expect(screen.queryAllByRole("button", { name: "Check them" })).toHaveLength(listedThere);
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    const { container } = open([{ ...GROUP, new_price: 2.29 }]);
    await ready();
    await screen.findByText(/12 artículos/);
    expect(englishLeftovers(container, ["invForm.", "item.", "checks."])).toEqual([]);
  });
});
