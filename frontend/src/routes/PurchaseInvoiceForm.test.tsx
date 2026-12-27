import { useState } from "react";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import PurchaseInvoiceForm from "./PurchaseInvoiceForm";
import type { InvoiceDetail, ScanLookup } from "../api/catalog";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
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

const useInvoice = vi.fn();
const createInvoice = vi.fn();
const updateInvoice = vi.fn();
const lookupScanCode = vi.fn();
const createVendor = vi.fn();
const useItemsNamed = vi.fn();
const purchasesChanged = vi.fn();
let vendorList: { id: number; name: string }[] = [];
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
      data: { departments: [{ id: 2, name: "Drinks" }, { id: 4, name: "Snacks" }] },
      isError: false,
    }),
  };
});

vi.mock("../api/account", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/account")>();
  return { ...real, useSessionStatus: () => ({ data: features && { features } }) };
});

const COLA = "012345678905";
const MILK = { ...ITEM, id: 10, pos_code: "041383090219", name: "Milk", cost: 2.1, price: 3.49, case_size: null, case_cost: null };
const NEW = "070000000012";
const NEW2 = "070000000029";

const loaded = (invoice: InvoiceDetail | undefined, over = {}) => ({
  data: invoice && { invoice }, isLoading: false, isError: false, refetch: vi.fn(), ...over,
});
const answer = (over: Partial<InvoiceDetail> = {}, more = {}) => ({
  invoice: invoiceDetail(over), items_cost_updated: 0, prices_to_check: 0,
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
function openNew() {
  return renderRouteWithGuard(<PurchaseInvoiceForm />, { path: "/purchase-invoices/new" });
}
function openSaved(over: Partial<InvoiceDetail> = {}) {
  useInvoice.mockReturnValue(loaded(invoiceDetail(over)));
  return renderRouteWithGuard(<PurchaseInvoiceForm />, { path: PATH, at: "/purchase-invoices/5" });
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
/** A box by its label, without the label's "*" and the box's "$". */
const box = (name: string) => screen.getByLabelText<HTMLInputElement>(
  (text) => text.replace(/[*$]$/, "") === name, { selector: "input, select, textarea" },
);
const quantity = (name: string) => box(`How many of ${name}`);
/** The invoice's lines, top to bottom. */
const lines = () => [...document.querySelectorAll("form ol > li")];
const scanBox = () => box("Scan an item, or type its name");
const leftFor = (path: string) => screen.findByText(`Navigated to ${path}`);

async function scan(user: ReturnType<typeof userEvent.setup>, code: string) {
  await user.type(scanBox(), `${code}{Enter}`);
}
async function type(user: ReturnType<typeof userEvent.setup>, el: HTMLElement, text: string) {
  await user.clear(el);
  await user.type(el, text);
}
async function header(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(box("Vendor"), "3");
  fireEvent.change(box("Invoice number"), { target: { value: "INV-1" } });
}

beforeEach(() => {
  vi.spyOn(Event.prototype, "timeStamp", "get").mockImplementation(keyClock);
  setLanguage("en");
  signInAs();
  features = undefined;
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

describe("entering a paper invoice", () => {
  it("scans, types what the paper says and saves it all", async () => {
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await scan(user, COLA);
    await scan(user, MILK.pos_code);
    expect(quantity("Cola 12oz")).toHaveValue("2");
    expect(screen.getByText("Items (2)")).toBeInTheDocument();
    await type(user, box("Milk: cost"), "2.25");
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

  it("verifies at once, says how many pieces came, and can take it back", async () => {
    createInvoice.mockResolvedValue(answer(
      { id: 8, verified_at: "2026-10-02T15:00:00Z" }, { prices_to_check: 2 },
    ));
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0]).toMatchObject({ verify: true }));
    const toast = await screen.findByText(
      "Verified. 24 pieces received. 2 prices to check in the Price book.",
    );
    expect(toast).toBeInTheDocument();
    await user.click(button("Undo"));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledWith(8, { verify: false }));
  });

  it("offers no Undo to a person who may not change an invoice", async () => {
    signInAs({ without: ["purchases.update"] });
    createInvoice.mockResolvedValue(answer({ id: 8, verified_at: "2026-10-02T15:00:00Z" }));
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    await screen.findByText(/^Verified\./);
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("sends a price nobody typed to nobody who cannot change prices", async () => {
    signInAs({ without: ["catalog.update"] });
    createInvoice.mockResolvedValue(answer(
      { verified_at: "2026-10-02T15:00:00Z" }, { prices_to_check: 2 },
    ));
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    expect(await screen.findByText("Verified. 24 pieces received.")).toBeInTheDocument();
  });

  it("a double click saves once", async () => {
    let done: (saved: unknown) => void = () => {};
    createInvoice.mockReturnValue(new Promise((resolve) => { done = resolve; }));
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await user.dblClick(button("Save"));
    expect(createInvoice).toHaveBeenCalledTimes(1);
    done(answer());
    await leftFor("/purchase-invoices");
  });

  it("asks for the vendor, the number and the day, one after the other", async () => {
    const user = start();
    openNew();
    await user.click(button("Save"));
    expect(screen.getByText("Pick the vendor first.")).toBeInTheDocument();
    await user.selectOptions(box("Vendor"), "3");
    expect(screen.queryByText("Pick the vendor first.")).toBeNull();
    await user.click(button("Save"));
    expect(screen.getByText(/Type the invoice number from the paper/)).toBeInTheDocument();
    await user.type(box("Invoice number"), "INV-1");
    fireEvent.change(box("Invoice date"), { target: { value: "2026-1" } });
    await user.click(button("Save"));
    expect(screen.getByText("Pick the day.")).toBeInTheDocument();
    fireEvent.change(box("Invoice date"), { target: { value: "2026-10-01" } });
    await user.click(button("Save"));
    expect(screen.getByText(/Scan what came in, or type the total/)).toBeInTheDocument();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it("keeps an invoice with only the paper's total", async () => {
    const user = start();
    openNew();
    await header(user);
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
    openNew();
    await user.selectOptions(box("Vendor"), "new");
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/^Vendor name/), "Frito-Lay");
    await user.click(within(dialog).getByRole("button", { name: "Add vendor" }));
    await waitFor(() => expect(box("Vendor")).toHaveValue("12"));
  });

  it("offers no new vendor without the Price book's Edit", () => {
    signInAs({ without: ["catalog.update"] });
    openNew();
    expect(screen.queryByRole("option", { name: "+ New vendor" })).toBeNull();
  });

  it("says why the server refused, at the box it is about", async () => {
    createInvoice.mockRejectedValueOnce(
      new ApiError(409, 'Invoice "INV-1" already exists for this vendor.', null),
    ).mockRejectedValueOnce(new ApiError(409, "The month is closed.", null));
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await user.click(button("Save"));
    await waitFor(() => expect(box("Invoice number")).toBeInvalid());
    await user.click(button("Save"));
    expect(await screen.findByText("The month is closed.")).toBeInTheDocument();
    expect(quantity("Cola 12oz")).toHaveValue("1");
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
    await user.keyboard("{ArrowDown}{Enter}");
    expect(quantity("Milk")).toHaveValue("1");
    expect(scanBox()).toHaveValue("");
    expect(scanBox()).toHaveFocus();
    expect(lookupScanCode).not.toHaveBeenCalled();
  });

  it("says when no item has that name", async () => {
    useItemsNamed.mockReturnValue({ data: { rows: [] }, isLoading: false, isError: false });
    const user = start();
    openNew();
    await user.type(scanBox(), "zzz{Enter}");
    expect(await screen.findByText(/No item is called "zzz"/)).toBeInTheDocument();
    expect(screen.getByText("Scan the first item")).toBeInTheDocument();
  });

  it("asks for a scan only, from a person who may not see the price book", () => {
    signInAs({ without: ["catalog.read"] });
    openNew();
    expect(screen.getByLabelText("Scan an item")).toBeInTheDocument();
  });

  it("takes a scan while the cursor is on a button", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(button("One more of Cola 12oz"));
    await user.keyboard(`${COLA}{Enter}`);
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("3"));
  });

  it("takes a scan while the cursor is in a cost, and leaves the cost alone", async () => {
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await type(user, quantity("Cola 12oz"), "3");
    // Three for $34.00: a case is $11.3333…, shown as 11.33.
    await type(user, box("Cola 12oz: total"), "34");
    await user.click(box("Cola 12oz: cost"));
    pause();
    await user.keyboard(`${MILK.pos_code}{Enter}`);
    await waitFor(() => expect(lines()).toHaveLength(2));
    expect(scanBox()).toHaveFocus();
    expect(box("Cola 12oz: cost")).toHaveValue("11.33");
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
    await screen.findByText(/No item is called "kola"/);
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
    await screen.findByText(/No item is called "AB12345"/);
    fireEvent.keyDown(scanBox(), { key: "Enter" });
    await waitFor(() => expect(lines()).toHaveLength(1));
    unmount();

    signInAs({ without: ["catalog.read", "catalog.update"] });
    lookupScanCode.mockClear();
    openNew();
    expect(screen.getByText("Or type the number under its barcode.")).toBeInTheDocument();
    await user.type(box("Scan an item"), "cola{Enter}");
    expect(await screen.findByText(/This is not a scan code/)).toBeInTheDocument();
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
    await header(user);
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
    await header(user);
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
    await header(user);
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

describe("the lines", () => {
  it("says what one costs, what it cost before and the margin", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await type(user, box("Cola 12oz: cost"), "24");
    const line = quantity("Cola 12oz").closest("li")!;
    expect(line).toHaveTextContent("One costs $1.00");
    expect(line).toHaveTextContent("▲ was $0.85");
    expect(line).toHaveTextContent("margin 50%");
    await user.selectOptions(box("Cola 12oz: bought by"), "each");
    expect(screen.queryByLabelText("Cola 12oz: how many in a case")).toBeNull();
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
    await header(user);
    await scan(user, COLA);
    await user.clear(quantity("Cola 12oz"));
    await user.click(button("Save"));
    expect(screen.getByText("Type how many.")).toBeInTheDocument();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it("a scanner that stops in the middle still scans one whole barcode", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    const cost = box("Cola 12oz: cost").value;
    await user.click(box("Cola 12oz: cost"));
    await user.keyboard(MILK.pos_code.slice(0, 5));
    pause();
    await user.keyboard(`${MILK.pos_code.slice(5)}{Enter}`);
    expect(await screen.findByRole("button", { name: "Remove Milk" })).toBeInTheDocument();
    expect(lines()).toHaveLength(2);
    expect(box("Cola 12oz: cost")).toHaveValue(cost);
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

  it("Enter goes on to the next box, then back to the scan box", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await user.click(box("Cola 12oz: cost"));
    await user.keyboard("{Enter}");
    expect(box("Cola 12oz: total")).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(scanBox()).toHaveFocus();
  });

  it("writes a delivery or a deposit as a charge", async () => {
    const user = start();
    openNew();
    await header(user);
    await user.click(button("+ Delivery, deposit or other charge"));
    await user.type(await screen.findByLabelText("What the charge is for"), "Delivery");
    await user.type(box("Delivery: cost"), "4.5");
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0].lines).toEqual([
      expect.objectContaining({
        item_id: null, new_code: "", description: "Delivery", quantity: 1, unit_cost: 4.5,
      }),
    ]));
  });

  it("a charge nobody filled in is not on the invoice", async () => {
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await user.click(button("+ Delivery, deposit or other charge"));
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0].lines).toHaveLength(1));
  });
});

describe("new items", () => {
  it("Save keeps them as they are; Verify asks for what is missing", async () => {
    const user = start();
    openNew();
    await header(user);
    await scan(user, NEW);
    await type(user, box(`${NEW}: total`), "18");
    await user.click(button("Save and verify"));
    expect(screen.getByText('Finish 1 new item first, or press "Save" and finish it later.'))
      .toBeInTheDocument();
    expect(screen.getByText("Type the item's name.")).toBeInTheDocument();
    await user.type(box("Item name"), "Spark 16oz");
    // Something was done about it: the bar does not go on asking.
    expect(screen.queryByText(/Finish 1 new item first/)).toBeNull();
    expect(screen.getByText("Pick a department.")).toBeInTheDocument();
    await user.selectOptions(box("Department"), "2");
    await user.type(box("Sells at"), "2.49");
    expect(screen.queryByText("1 new item to finish")).toBeNull();
    await user.click(button("Save and verify"));
    expect(screen.getByText(/Type how many are in a case first/)).toBeInTheDocument();
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice).toHaveBeenCalledTimes(1));
    expect(createInvoice.mock.calls[0][0].lines).toEqual([expect.objectContaining({
      item_id: null, new_code: NEW, description: "Spark 16oz",
      new_department_id: 2, new_price: 2.49, buy_unit: "case", units_per_case: null,
    })]);
  });

  it("one scanned after the press is not in red at once", async () => {
    const user = start();
    openNew();
    await header(user);
    await scan(user, NEW);
    await user.click(button("Save and verify"));
    expect(screen.getByText("Type the item's name.")).toBeInTheDocument();
    await scan(user, NEW2);
    await waitFor(() => expect(lines()).toHaveLength(2));
    expect(screen.queryByText("Type the item's name.")).toBeNull();
    // Two of them, told apart by their code.
    expect(box(`${NEW}: item name`)).not.toBe(box(`${NEW2}: item name`));
  });

  it("a barcode is no price", async () => {
    const user = start();
    openNew();
    await header(user);
    await scan(user, NEW);
    fireEvent.change(box("Sells at"), { target: { value: "01234565" } });
    await user.click(button("Save"));
    expect(screen.getByText("Check this amount.")).toBeInTheDocument();
    expect(createInvoice).not.toHaveBeenCalled();
  });

  it("a line with something wrong is not hidden with the finished ones", async () => {
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await scan(user, NEW);
    await user.clear(quantity("Cola 12oz"));
    await user.click(button("Show only these"));
    expect(screen.queryByRole("button", { name: "Remove Cola 12oz" })).toBeNull();
    await user.click(button("Save"));
    expect(button("Remove Cola 12oz")).toBeInTheDocument();
  });

  it("one department for all of them, and only them on the page", async () => {
    const user = start();
    openNew();
    await scan(user, COLA);
    await scan(user, NEW);
    await scan(user, NEW2);
    await user.selectOptions(box("Department for all of them"), "4");
    for (const one of screen.getAllByLabelText("Department")) expect(one).toHaveValue("4");
    await user.click(button("Show only these"));
    expect(screen.queryByRole("button", { name: "Remove Cola 12oz" })).toBeNull();
    // Scanned meanwhile: it is on the page again.
    await scan(user, COLA);
    expect(quantity("Cola 12oz")).toHaveValue("2");
    await user.click(button("Show all items"));
    expect(lines()).toHaveLength(3);
  });

  it("is not an item we sell: a charge, until Undo", async () => {
    const user = start();
    openNew();
    await scan(user, NEW);
    await user.click(button(`${NEW}: not an item we sell`));
    expect(screen.queryByText("1 new item to finish")).toBeNull();
    expect(box("What the charge is for")).toHaveValue(NEW);
    await user.click(button("Undo"));
    expect(screen.getByText("1 new item to finish")).toBeInTheDocument();
    // An Undo of this page does not outlive it.
    await user.click(button(`Remove ${NEW}`));
    expect(screen.getAllByRole("button", { name: "Undo" })).not.toHaveLength(0);
    await header(user);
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
    await header(user);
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
    await header(user);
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
    await type(user, box("Milk: cost"), "2");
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
    await header(user);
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

  it("asks if goods counted that day came before the count", async () => {
    createInvoice.mockRejectedValueOnce(new ApiError(409, "counted", {
      detail: { code: "counted_same_day", item: "Cola 12oz", more: 2 },
    })).mockResolvedValueOnce(answer({ verified_at: "2026-10-02T15:00:00Z" }));
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await user.type(box("Total on the paper"), "20.4");
    await user.click(button("Save and verify"));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("You counted Cola 12oz and 2 more on");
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
    await header(user);
    await scan(user, COLA);
    expect(button("Not paid yet")).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByLabelText("Paid on")).toBeNull();
    fireEvent.change(box("Invoice date"), { target: { value: "2026-10-01" } });
    await user.click(button("Check"));
    await user.type(box("Check number (optional)"), "1042");
    // The day it was paid follows the invoice's until one is typed.
    expect(box("Paid on")).toHaveValue("2026-10-01");
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0]).toMatchObject({
      status: "paid", paid_how: "check", check_number: "1042",
      paid_on: "2026-10-01", paid_from_register: false,
    }));
  });

  it("asks which cash, and sends no check number with it", async () => {
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await user.click(button("Check"));
    await user.type(box("Check number (optional)"), "1042");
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
    await header(user);
    await scan(user, COLA);
    await user.click(button("Cash"));
    expect(screen.queryByLabelText(/^Which cash/)).toBeNull();
    await user.click(button("Save"));
    await waitFor(() => expect(createInvoice.mock.calls[0][0]).toMatchObject({
      paid_how: "cash", paid_from_register: false,
    }));
  });

  it("asks for a half-typed day", async () => {
    const user = start();
    openNew();
    await header(user);
    await scan(user, COLA);
    await user.click(button("Bank"));
    fireEvent.change(box("Paid on"), { target: { value: "2026-1" } });
    await user.click(button("Save"));
    expect(screen.getByText("Pick the day.")).toBeInTheDocument();
  });
});

