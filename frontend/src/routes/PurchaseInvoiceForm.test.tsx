import { useState } from "react";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import PurchaseInvoiceForm from "./PurchaseInvoiceForm";
import type { InvoiceDetail, PriceBookItem, ScanLookup } from "../api/catalog";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { seedSuggestionQuery, seedTypesQuery } from "../test/departmentTypes";
import { englishLeftovers } from "../test/i18n";
import { ITEM, scanOf } from "../test/priceBookItem";
import { invoiceDetail, invoiceLine } from "../test/purchaseInvoice";
import { renderRouteWithGuard, signInAs } from "../test/renderRoute";

// A vendor's paper invoice, entered. Pinned here:
//   - Scan, type or pick; the same item twice is two; a code nobody
//     sells yet is a line at once; nothing scanned is lost.
//   - Save keeps whatever is missing; Verify asks for it, and holds the
//     items against the paper's total first.
//   - What a save sends: the whole body of a new one, only what changed
//     of a verified one.
//   - How it was paid, with the day that follows the invoice's.
//   - Asked, never refused: a paper much like one saved, a date ahead or
//     long ago. Refused at its box: a year that cannot be.

const useInvoice = vi.fn();
const createInvoice = vi.fn();
const updateInvoice = vi.fn();
const lookupScanCode = vi.fn();
const createVendor = vi.fn();
const useItemsNamed = vi.fn();
const purchasesChanged = vi.fn();
let vendorList: { id: number; name: string }[] = [];
let departmentsFailed = false;
let departmentList: { id: number; name: string; pos_codes?: string[] }[] = [];
const createDepartment = vi.fn();
let features: string[] | undefined;

vi.mock("../api/catalog", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/catalog")>();
  return {
    ...real,
    useInvoice: (...a: unknown[]) => useInvoice(...a),
    useVendors: () => ({ data: { vendors: vendorList }, isError: false }),
    useItemsNamed: (...a: unknown[]) => useItemsNamed(...a),
    createInvoice: (...a: unknown[]) => createInvoice(...a),
    updateInvoice: (...a: unknown[]) => updateInvoice(...a),
    lookupScanCode: (...a: unknown[]) => lookupScanCode(...a),
    createVendor: (...a: unknown[]) => createVendor(...a),
    purchasesChanged: (...a: unknown[]) => purchasesChanged(...a),
  };
});

vi.mock("../api/dayclose", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/dayclose")>();
  return {
    ...real,
    useDepartments: () => ({
      data: { departments: departmentList }, isError: departmentsFailed,
    }),
    useDepartmentTypes: () => seedTypesQuery(),
    useDepartmentSuggestion: (name: string) => seedSuggestionQuery(name),
    createDepartment: (...a: unknown[]) => createDepartment(...a),
  };
});

vi.mock("../api/account", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/account")>();
  return { ...real, useSessionStatus: () => ({ data: features && { features } }) };
});

// What the server takes is 1,000: so many boxes are slow to read here.
const MOST = 6;
vi.mock("../lib/invoiceLines", async (importOriginal) => ({
  ...await importOriginal<typeof import("../lib/invoiceLines")>(), MOST_LINES: 6,
}));

const COLA = "012345678905";
const MILK = { ...ITEM, id: 10, pos_code: "041383090219", name: "Milk", cost: 2.1, price: 3.49, case_size: null, case_cost: null };
const NEW = "070000000012";
const NEW2 = "070000000029";

const loaded = (invoice: InvoiceDetail | undefined, over = {}) => ({
  data: invoice && { invoice }, isLoading: false, isError: false, refetch: vi.fn(), ...over,
});
const answer = (over: Partial<InvoiceDetail> = {}, more = {}) => ({
  invoice: invoiceDetail(over), items_cost_updated: 0, prices_to_check: 0,
  prices_changed: 0,
  verified_now: false, ...more,
});

/** No pause between keys: a scanner has none either. */
const start = () => userEvent.setup({ delay: null });
/** When a key was pressed, by a clock of its own, ten milliseconds after
 *  the last one: a computer that is busy makes no pause inside a scan. */
let keyTime = 0;
const pressedAt = new WeakMap<Event, number>();
function keyClock(this: Event): number {
  if (this.type === "keydown" && !pressedAt.has(this)) pressedAt.set(this, keyTime += 10);
  return pressedAt.get(this) ?? keyTime;
}
/** The hand goes from the keys to the scanner. */
const pause = () => { keyTime += 80; };

const PATH = "/purchase-invoices/:id";
/** A new one, at its first step: what the paper says. */
function openPaper() {
  return renderRouteWithGuard(<PurchaseInvoiceForm />, { path: "/purchase-invoices/new" });
}
function typePaper() {
  fireEvent.change(box("Vendor"), { target: { value: "3" } });
  fireEvent.change(box("Invoice number"), { target: { value: "INV-1" } });
}
/** A new one whose paper is typed, at the list: "By hand". */
function openNew() {
  const page = openPaper();
  typePaper();
  fireEvent.click(button(/^By hand/));
  return page;
}
/** A saved one. Once verified, what it had is in the stock. */
function openSaved(over: Partial<InvoiceDetail> = {}) {
  const invoice = invoiceDetail(over);
  if (invoice.verified_at != null || invoice.was_verified) {
    invoice.lines = invoice.lines.map((l) => ({ ...l, in_stock: l.item_id != null }));
  }
  useInvoice.mockReturnValue(loaded(invoice));
  return renderRouteWithGuard(<PurchaseInvoiceForm />, { path: PATH, at: "/purchase-invoices/5" });
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
/** A box by its label, without the label's "*" and the box's "$". */
const box = (name: string) => screen.getByLabelText<HTMLInputElement>(
  (text) => text.replace(/[*$]$/, "") === name, { selector: "input, select, textarea" },
);
/** What the paper says it cost: of a case, of one, or of a charge. */
const costBox = (name: string) => screen.getByLabelText<HTMLInputElement>(
  (text) => ["Case cost", "Unit cost", "Cost"].some((label) => text === `${name}: ${label}`),
);
const quantity = (name: string) => box(`How many of ${name}`);
/** The invoice's lines, top to bottom. */
const lines = () => [...document.querySelectorAll("form ol > li")];
const scanBox = () => box("Scan an item, or type its UPC or name");
const leftFor = (path: string) => screen.findByText(`Navigated to ${path}`);

async function scan(user: ReturnType<typeof userEvent.setup>, code: string) {
  await user.type(scanBox(), `${code}{Enter}`);
}
async function type(user: ReturnType<typeof userEvent.setup>, el: HTMLElement, text: string) {
  await user.clear(el);
  await user.type(el, text);
}
/** The popup of a new item. */
const popup = async () => within(await screen.findByRole("dialog", { name: /^Add (as a )?new item$/ }));
type Popup = Awaited<ReturnType<typeof popup>>;
const field = (dialog: Popup, name: string) => dialog.getByLabelText(new RegExp(`^${name}`));
/** The button on the line of a new code. */
const openItem = (user: ReturnType<typeof userEvent.setup>, code: string) =>
  user.click(button(`${code}: add as a new item`));

beforeEach(() => {
  // The day of the papers below: a date long ago is asked about.
  vi.setSystemTime(new Date("2026-10-02T18:00:00Z"));
  vi.spyOn(Event.prototype, "timeStamp", "get").mockImplementation(keyClock);
  setLanguage("en");
  signInAs();
  features = undefined;
  departmentsFailed = false;
  departmentList = [{ id: 2, name: "Drinks" }, { id: 4, name: "Snacks" }];
  createDepartment.mockReset();
  vendorList = [{ id: 3, name: "Coca-Cola Bottling" }];
  useInvoice.mockReset().mockReturnValue(loaded(undefined));
  createInvoice.mockReset().mockResolvedValue(answer());
  updateInvoice.mockReset().mockResolvedValue(answer());
  createVendor.mockReset();
  purchasesChanged.mockReset();
  useItemsNamed.mockReset().mockReturnValue({ data: undefined, isLoading: false, isError: false });
  lookupScanCode.mockReset().mockImplementation((code: string): Promise<ScanLookup> =>
    Promise.resolve(scanOf({
      code, item: code === COLA ? ITEM : code === MILK.pos_code ? MILK : null,
    })));
});

afterEach(() => { vi.useRealTimers(); });

describe("entering a paper invoice", () => {
  it("scans, types what the paper says and saves it all", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await scan(user, COLA);
    await scan(user, MILK.pos_code);
    expect(quantity("Cola 12oz")).toHaveValue("2");
    expect(screen.getByText("Items (2)")).toBeInTheDocument();
    await type(user, costBox("Milk"), "2.25");
    await user.type(box("Tax on the paper"), "1.15");
    expect(screen.getByText("Adds up to").parentElement).toHaveTextContent("$44.20");
    await type(user, box("Total on the paper"), "44.20");
    expect(screen.getByText("Matches the paper")).toBeInTheDocument();
    await user.click(button("Save"));

    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice).toHaveBeenCalledWith(expect.objectContaining({
      vendor_id: 3, invoice_number: "INV-1", tax: 1.15, paper_total: 44.2,
      status: "open", verify: false, due_date: null, notes: "",
      lines: [
        expect.objectContaining({
          item_id: 10, buy_unit: "each", units_per_case: null, quantity: 1,
          unit_cost: 2.25, is_return: false,
        }),
        expect.objectContaining({
          item_id: 9, buy_unit: "case", units_per_case: 24, quantity: 2,
          unit_cost: 20.4, is_return: false,
        }),
      ],
    }));
    await leftFor("/purchase-invoices");
    expect(screen.getByText("Saved. The goods count in stock after Verify.")).toBeInTheDocument();
  });

  it("verifies at once, and says how many pieces came", async () => {
    createInvoice.mockResolvedValue(answer(
      { id: 8, verified_at: "2026-10-02T15:00:00Z" }, { prices_to_check: 2 },
    ));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0]).toMatchObject({ verify: true }));
    const toast = await screen.findByText(
      "Verified. 24 pieces received. 2 prices to check in the Price book.",
    );
    expect(toast).toBeInTheDocument();
    // The stock and the costs have it: no Undo that would not undo it.
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("counts what came only: no charge, and nothing that went back", async () => {
    createInvoice.mockResolvedValue(answer({ id: 8, verified_at: "2026-10-02T15:00:00Z" }));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("+ Add delivery, deposit or other charge"));
    await user.type(await screen.findByLabelText("What the charge is for"), "Delivery");
    await user.type(costBox("Delivery"), "4.5");
    await user.click(button("Sent back"));
    await scan(user, MILK.pos_code);
    await user.type(box("Total on the paper"), "22.80");
    await user.click(button("Save and verify"));
    expect(await screen.findByText("Verified. 24 pieces received.")).toBeInTheDocument();
  });

  it("sends a price nobody typed to nobody who cannot change prices", async () => {
    signInAs({ without: ["catalog.update"] });
    createInvoice.mockResolvedValue(answer(
      { verified_at: "2026-10-02T15:00:00Z" }, { prices_to_check: 2 },
    ));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    expect(await screen.findByText("Verified. 24 pieces received.")).toBeInTheDocument();
  });

  it("goes on to the prices to check, for who may change them", async () => {
    createInvoice.mockResolvedValue(answer(
      { verified_at: "2026-10-02T15:00:00Z" }, { prices_to_check: 2 },
    ));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    expect(await screen.findByText(
      "Verified. 24 pieces received. 2 prices to check in the Price book.",
    )).toBeInTheDocument();
    await user.click(button("Check them"));
    await leftFor("/price-book");
  });

  it("once saved it asks nothing more, however long the next page takes", async () => {
    createInvoice.mockResolvedValue(answer(
      { verified_at: "2026-10-02T15:00:00Z" }, { prices_to_check: 2 },
    ));
    const user = start();
    renderRouteWithGuard(<PurchaseInvoiceForm />, { path: "/purchase-invoices/new", slow: true });
    typePaper();
    fireEvent.click(button(/^By hand/));
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "Check them" }));
    // Still on the page: neither a question about leaving, nor a Save
    // that would write the same invoice a second time.
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(button("Save and verify")).toBeDisabled();
    expect(createInvoice).toHaveBeenCalledTimes(1);
  });

  it("a double click saves once", async () => {
    let done: (saved: unknown) => void = () => {};
    createInvoice.mockReturnValue(new Promise((resolve) => { done = resolve; }));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.dblClick(button("Save"));
    expect(createInvoice).toHaveBeenCalledTimes(1);
    done(answer());
    await leftFor("/purchase-invoices");
  });

  it("asks for the vendor, the number and the day, one after the other", async () => {
    const user = start();
    openPaper();
    await user.click(button(/^Scan/));
    expect(screen.getByText("Pick the vendor first.")).toBeInTheDocument();
    await user.selectOptions(box("Vendor"), "3");
    expect(screen.queryByText("Pick the vendor first.")).toBeNull();
    await user.click(button(/^By hand/));
    expect(screen.getByText(/Type the invoice number from the paper/)).toBeInTheDocument();
    await user.type(box("Invoice number"), "INV-1");
    fireEvent.change(box("Invoice date"), { target: { value: "2026-1" } });
    await user.click(button(/^By hand/));
    expect(screen.getByText("Pick the day.")).toBeInTheDocument();
    fireEvent.change(box("Invoice date"), { target: { value: "2026-10-01" } });
    await user.click(button("Check"));
    fireEvent.change(box("Paid on"), { target: { value: "" } });
    await user.click(button(/^By hand/));
    expect(screen.getByText("Pick the day.")).toBeInTheDocument();
    fireEvent.change(box("Paid on"), { target: { value: "2026-10-01" } });
    await user.click(button(/^By hand/));
    await user.click(button("Save"));
    expect(screen.getByText(/Scan what came in, or type the total/)).toBeInTheDocument();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it("keeps an invoice with only the paper's total", async () => {
    const user = start();
    openNew();
    await user.type(box("Total on the paper"), "1204.55");
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0]).toMatchObject({
      paper_total: 1204.55, lines: [],
    }));
  });

  it("adds the vendor from the vendor picker and picks it", async () => {
    createVendor.mockImplementation(() => {
      vendorList = [...vendorList, { id: 12, name: "Frito-Lay" }];
      return Promise.resolve({ vendor: { id: 12, name: "Frito-Lay" } });
    });
    const user = start();
    openPaper();
    await user.click(button("+ Add vendor"));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/^Vendor name/), "Frito-Lay");
    await user.click(within(dialog).getByRole("button", { name: "Add vendor" }));
    await waitFor(() => expect(box("Vendor")).toHaveValue("12"));
  });

  it("a store without a vendor hears who adds the first one", () => {
    vendorList = [];
    const none = /^No vendor yet/;
    const { unmount } = openPaper();
    expect(screen.queryByText(none)).toBeNull(); // this one may add it
    unmount();
    signInAs({ without: ["catalog.update"] });
    openPaper();
    expect(screen.getByText(none)).toBeInTheDocument();
  });

  it("offers no new vendor without the Price book's Edit", () => {
    signInAs({ without: ["catalog.update"] });
    openPaper();
    expect(screen.queryByRole("button", { name: "+ Add vendor" })).toBeNull();
  });

  it("says why the server refused, at the box it is about", async () => {
    createInvoice.mockRejectedValueOnce(
      new ApiError(409, 'Invoice "INV-1" already exists for this vendor.', null),
    ).mockRejectedValueOnce(new ApiError(409, "The month is closed.", null));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("Save"));
    await waitFor(() => expect(box("Invoice number")).toBeInvalid());
    await user.click(button("Save"));
    expect(await screen.findByText("The month is closed.")).toBeInTheDocument();
    expect(quantity("Cola 12oz")).toHaveValue("1");
    // Pressed again: the old refusal does not stand there meanwhile.
    createInvoice.mockReturnValueOnce(new Promise(() => {}));
    await user.click(button("Save"));
    await waitFor(() => expect(screen.queryByText("The month is closed.")).toBeNull());
  });
});

