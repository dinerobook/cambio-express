import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import PurchaseInvoiceForm from "./PurchaseInvoiceForm";
import { ITEM as BOOK_ITEM, scanOf } from "../test/priceBookItem";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { Elsewhere } from "../test/Elsewhere";
import { TEST_ADMIN } from "../test/setup";
import { renderRouteWithGuard } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Purchase invoice form. Pinned here:
//   - Line unit cost / line total are <MoneyInput>s; the API gets the
//     same numbers as before, and a blank line total still means
//     "derive it" (line_total: null).
//   - Editing an invoice sends its lines' money back unchanged.
//   - A refused save shows the server's reason and stays on the page;
//     a failed load offers Retry.
//   - One scan box under the lines (Purchases, 2026-12-25): the item
//     comes by the case or the piece as the last time, the same item
//     again is one more, an unknown code offers "Add to price book" or
//     a line without the item.
//   - By the case: what one comes to, beside what it cost before.
//   - A saved total that is just qty × cost loads as "derive it" again;
//     a keyed one stays keyed.
//   - A line with only a total is kept; the subtotal follows the
//     lines until someone types one; every line labels its boxes.

const useInvoice = vi.fn();
const createInvoice = vi.fn();
const updateInvoice = vi.fn();
const lookupScanCode = vi.fn();
const createVendor = vi.fn();
const createItem = vi.fn();
let vendorList: { id: number; name: string }[] = [];

vi.mock("../api/catalog", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/catalog")>();
  return {
    ...real,
    useInvoice: (...a: unknown[]) => useInvoice(...a),
    useVendors: () => ({ data: { vendors: vendorList }, isLoading: false }),
    createInvoice: (...a: unknown[]) => createInvoice(...a),
    updateInvoice: (...a: unknown[]) => updateInvoice(...a),
    lookupScanCode: (...a: unknown[]) => lookupScanCode(...a),
    createVendor: (...a: unknown[]) => createVendor(...a),
    createItem: (...a: unknown[]) => createItem(...a),
  };
});

vi.mock("../api/dayclose", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/dayclose")>();
  return {
    ...real,
    useDepartments: () => ({ data: { departments: [] }, isLoading: false }),
  };
});

/** What every line carries besides its item, words and money. */
const PLAIN = {
  buy_unit: "each", units_per_case: null, is_return: false,
  item_case_size: null, item_case_cost: null,
};

const EXISTING = {
  id: 5, vendor_id: 3, vendor_name: "Coca-Cola Bottling",
  invoice_number: "INV-77", invoice_date: "2026-10-01", due_date: null,
  subtotal: 120, tax: 0, other: 4.5, total: 124.5, status: "open",
  paid_on: null, notes: "", line_count: 1,
  lines: [{
    id: 1, item_id: null, item_name: "", item_pos_code: "",
    description: "Cola cases", quantity: 6, unit_cost: 19.99, line_total: 119.94,
    ...PLAIN,
  }],
};

const ITEM = {
  ...BOOK_ITEM, pos_code: "049000006346", name: "Coke 20oz",
  vendor_id: 3, vendor_name: "Coca-Cola Bottling", price: 2.29, cost: 1.1,
  size: "20oz",
};
const scan = scanOf;