describe("a saved invoice", () => {
  it("not verified: sends everything back as it was, and clears a due date", async () => {
    const user = start();
    openSaved({ due_date: "2026-10-15", tax: 1.5, total: 42.3, paper_total: 42.3 });
    expect(screen.getByRole("heading", { name: "Coca-Cola Bottling INV-77" })).toBeInTheDocument();
    expect(screen.getByText("Entered by Ana")).toBeInTheDocument();
    expect(box("Total on the paper")).toHaveValue("42.30");
    fireEvent.change(box("Due date (optional)"), { target: { value: "" } });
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
    openSaved({ verified_at: "2026-10-02T15:00:00Z", verified_by: "Omar", was_verified: true });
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
    openSaved({ verified_at: "2026-10-02T15:00:00Z", was_verified: true });
    await type(user, quantity("Cola 12oz"), "3");
    expect(screen.getByText("Changed, verify again")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    await type(user, box("Total on the paper"), "61.2");
    await user.click(button("Save and verify"));
    await waitFor(() => expect(updateInvoice.mock.calls[0][1]).toMatchObject({
      verify: true, paper_total: 61.2, lines: [{ quantity: 3 }],
    }));
    // What stood on it before is gone: no Undo that would not undo it.
    await screen.findByText(/^Verified\. 72 pieces received/);
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("without the Verify box a correction goes back to To verify", async () => {
    signInAs({ without: ["purchases_verify.update"] });
    const user = start();
    openSaved({ verified_at: "2026-10-02T15:00:00Z", was_verified: true });
    await type(user, quantity("Cola 12oz"), "3");
    expect(screen.queryByRole("button", { name: "Save and verify" })).toBeNull();
    await user.click(button("Save"));
    expect(await screen.findByText(
      "Saved. It has to be verified again before its goods count.",
    )).toBeInTheDocument();
    expect(updateInvoice.mock.calls[0][1]).not.toHaveProperty("verify");
  });

  it("keeps the vendor of an invoice whose vendor was deleted", () => {
    vendorList = [];
    openSaved();
    expect(box("Vendor")).toHaveValue("3");
  });

  it("shows an unfinished new item with what was typed", () => {
    openSaved({
      new_items: 1,
      lines: [invoiceLine({
        item_id: null, item_name: "", item_pos_code: "", item_case_size: null,
        item_case_cost: null, item_cost: null, item_price: null,
        new_code: NEW, description: "Spark 16oz", new_price: 2.49, units_per_case: null,
      })],
    });
    expect(box("Item name")).toHaveValue("Spark 16oz");
    expect(box("Sells at")).toHaveValue("2.49");
    expect(box("Department")).toHaveValue("");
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
      verified_at: "2026-10-02T15:00:00Z", was_verified: true,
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
    openSaved({ ...dearer, verified_at: "2026-10-02T15:00:00Z" });
    expect(screen.queryByText(/was \$0\.50/)).toBeNull();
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
  openNew();
  await user.selectOptions(box("Proveedor"), "3");
  await user.type(box("Escanee un artículo o escriba su nombre"), `${COLA}{Enter}`);
  await user.type(box("Escanee un artículo o escriba su nombre"), `${NEW}{Enter}`);
  await user.click(button("Cheque"));
  await user.click(button("Guardar"));
  await user.type(box("Total en el papel"), "99");
  expect(englishLeftovers(document.body, ["inv.", "invForm."])).toEqual([]);
});