describe("step by step", () => {
  it("scans everything first, only how many; then the list with the costs", async () => {
    const user = start();
    openPaper();
    // First the paper alone, and how its items go in.
    expect(screen.getByText("Step 1: what the paper says")).toBeInTheDocument();
    expect(scanBox()).not.toBeVisible();
    expect(screen.queryByLabelText(/Total on the paper/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    typePaper();
    await user.click(button(/^Scan/));
    expect(scanBox()).toHaveFocus();
    expect(screen.getByText("Nothing scanned yet")).toBeInTheDocument();
    expect(screen.queryByLabelText(/Vendor/)).toBeNull();
    for (const code of [COLA, COLA, COLA, MILK.pos_code, NEW]) await scan(user, code);
    await waitFor(() => expect(lines()).toHaveLength(3));
    expect(quantity("Cola 12oz")).toHaveValue("3");
    expect(screen.queryByLabelText("Cola 12oz: Case cost")).toBeNull();
    expect(lines().map((line) => /Case|Each/.exec(line.textContent ?? "")?.[0]))
      .toEqual(["Case", "Each", "Case"]);
    expect(screen.getByText("3 items").parentElement).toHaveTextContent("4 cases, 1 piece");

    await user.click(button("Next: check the list"));
    expect(screen.getByText("Step 3: check the list, then save")).toBeInTheDocument();
    expect(costBox("Cola 12oz")).toHaveValue("20.40");
    expect(box("Cola 12oz: Total cost")).toHaveValue("61.20");
    expect(box("Vendor")).toHaveValue("3");
    expect(button(`${NEW}: add as a new item`)).toBeInTheDocument();
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0]).toMatchObject({
      vendor_id: 3, invoice_number: "INV-1",
      lines: [{ new_code: NEW }, { item_id: 10 }, { item_id: 9, quantity: 3 }],
    }));
  });

  it("a new item is told what it is while scanning, or put in by hand", async () => {
    const user = start();
    openPaper();
    typePaper();
    await user.click(button(/^Scan/));
    expect(screen.getByText("Scan the first item")).toBeInTheDocument();
    await scan(user, NEW);
    await openItem(user, NEW);
    let dialog = await popup();
    await user.type(field(dialog, "Item name"), "Chips");
    await user.selectOptions(field(dialog, "Department"), "4");
    await user.type(field(dialog, "Retail price"), "2");
    await user.click(dialog.getByRole("button", { name: "Done" }));
    // Still scanning, and its button is where the cursor is.
    await waitFor(() => expect(button("Chips: change")).toHaveFocus());
    expect(button("Next: check the list")).toBeInTheDocument();
    // One without a UPC on the paper.
    await user.click(button("+ Add new item"));
    dialog = await popup();
    await user.type(field(dialog, "Item name"), "Lids");
    await user.type(field(dialog, "UPC"), "55{Enter}");
    await waitFor(() => expect(lines()).toHaveLength(2));
    // How many of it, and Enter goes back to the scanning.
    await waitFor(() => expect(quantity("Lids")).toHaveFocus());
    await user.keyboard("6{Enter}");
    expect(scanBox()).toHaveFocus();
    await user.click(button("Next: check the list"));
    expect(quantity("Lids")).toHaveValue("6");
    expect(screen.getByText("1 new item to finish")).toBeInTheDocument();
  });

  it("by hand there is the list at once", async () => {
    const user = start();
    openPaper();
    typePaper();
    await user.click(button(/^By hand/));
    expect(screen.getByText("Add the first item")).toBeInTheDocument();
    expect(screen.getByText("Step 2: put the items in, then save")).toBeInTheDocument();
    expect(scanBox()).toHaveFocus();
    expect(button("+ Add new item")).toBeInTheDocument();
    expect(box("Total on the paper")).toBeInTheDocument();
  });

  it("a scan before anybody pressed Scan is on the invoice", async () => {
    const user = start();
    openPaper();
    await user.type(box("Invoice number"), "INV-1");
    pause();
    await user.keyboard(`${COLA}{Enter}`);
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("1"));
    expect(scanBox()).toHaveFocus();
    // The number is as it was typed, and the vendor is asked for at Save.
    await user.click(button("Next: check the list"));
    expect(box("Invoice number")).toHaveValue("INV-1");
    await user.click(button("Save"));
    expect(screen.getByText("Pick the vendor first.")).toBeInTheDocument();
  });

  it("back to the paper and on again: nothing scanned is gone", async () => {
    const user = start();
    openPaper();
    typePaper();
    await user.click(button(/^Scan/));
    await scan(user, COLA);
    await waitFor(() => expect(lines()).toHaveLength(1));
    await user.click(button("Back"));
    expect(button(/^Scan/)).toHaveFocus();
    expect(screen.getByText("1 item")).toBeInTheDocument();
    expect(box("Invoice number")).toHaveValue("INV-1");
    await user.click(button(/^Scan/));
    await scan(user, COLA);
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("2"));
    await user.click(button("Next: check the list"));
    // The whole page was there: back to the scanning, not to step one.
    await user.click(button("Scan many at once"));
    expect(screen.queryByRole("button", { name: "Back" })).toBeNull();
    await user.click(button("Next: check the list"));
    expect(quantity("Cola 12oz")).toHaveValue("2");
  });

  it("Next does not leave a scan behind that is on its way, or that failed", async () => {
    let answerCola: (found: ScanLookup) => void = () => {};
    lookupScanCode
      .mockReturnValueOnce(new Promise((resolve) => { answerCola = resolve; }))
      .mockRejectedValueOnce(new ApiError(500, "", null));
    const user = start();
    openPaper();
    typePaper();
    await user.click(button(/^Scan/));
    await scan(user, COLA);
    await scan(user, MILK.pos_code);
    await user.click(button("Next: check the list"));
    expect(lines()).toHaveLength(0);
    answerCola(scanOf({ code: COLA, item: ITEM }));
    await waitFor(() => expect(costBox("Cola 12oz")).toHaveValue("20.40"));
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(quantity("Milk")).toHaveValue("1"));
  });

  it("asks once what a code is, however often it is scanned", async () => {
    const user = start();
    openPaper();
    typePaper();
    await user.click(button(/^Scan/));
    for (let n = 0; n < 5; n += 1) await scan(user, COLA);
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("5"));
    expect(lookupScanCode).toHaveBeenCalledTimes(1);
    // Off the invoice it is asked again: it may be another one by now.
    await user.click(button("Remove Cola 12oz"));
    await scan(user, COLA);
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("1"));
    expect(lookupScanCode).toHaveBeenCalledTimes(2);
  });

  it("counts what goes back apart, and has no place for a charge", async () => {
    const user = start();
    openNew();
    await user.click(button("+ Add delivery, deposit or other charge"));
    await user.type(await screen.findByLabelText("What the charge is for"), "Delivery");
    await user.click(button("Scan many at once"));
    expect(screen.getByText("Scan the first item")).toBeInTheDocument();
    await scan(user, COLA);
    await user.click(button("Sent back"));
    await scan(user, MILK.pos_code);
    await waitFor(() => expect(lines()).toHaveLength(2));
    expect(screen.getByText("2 items").parentElement).toHaveTextContent("1 case1 piece sent back");
    await user.click(button("Next: check the list"));
    expect(lines()).toHaveLength(3);
    expect(box("What the charge is for")).toHaveValue("Delivery");
  });

  it("a saved one opens whole, and can be scanned on to", async () => {
    const user = start();
    openSaved();
    expect(costBox("Cola 12oz")).toHaveValue("20.40");
    expect(screen.queryByText(/^Step /)).toBeNull();
    await user.click(button("Scan many at once"));
    await scan(user, COLA);
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("3"));
    expect(screen.queryByRole("button", { name: "Back" })).toBeNull();
    await user.click(button("Next: check the list"));
    expect(box("Cola 12oz: Total cost")).toHaveValue("61.20");
  });
});