function editing(lines: unknown[], over: Record<string, unknown> = {}) {
  useInvoice.mockReturnValue({
    data: { invoice: { ...EXISTING, ...over, lines } }, isLoading: false,
    isError: false, refetch: vi.fn(),
  });
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/purchase-invoices" element={<p>invoice list</p>} />
            <Route path="/purchase-invoices/new" element={<PurchaseInvoiceForm />} />
            <Route path="/purchase-invoices/:id" element={<PurchaseInvoiceForm />} />
            <Route path="*" element={<Elsewhere />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

async function fillHeader(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(screen.getByLabelText(/^Vendor/), "3");
  await user.type(screen.getByLabelText(/^Invoice #/), "INV-1");
  await user.type(screen.getByLabelText(/^Merchandise subtotal/), "10");
}

/** Scan into the box under the lines, as a scanner does it. */
async function scanItem(user: ReturnType<typeof userEvent.setup>, code: string) {
  await user.type(screen.getByLabelText("Scan an item"), `${code}{Enter}`);
}

describe("PurchaseInvoiceForm", () => {
  beforeEach(() => {
    useInvoice.mockReset();
    useInvoice.mockReturnValue({
      data: undefined, isLoading: false, isError: false, refetch: vi.fn(),
    });
    createInvoice.mockReset();
    createInvoice.mockResolvedValue({ invoice: EXISTING, items_cost_updated: 0, prices_to_check: 0 });
    updateInvoice.mockReset();
    updateInvoice.mockResolvedValue({ invoice: EXISTING, items_cost_updated: 0, prices_to_check: 0 });
    lookupScanCode.mockReset();
    lookupScanCode.mockResolvedValue(scan());
    createVendor.mockReset();
    createItem.mockReset();
    vendorList = [{ id: 3, name: "Coca-Cola Bottling" }];
  });

  it("saves a line's unit cost, and a blank line total as 'derive it'", async () => {
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    await user.click(screen.getByRole("button", { name: "+ Line without an item" }));
    await user.type(screen.getByLabelText("Description"), "Ice bags");
    await user.clear(screen.getByLabelText("Qty"));
    await user.type(screen.getByLabelText("Qty"), "4");
    await user.type(screen.getByLabelText("Line 1 cost"), "2.5");
    // qty × cost shows in the running total before save.
    expect(screen.getByText("Lines:").parentElement).toHaveTextContent("$10.00");
    await user.click(screen.getByRole("button", { name: "Add invoice" }));

    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice).toHaveBeenCalledWith(expect.objectContaining({
      vendor_id: 3,
      invoice_number: "INV-1",
      subtotal: 10,
      lines: [{
        item_id: null, description: "Ice bags", buy_unit: "each",
        units_per_case: null, is_return: false, quantity: 4,
        unit_cost: 2.5, line_total: null,
      }],
    }));
    expect(await screen.findByText("Invoice saved.")).toBeInTheDocument();
    expect(screen.getByText("invoice list")).toBeInTheDocument();
  });

  it("sends a keyed line total as a number", async () => {
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    await user.click(screen.getByRole("button", { name: "+ Line without an item" }));
    await user.type(screen.getByLabelText("Description"), "Freight");
    await user.type(screen.getByLabelText("Line 1 cost"), "3");
    await user.type(screen.getByLabelText("Line 1 total"), "9.99");
    await user.click(screen.getByRole("button", { name: "Add invoice" }));

    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    const body = createInvoice.mock.calls[0][0];
    expect(body.lines[0]).toMatchObject({ unit_cost: 3, line_total: 9.99 });
  });

  it("says an invoice was paid from the register's cash", async () => {
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    await user.click(screen.getByLabelText(/Paid from the register's cash/));
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    // Money out of the register is money paid.
    expect(createInvoice.mock.calls[0][0]).toMatchObject({
      paid_from_register: true, status: "paid",
    });
  });

  it("takes the register's tick off an invoice put back to Open", async () => {
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await user.click(screen.getByLabelText(/Paid from the register's cash/));
    await user.selectOptions(screen.getByLabelText("Status"), "open");
    expect(screen.getByLabelText(/Paid from the register's cash/)).not.toBeChecked();
  });

  it("edits an invoice and sends its lines' money back unchanged", async () => {
    useInvoice.mockReturnValue({
      data: { invoice: EXISTING }, isLoading: false, isError: false,
      refetch: vi.fn(),
    });
    const user = userEvent.setup();
    renderAt("/purchase-invoices/5");
    expect(screen.getByLabelText("Line 1 cost")).toHaveValue("19.99");
    // 6 × $19.99 is the stored $119.94: a derived total, so it loads
    // blank and the server works it out again.
    expect(screen.getByLabelText("Line 1 total")).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    expect(updateInvoice).toHaveBeenCalledWith(5, expect.objectContaining({
      subtotal: 120,
      other: 4.5,
      lines: [{
        item_id: null, description: "Cola cases", buy_unit: "each",
        units_per_case: null, is_return: false, quantity: 6,
        unit_cost: 19.99, line_total: null,
      }],
    }));
  });

  it("a derived line total follows a changed quantity; a keyed one stays", async () => {
    editing([
      { ...EXISTING.lines[0] },
      {
        id: 2, item_id: null, item_name: "", item_pos_code: "",
        description: "Freight", quantity: 1, unit_cost: 5, line_total: 7.5, ...PLAIN,
      },
    ]);
    const user = userEvent.setup();
    renderAt("/purchase-invoices/5");
    expect(screen.getByLabelText("Line 2 total")).toHaveValue("7.50");
    const qty = screen.getAllByLabelText("Qty")[0];
    await user.clear(qty);
    await user.type(qty, "2");
    // 2 × 19.99 + the keyed 7.50.
    expect(screen.getByText("Lines:").parentElement).toHaveTextContent("$47.48");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    const body = updateInvoice.mock.calls[0][1];
    expect(body.lines).toEqual([
      expect.objectContaining({ quantity: 2, unit_cost: 19.99, line_total: null }),
      expect.objectContaining({ quantity: 1, unit_cost: 5, line_total: 7.5 }),
    ]);
  });

  it("a scanned item comes the way it was bought the last time: by the case", async () => {
    lookupScanCode.mockResolvedValue(scan({ item: ITEM }));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    // A scanner ends with Enter: it looks the code up, never saves.
    await scanItem(user, "49000006346");
    expect(lookupScanCode).toHaveBeenCalledWith("49000006346");
    expect(createInvoice).not.toHaveBeenCalled();
    expect(await screen.findByText("Coke 20oz")).toBeInTheDocument();
    expect(screen.getByText("049000006346")).toBeInTheDocument();
    expect(screen.getByLabelText("Bought by")).toHaveValue("case");
    expect(screen.getByLabelText("In a case")).toHaveValue("24");
    expect(screen.getByLabelText("Line 1 cost")).toHaveValue("20.40");
    // 20.40 / 24, against the $1.10 of the price book.
    expect(screen.getByText("$0.85 each")).toHaveTextContent("went down from $1.10");
    await user.clear(screen.getByLabelText("Qty"));
    await user.type(screen.getByLabelText("Qty"), "2");
    await user.clear(screen.getByLabelText("Line 1 cost"));
    await user.type(screen.getByLabelText("Line 1 cost"), "28.8");
    expect(screen.getByText("$1.20 each")).toHaveTextContent("went up from $1.10");
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice.mock.calls[0][0].lines).toEqual([{
      item_id: 9, description: "Coke 20oz", buy_unit: "case",
      units_per_case: 24, is_return: false, quantity: 2, unit_cost: 28.8,
      line_total: null,
    }]);
  });

  it("by the piece takes the cost of one, and keeps a typed cost", async () => {
    lookupScanCode.mockResolvedValue(scan({ item: ITEM }));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await scanItem(user, "049000006346");
    await screen.findByText("Coke 20oz");
    await user.selectOptions(screen.getByLabelText("Bought by"), "each");
    expect(screen.getByLabelText("Line 1 cost")).toHaveValue("1.10");
    expect(screen.queryByLabelText("In a case")).toBeNull();
    await user.clear(screen.getByLabelText("Line 1 cost"));
    await user.type(screen.getByLabelText("Line 1 cost"), "1.3");
    await user.selectOptions(screen.getByLabelText("Bought by"), "case");
    expect(screen.getByLabelText("Line 1 cost")).toHaveValue("1.30");
  });

  it("the same item again is one more on its line", async () => {
    lookupScanCode.mockResolvedValue(scan({ item: ITEM }));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await scanItem(user, "049000006346");
    await scanItem(user, "049000006346");
    expect(await screen.findByText("Coke 20oz is on line 1. It now says 2."))
      .toBeInTheDocument();
    expect(screen.getAllByLabelText("Qty")).toHaveLength(1);
    expect(screen.getByLabelText("Qty")).toHaveValue(2);
  });

  it("asks how many are in a case before it saves", async () => {
    lookupScanCode.mockResolvedValue(scan({
      item: { ...ITEM, case_size: null, case_cost: null },
    }));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    await scanItem(user, "049000006346");
    await screen.findByText("Coke 20oz");
    await user.selectOptions(screen.getByLabelText("Bought by"), "case");
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    expect(createInvoice).not.toHaveBeenCalled();
    expect(screen.getByText("Type how many.")).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^In a case/), "12");
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice.mock.calls[0][0].lines[0]).toMatchObject({
      buy_unit: "case", units_per_case: 12,
    });
  });

  it("goods sent back take money off the invoice", async () => {
    const user = userEvent.setup();
    editing([...EXISTING.lines, {
      ...PLAIN, id: 2, item_id: 9, item_name: "Coke 20oz",
      item_pos_code: "049000006346", description: "Coke 20oz", quantity: 2,
      unit_cost: 1, line_total: 2,
    }], { subtotal: 121.94 });
    renderAt("/purchase-invoices/5");
    await user.click(screen.getAllByLabelText("Sent back to the vendor")[1]);
    expect(screen.getByText("Lines:").parentElement).toHaveTextContent("$117.94");
    expect(screen.getByLabelText(/^Merchandise subtotal/)).toHaveValue("117.94");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    expect(updateInvoice.mock.calls[0][1].lines[1]).toMatchObject({
      item_id: 9, is_return: true, quantity: 2, unit_cost: 1,
    });
  });

  it("a saved invoice with goods sent back still adds its lines up", async () => {
    const user = userEvent.setup();
    editing([...EXISTING.lines, {
      ...PLAIN, id: 2, item_id: 9, item_name: "Coke 20oz", is_return: true,
      item_pos_code: "049000006346", description: "Coke 20oz", quantity: 2,
      unit_cost: 1, line_total: 2,
    }], { subtotal: 117.94 });
    renderAt("/purchase-invoices/5");
    await user.click(screen.getAllByLabelText("Sent back to the vendor")[1]);
    expect(screen.getByLabelText(/^Merchandise subtotal/)).toHaveValue("121.94");
  });

  it("Enter in a line goes on to the next box, then back to the scan box", async () => {
    lookupScanCode.mockResolvedValue(scan({ item: ITEM }));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    await scanItem(user, "049000006346");
    await screen.findByText("Coke 20oz");
    await user.type(screen.getByLabelText("Qty"), "{Enter}");
    expect(screen.getByLabelText("In a case")).toHaveFocus();
    await user.type(screen.getByLabelText("Line 1 total"), "{Enter}");
    expect(screen.getByLabelText("Scan an item")).toHaveFocus();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it("goes to the prices to check when a cost went up", async () => {
    createInvoice.mockResolvedValue({
      invoice: EXISTING, items_cost_updated: 2, prices_to_check: 2,
    });
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    expect(await screen.findByText("Invoice saved. 2 prices to check.")).toBeInTheDocument();
    expect(screen.getByText("Navigated to /price-book")).toBeInTheDocument();
  });

  it("asks if goods counted that day came before the count", async () => {
    createInvoice.mockRejectedValueOnce(new ApiError(409, "Counted that day.", {
      detail: { code: "counted_same_day", message: "Counted that day.", item: "Coke 20oz", more: 2 },
    }));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Which came first, the goods or the count?",
    });
    expect(dialog).toHaveTextContent("You counted Coke 20oz and 2 more on");
    expect(createInvoice.mock.calls[0][0]).not.toHaveProperty("came_after_count");
    await user.click(within(dialog).getByRole("button", { name: "After I counted" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(2));
    expect(createInvoice.mock.calls[1][0]).toMatchObject({ came_after_count: true });
    expect(await screen.findByText("invoice list")).toBeInTheDocument();
  });

  it("adds an unknown code to the price book and puts it on a line", async () => {
    lookupScanCode.mockResolvedValue(scan({
      product: {
        id: 3, code: "049000006346", name: "Coke 20oz", size: "20oz",
        is_verified: false,
      },
    }));
    createItem.mockResolvedValue({ item: ITEM });
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    await scanItem(user, "049000006346");
    await user.click(await screen.findByRole("button", { name: "Add to price book" }));

    const dialog = await screen.findByRole("dialog", { name: "Add an item" });
    // The popup starts from the scanned code and the shared catalog's
    // name; the vendor and the cost are the invoice's.
    expect(within(dialog).getByLabelText(/^Scan code/)).toHaveValue("049000006346");
    expect(within(dialog).getByLabelText(/^Item name/)).toHaveValue("Coke 20oz");
    expect(within(dialog).queryByLabelText(/^Vendor/)).toBeNull();
    expect(within(dialog).queryByLabelText(/^Cost/)).toBeNull();
    await user.type(within(dialog).getByLabelText(/^Price/), "2.29");
    await user.click(within(dialog).getByRole("button", { name: "Add item" }));

    await waitFor(() => expect(createItem).toHaveBeenCalledTimes(1));
    expect(createItem).toHaveBeenCalledWith(expect.objectContaining({
      pos_code: "049000006346", name: "Coke 20oz", vendor_id: 3, price: 2.29,
    }));
    // The popup's save never submits the invoice behind it.
    expect(createInvoice).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice.mock.calls[0][0].lines[0]).toMatchObject({
      item_id: 9, description: "Coke 20oz",
    });
  });

  it("writes an unknown code down as a line without the item", async () => {
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await scanItem(user, "049000006346");
    await user.click(await screen.findByRole("button", {
      name: "Add a line without the item",
    }));
    expect(screen.getByLabelText("Description")).toHaveValue("049000006346");
  });

  it("a scan that put nothing on it stays until it is dealt with", async () => {
    lookupScanCode.mockImplementation(async (code: string) => (
      code === ITEM.pos_code ? scan({ item: ITEM }) : scan({ code })
    ));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await scanItem(user, "111111");
    await scanItem(user, "222222");
    await scanItem(user, ITEM.pos_code);
    expect(await screen.findByText("Coke 20oz")).toBeInTheDocument();
    expect(screen.getByText(/^111111/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Leave 222222 out" }));
    expect(screen.queryByText(/^222222/)).toBeNull();
    await waitFor(() => expect(screen.getByLabelText("Scan an item")).toHaveFocus());
    await user.click(screen.getByRole("button", { name: "Add a line without the item" }));
    expect(screen.queryByText(/^111111/)).toBeNull();
    await waitFor(() => expect(screen.getByLabelText("Description")).toHaveFocus());
    expect(screen.getByLabelText("Description")).toHaveValue("111111");
  });

  it("is not saved while something scanned is not on it", async () => {
    let answer: (found: ReturnType<typeof scan>) => void = () => undefined;
    lookupScanCode.mockImplementation(() => new Promise((done) => { answer = done; }));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    const save = () => user.click(screen.getByRole("button", { name: "Add invoice" }));
    await scanItem(user, "111111");
    await save();
    expect(await screen.findByText(/^A scanned code is not on the invoice yet/)).toBeInTheDocument();
    answer(scan({ code: "111111" }));
    await screen.findByRole("button", { name: "Leave 111111 out" });
    await save();
    expect(createInvoice).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Leave 111111 out" }));
    await save();
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
  });

  it("an unknown code scanned twice is two of them", async () => {
    lookupScanCode.mockImplementation(async (code: string) => scan({ code }));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await scanItem(user, "111111");
    await scanItem(user, "111111");
    expect(await screen.findByText(/Scanned 2 times\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add a line without the item" }));
    expect(screen.getByLabelText("Qty")).toHaveValue(2);
  });

  it("a case comes at what the vendor asks after the discount", async () => {
    lookupScanCode.mockResolvedValue(scan({
      item: { ...ITEM, case_size: 24, case_cost: 26.4, case_discount: 2.4 },
    }));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await scanItem(user, ITEM.pos_code);
    expect(await screen.findByLabelText("Line 1 cost")).toHaveValue("24.00");
  });

  it("saves no invoice with nothing on it", async () => {
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await user.selectOptions(screen.getByLabelText(/^Vendor/), "3");
    await user.type(screen.getByLabelText(/^Invoice #/), "INV-1{Enter}");
    expect(await screen.findByText("Scan what you bought, or type the invoice's total.")).toBeInTheDocument();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it("adds a new vendor from the vendor picker and picks it", async () => {
    createVendor.mockImplementation(async (body: { name: string }) => {
      const vendor = { id: 8, name: body.name };
      vendorList = [...vendorList, vendor];
      return { vendor };
    });
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await user.selectOptions(screen.getByLabelText(/^Vendor/), "+ New vendor");
    const dialog = await screen.findByRole("dialog", { name: "Add a vendor" });
    await user.type(within(dialog).getByLabelText("Vendor name"), "Frito-Lay");
    await user.click(within(dialog).getByRole("button", { name: "Add vendor" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByText("Vendor Frito-Lay added.")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Vendor/)).toHaveValue("8");
    expect(createInvoice).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText(/^Invoice #/), "FL-1");
    await user.type(screen.getByLabelText(/^Merchandise subtotal/), "10");
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice.mock.calls[0][0]).toMatchObject({ vendor_id: 8 });
  });

  it("hides + New vendor and Add to price book without price book Edit", async () => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["purchases.read", "purchases.create", "catalog.read"],
    });
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    expect(screen.queryByRole("option", { name: "+ New vendor" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "+ Line without an item" }));
    await scanItem(user, "123");
    await screen.findByRole("button", { name: "Add a line without the item" });
    expect(screen.queryByRole("button", { name: "Add to price book" })).toBeNull();
    setCurrentIdentity(TEST_ADMIN);
  });

  it("keeps a line keyed with only its total", async () => {
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    await user.click(screen.getByRole("button", { name: "+ Line without an item" }));
    await user.type(screen.getByLabelText("Line 1 total"), "12.5");
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice.mock.calls[0][0].lines).toEqual([
      expect.objectContaining({ item_id: null, unit_cost: 0, line_total: 12.5 }),
    ]);
  });

  it("fills the subtotal from the lines until one is typed", async () => {
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await user.click(screen.getByRole("button", { name: "+ Line without an item" }));
    await user.clear(screen.getByLabelText("Qty"));
    await user.type(screen.getByLabelText("Qty"), "3");
    await user.type(screen.getByLabelText("Line 1 cost"), "2.5");
    const subtotal = screen.getByLabelText(/^Merchandise subtotal/);
    expect(subtotal).toHaveValue("7.50");
    expect(screen.getByText("Filled in from the lines until you type your own.")).toBeInTheDocument();
    await user.clear(subtotal);
    await user.type(subtotal, "8");
    await user.type(screen.getByLabelText("Line 1 cost"), "1");
    expect(screen.getByText("Lines:").parentElement).toHaveTextContent("$7.53");
    expect(subtotal).toHaveValue("8.00");
  });

  it("does not fill the subtotal itself while it is retyped", async () => {
    editing(EXISTING.lines, { subtotal: 119.94 });
    renderAt("/purchase-invoices/5");
    const box = await screen.findByLabelText(/^Merchandise subtotal/);
    await userEvent.click(box);
    await userEvent.clear(box);
    expect(box).toHaveValue("");
    await userEvent.type(box, "55");
    await userEvent.tab();
    expect(box).toHaveValue("55.00");
    await userEvent.clear(box);
    await userEvent.tab();
    // Left empty: the lines' total again.
    expect(box).toHaveValue("119.94");
  });

  it("a saved subtotal that is the lines' total follows an edited line", async () => {
    const user = userEvent.setup();
    editing(EXISTING.lines, { subtotal: 119.94 });
    renderAt("/purchase-invoices/5");
    const qty = await screen.findByLabelText("Qty");
    await user.clear(qty);
    await user.type(qty, "7");
    expect(screen.getByLabelText(/^Merchandise subtotal/)).toHaveValue("139.93");
  });

  it("a saved subtotal somebody typed stays", async () => {
    const user = userEvent.setup();
    editing(EXISTING.lines);
    renderAt("/purchase-invoices/5");
    const qty = await screen.findByLabelText("Qty");
    await user.clear(qty);
    await user.type(qty, "7");
    expect(screen.getByLabelText(/^Merchandise subtotal/)).toHaveValue("120.00");
  });

  it("asks for a quantity instead of saving 1", async () => {
    const user = userEvent.setup();
    editing(EXISTING.lines);
    renderAt("/purchase-invoices/5");
    await user.clear(await screen.findByLabelText("Qty"));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(updateInvoice).not.toHaveBeenCalled();
  });

  it("clears a due date that was emptied", async () => {
    const user = userEvent.setup();
    editing(EXISTING.lines, { due_date: "2026-10-20" });
    renderAt("/purchase-invoices/5");
    fireEvent.change(await screen.findByLabelText(/^Due date/), { target: { value: "" } });
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    expect(updateInvoice.mock.calls[0][1]).toMatchObject({ clear_due_date: true });
  });

  it("keeps the vendor of an invoice whose vendor is switched off", async () => {
    editing(EXISTING.lines, { vendor_id: 8, vendor_name: "Old Vendor" });
    renderAt("/purchase-invoices/5");
    expect(await screen.findByLabelText(/^Vendor/)).toHaveDisplayValue("Old Vendor");
  });

  it("labels every line's boxes, not only the first line's", async () => {
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await user.click(screen.getByRole("button", { name: "+ Line without an item" }));
    await user.click(screen.getByRole("button", { name: "+ Line without an item" }));
    for (const label of ["Description", "Qty"]) {
      expect(screen.getAllByLabelText(label)).toHaveLength(2);
    }
    expect(screen.getByLabelText("Line 2 cost")).toBeInTheDocument();
    expect(screen.getByLabelText("Line 2 total")).toBeInTheDocument();
  });

  it("shows the server's reason when a save is refused and stays put", async () => {
    createInvoice.mockRejectedValue(
      new ApiError(409, "Invoice INV-1 already exists for this vendor.", null),
    );
    const user = userEvent.setup();
    renderAt("/purchase-invoices/new");
    await fillHeader(user);
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    expect(
      await screen.findByText("Invoice INV-1 already exists for this vendor."),
    ).toBeInTheDocument();
    expect(screen.queryByText("invoice list")).toBeNull();
  });

  it("a failed load offers a Retry that refetches", async () => {
    const refetch = vi.fn();
    useInvoice.mockReturnValue({
      data: undefined, isLoading: false, isError: true, refetch,
    });
    renderAt("/purchase-invoices/5");
    expect(screen.getByText("Could not load the invoice.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("guards unsaved edits: the bar, Cancel and the breadcrumb all ask first", async () => {
    useInvoice.mockReturnValue({
      data: { invoice: EXISTING }, isLoading: false, isError: false,
      refetch: vi.fn(),
    });
    const user = userEvent.setup();
    renderRouteWithGuard(<PurchaseInvoiceForm />, {
      path: "/purchase-invoices/:id", at: "/purchase-invoices/5",
    });
    expect(screen.queryByText("Unsaved changes")).toBeNull();
    await user.type(screen.getByLabelText(/^Invoice #/), "-B");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(await screen.findByRole("button", { name: "Keep editing" }));
    expect(screen.getByLabelText(/^Invoice #/)).toHaveValue("INV-77-B");

    await user.click(screen.getByRole("link", { name: "Purchases" }));
    await user.click(await screen.findByRole("button", { name: "Leave" }));
    expect(await screen.findByText("Navigated to /purchase-invoices")).toBeInTheDocument();
  });

  it("a saved invoice leaves without asking", async () => {
    const user = userEvent.setup();
    renderRouteWithGuard(<PurchaseInvoiceForm />, { path: "/purchase-invoices/new" });
    await fillHeader(user);
    await user.click(screen.getByRole("button", { name: "Add invoice" }));
    expect(await screen.findByText("Navigated to /purchase-invoices")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Keep editing" })).toBeNull();
  });

  it("reads in Spanish", async () => {
    useInvoice.mockReturnValue({ data: { invoice: EXISTING }, isLoading: false, isError: false });
    setLanguage("es");
    renderAt("/purchase-invoices/5");
    expect(screen.getByRole("heading", { name: "Editar factura" })).toBeInTheDocument();
    expect(screen.getByLabelText(/^Proveedor/)).toBeInTheDocument();
    expect(screen.getByText("Lo que compró")).toBeInTheDocument();
    expect(screen.getByLabelText("Costo de la línea 1")).toBeInTheDocument();
    expect(screen.getByText(/^Total de la factura:/)).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["invForm.", "inv."])).toEqual([]);
  });
});

describe("PurchaseInvoiceForm: the scout, 2026-12-23", () => {
  beforeEach(() => {
    lookupScanCode.mockReset().mockResolvedValue(scan());
    updateInvoice.mockReset().mockResolvedValue({ invoice: EXISTING, items_cost_updated: 0, prices_to_check: 0 });
    vendorList = [{ id: 3, name: "Coca-Cola Bottling" }];
  });
  const LINKED = {
    id: 1, item_id: 9, item_name: "Coke 20oz", item_pos_code: "049000006346",
    description: "Coke", quantity: 1, unit_cost: 1.1, line_total: 1.1, ...PLAIN,
  };

  it("a linked line keeps its item", async () => {
    editing([LINKED], { subtotal: 1.1 });
    const user = userEvent.setup();
    renderAt("/purchase-invoices/5");
    expect(screen.getByText("Coke 20oz")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    expect(updateInvoice.mock.calls[0][1].lines[0]).toMatchObject({ item_id: 9 });
  });

  it("a scan whose lookup failed says so and adds no line", async () => {
    editing([LINKED], { subtotal: 1.1 });
    lookupScanCode.mockRejectedValue(new TypeError("Failed to fetch"));
    const user = userEvent.setup();
    renderAt("/purchase-invoices/5");
    await scanItem(user, "012345678905");
    expect(await screen.findByRole("alert")).toHaveTextContent("012345678905");
    expect(screen.getAllByLabelText("Qty")).toHaveLength(1);
  });

  it("adds whole cents, like the lines it shows", async () => {
    const half = { ...LINKED, item_id: null, item_name: "", item_pos_code: "", quantity: 1.5, unit_cost: 0.33, line_total: 0.5 };
    editing([{ ...half, id: 1 }, { ...half, id: 2 }, { ...half, id: 3 }], { subtotal: 1.5 });
    const user = userEvent.setup();
    renderAt("/purchase-invoices/5");
    await user.type(screen.getByLabelText(/^Invoice #/), "A");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    expect(updateInvoice.mock.calls[0][1].subtotal).toBe(1.5);
  });

  it("a refresh that failed takes no open invoice off the page", () => {
    useInvoice.mockReturnValue({
      data: { invoice: EXISTING }, isLoading: false, isError: true, refetch: vi.fn(),
    });
    renderAt("/purchase-invoices/5");
    expect(screen.getByLabelText(/^Invoice #/)).toHaveValue("INV-77");
  });
});