describe("the scan box", () => {
  it("a code nobody sells yet is a line at once, twice is two", async () => {
    const user = start();
    openNew();
    await scan(user, NEW);
    await scan(user, NEW);
    expect(screen.getByText(/Keep scanning/)).toHaveTextContent(
      `${NEW}, 2 cases. Keep scanning, finish it later.`,
    );
    expect(quantity(NEW)).toHaveValue("2");
    expect(screen.getByText("1 new item to finish")).toBeInTheDocument();
    // Its price may wait; none is no price of $0.
    await type(user, costBox(NEW), "24");
    await type(user, box(`${NEW}: how many in a case`), "12");
    const line = quantity(NEW).closest("li")!;
    expect(line).toHaveTextContent("Unit cost $2.00");
    expect(line).not.toHaveTextContent("Profit on one");
  });

  it("finds an item by a part of its name and takes the first with Enter", async () => {
    useItemsNamed.mockImplementation((name: string) => ({
      data: name === "col" ? { rows: [ITEM, MILK] } : undefined,
      isLoading: false, isError: false,
    }));
    const user = start();
    openNew();
    await user.type(scanBox(), "col");
    expect(await screen.findByRole("option", { name: /Cola 12oz/ }))
      .toHaveAttribute("aria-selected", "true");
    // Asked once the typing stopped: not at every letter.
    const asked = useItemsNamed.mock.calls.filter(([, ask]) => ask).map(([name]) => name);
    expect(new Set(asked)).toEqual(new Set(["col"]));
    await user.keyboard("{ArrowDown}{Enter}");
    expect(quantity("Milk")).toHaveValue("1");
    expect(scanBox()).toHaveValue("");
    expect(scanBox()).toHaveFocus();
    expect(lookupScanCode).not.toHaveBeenCalled();
  });

  it("the Add button takes the first too; Enter before the list is there leaves what was typed", async () => {
    const found: { data?: { rows: PriceBookItem[] } } = {};
    useItemsNamed.mockImplementation(() => ({
      ...found, isLoading: found.data == null, isError: false,
    }));
    const user = start();
    openNew();
    await user.type(scanBox(), "co{Enter}");
    found.data = { rows: [ITEM, MILK] };
    await user.keyboard("l");
    expect(scanBox()).toHaveValue("col");
    await screen.findByRole("option", { name: /Cola 12oz/ });
    await user.click(button("Add"));
    expect(quantity("Cola 12oz")).toHaveValue("1");
    expect(scanBox()).toHaveValue("");
    expect(scanBox()).toHaveFocus();
  });

  it("two letters are enough, one is not", async () => {
    useItemsNamed.mockReturnValue({ data: { rows: [ITEM] }, isLoading: false, isError: false });
    const user = start();
    openNew();
    await user.type(scanBox(), "c");
    await act(() => new Promise((done) => { setTimeout(done, 350); }));
    expect(screen.queryByRole("option", { name: /Cola 12oz/ })).toBeNull();
    await user.type(scanBox(), "o");
    expect(await screen.findByRole("option", { name: /Cola 12oz/ })).toBeInTheDocument();
  });

  it("says when no item has that name", async () => {
    useItemsNamed.mockReturnValue({ data: { rows: [] }, isLoading: false, isError: false });
    const user = start();
    openNew();
    await user.type(scanBox(), "zzz{Enter}");
    expect(await screen.findByText(/"zzz" is not in your store/)).toBeInTheDocument();
    expect(screen.getByText("Add the first item")).toBeInTheDocument();
  });

  describe("a new item by hand", () => {
    beforeEach(() => {
      useItemsNamed.mockReturnValue({ data: { rows: [] }, isLoading: false, isError: false });
    });

    it("goes on the invoice with its name, and on to the boxes of its line", async () => {
      lookupScanCode.mockResolvedValue(scanOf({ code: "101" }));
      const user = start();
      openNew();
      await user.type(scanBox(), "Blue cup");
      await user.click(await screen.findByRole("button", { name: '+ Add "Blue cup" as a new item' }));
      const dialog = await popup();
      expect(field(dialog, "Item name")).toHaveValue("Blue cup");
      // Its name is there already: the number is what is asked.
      expect(field(dialog, "UPC")).toHaveFocus();
      await user.selectOptions(field(dialog, "Department"), "2");
      await user.type(field(dialog, "UPC"), "101{Enter}");
      await waitFor(() => expect(lines()).toHaveLength(1));
      expect(lookupScanCode).toHaveBeenCalledWith("101");
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(scanBox()).toHaveValue("");
      await waitFor(() => expect(quantity("Blue cup")).toHaveFocus());
      expect(box("Blue cup: bought by")).toHaveValue("case");
      await user.click(button("Save"));
      await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
      expect(createInvoice.mock.calls[0][0].lines).toMatchObject([
        {
          item_id: null, new_code: "101", description: "Blue cup",
          new_department_id: 2, new_price: null, quantity: 1,
        },
      ]);
    });

    it("a UPC of the shared products brings its name along", async () => {
      lookupScanCode.mockResolvedValue(scanOf({
        code: NEW, product: { id: 3, code: NEW, name: "Coke", size: "20oz", is_verified: true },
      }));
      const user = start();
      openNew();
      await user.type(scanBox(), NEW);
      await user.click(await screen.findByRole("button", { name: `+ Add "${NEW}" as a new item` }));
      const dialog = await popup();
      expect(field(dialog, "UPC")).toHaveValue(NEW);
      expect(field(dialog, "Item name")).toHaveValue("Coke");
      for (const name of ["Item name", "UPC"]) expect(field(dialog, name)).toBeRequired();
    });

    it("its price typed there goes on the invoice too", async () => {
      lookupScanCode.mockResolvedValue(scanOf({ code: "101" }));
      const user = start();
      openNew();
      await user.click(button("+ Add new item"));
      const dialog = await popup();
      await user.type(field(dialog, "Item name"), "Blue cup");
      await user.type(field(dialog, "Retail price"), "1.5");
      await user.type(field(dialog, "UPC"), "101{Enter}");
      await waitFor(() => expect(lines()).toHaveLength(1));
      await user.click(button("Save"));
      await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
      expect(createInvoice.mock.calls[0][0].lines).toMatchObject([
        { new_code: "101", description: "Blue cup", new_department_id: null, new_price: 1.5 },
      ]);
    });

    it("a number scanned while its department is being saved stays", async () => {
      let saved = () => {};
      createDepartment.mockImplementation((body: { name: string }) => new Promise((done) => {
        saved = () => {
          departmentList = [...departmentList, { id: 7, name: body.name, pos_codes: [] }];
          done({ department: { id: 7, name: body.name } });
        };
      }));
      departmentList = departmentList.map((d) => ({ ...d, pos_codes: [] }));
      const user = start();
      openNew();
      await user.click(button("+ Add new item"));
      const dialog = await popup();
      await user.type(field(dialog, "Item name"), "Blue cup");
      await user.click(dialog.getByRole("button", { name: "+ Add department" }));
      const add = within(await screen.findByRole("dialog", { name: "Add department" }));
      await user.type(add.getByRole("textbox", { name: /^Name/ }), "Cups");
      await user.selectOptions(add.getByRole("combobox", { name: /^Department type/ }), "merchandise");
      const save = add.getByRole("button", { name: "Add department" });
      await waitFor(() => expect(save).toBeEnabled());
      await user.click(save);
      await user.keyboard(`${NEW}{Enter}`);
      act(() => saved());
      await waitFor(() => expect(field(dialog, "Department")).toHaveValue("7"));
      expect(field(dialog, "Item name")).toHaveValue("Blue cup");
      expect(field(dialog, "UPC")).toHaveValue(NEW);
    });

    it("closed again, the cursor is back where it was", async () => {
      const user = start();
      openNew();
      await user.click(button("+ Add new item"));
      const dialog = await popup();
      expect(field(dialog, "Item name")).toHaveFocus();
      await user.click(dialog.getByRole("button", { name: "Cancel" }));
      await waitFor(() => expect(button("+ Add new item")).toHaveFocus());
      // From the search: the name is still in the box.
      await user.type(scanBox(), "Blue cup");
      await user.click(await screen.findByRole("button", { name: '+ Add "Blue cup" as a new item' }));
      await popup();
      await user.keyboard("{Escape}");
      await waitFor(() => expect(scanBox()).toHaveFocus());
      expect(scanBox()).toHaveValue("Blue cup");
    });

    it("asks for what is missing, and a scan goes in its number", async () => {
      const user = start();
      openNew();
      await user.click(button("+ Add new item"));
      const dialog = await popup();
      await user.click(dialog.getByRole("button", { name: "Add new item" }));
      expect(dialog.getByText("Type the item's name.")).toBeInTheDocument();
      expect(dialog.getByText("Scan or type its UPC.")).toBeInTheDocument();
      await waitFor(() => expect(field(dialog, "Item name")).toHaveFocus());
      // One of the two is not enough.
      await user.type(field(dialog, "UPC"), "102{Enter}");
      expect(dialog.getByText("Type the item's name.")).toBeInTheDocument();
      await user.clear(field(dialog, "UPC"));
      await user.type(field(dialog, "Item name"), "Lids{Enter}");
      expect(dialog.getByText("Scan or type its UPC.")).toBeInTheDocument();
      expect(lookupScanCode).not.toHaveBeenCalled();
      pause();
      await user.keyboard(`${COLA}{Enter}`);
      expect(field(dialog, "UPC")).toHaveValue(COLA);
      expect(field(dialog, "Item name")).toHaveValue("Lids");
      expect(lines()).toHaveLength(0);
      expect(lookupScanCode).not.toHaveBeenCalled();
    });

    it("says whose number it is, and makes nothing twice", async () => {
      const user = start();
      openNew();
      await user.type(scanBox(), COLA);
      await user.click(button("+ Add new item"));
      const dialog = await popup();
      expect(field(dialog, "UPC")).toHaveValue(COLA);
      await user.type(field(dialog, "Item name"), "Kola");
      await user.click(dialog.getByRole("button", { name: "Add new item" }));
      expect(await dialog.findByText(/This UPC is already Cola 12oz/)).toBeInTheDocument();
      expect(lines()).toHaveLength(0);
      expect(dialog.getByRole("button", { name: "Add new item" })).toBeDisabled();
      await user.click(dialog.getByRole("button", { name: "Add Cola 12oz" }));
      await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("1"));
      expect(scanBox()).toHaveValue("");
    });

    it("another number after that is asked anew; no answer keeps the popup", async () => {
      const user = start();
      openNew();
      await user.click(button("+ Add new item"));
      const dialog = await popup();
      await user.type(field(dialog, "Item name"), "Lids");
      const number = field(dialog, "UPC");
      await user.type(number, `${COLA}`);
      await user.click(dialog.getByRole("button", { name: "Add new item" }));
      await dialog.findByText(/This UPC is already/);
      lookupScanCode.mockRejectedValueOnce(new ApiError(500, "", null));
      await type(user, number, "102");
      expect(dialog.queryByText(/This UPC is already/)).toBeNull();
      await user.click(dialog.getByRole("button", { name: "Add new item" }));
      expect(await dialog.findByText("Could not look up the UPC. Try again.")).toBeInTheDocument();
      lookupScanCode.mockResolvedValueOnce(scanOf({ code: "102", kind: "invalid" }));
      await user.click(dialog.getByRole("button", { name: "Add new item" }));
      expect(await dialog.findByText(/This is not a UPC/)).toBeInTheDocument();
      expect(lines()).toHaveLength(0);
      lookupScanCode.mockResolvedValueOnce(scanOf({ code: "102" }));
      await user.click(dialog.getByRole("button", { name: "Add new item" }));
      await waitFor(() => expect(quantity("Lids")).toHaveValue("1"));
    });

    it("a scan while its number is looked up is the next item", async () => {
      let done: (found: ScanLookup) => void = () => {};
      lookupScanCode.mockReturnValueOnce(new Promise((resolve) => { done = resolve; }));
      const user = start();
      openNew();
      await user.click(button("+ Add new item"));
      const dialog = await popup();
      await user.type(field(dialog, "Item name"), "Lids");
      await user.type(field(dialog, "UPC"), "102{Enter}");
      pause();
      await user.keyboard(`${COLA}{Enter}`);
      expect(field(dialog, "UPC")).toHaveValue("102");
      await waitFor(() => expect(lines()).toHaveLength(1));
      done(scanOf({ code: "102" }));
      await waitFor(() => expect(lines()).toHaveLength(2));
      expect(quantity("Lids")).toHaveValue("1");
      expect(quantity("Cola 12oz")).toHaveValue("1");
    });

    it("names a line that was scanned already, and counts no second one", async () => {
      lookupScanCode.mockResolvedValue(scanOf({ code: "101" }));
      const user = start();
      openNew();
      await scan(user, "101");
      await waitFor(() => expect(lines()).toHaveLength(1));
      for (const [name, by] of [["Lids", "Add new item"], ["Tops", "Add Lids"]]) {
        await user.click(button("+ Add new item"));
        const dialog = await popup();
        await user.type(field(dialog, "Item name"), name);
        await user.type(field(dialog, "UPC"), "101");
        await user.click(dialog.getByRole("button", { name: "Add new item" }));
        if (by !== "Add new item") {
          await user.click(await dialog.findByRole("button", { name: by }));
        }
        await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
        expect(lines()).toHaveLength(1);
        expect(quantity("Lids")).toHaveValue(name === "Lids" ? "1" : "2");
      }
    });
  });

  it("asks for a scan only, from a person who may not see the price book", () => {
    signInAs({ without: ["catalog.read"] });
    openNew();
    expect(screen.getByLabelText("Scan an item, or type its UPC")).toBeInTheDocument();
  });

  it("takes a scan while the cursor is on a button", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("One more of Cola 12oz"));
    await user.keyboard(`${COLA}{Enter}`);
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("3"));
  });

  it("a number typed on a button is typed here; a letter, or a vendor's name, is not", async () => {
    vendorList = [...vendorList, { id: 4, name: "7up Bottling" }];
    const user = start();
    openNew();
    const back = button("Sent back");
    back.focus();
    await user.keyboard("a");
    expect(back).toHaveFocus();
    await user.keyboard("{Control>}5{/Control}");
    expect(back).toHaveFocus();
    pause();
    await user.keyboard("7");
    expect(scanBox()).toHaveFocus();
    expect(scanBox()).toHaveValue("7");
    // The vendor picker finds its vendors by their first letter or digit.
    box("Vendor").focus();
    pause();
    await user.keyboard("7");
    expect(box("Vendor")).toHaveFocus();
  });

  it("takes a scan while the cursor is in a cost, and leaves the cost alone", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await type(user, quantity("Cola 12oz"), "3");
    // Three for $34.00: a case is $11.3333…, shown as 11.33.
    await type(user, box("Cola 12oz: Total cost"), "34");
    await user.click(costBox("Cola 12oz"));
    pause();
    await user.keyboard(`${MILK.pos_code}{Enter}`);
    await waitFor(() => expect(lines()).toHaveLength(2));
    expect(scanBox()).toHaveFocus();
    expect(costBox("Cola 12oz")).toHaveValue("11.33");
    await user.type(box("Total on the paper"), "20.40");
    pause();
    await user.keyboard(`${MILK.pos_code}{Enter}`);
    await waitFor(() => expect(quantity("Milk")).toHaveValue("2"));
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    const body = createInvoice.mock.calls[0][0];
    expect(body.paper_total).toBe(20.4);
    expect(body.lines[1]).toMatchObject({ quantity: 3, line_total: 34 });
  });

  it("puts them on in the order they were scanned, however slow the first is", async () => {
    let first: (scan: ScanLookup) => void = () => {};
    lookupScanCode.mockReturnValueOnce(new Promise((resolve) => { first = resolve; }));
    const user = start();
    openNew();
    await scan(user, COLA);
    await scan(user, MILK.pos_code);
    first(scanOf({ code: COLA, item: ITEM }));
    await waitFor(() => expect(lines()).toHaveLength(2));
    expect(lines()[0]).toHaveTextContent("Milk"); // the last one is on top
  });

  it("the next scan takes the place of a name nobody sells", async () => {
    const user = start();
    openNew();
    await user.type(scanBox(), "kola");
    await screen.findByText(/"kola" is not in your store/);
    await user.keyboard("{Enter}");
    expect(lookupScanCode).not.toHaveBeenCalled();
    const el = scanBox();
    expect(el.value.slice(el.selectionStart ?? 0, el.selectionEnd ?? 0)).toBe("kola");
    await user.keyboard(`${COLA}{Enter}`);
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("1"));
    expect(scanBox()).toHaveValue("");
  });

  it("looks a typed code with letters up; a word is no code", async () => {
    lookupScanCode.mockResolvedValue(scanOf({ code: "AB12345" }));
    const user = start();
    const { unmount } = openNew();
    fireEvent.change(scanBox(), { target: { value: "AB12345" } });
    await screen.findByText(/"AB12345" is not in your store/);
    fireEvent.keyDown(scanBox(), { key: "Enter" });
    await waitFor(() => expect(lines()).toHaveLength(1));

    // Added as new instead: it is looked up too, and is none.
    lookupScanCode.mockResolvedValue(scanOf({ code: "", kind: "invalid" }));
    await user.type(scanBox(), "AB99999");
    await user.click(await screen.findByRole("button", { name: '+ Add "AB99999" as a new item' }));
    expect(await screen.findByText(/This is not a UPC/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Add new item" })).toBeNull();
    expect(lines()).toHaveLength(1);
    unmount();

    signInAs({ without: ["catalog.read", "catalog.update"] });
    lookupScanCode.mockClear();
    openNew();
    expect(screen.getByText("Or type its UPC.")).toBeInTheDocument();
    await user.type(box("Scan an item, or type its UPC"), "cola{Enter}");
    expect(await screen.findByText(/This is not a UPC/)).toBeInTheDocument();
    expect(lookupScanCode).not.toHaveBeenCalled();
  });

  it("a sent back scan that failed goes back when it is tried again", async () => {
    lookupScanCode.mockRejectedValueOnce(new ApiError(500, "", null));
    const user = start();
    openNew();
    await user.click(button("Sent back"));
    await scan(user, COLA);
    await screen.findByRole("button", { name: "Try again" });
    await user.click(button("Received"));
    await user.click(button("Try again"));
    expect(await screen.findByRole("button", { name: "Change to received" })).toBeInTheDocument();
  });

  it("loses no scan whose lookup failed", async () => {
    lookupScanCode.mockRejectedValueOnce(new ApiError(500, "", null))
      .mockRejectedValueOnce(new ApiError(500, "", null));
    const user = start();
    openNew();
    await scan(user, COLA);
    await scan(user, COLA);
    expect(await screen.findByText(/Scanned 2 times/)).toBeInTheDocument();
    await user.click(button("Save"));
    expect(screen.getByText(/Something in the scan box is not on the invoice yet/))
      .toBeInTheDocument();
    await user.click(button("Try again"));
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("2"));
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
  });

  it("leaves a wrong code out when told to", async () => {
    lookupScanCode.mockResolvedValue(scanOf({ code: "12", kind: "invalid" }));
    const user = start();
    openNew();
    await scan(user, "12");
    await user.click(await screen.findByRole("button", { name: "Leave 12 out" }));
    expect(screen.queryByRole("button", { name: "Leave 12 out" })).toBeNull();
  });

  it("does not save while a scan is on its way", async () => {
    let found: (scan: ScanLookup) => void = () => {};
    lookupScanCode.mockReturnValue(new Promise((resolve) => { found = resolve; }));
    const user = start();
    openNew();
    await user.type(box("Total on the paper"), "20.4");
    await scan(user, COLA);
    expect(await screen.findByText("Looking it up…")).toBeInTheDocument();
    await user.click(button("Save"));
    expect(createInvoice).not.toHaveBeenCalled();
    expect(screen.getByText(/The last scan is still being looked up/)).toBeInTheDocument();
    found(scanOf({ code: COLA, item: ITEM }));
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("1"));
    expect(screen.queryByText(/The last scan is still being looked up/)).toBeNull();
  });

  it("says so when something is scanned while the invoice is being saved", async () => {
    let saved: (result: unknown) => void = () => {};
    createInvoice.mockReturnValue(new Promise((resolve) => { saved = resolve; }));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("Save"));
    expect(document.querySelector("form")).toHaveAttribute("inert");
    lookupScanCode.mockClear();
    await user.keyboard(`${MILK.pos_code}{Enter}`);
    expect(await screen.findByText(/041383090219 was scanned while the invoice/))
      .toBeInTheDocument();
    expect(lookupScanCode).not.toHaveBeenCalled();
    saved(answer());
    await leftFor("/purchase-invoices");
  });

  it("puts goods sent back on a line of their own, off the total", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await scan(user, COLA);
    await user.click(button("Sent back"));
    await scan(user, COLA);
    expect(screen.getByText("Adds up to").parentElement).toHaveTextContent("$20.40");
    await user.click(button("Change to received"));
    expect(screen.getByText("Adds up to").parentElement).toHaveTextContent("$61.20");
  });
});

describe("a credit memo", () => {
  it("printed without a minus anywhere still takes all of it off", async () => {
    const user = start();
    openNew();
    await user.click(button("Sent back"));
    await scan(user, COLA);
    await user.type(box("Tax on the paper"), "1.65");
    await user.type(box("Total on the paper"), "22.05");
    expect(await screen.findByText("Matches the paper")).toBeInTheDocument();
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "Yes, it went back" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice.mock.calls[0][0])
      .toMatchObject({ tax: -1.65, paper_total: -22.05, verify: true });
  });

  it("the switch was left on Sent back for a delivery: one press turns all of it", async () => {
    const user = start();
    openNew();
    await user.click(button("Sent back"));
    await scan(user, COLA);
    await scan(user, MILK.pos_code);
    await user.type(box("Tax on the paper"), "1.65");
    await user.type(box("Total on the paper"), "24.15");
    // Nothing else says so: its total matches.
    expect(await screen.findByText("Matches the paper")).toBeInTheDocument();
    await user.click(button("Save and verify"));
    const title = "Did all of this go back to the vendor?";
    await user.click(within(await screen.findByRole("dialog", { name: title }))
      .getByRole("button", { name: "No, it came in" }));
    expect(createInvoice).not.toHaveBeenCalled();
    expect(await screen.findByText(/^Every item says it came in now\./)).toBeInTheDocument();
    expect(button("Received")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("Matches the paper")).toBeInTheDocument();
    await scan(user, COLA);                       // the next one came in too
    await type(user, box("Total on the paper"), "44.55");
    await user.click(button("Save and verify"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    const body = createInvoice.mock.calls[0][0];
    expect(body).toMatchObject({ tax: 1.65, paper_total: 44.55, verify: true });
    expect(body.lines.map((l: { is_return: boolean }) => l.is_return)).toEqual([false, false]);
  });

  it("is not made of a paper whose goods sent back were scanned first", async () => {
    const user = start();
    openNew();
    await user.click(button("Sent back"));
    await scan(user, COLA);
    await user.type(box("Tax on the paper"), "1.65");
    await user.type(box("Total on the paper"), "60");
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice.mock.calls[0][0]).toMatchObject({ tax: 1.65, paper_total: 60 });
  });

  // What is on it: 2 cases sent back, $40.80.
  const memo = (tax: number, paper_total: number | null, over = {}) => openSaved({
    tax, paper_total, total: paper_total ?? tax - 40.8,
    lines: [invoiceLine({ is_return: true })], ...over,
  });
  const sent = async () => {
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    const { tax, paper_total } = updateInvoice.mock.calls[0][1];
    return [tax, paper_total];
  };

  it("saved first, verified by somebody else: asked, and its minuses turn too", async () => {
    const user = start();
    memo(-1.65, -42.45);
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "No, it came in" }));
    await user.click(button("Save and verify"));
    expect(await sent()).toEqual([1.65, 42.45]);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("a save refused after the answer leaves no question open", async () => {
    updateInvoice.mockRejectedValueOnce(new ApiError(500, "down", {}));
    const user = start();
    memo(-1.65, -42.45);
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "Yes, it went back" }));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    // And it is not asked again.
    await user.click(button("Save and verify"));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(2));
  });

  it("verified as one before: not asked again", async () => {
    const user = start();
    memo(-1.65, -42.45, { was_verified: true });
    await user.click(button("Save and verify"));
    expect(await sent()).toEqual([-1.65, -42.45]);
  });

  it.each([
    ["one that matches", -1.65, -42.45],
    ["one verified though it does not, then undone", -1.65, -42],
    ["a minus typed on a bill whose goods are not all here", -1.65, 88],
  ])("a note leaves its money as it was saved: %s", async (_what, tax, total) => {
    const user = start();
    memo(tax, total);
    await user.type(box("Notes"), "left at the door");
    await user.click(button("Save"));
    expect(await sent()).toEqual([tax, total]);
  });

  it("one more cost typed on it does not make it a bill", async () => {
    const user = start();
    signInAs({ without: ["purchases_verify.update"] });
    memo(-1.65, -42.45, { verified_at: "2026-10-02T15:00:00Z" });
    await type(user, costBox("Cola 12oz"), "20.80");
    await type(user, box("Tax on the paper"), "1.70");
    await type(user, box("Total on the paper"), "42.50");
    await user.click(button("Save"));
    expect(await sent()).toEqual([-1.7, -42.5]);
  });

  it("no total typed, and the goods that came are scanned after: no credit", async () => {
    const user = start();
    memo(-1.65, null);
    expect(box("Tax on the paper")).toHaveValue("1.65");
    for (let n = 0; n < 3; n++) await scan(user, COLA);
    await user.type(box("Total on the paper"), "22.05");
    expect(await screen.findByText("Matches the paper")).toBeInTheDocument();
    await user.click(button("Save"));
    expect(await sent()).toEqual([1.65, 22.05]);
  });

  it("a minus from the paper stays when the goods that came are scanned", async () => {
    const user = start();
    memo(-1.65, 18.75);
    for (let n = 0; n < 3; n++) await scan(user, COLA);
    expect(await screen.findByText("Matches the paper")).toBeInTheDocument();
    await user.click(button("Save"));
    expect(await sent()).toEqual([-1.65, 18.75]);
  });

  it("goods sent back that are not scanned yet are missing", async () => {
    const user = start();
    memo(0, -61.2);
    expect(screen.getByText("$20.40 is missing")).toBeInTheDocument();
    expect(screen.getByText("That is one case of Cola 12oz.")).toBeInTheDocument();
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "Yes, it went back" }));
    expect(await screen.findByRole("dialog", { name: "$20.40 is missing" })).toBeInTheDocument();
    expect(updateInvoice).not.toHaveBeenCalled();
  });
});

describe("the same paper twice", () => {
  const SAME = new ApiError(409, "same", { detail: {
    code: "same_invoice", invoice_id: 41, number: "INV 01", date: "2026-10-01", total: 20.4,
  } });
  async function entered() {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    return user;
  }

  it("shows the one there is, and opens it", async () => {
    createInvoice.mockRejectedValueOnce(SAME);
    const user = await entered();
    await user.click(button("Save"));
    const dialog = await screen.findByRole("dialog", { name: "Is it the same paper?" });
    expect(dialog).toHaveTextContent(
      "Coca-Cola Bottling INV 01 of Oct 1, 2026 for $20.40 is saved already.",
    );
    await user.click(within(dialog).getByRole("button", { name: "Same paper, open it" }));
    // What was typed is not thrown away without a word.
    await user.click(await screen.findByRole("button", { name: /^Leave/ }));
    await leftFor("/purchase-invoices/41");
    expect(createInvoice).toHaveBeenCalledTimes(1);
  });

  it("opens it for who may only look, too", async () => {
    signInAs({ without: ["purchases.update"] });
    createInvoice.mockRejectedValueOnce(SAME);
    const user = await entered();
    await user.click(button("Save"));
    const dialog = await screen.findByRole("dialog", { name: "Is it the same paper?" });
    await user.click(within(dialog).getByRole("button", { name: "Same paper, open it" }));
    await user.click(await screen.findByRole("button", { name: /^Leave/ }));
    await leftFor("/purchase-invoices/41");
  });

  it("another one is saved, as it was pressed, with every answer kept", async () => {
    createInvoice.mockRejectedValueOnce(SAME)
      .mockRejectedValueOnce(new ApiError(409, "counted", {
        detail: { code: "counted_same_day", item: "Cola 12oz", more: 0 },
      }))
      .mockResolvedValueOnce(answer({ verified_at: "2026-10-02T15:00:00Z" }));
    const user = await entered();
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "No, save this one too" }));
    await user.click(await screen.findByRole("button", { name: "After I counted" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(3));
    expect(createInvoice.mock.calls.map(([body]) => [
      body.verify, body.another_paper, body.came_after_count,
    ])).toEqual([[true, false, undefined], [true, true, undefined], [true, true, true]]);
  });

  it("closed, nothing is saved and all of it is still there", async () => {
    createInvoice.mockRejectedValueOnce(SAME);
    const user = await entered();
    await user.click(button("Save"));
    await screen.findByRole("dialog");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(lines()).toHaveLength(1);
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(2));
    expect(createInvoice.mock.calls[1][0]).toMatchObject({ another_paper: false });
  });

  it("a correction asks the same", async () => {
    updateInvoice.mockRejectedValueOnce(SAME);
    const user = start();
    openSaved();
    await type(user, box("Invoice number"), "INV-01");
    await user.click(button("Save"));
    await user.click(await screen.findByRole("button", { name: "No, save this one too" }));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(2));
    expect(updateInvoice.mock.calls[0][1]).not.toHaveProperty("another_paper");
    expect(updateInvoice.mock.calls[1][1]).toMatchObject({
      invoice_number: "INV-01", another_paper: true,
    });
  });
});

describe("the date on the paper", () => {
  async function dated(on: string) {
    const user = start();
    openNew();
    fireEvent.change(box("Invoice date"), { target: { value: on } });
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    return user;
  }

  it.each(["2000-01-01", "2027-10-03"])("%s is the first or last that can be", async (on) => {
    const user = await dated(on);
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
  });

  it.each(["1999-12-31", "2062-10-01"])("%s cannot be", async (on) => {
    const user = await dated(on);
    await user.click(button("Save"));
    expect(await screen.findByText("This date cannot be right. Check the year.")).toBeInTheDocument();
    expect(box("Invoice date")).toHaveAttribute("aria-invalid", "true");
    expect(createInvoice).not.toHaveBeenCalled();
    fireEvent.change(box("Invoice date"), { target: { value: "2026-10-01" } });
    expect(screen.queryByText("This date cannot be right. Check the year.")).toBeNull();
  });

  it("a due date and a payment day are held to the same", async () => {
    const user = await dated("2026-10-01");
    fireEvent.change(box("Due date"), { target: { value: "2062-10-01" } });
    await user.click(button("Save"));
    expect(await screen.findByText("This date cannot be right. Check the year.")).toBeInTheDocument();
    fireEvent.change(box("Due date"), { target: { value: "" } });
    await waitFor(() => expect(
      screen.queryByText("This date cannot be right. Check the year.")).toBeNull());
    await user.click(button("Check"));
    fireEvent.change(box("Paid on"), { target: { value: "2062-10-01" } });
    await user.click(button("Save"));
    expect(await screen.findByText("This date cannot be right. Check the year.")).toBeInTheDocument();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it.each([
    ["2026-10-09", "That day has not come yet"],
    ["2026-03-01", "more than half a year ago"],
  ])("%s is asked about before it counts", async (on, why) => {
    const user = await dated(on);
    await user.click(button("Save and verify"));
    const dialog = await screen.findByRole("dialog", { name: "Is this date right?" });
    expect(dialog).toHaveTextContent(why);
    await user.click(within(dialog).getByRole("button", { name: "Change the date" }));
    expect(await screen.findByText("Pick the date printed on the invoice.")).toBeInTheDocument();
    expect(createInvoice).not.toHaveBeenCalled();
    // Said once that it is right, not asked again.
    createInvoice.mockRejectedValueOnce(new ApiError(500, "down", null));
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "The date is right" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    await user.click(button("Save and verify"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(2));
  });

  it("only Verify asks, and the total is asked about after it", async () => {
    const user = await dated("2026-03-01");
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    openSaved({ invoice_date: "2026-03-01", total: 50, paper_total: 50 });
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "The date is right" }));
    expect(await screen.findByRole("button", { name: "Verify anyway" })).toBeInTheDocument();
    expect(updateInvoice).not.toHaveBeenCalled();
  });

  it("one verified before is not asked about again", async () => {
    const user = start();
    openSaved({ invoice_date: "2026-03-01", was_verified: true });
    await user.click(button("Save and verify"));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
  });
});

describe("the lines", () => {
  it("says what one costs, what it cost before and the margin", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await type(user, costBox("Cola 12oz"), "24");
    const line = quantity("Cola 12oz").closest("li")!;
    expect(line).toHaveTextContent("Unit cost $1.00");
    expect(line).toHaveTextContent("▲ went up, was $0.85");
    // $1.99 less $1.00.
    expect(box("Cola 12oz: Margin %")).toHaveValue("49.75");
    await user.selectOptions(box("Cola 12oz: bought by"), "each");
    expect(screen.queryByLabelText("Cola 12oz: how many in a case")).toBeNull();
  });

  it("asks how many are in a case, and says what one costs then", async () => {
    const user = start();
    openNew();
    await scan(user, MILK.pos_code);
    await type(user, costBox("Milk"), "0");
    await user.selectOptions(box("Milk: bought by"), "case");
    const line = quantity("Milk").closest("li")!;
    // One thing asked at a time: the cost first.
    expect(line).toHaveTextContent("Type the cost or the total from the paper");
    await type(user, costBox("Milk"), "24");
    expect(line).toHaveTextContent("Type how many are in a case");
    await type(user, box("Milk: how many in a case"), "12");
    expect(line).toHaveTextContent("Unit cost $2.00");
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0].lines).toEqual([
      expect.objectContaining({ item_id: 10, buy_unit: "case", units_per_case: 12, unit_cost: 24 }),
    ]));
  });

  it("one less and one more, and never less than one", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("One more of Cola 12oz"));
    await user.click(button("One more of Cola 12oz"));
    await user.click(button("One less of Cola 12oz"));
    expect(quantity("Cola 12oz")).toHaveValue("2");
    for (let i = 0; i < 4; i += 1) await user.click(button("One less of Cola 12oz"));
    expect(quantity("Cola 12oz")).toHaveValue("1");
  });

  it("asks how many when the box is empty", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.clear(quantity("Cola 12oz"));
    await user.click(button("Save"));
    expect(screen.getByText("Type how many.")).toBeInTheDocument();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it("a scanner that stops in the middle still scans one whole UPC", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    const cost = costBox("Cola 12oz").value;
    await user.click(costBox("Cola 12oz"));
    await user.keyboard(MILK.pos_code.slice(0, 5));
    pause();
    await user.keyboard(`${MILK.pos_code.slice(5)}{Enter}`);
    expect(await screen.findByRole("button", { name: "Remove Milk" })).toBeInTheDocument();
    expect(lines()).toHaveLength(2);
    expect(costBox("Cola 12oz")).toHaveValue(cost);
  });

  it("a computer that stops at every digit leaves the cost, and what was answered meanwhile", async () => {
    let answerIt: ((found: ScanLookup) => void) | undefined;
    const user = start();
    openNew();
    await scan(user, COLA);
    const cost = costBox("Cola 12oz").value;
    // The same item under another number: this one is looked up.
    lookupScanCode.mockImplementationOnce(() => new Promise((done) => { answerIt = done; }));
    await scan(user, "4900001000");
    await user.click(costBox("Cola 12oz"));
    pause();
    for (const [i, digit] of [...MILK.pos_code].entries()) {
      await user.keyboard(digit);
      if (i < MILK.pos_code.length - 1) pause();
      if (i === 7) await act(async () => answerIt?.(scanOf({ code: "4900001000", item: ITEM })));
    }
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("button", { name: "Remove Milk" })).toBeInTheDocument();
    expect(lines()).toHaveLength(2);
    expect(costBox("Cola 12oz")).toHaveValue(cost);
    expect(quantity("Cola 12oz")).toHaveValue("2");
  });

  it("removes a line, and Undo puts it back where it was", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await scan(user, MILK.pos_code);
    await user.click(button("Remove Milk"));
    expect(screen.queryByRole("button", { name: "Remove Milk" })).toBeNull();
    await user.click(button("Undo"));
    expect(lines()[0]).toHaveTextContent("Milk");
  });

  it("a click into a figure marks it: the new one takes its place", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(costBox("Cola 12oz"));
    await user.keyboard("30");
    expect(costBox("Cola 12oz")).toHaveValue("30");
    // The next click is to change one digit.
    await user.click(costBox("Cola 12oz"));
    await user.keyboard(".5");
    expect(costBox("Cola 12oz")).toHaveValue("30.5");
    // Words are not marked.
    await user.click(button("+ Add delivery, deposit or other charge"));
    await user.type(box("What the charge is for"), "Fuel");
    await user.click(scanBox());
    await user.click(box("What the charge is for"));
    await user.keyboard(" fee");
    expect(box("What the charge is for")).toHaveValue("Fuel fee");
  });

  it("Enter goes on to the next box, then back to the scan box", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(costBox("Cola 12oz"));
    await user.keyboard("{Enter}");
    expect(box("Cola 12oz: Case discount")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(box("Cola 12oz: Total cost")).toHaveFocus();
    // What is typed there takes the place of what stood in it.
    const { selectionStart, selectionEnd, value } = box("Cola 12oz: Total cost");
    expect([selectionStart, selectionEnd]).toEqual([0, value.length]);
    await user.keyboard("{Enter}");
    expect(box("Cola 12oz: Retail price")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(box("Cola 12oz: Margin %")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(scanBox()).toHaveFocus();
  });

  it("writes a delivery or a deposit as a charge", async () => {
    const user = start();
    openNew();
    await user.click(button("+ Add delivery, deposit or other charge"));
    // Ready to type what it is for.
    await waitFor(() => expect(box("What the charge is for")).toHaveFocus());
    await user.type(await screen.findByLabelText("What the charge is for"), "Delivery");
    await user.type(costBox("Delivery"), "4.5");
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0].lines).toEqual([
      expect.objectContaining({
        item_id: null, new_code: "", description: "Delivery", quantity: 1, unit_cost: 4.5,
      }),
    ]));
  });

  it("a charge without a word is removed as a charge", async () => {
    const user = start();
    openNew();
    await user.click(button("+ Add delivery, deposit or other charge"));
    await user.type(costBox("Charge"), "4.5");
    await user.click(button("Remove Charge"));
    expect(await screen.findByText("Charge removed.")).toBeInTheDocument();
    await scan(user, NEW);
    await user.click(button(`Remove ${NEW}`));
    expect(await screen.findByText(`${NEW} removed.`)).toBeInTheDocument();
  });

  it("a charge nobody filled in is not on the invoice", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("+ Add delivery, deposit or other charge"));
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0].lines).toHaveLength(1));
  });
});

describe("for store use", () => {
  const ADD = "+ Add something for store use";
  const mark = () => screen.getByRole("checkbox", { name: /for store use$/ });

  it("has a button of its own for what has no barcode: a name and the money", async () => {
    const user = start();
    openNew();
    await user.click(button(ADD));
    await waitFor(() => expect(box("What it is")).toHaveFocus());
    await user.type(box("What it is"), "Paper bags");
    expect(mark()).toBeChecked();
    expect(screen.getByText("Goes to Expenses, not in the stock")).toBeInTheDocument();
    // Nothing about a case, a department or a price.
    expect(screen.queryByLabelText("Paper bags: bought by")).toBeNull();
    expect(screen.queryByText(/new item to finish/)).toBeNull();
    await user.type(box("Paper bags: Total cost"), "20");
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0].lines).toEqual([
      expect.objectContaining({
        item_id: null, new_code: "", description: "Paper bags", store_use: true,
        quantity: 1, unit_cost: 20, line_total: 20,
      }),
    ]));
  });

  it("nobody filled in is not on the invoice, and goes under its own name", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button(ADD));
    await user.type(costBox("For store use"), "4");
    await user.click(button("Remove For store use"));
    expect(await screen.findByText("For store use removed.")).toBeInTheDocument();
    await user.click(button(ADD));
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0].lines).toHaveLength(1));
  });

  it("is marked while scanning too: it stays in sight and is counted", async () => {
    const user = start();
    openPaper();
    typePaper();
    await user.click(button(/^Scan/));
    await scan(user, COLA);
    await scan(user, NEW);
    await openItem(user, NEW);
    const asked = await popup();
    expect(asked.getByText(/does the store use it itself\?/)).toBeInTheDocument();
    await user.click(asked.getByRole("button", { name: "For store use" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(lines()).toHaveLength(2);
    expect(quantity(NEW).closest("li")).toHaveTextContent("For store use");
    expect(screen.getByText("2 items").parentElement).toHaveTextContent("2 cases");
    // On with the next one, not into its quantity.
    await waitFor(() => expect(scanBox()).toHaveFocus());
    await user.click(button("Next: check the list"));
    expect(mark()).toBeChecked();
    expect(box("What it is")).toHaveValue(NEW);
  });

  it("a line saved as a charge can be marked later, and the other way round", async () => {
    const user = start();
    openSaved({
      verified_at: "2026-10-02T15:00:00",
      lines: [invoiceLine(), invoiceLine({
        id: 2, item_id: null, item_name: "", item_pos_code: "", description: "Bags",
        buy_unit: "each", units_per_case: null, quantity: 1, unit_cost: 20, line_total: 20,
      })],
    });
    // Nobody ever said it: not marked by itself.
    expect(mark()).not.toBeChecked();
    expect(screen.getByText("Not an item")).toBeInTheDocument();
    await user.click(mark());
    // Its figure on the Retail P&L moves: somebody looks at it again.
    expect(screen.getByText("Changed, verify again")).toBeInTheDocument();
    await user.click(mark());
    expect(screen.queryByText("Changed, verify again")).toBeNull();
    await user.click(mark());
    await type(user, box("Total on the paper"), "60.8");
    await user.click(button("Save and verify"));
    await waitFor(() => expect(updateInvoice.mock.calls[0][1].lines[1]).toMatchObject({
      description: "Bags", store_use: true,
    }));
  });

  it("opens again as it was saved", () => {
    openSaved({ lines: [invoiceLine({
      id: 2, item_id: null, item_name: "", item_pos_code: "", description: "Bags",
      store_use: true, buy_unit: "case", units_per_case: null, quantity: 2,
      unit_cost: 10, line_total: 20,
    })] });
    expect(mark()).toBeChecked();
    expect(box("What it is")).toHaveValue("Bags");
    expect(box("Bags: Total cost")).toHaveValue("20.00");
  });
});

describe("new items", () => {
  it("Save keeps them as they are; Verify asks for what is missing", async () => {
    const user = start();
    openNew();
    await scan(user, NEW);
    await type(user, box(`${NEW}: Total cost`), "18");
    await user.click(button("Save and verify"));
    // The popup of the first one opens; behind it the bar says why.
    const dialog = await popup();
    expect(screen.getByText('Finish 1 new item first. Or press "Save" and do the rest later.'))
      .toBeInTheDocument();
    expect(field(dialog, "Item name")).toHaveFocus();
    await user.click(dialog.getByRole("button", { name: "Done" }));
    expect(dialog.getByText("Type the item's name.")).toBeInTheDocument();
    await user.type(field(dialog, "Item name"), "Spark 16oz");
    expect(dialog.getByText("Pick a department.")).toBeInTheDocument();
    await user.selectOptions(field(dialog, "Department"), "2");
    await user.type(field(dialog, "Retail price"), "2.49");
    await user.click(dialog.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(button("Spark 16oz: change")).toHaveFocus();
    // Something was done about it: the bar does not go on asking.
    expect(screen.queryByText(/Finish 1 new item first/)).toBeNull();
    expect(screen.queryByText("1 new item to finish")).toBeNull();
    await user.click(button("Save and verify"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText(
      'Type how many are in a case first. Or press "Save" and do the rest later.',
    )).toBeInTheDocument();
    // Only the box that is asked for is in red, until it is filled.
    const inCase = box("Spark 16oz: how many in a case");
    expect(inCase).toBeInvalid();
    expect(costBox("Spark 16oz")).toBeValid();
    await user.type(inCase, "6");
    expect(inCase).toBeValid();
    await user.clear(inCase);
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice.mock.calls[0][0].lines).toEqual([expect.objectContaining({
      item_id: null, new_code: NEW, description: "Spark 16oz",
      new_department_id: 2, new_price: 2.49, buy_unit: "case", units_per_case: null,
    })]);
  });

  it("the button on its line asks what it is, and says what one makes", async () => {
    lookupScanCode.mockResolvedValue(scanOf({ code: NEW }));
    const user = start();
    openNew();
    await scan(user, NEW);
    await type(user, box(`${NEW}: how many in a case`), "12");
    await type(user, costBox(NEW), "18");
    await openItem(user, NEW);
    const dialog = await popup();
    expect(dialog.getByText(NEW)).toBeInTheDocument();
    await user.type(field(dialog, "Item name"), "Spark 16oz");
    await user.type(field(dialog, "Retail price"), "3");
    expect(dialog.getByText(/^Unit cost/)).toHaveTextContent("Unit cost $1.50");
    expect(field(dialog, "Margin %")).toHaveValue("50.00");
    // Not all of it: what was typed stays, and the line still asks.
    await user.click(dialog.getByRole("button", { name: "Finish later" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(quantity("Spark 16oz")).toHaveValue("1");
    await openItem(user, "Spark 16oz");
    expect(field(await popup(), "Retail price")).toHaveValue("3.00");
  });

  it("one after the other, down the list and round to the first", async () => {
    const user = start();
    openNew();
    for (const code of [NEW, NEW2]) await scan(user, code);
    await waitFor(() => expect(lines()).toHaveLength(2));
    expect(screen.getByText("2 new items to finish")).toBeInTheDocument();
    // The older one stands below: after it comes the one on top.
    await openItem(user, NEW);
    const fill = async (code: string, name: string, more: boolean) => {
      const dialog = await popup();
      expect(await dialog.findByText(code)).toBeInTheDocument();
      expect(dialog.queryByText(/ more after this one/)?.textContent)
        .toBe(more ? "1 more after this one" : undefined);
      // The cursor is in its first box, also of the next one.
      expect(field(dialog, "Item name")).toHaveValue("");
      await waitFor(() => expect(field(dialog, "Item name")).toHaveFocus());
      await user.keyboard(name);
      await user.selectOptions(field(dialog, "Department"), "4");
      await user.type(field(dialog, "Retail price"), "2");
      await user.click(dialog.getByRole("button", { name: more ? "Next new item" : "Done" }));
    };
    await fill(NEW, "Chips", true);
    await fill(NEW2, "Dip", false);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByText(/to finish/)).toBeNull();
    // Finished ones are corrected with the same popup.
    await user.click(button("Chips: change"));
    expect(field(await popup(), "Item name")).toHaveValue("Chips");
  });

  it("a scan while its popup is open is the next item, not its name", async () => {
    const user = start();
    openNew();
    await user.click(button("Sent back"));
    await scan(user, NEW);
    await user.click(button("Received"));
    await scan(user, NEW);
    await waitFor(() => expect(lines()).toHaveLength(2));
    await user.click(screen.getAllByRole("button", { name: /add as a new item/ })[0]);
    const dialog = await popup();
    await user.type(field(dialog, "Item name"), "Chips");
    pause();
    await user.keyboard(`${COLA}{Enter}`);
    await waitFor(() => expect(lines()).toHaveLength(3));
    expect(field(dialog, "Item name")).toHaveValue("Chips");
    // It came in and it went back: both lines have the name it has.
    expect(screen.getAllByRole("button", { name: "Chips: add as a new item", hidden: true }))
      .toHaveLength(2);
  });

  it("counts a scan that is answered while the next one is on its way in", async () => {
    const late: ((found: ScanLookup) => void)[] = [];
    const user = start();
    openNew();
    await scan(user, NEW);
    await type(user, costBox(NEW), "18");
    await openItem(user, NEW);
    const name = field(await popup(), "Item name");
    await user.type(name, "Chips");
    lookupScanCode.mockImplementation(() => new Promise((done) => late.push(done)));
    pause();
    await user.keyboard(`${NEW}{Enter}`);
    pause();
    await user.keyboard(NEW.slice(0, 6));
    await act(async () => { late[0](scanOf({ code: NEW })); });
    await user.keyboard(`${NEW.slice(6)}{Enter}`);
    await waitFor(() => expect(late).toHaveLength(2));
    await act(async () => { late[1](scanOf({ code: NEW })); });
    expect(name).toHaveValue("Chips");
    await user.click((await popup()).getByRole("button", { name: "Finish later" }));
    await waitFor(() => expect(quantity("Chips")).toHaveValue("3"));
    expect(costBox("Chips")).toHaveValue("18.00");
  });

  it("adds the department it belongs to, and picks it", async () => {
    createDepartment.mockImplementation((body: { name: string }) => {
      departmentList = [...departmentList, { id: 7, name: body.name, pos_codes: [] }];
      return Promise.resolve({ department: { id: 7, name: body.name } });
    });
    departmentList = departmentList.map((d) => ({ ...d, pos_codes: [] }));
    const user = start();
    openNew();
    await scan(user, NEW);
    await openItem(user, NEW);
    const dialog = await popup();
    await user.type(field(dialog, "Item name"), "Marlboro Gold");
    await user.click(dialog.getByRole("button", { name: "+ Add department" }));
    const add = within(await screen.findByRole("dialog", { name: "Add department" }));
    await user.type(add.getByRole("textbox", { name: /^Name/ }), "Cigarettes");
    await user.selectOptions(add.getByRole("combobox", { name: /^Department type/ }), "merchandise");
    const save = add.getByRole("button", { name: "Add department" });
    await waitFor(() => expect(save).toBeEnabled());
    await user.click(save);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add department" })).toBeNull());
    expect(createDepartment.mock.calls[0][0]).toMatchObject({ name: "Cigarettes" });
    // The item's own popup is still open, and nothing in it was sent.
    expect(field(dialog, "Item name")).toHaveValue("Marlboro Gold");
    expect(field(dialog, "Department")).toHaveValue("7");
    expect(dialog.queryByText("Type what it sells for.")).toBeNull();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it("offers a new department to who may add one, also the very first", async () => {
    departmentList = [];
    const user = start();
    const { unmount } = openNew();
    await scan(user, NEW);
    await openItem(user, NEW);
    const first = await popup();
    expect(first.getByRole("button", { name: "+ Add department" })).toBeInTheDocument();
    // Nothing to pick yet, and no "add" among the choices.
    expect(within(field(first, "Department")).getAllByRole("option").map((o) => o.textContent))
      .toEqual(["— Select —"]);
    unmount();
    signInAs({ without: ["departments.create"] });
    openNew();
    await scan(user, NEW);
    await openItem(user, NEW);
    const dialog = await popup();
    expect(dialog.queryByLabelText(/^Department/)).toBeNull();
    expect(dialog.getByText(
      "You have no departments yet. Whoever looks after them adds the first one.",
    )).toBeInTheDocument();
  });

  it("one scanned after the press is not in red at once", async () => {
    const user = start();
    openNew();
    await scan(user, NEW);
    await user.click(button("Save and verify"));
    await user.click((await popup()).getByRole("button", { name: "Finish later" }));
    await scan(user, NEW2);
    await waitFor(() => expect(lines()).toHaveLength(2));
    await openItem(user, NEW2);
    expect((await popup()).queryByText("Type the item's name.")).toBeNull();
  });

  it("a UPC is no price", async () => {
    const user = start();
    openNew();
    await scan(user, NEW);
    await openItem(user, NEW);
    const dialog = await popup();
    fireEvent.change(field(dialog, "Retail price"), { target: { value: "01234565" } });
    await user.click(dialog.getByRole("button", { name: "Finish later" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.click(button("Save"));
    expect(screen.getByText("Check this amount.")).toBeInTheDocument();
    expect(box(`${NEW}: Retail price`)).toBeInvalid();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it("says so when the departments did not load, to who needs one", async () => {
    departmentsFailed = true;
    const user = start();
    openNew();
    await scan(user, COLA);
    expect(screen.queryByText("Could not load the departments.")).toBeNull();
    await scan(user, NEW);
    expect(screen.getByText("Could not load the departments.")).toBeInTheDocument();
  });

  it("one department for all of them", async () => {
    const user = start();
    openNew();
    for (const code of [COLA, NEW, NEW2]) await scan(user, code);
    await user.selectOptions(box("Department for all of them"), "4");
    expect(screen.queryByLabelText("Department for all of them")).toBeNull();
    await user.click(button("Finish them"));
    const dialog = await popup();
    expect(dialog.getByText(NEW2)).toBeInTheDocument();
    expect(field(dialog, "Department")).toHaveValue("4");
  });

  it("which leaves the department one of them has already", async () => {
    const user = start();
    openNew();
    await scan(user, NEW);
    await openItem(user, NEW);
    const pick = async (id: string) => user.selectOptions(field(await popup(), "Department"), id);
    const later = async () => user.click((await popup()).getByRole("button", { name: "Finish later" }));
    await pick("2");
    await later();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    for (const code of [NEW2, "070000000036"]) await scan(user, code);
    await user.selectOptions(box("Department for all of them"), "4");
    for (const [code, has] of [[NEW, "2"], [NEW2, "4"], ["070000000036", "4"]]) {
      await openItem(user, code);
      expect(field(await popup(), "Department")).toHaveValue(has);
      await later();
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    }
  });

  it("is for store use: no item, until Undo", async () => {
    const user = start();
    openNew();
    await scan(user, NEW);
    const later = () => screen.queryByText(/Keep scanning, finish it later/);
    expect(later()).toBeInTheDocument();
    await openItem(user, NEW);
    await user.click((await popup()).getByRole("button", { name: "For store use" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByText("1 new item to finish")).toBeNull();
    expect(later()).toBeNull();
    expect(screen.getByText(`${NEW} is for store use now, not an item to sell.`)).toBeInTheDocument();
    expect(box("What it is")).toHaveValue(NEW);
    await waitFor(() => expect(box("What it is")).toHaveFocus());
    await user.click(button("Undo"));
    expect(screen.getByText("1 new item to finish")).toBeInTheDocument();
    // It also went back: both its lines are turned, and both come again.
    await user.click(button("Sent back"));
    await scan(user, NEW);
    await user.click(button("Received"));
    await waitFor(() => expect(lines()).toHaveLength(2));
    await user.click(screen.getAllByRole("button", { name: /add as a new item/ })[0]);
    await user.click((await popup()).getByRole("button", { name: "For store use" }));
    await waitFor(() => expect(screen.getAllByLabelText("What it is")).toHaveLength(2));
    await user.click(screen.getAllByRole("button", { name: "Undo" }).at(-1)!);
    expect(screen.queryByLabelText("What it is")).toBeNull();
    expect(screen.getAllByRole("button", { name: `${NEW}: add as a new item` })).toHaveLength(2);
    await user.click(screen.getAllByRole("button", { name: `Remove ${NEW}` })[0]);
    // An Undo of this page does not outlive it.
    await user.click(button(`Remove ${NEW}`));
    expect(screen.getAllByRole("button", { name: "Undo" })).not.toHaveLength(0);
    await scan(user, COLA);
    await user.click(button("Save"));
    await leftFor("/purchase-invoices");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Undo" })).toBeNull());
  });
});

describe("a question, and the scanner", () => {
  it("answers none: the item goes on, and nothing is verified", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "30");
    await user.click(button("Save and verify"));
    await screen.findByRole("dialog");
    expect(button("Look at the items")).toHaveFocus();
    await user.keyboard(`${MILK.pos_code}{Enter}`);
    await waitFor(() => expect(lines()).toHaveLength(2));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it("goods or count first: the scan is no answer either", async () => {
    createInvoice.mockRejectedValueOnce(new ApiError(409, "", {
      detail: { code: "counted_same_day", item: "Cola 12oz", more: 0 },
    }));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    await screen.findByRole("dialog");
    expect(button("Before I counted")).not.toHaveFocus();
    await user.keyboard(`${MILK.pos_code}{Enter}`);
    await waitFor(() => expect(lines()).toHaveLength(2));
    expect(createInvoice).toHaveBeenCalledTimes(1);
  });
});

describe("against the paper", () => {
  it("says what the difference is, and changes it", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await scan(user, MILK.pos_code);
    await type(user, costBox("Milk"), "2");
    // The paper takes the cola off: 2 − 20.40.
    await user.type(box("Total on the paper"), "-18.4");
    await user.tab();
    expect(screen.getByText("$40.80 too much")).toBeInTheDocument();
    expect(screen.getByText("Was Cola 12oz sent back?")).toBeInTheDocument();
    await user.click(button("Change it"));
    expect(screen.getByText("Matches the paper")).toBeInTheDocument();
  });

  it("asks before it verifies one that does not add up", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("$20.40 too much");
    expect(dialog).toHaveTextContent("adds up to $40.80. The paper says $20.40.");
    expect(dialog).toHaveTextContent("That is one case of Cola 12oz.");
    await user.click(within(dialog).getByRole("button", { name: "Look at the items" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(createInvoice).not.toHaveBeenCalled();
    await user.click(button("Save and verify"));
    await user.click(within(await screen.findByRole("dialog"))
      .getByRole("button", { name: "Verify anyway" }));
    await waitFor(() => expect(createInvoice.mock.calls[0][0])
      .toMatchObject({ verify: true, paper_total: 20.4 }));
  });

  it("nothing is compared with a paper whose total nobody typed: asked too", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("Save and verify"));
    const title = "Does the paper say $20.40?";
    const dialog = await screen.findByRole("dialog", { name: title });
    await user.click(within(dialog).getByRole("button", { name: "Type the total" }));
    await waitFor(() => expect(box("Total on the paper")).toHaveFocus());
    expect(createInvoice).not.toHaveBeenCalled();
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "Yes, $20.40" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice.mock.calls[0][0]).toMatchObject({ verify: true, paper_total: 20.4 });
  });

  it("nothing refused before stands behind a question", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await type(user, quantity("Cola 12oz"), "0");
    await user.click(button("Save and verify"));
    const missing = /^Something is missing on a line/;
    expect(await screen.findByText(missing)).toBeInTheDocument();
    await type(user, quantity("Cola 12oz"), "1");
    await user.click(button("Save and verify"));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(screen.queryByText(missing)).toBeNull();
  });

  it("a refused save leaves no question open", async () => {
    createInvoice.mockRejectedValueOnce(new ApiError(500, "down", {}));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "Yes, $20.40" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(button("Save and verify")).toBeEnabled();
  });

  it("the paper's answer outlives the questions after it", async () => {
    createInvoice.mockRejectedValueOnce(new ApiError(409, "counted", {
      detail: { code: "counted_same_day", item: "Cola 12oz", more: 0 },
    }));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("Save and verify"));
    await user.click(await screen.findByRole("button", { name: "Yes, $20.40" }));
    await user.click(await screen.findByRole("button", { name: "Before I counted" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(2));
    expect(createInvoice.mock.calls[1][0])
      .toMatchObject({ paper_total: 20.4, came_after_count: false });
  });

  it("asks if goods counted that day came before the count", async () => {
    createInvoice.mockRejectedValueOnce(new ApiError(409, "counted", {
      // Dated ahead, it is today's count that is asked about.
      detail: { code: "counted_same_day", item: "Cola 12oz", more: 2, date: "2026-09-30" },
    })).mockResolvedValueOnce(answer({ verified_at: "2026-10-02T15:00:00Z" }));
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(
      "You counted Cola 12oz and 2 more on Sep 30, 2026. Did these goods come (or go back) before you counted, or after?",
    );
    await user.click(within(dialog).getByRole("button", { name: "After I counted" }));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(2));
    expect(createInvoice.mock.calls[1][0])
      .toMatchObject({ verify: true, came_after_count: true });
  });
});

describe("how it was paid", () => {
  it("not paid yet, until told otherwise; a check with its number", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    expect(button("Not paid yet")).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByLabelText("Paid on")).toBeNull();
    fireEvent.change(box("Invoice date"), { target: { value: "2026-10-01" } });
    await user.click(button("Check"));
    await user.type(box("Check number"), "1042");
    // The day it was paid follows the invoice's until one is typed.
    expect(box("Paid on")).toHaveValue("2026-10-01");
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0]).toMatchObject({
      status: "paid", paid_how: "check", check_number: "1042",
      paid_on: "2026-10-01", paid_from_register: false,
    }));
  });

  it("a day that was typed stays, however it is paid then", async () => {
    const user = start();
    openNew();
    await user.click(button("Check"));
    fireEvent.change(box("Paid on"), { target: { value: "2026-09-28" } });
    await user.click(button("Cash"));
    fireEvent.change(box("Invoice date"), { target: { value: "2026-10-01" } });
    expect(box("Paid on")).toHaveValue("2026-09-28");
    // Emptied, then paid another way: as if none was typed.
    fireEvent.change(box("Paid on"), { target: { value: "" } });
    await user.click(button("Check"));
    expect(box("Paid on")).toHaveValue("2026-10-01");
  });

  it("asks which cash, and sends no check number with it", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("Check"));
    await user.type(box("Check number"), "1042");
    await user.click(button("Cash"));
    expect(box("Which cash?")).toHaveValue("register");
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0]).toMatchObject({
      paid_how: "cash", paid_from_register: true, check_number: "",
    }));
  });

  it("has no register's cash in a store without the Daily book", async () => {
    features = ["module_price_book"];
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("Cash"));
    expect(screen.queryByLabelText(/^Which cash/)).toBeNull();
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0]).toMatchObject({
      paid_how: "cash", paid_from_register: false,
    }));
  });

  it("asks for a day that was taken out", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("Bank"));
    fireEvent.change(box("Paid on"), { target: { value: "" } });
    await user.click(button("Save"));
    expect(box("Paid on")).toHaveAttribute("aria-invalid", "true");
    expect(createInvoice).not.toHaveBeenCalled();
    fireEvent.change(box("Paid on"), { target: { value: "2026-10-01" } });
    expect(box("Paid on")).not.toHaveAttribute("aria-invalid", "true");
  });

  it("asks for a half-typed day", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("Bank"));
    fireEvent.change(box("Paid on"), { target: { value: "2026-1" } });
    await user.click(button("Save"));
    expect(screen.getByText("Pick the day.")).toBeInTheDocument();
    // Not paid after all: nobody asks for the day any more.
    fireEvent.change(box("Paid on"), { target: { value: "2062-10-02" } });
    await user.click(button("Not paid yet"));
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
  });
});

describe("a saved invoice", () => {
  it.each([
    ["Check", { paid_how: "check" as const, check_number: "1042", paid_from_register: false }],
    ["Cash", { paid_how: "cash" as const, check_number: "", paid_from_register: false }],
    ["Cash", { paid_how: "cash" as const, check_number: "", paid_from_register: true }],
    ["Bank", { paid_how: "bank" as const, check_number: "", paid_from_register: false }],
  ])("paid already (%s): another change leaves the payment as it was", async (how, paid) => {
    const user = start();
    openSaved({ status: "paid", paid_on: "2026-10-05", ...paid });
    expect(button(how)).toHaveAttribute("aria-pressed", "true");
    expect(box("Paid on")).toHaveValue("2026-10-05");
    await user.type(box("Notes"), "Late");
    await user.click(button("Save"));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    // Only what was changed is sent.
    const [, body] = updateInvoice.mock.calls[0];
    expect(body.notes).toBe("Late");
    for (const key of ["status", "paid_on", ...Object.keys(paid)]) expect(body).not.toHaveProperty(key);
  });

  it("paid already: its day is corrected, the rest of the payment goes with it", async () => {
    const user = start();
    openSaved({ status: "paid", paid_on: "2026-10-05", paid_how: "check", check_number: "1042" });
    fireEvent.change(box("Paid on"), { target: { value: "2026-10-06" } });
    await user.click(button("Save"));
    await waitFor(() => expect(updateInvoice.mock.calls[0][1]).toMatchObject({
      status: "paid", paid_how: "check", check_number: "1042", paid_on: "2026-10-06",
    }));
  });

  it("not verified: sends everything back as it was, and clears a due date", async () => {
    const user = start();
    openSaved({ due_date: "2026-10-15", tax: 1.5, total: 42.3, paper_total: 42.3 });
    expect(screen.getByRole("heading", { name: "Coca-Cola Bottling INV-77" })).toBeInTheDocument();
    expect(screen.getByText("Entered by Ana")).toBeInTheDocument();
    expect(box("Total on the paper")).toHaveValue("42.30");
    fireEvent.change(box("Due date"), { target: { value: "" } });
    await user.click(button("Save"));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    const [id, body] = updateInvoice.mock.calls[0];
    expect(id).toBe(5);
    expect(body).toMatchObject({
      vendor_id: 3, invoice_number: "INV-77", invoice_date: "2026-10-01",
      tax: 1.5, paper_total: 42.3, due_date: null, clear_due_date: true,
      lines: [{ item_id: 9, buy_unit: "case", units_per_case: 24, quantity: 2, unit_cost: 20.4 }],
      seen_at: "2026-10-01T18:00:00",
    });
    // Nobody touched the payment, so nothing is said about it.
    expect(body).not.toHaveProperty("status");
    expect(body).not.toHaveProperty("verify");
  });

  it("verified: only Close, and a payment changes nothing it vouched for", async () => {
    const user = start();
    updateInvoice.mockResolvedValue(answer({ verified_at: "2026-10-02T15:00:00Z" }));
    openSaved({ verified_at: "2026-10-02T15:00:00Z", verified_by: "Omar" });
    expect(screen.getByText(/^Verified by Omar, Oct 2/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(button("Close")).toBeInTheDocument();
    await user.click(button("Check"));
    await user.click(button("Save"));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
    const body = updateInvoice.mock.calls[0][1];
    expect(body).toMatchObject({ status: "paid", paid_how: "check" });
    expect(body).not.toHaveProperty("lines");
    expect(body).not.toHaveProperty("tax");
    expect(await screen.findByText("Invoice saved.")).toBeInTheDocument();
  });

  it("changed by somebody else meanwhile: says so, and stays", async () => {
    updateInvoice.mockRejectedValue(new ApiError(409, "This invoice was changed meanwhile. "
      + "Open it again to see it as it is now.", null));
    const user = start();
    openSaved();
    await type(user, quantity("Cola 12oz"), "3");
    await user.click(button("Save"));
    expect(await screen.findByText(/^This invoice was changed meanwhile/)).toBeInTheDocument();
    expect(quantity("Cola 12oz")).toHaveValue("3");
  });

  it("read again behind the page: still says which one it was opened from", async () => {
    // The Wi-Fi was gone for a while; somebody else saved and verified it.
    updateInvoice.mockRejectedValue(new ApiError(409, "This invoice was changed meanwhile. "
      + "Open it again to see it as it is now.", null));
    const user = start();
    let arrives: (invoice: InvoiceDetail) => void = () => {};
    useInvoice.mockImplementation(function useIt() {
      const [invoice, setInvoice] = useState(invoiceDetail());
      arrives = setInvoice;
      return loaded(invoice);
    });
    renderRouteWithGuard(<PurchaseInvoiceForm />, { path: PATH, at: "/purchase-invoices/5" });
    act(() => arrives(invoiceDetail({ updated_at: "2026-10-01T19:30:00" })));
    await type(user, quantity("Cola 12oz"), "3");
    await user.click(button("Save"));
    await waitFor(() => expect(updateInvoice.mock.calls[0][1]).toMatchObject({
      seen_at: "2026-10-01T18:00:00", lines: [{ quantity: 3 }], vendor_id: 3,
    }));
    expect(await screen.findByText(/^This invoice was changed meanwhile/)).toBeInTheDocument();
  });

  it("verified, then corrected: it is verified again in the same press", async () => {
    updateInvoice.mockResolvedValue(answer({ verified_at: "2026-10-03T15:00:00Z" }));
    const user = start();
    openSaved({ verified_at: "2026-10-02T15:00:00Z" });
    await type(user, quantity("Cola 12oz"), "3");
    expect(screen.getByText("Changed, verify again")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    await type(user, box("Total on the paper"), "61.2");
    await user.click(button("Save and verify"));
    await waitFor(() => expect(updateInvoice.mock.calls[0][1]).toMatchObject({
      verify: true, paper_total: 61.2, lines: [{ quantity: 3 }],
    }));
    // Nothing came in with a correction.
    expect(await screen.findByText("Verified.")).toBeInTheDocument();
  });

  it("an item added to a verified one: only that one comes in", async () => {
    updateInvoice.mockResolvedValue(answer({ verified_at: "2026-10-03T15:00:00Z" }));
    const user = start();
    openSaved({ verified_at: "2026-10-02T15:00:00Z" });
    await scan(user, MILK.pos_code);
    await type(user, costBox("Milk"), "2.50");
    // What it had cost is today's price book for the new one alone.
    expect(quantity("Milk").closest("li")).toHaveTextContent("was $2.10");
    expect(quantity("Cola 12oz").closest("li")).not.toHaveTextContent(/was/);
    await type(user, box("Total on the paper"), "43.30");
    await user.click(button("Save and verify"));
    expect(await screen.findByText("Verified. 1 piece received.")).toBeInTheDocument();
  });

  it("nothing on it goes in now: not asked if all of it went back", async () => {
    updateInvoice.mockResolvedValue(answer({ verified_at: "2026-10-03T15:00:00Z" }));
    const user = start();
    openSaved({
      verified_at: "2026-10-02T15:00:00Z", paper_total: 38.7,
      lines: [invoiceLine(), invoiceLine({
        id: 2, item_id: 10, item_name: "Milk", item_pos_code: MILK.pos_code,
        buy_unit: "each", units_per_case: null, quantity: 1, unit_cost: 2.1,
        line_total: 2.1, is_return: true,
      })],
    });
    await user.click(button("Remove Cola 12oz"));
    await type(user, box("Total on the paper"), "2.10");
    await user.click(button("Save and verify"));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
  });

  it("a verified one has no Save to finish a new item later with", async () => {
    const user = start();
    openSaved({ verified_at: "2026-10-02T15:00:00Z" });
    await scan(user, NEW);
    await user.click(button("Save and verify"));
    expect(await screen.findByText("Finish 1 new item first.")).toBeInTheDocument();
    expect(screen.queryByText(/Or press "Save"/)).toBeNull();
  });

  it("says that a change moves neither the stock nor a cost", async () => {
    const user = start();
    const moves = /^What you verified before is in the stock already/;
    const { unmount } = openSaved({
      verified_at: "2026-10-02T15:00:00Z" });
    expect(screen.queryByText(moves)).toBeNull();
    await type(user, quantity("Cola 12oz"), "3");
    expect(screen.getByText(moves)).toBeInTheDocument();
    // The way to where it is put right.
    expect(screen.getByRole("link", { name: "Cola 12oz" }))
      .toHaveAttribute("href", expect.stringMatching(/\/price-book\/9$/));
    unmount();
    // Changed by somebody else, and waiting to be verified again.
    const again = openSaved({ was_verified: true });
    expect(screen.getByText(moves)).toBeInTheDocument();
    again.unmount();
    openSaved();
    await type(user, quantity("Cola 12oz"), "3");
    expect(screen.queryByText(moves)).toBeNull();
  });

  it("an item's name goes to its own page, and asks first when something is not saved", async () => {
    const user = start();
    openSaved();
    await type(user, quantity("Cola 12oz"), "3");
    await user.click(screen.getByRole("link", { name: "Cola 12oz" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent(/Leave without saving/);
  });

  it("without the Verify box a correction goes back to To verify", async () => {
    signInAs({ without: ["purchases_verify.update"] });
    const user = start();
    openSaved({ verified_at: "2026-10-02T15:00:00Z" });
    await type(user, quantity("Cola 12oz"), "3");
    expect(screen.queryByRole("button", { name: "Save and verify" })).toBeNull();
    await user.click(button("Save"));
    expect(await screen.findByText(
      "Saved. It has to be verified again.",
    )).toBeInTheDocument();
    expect(updateInvoice.mock.calls[0][1]).not.toHaveProperty("verify");
  });

  it("keeps the vendor of an invoice whose vendor was deleted", () => {
    vendorList = [];
    openSaved();
    expect(box("Vendor")).toHaveValue("3");
  });

  it("shows an unfinished new item with what was typed", async () => {
    openSaved({
      new_items: 1,
      lines: [invoiceLine({
        item_id: null, item_name: "", item_pos_code: "", item_case_size: null,
        item_case_cost: null, item_cost: null, item_price: null,
        new_code: NEW, description: "Spark 16oz", new_price: 2.49, units_per_case: null,
      })],
    });
    await openItem(start(), "Spark 16oz");
    const dialog = await popup();
    expect(field(dialog, "Item name")).toHaveValue("Spark 16oz");
    expect(field(dialog, "Retail price")).toHaveValue("2.49");
    expect(field(dialog, "Department")).toHaveValue("");
  });

  it("goes back to the tab it was opened from", async () => {
    // The list hands its own search along; without it, the plain list.
    const user = start();
    const verified = { verified_at: "2026-10-02T15:00:00Z" };
    const { unmount } = openSaved(verified);
    await user.click(button("Close"));
    await leftFor("/purchase-invoices");
    unmount();

    useInvoice.mockReturnValue(loaded(invoiceDetail(verified)));
    const { router } = renderRouteWithGuard(<PurchaseInvoiceForm />, {
      path: PATH, at: "/purchase-invoices/5", state: { list: "?tab=to_verify" },
    });
    await user.click(button("Check"));
    await user.click(button("Save"));
    await leftFor("/purchase-invoices");
    expect(router.state.location.search).toBe("?tab=to_verify");
    // Every list, the price book and the P&L read it anew.
    expect(purchasesChanged).toHaveBeenCalledTimes(1);
  });

  it("a scan too many, taken back, changes nothing", async () => {
    const user = start();
    openSaved({
      verified_at: "2026-10-02T15:00:00Z",
      lines: [
        invoiceLine({ id: 1 }),
        invoiceLine({ id: 2, item_id: MILK.id, item_name: "Milk", item_pos_code: MILK.pos_code }),
      ],
    });
    await scan(user, MILK.pos_code);
    expect(await screen.findByText("Changed, verify again")).toBeInTheDocument();
    await user.click(button("One less of Milk"));
    expect(screen.queryByText("Changed, verify again")).toBeNull();
    expect(button("Close")).toBeInTheDocument();
  });

  it("not paid, then paid: the day is today, not the invoice's", async () => {
    const user = start();
    openSaved();
    await user.click(button("Cash"));
    expect(box("Paid on")).not.toHaveValue("2026-10-01");
  });

  it("says no \"was\" on a verified one: that cost may be a later one", () => {
    const dearer = { lines: [invoiceLine({ item_cost: 0.5 })] };
    const { unmount } = openSaved(dearer);
    expect(screen.getByText(/was \$0\.50/)).toBeInTheDocument();
    unmount();
    for (const before of [{ verified_at: "2026-10-02T15:00:00Z" }, { was_verified: true }]) {
      const page = openSaved({ ...dearer, ...before });
      expect(screen.queryByText(/was \$0\.50/)).toBeNull();
      page.unmount();
    }
  });

  it("a failed load offers Retry; a failed refresh takes nothing away", async () => {
    const refetch = vi.fn();
    useInvoice.mockReturnValue(loaded(undefined, { isError: true, refetch }));
    const { unmount } = renderRouteWithGuard(
      <PurchaseInvoiceForm />, { path: PATH, at: "/purchase-invoices/5" },
    );
    await userEvent.click(button("Retry"));
    expect(refetch).toHaveBeenCalled();
    unmount();
    useInvoice.mockReturnValue(loaded(invoiceDetail(), { isError: true }));
    renderRouteWithGuard(<PurchaseInvoiceForm />, { path: PATH, at: "/purchase-invoices/5" });
    expect(quantity("Cola 12oz")).toHaveValue("2");
  });
});

describe("one who may only look", () => {
  const look = () => {
    signInAs({ role: "employee", permissions: ["purchases.read"] });
    return openSaved({
      status: "paid", paid_how: "check", check_number: "1042", paid_on: "2026-10-05",
      due_date: "2026-10-20", notes: "Left at the back door", tax: 1.25, total: 60.05,
      lines: [
        invoiceLine(),
        invoiceLine({
          id: 2, item_id: null, item_name: "", item_pos_code: "", item_case_size: null,
          new_code: NEW, description: "", buy_unit: "each", units_per_case: null,
          quantity: 3, unit_cost: 2, line_total: 6, is_return: true,
        }),
        invoiceLine({
          id: 3, item_id: null, item_name: "", item_pos_code: "", item_case_size: null,
          description: "Delivery", buy_unit: "each", units_per_case: null,
          quantity: 1, unit_cost: 24, line_total: 24,
        }),
        invoiceLine({
          id: 4, item_id: null, item_name: "", item_pos_code: "", item_case_size: null,
          description: "Bags", store_use: true, units_per_case: null,
          quantity: 2, unit_cost: 10, line_total: 20,
        }),
      ],
    });
  };

  it("sees what came, how many and for how much; no box and no Save", async () => {
    look();
    expect(screen.getByRole("heading", { name: "Coca-Cola Bottling INV-77" })).toBeInTheDocument();
    expect(screen.getByText("To verify")).toBeInTheDocument();
    for (const fact of ["Check 1042", "Oct 5, 2026", "Oct 20, 2026", "Left at the back door", "$1.25", "$60.05"]) {
      expect(screen.getByText(fact)).toBeInTheDocument();
    }
    const row = (name: string) => screen.getByText(name).closest("tr")!;
    expect(row("Cola 12oz")).toHaveTextContent("2 cases of 24");
    expect(row("Cola 12oz")).toHaveTextContent("$40.80");
    expect(row(NEW)).toHaveTextContent(/New item.*Sent back.*3 pieces.*-\$6\.00/);
    expect(row("Delivery")).toHaveTextContent("$24.00");
    expect(row("Delivery")).not.toHaveTextContent("For store use");
    expect(row("Bags")).toHaveTextContent(/For store use.*2 cases.*\$20\.00/);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button", { name: /Save|Remove|Verify/ })).toBeNull();
    fireEvent.click(screen.getByRole("link", { name: "Close" }));
    await leftFor("/purchase-invoices");
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    look();
    expect(englishLeftovers(document.body, ["invForm.", "inv.", "bought.", "common."])).toEqual([]);
  });
});

describe("a very long invoice", () => {
  const fees = (length: number) => openSaved({
    lines: Array.from({ length }, (_, n) => invoiceLine({
      id: n + 1, item_id: null, item_name: "", item_pos_code: "",
      description: "Fee", buy_unit: "each", units_per_case: null,
    })),
  });

  it("holds as many as it says", async () => {
    const user = start();
    fees(MOST);
    fireEvent.change(box("Notes"), { target: { value: "x" } });
    await user.click(button("Save"));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledTimes(1));
  });

  it("says how many lines one holds, and saves nothing cut off", async () => {
    const user = start();
    fees(MOST + 1);
    fireEvent.change(box("Notes"), { target: { value: "x" } });
    await user.click(button("Save"));
    expect(await screen.findByText(/^One invoice holds at most 6 lines\./)).toBeInTheDocument();
    expect(updateInvoice).not.toHaveBeenCalled();
  });
});

describe("leaving", () => {
  it("asks before typed work is left, also a scan not yet on it", async () => {
    const { router } = openNew();
    const user = start();
    await user.type(scanBox(), "0123");
    void router.navigate("/elsewhere");
    expect(await screen.findByRole("dialog")).toHaveTextContent(/Leave without saving/);
  });
});

it("reads in Spanish", async () => {
  setLanguage("es");
  const user = start();
  openPaper();
  await user.selectOptions(box("Proveedor"), "3");
  await user.type(box("Número de factura"), "INV-1");
  await user.click(button(/^Escanear/));
  const scans = box("Escanee un artículo o escriba su UPC o nombre");
  await user.type(scans, `${COLA}{Enter}`);
  await user.type(scans, `${NEW}{Enter}`);
  await user.click(button("Siguiente: revisar la lista"));
  await user.click(button(`${NEW}: agregar como artículo nuevo`));
  expect(englishLeftovers(document.body, ["inv.", "invForm."])).toEqual([]);
  await user.click(button("Completar después"));
  await user.click(button("+ Agregar algo para uso de la tienda"));
  await user.click(button("Cheque"));
  await user.click(button("Guardar"));
  await user.type(box("Total en el papel"), "99");
  expect(englishLeftovers(document.body, ["inv.", "invForm."])).toEqual([]);
});
