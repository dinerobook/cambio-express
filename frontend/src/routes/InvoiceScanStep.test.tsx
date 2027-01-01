import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import PurchaseInvoiceForm from "./PurchaseInvoiceForm";
import type { InvoiceDetail, PriceBookItem, ScanLookup } from "../api/catalog";
import { callsTo, mockFetch, type MockRequest, type MockResponse } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { pause, startKeyClock } from "../test/keyClock";
import { ITEM, scanOf } from "../test/priceBookItem";
import { invoiceDetail } from "../test/purchaseInvoice";
import { renderRouteWithGuard, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";

// The scan step of a purchase invoice (owner, 2026-12-30). Each test is a
// row of api/Modules/Catalog/SCENARIOS.md, "The scan step": what he said
// is what they hold the page to.
//   - A scan is a row at once: the UPC and how many. Nothing is asked.
//   - The same UPC again is one more. Another UPC is another product,
//     always: a roll and the can in it are two.
//   - "Next" asks for all of them together, and the list shows what is
//     known and what is new.
//   - "Back" there: a wrong UPC is put right, a row too many has a cross.

const API = "/api/v2/catalog";
const ONE = `GET ${API}/products/lookup`;
const MANY = `POST ${API}/products/lookup`;

const COLA = ITEM.pos_code;
const SMOKES = "070000000043";
const CHIPS = "070000000012";
const CAN = "070000000029";
const ROLL = "070000000036";
const SMOKES_ITEM: PriceBookItem = {
  ...ITEM, id: 10, pos_code: SMOKES, name: "Cigarettes", cost: 6, price: 8,
  case_size: 10, case_cost: 60,
};

let calls: MockRequest[] = [];
/** The price book, by UPC. */
let book: Record<string, PriceBookItem> = {};
/** What the register or the shared products say about a UPC. */
let heard: Record<string, Partial<ScanLookup>> = {};
/** Instead of the answer to "Next". */
let instead: ((req: MockRequest) => MockResponse | Promise<MockResponse>) | null = null;
/** How the server writes a UPC. */
let written: Record<string, string> = {};

const said = (code: string): ScanLookup => {
  const full = written[code] ?? code;
  return scanOf({ code: full, item: book[full] ?? null, ...heard[full] });
};
const answerAll = (req: MockRequest): MockResponse => ({
  body: { found: (req.body as { codes: { code: string }[] }).codes.map((c) => said(c.code)) },
});
const saved = (over: Partial<InvoiceDetail> = {}) => ({
  invoice: invoiceDetail(over), items_cost_updated: 0, prices_to_check: 0,
  prices_changed: 0, prices_at_register: 0, verified_now: false,
});

function serve(existing?: InvoiceDetail) {
  calls = mockFetch({
    [`GET ${API}/invoices/5`]: { body: { invoice: existing } },
    [`POST ${API}/invoices`]: { status: 201, body: saved() },
    [`PUT ${API}/invoices/5`]: { body: saved() },
    [`GET ${API}/vendors`]: { body: { vendors: [{ id: 3, name: "Frio" }] } },
    [ONE]: (req) => ({ body: said(req.url.searchParams.get("code") ?? "") }),
    [MANY]: (req) => (instead ?? answerAll)(req),
    [`GET ${API}/items`]: (req) => {
      const text = (req.url.searchParams.get("q") ?? "").toLowerCase();
      const rows = Object.values(book).filter((i) => i.name.toLowerCase().includes(text)
        || i.pos_code.startsWith(text) || i.item_number === text);
      return { body: { rows, page: 1, per_page: 8, total: rows.length, total_pages: 1 } };
    },
    "GET /api/v2/dayclose/departments": {
      body: { departments: [{ id: 4, name: "Snacks", pos_codes: [] }] },
    },
  });
}

const user = () => userEvent.setup({ delay: null });
type User = ReturnType<typeof user>;
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const noButton = (name: string | RegExp) => screen.queryByRole("button", { name });
const rows = () => [...document.querySelectorAll<HTMLElement>("form ol > li")];
/** Every row, top to bottom: what it says and how many. */
const seen = () => rows().map((row) => {
  const words = [...row.querySelectorAll("strong, [class*=_code], .ds-pill")]
    .map((el) => el.textContent).join(" ");
  return [words, within(row).getByLabelText<HTMLInputElement>(/^How many of/).value];
});
const quantity = (name: string) =>
  screen.getByLabelText<HTMLInputElement>(`How many of ${name}`);
const cost = (name: string) => screen.getByLabelText<HTMLInputElement>(`${name}: Case cost`);
const upcBox = () => screen.getByLabelText<HTMLInputElement>(/^UPC of/);
const scanBox = () => document.querySelector<HTMLInputElement>("[data-scan-box]")!;
const NEXT = "Next: check the list";
const inTheList = () => screen.findByText(/check the list, then save/);

/** The scanner, wherever the cursor is. */
async function scan(as: User, ...codes: string[]) {
  for (const code of codes) {
    pause();
    await as.keyboard(`${code}{Enter}`);
  }
}
/** A person at the keys: every key a while after the last. */
async function slowly(as: User, text: string) {
  for (const key of text) {
    pause();
    await as.keyboard(key);
  }
}
async function typePaper() {
  fireEvent.change(await screen.findByLabelText(/^Vendor/), { target: { value: "3" } });
  fireEvent.change(screen.getByLabelText(/^Invoice number/), { target: { value: "INV-1" } });
}
/** A new invoice at its scan step. */
async function openScan(...codes: string[]): Promise<User> {
  const as = user();
  serve();
  renderRouteWithGuard(<PurchaseInvoiceForm />, { path: "/purchase-invoices/new" });
  await screen.findByRole("option", { name: "Frio" });
  await typePaper();
  await as.click(button(/^Scan/));
  await scan(as, ...codes);
  return as;
}
/** What "Next" asked, call by call. */
const asked = () => callsTo(calls, MANY)
  .map((c) => (c.body as { codes: { code: string; by_hand: boolean }[] }).codes);
const askedCodes = () => asked().map((codes) => codes.map((c) => c.code));
async function savedLines(as: User): Promise<Record<string, unknown>[]> {
  await as.click(button("Save"));
  await waitFor(() => expect(callsTo(calls, `POST ${API}/invoices`)).toHaveLength(1));
  return (callsTo(calls, `POST ${API}/invoices`)[0].body as {
    lines: Record<string, unknown>[];
  }).lines;
}
/** An answer that waits until it is let go. */
function hold() {
  let go: () => void = () => {};
  const gate = new Promise<void>((resolve) => { go = resolve; });
  instead = async (req) => { await gate; return answerAll(req); };
  return () => { instead = null; go(); };
}

beforeEach(() => {
  vi.setSystemTime(new Date("2026-10-02T18:00:00Z"));
  setLanguage("en");
  signInAs();
  startKeyClock();
  book = { [COLA]: ITEM, [SMOKES]: SMOKES_ITEM };
  heard = {};
  written = {};
  instead = null;
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe("InvoiceScanStep: scanning", () => {
  it("one paper from the first scan to Save", async () => {
    const as = await openScan();
    expect(screen.getByText("Step 2: scan the items")).toBeInTheDocument();
    expect(screen.getByText("Nothing scanned yet")).toBeInTheDocument();
    // Cola three times, cigarettes once, chips nobody sells yet twice,
    // and one that is not on the paper at all.
    await scan(as, COLA, COLA, COLA, SMOKES, CHIPS, CHIPS, ROLL);
    expect(seen()).toEqual([[ROLL, "1"], [CHIPS, "2"], [SMOKES, "1"], [COLA, "3"]]);
    expect(screen.getByText("4 items").parentElement).toHaveTextContent("Quantity 7");

    await as.click(button(NEXT));
    await inTheList();
    expect(cost("Cola 12oz")).toHaveValue("20.40");
    expect(cost("Cigarettes")).toHaveValue("60.00");
    // The new one is told what it is, in the list.
    await as.click(button(`${CHIPS}: add as a new item`));
    const dialog = within(await screen.findByRole("dialog", { name: "Add as a new item" }));
    await as.type(dialog.getByLabelText(/^Item name/), "Chips");
    await as.selectOptions(dialog.getByLabelText(/^Department/), "4");
    await as.type(dialog.getByLabelText(/^Retail price/), "2");
    await as.click(dialog.getByRole("button", { name: "Finish later" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    // Back: one row is too many, one UPC was the wrong one.
    await as.click(button("Back"));
    expect(seen().map(([text]) => text)).toEqual([
      `${ROLL} New item`, `Chips ${CHIPS} New item`, `Cigarettes ${SMOKES}`,
      `Cola 12oz ${COLA}`]);
    await as.click(button(`Remove ${ROLL}`));
    await as.click(button("Edit the UPC of Cigarettes"));
    await scan(as, CAN);
    await as.click(button(NEXT));
    await inTheList();
    expect(await savedLines(as)).toMatchObject([
      { new_code: CHIPS, description: "Chips", new_department_id: 4, new_price: 2, quantity: 2 },
      { new_code: CAN, item_id: null, quantity: 1 },
      { item_id: ITEM.id, quantity: 3, unit_cost: 20.4 },
    ]);
  }, 20_000);

  it("a scan is a row at once: the UPC and how many, and nothing is looked up", async () => {
    const as = await openScan(COLA, CHIPS);
    expect(seen()).toEqual([[CHIPS, "1"], [COLA, "1"]]);
    expect(screen.queryByText("New item")).toBeNull();
    expect(noButton(/add as a new item/i)).toBeNull();
    expect(noButton("+ Add new item")).toBeNull();
    expect(screen.queryByText("Cola 12oz")).toBeNull();
    expect(calls.filter((c) => c.path.includes("/products/lookup"))).toHaveLength(0);
    // Said beside the box, for who looks there.
    expect(document.querySelector("[role=status]")).toHaveTextContent(`${CHIPS}: quantity 1`);
    await as.click(button("Sent back"));
    await scan(as, COLA);
    expect(document.querySelector("[role=status]"))
      .toHaveTextContent(`${COLA}: quantity 1, sent back`);
  });

  it("the same UPC again is one more, on top", async () => {
    const as = await openScan(COLA, CHIPS, COLA);
    expect(seen()).toEqual([[COLA, "2"], [CHIPS, "1"]]);
    await scan(as, COLA, COLA);
    expect(seen()).toEqual([[COLA, "4"], [CHIPS, "1"]]);
  });

  it("one scan right behind the other, with no pause: every one counts, nothing is asked", async () => {
    const as = await openScan();
    const before = calls.length;
    await as.keyboard(Array.from(
      { length: 24 }, (_, i) => `${i % 3 ? COLA : CHIPS}{Enter}`).join(""));
    expect(seen()).toEqual([[COLA, "16"], [CHIPS, "8"]]);
    expect(calls).toHaveLength(before);
  });

  it("two UPCs are two products, always: a roll and its can", async () => {
    const as = await openScan(ROLL, CAN, CAN);
    expect(seen()).toEqual([[CAN, "2"], [ROLL, "1"]]);
    await as.click(button(NEXT));
    await inTheList();
    expect(await savedLines(as)).toMatchObject([
      { new_code: CAN, quantity: 2 }, { new_code: ROLL, quantity: 1 }]);
  });

  it("a carton and its single the store linked are two lines as well", async () => {
    book[CAN] = { ...ITEM, id: 21, pos_code: CAN, name: "Snuff can" };
    book[ROLL] = {
      ...ITEM, id: 22, pos_code: ROLL, name: "Snuff roll", pack_of_item_id: 21, pack_units: 5,
    };
    const as = await openScan(ROLL, CAN);
    expect(rows()).toHaveLength(2);
    await as.click(button(NEXT));
    await inTheList();
    expect(await savedLines(as)).toMatchObject([
      { item_id: 21, quantity: 1 }, { item_id: 22, quantity: 1 }]);
  });

  it("the same UPC received and sent back is two rows", async () => {
    const as = await openScan(COLA, COLA);
    await as.click(button("Sent back"));
    await scan(as, COLA);
    expect(seen()).toEqual([[`${COLA} Sent back`, "1"], [COLA, "2"]]);
    expect(screen.getByText("2 items").parentElement)
      .toHaveTextContent("2 itemsQuantity 21 sent back");
    await as.click(button(NEXT));
    await inTheList();
    // The same question for both of them.
    expect(askedCodes()).toEqual([[COLA]]);
    expect(rows()).toHaveLength(2);
  });

  it("scanned once and the quantity typed; a scan leaves it as typed", async () => {
    const as = await openScan(COLA);
    await as.click(quantity(COLA));
    await slowly(as, "24");
    expect(quantity(COLA)).toHaveValue("24");
    await scan(as, CHIPS);
    expect(seen()).toEqual([[CHIPS, "1"], [COLA, "24"]]);
    await as.click(button(`One more of ${CHIPS}`));
    await scan(as, COLA);
    expect(seen()).toEqual([[COLA, "25"], [CHIPS, "2"]]);
  });

  it("a UPC typed by hand is a row too; a word is none", async () => {
    const as = await openScan();
    await as.click(scanBox());
    await slowly(as, "55210");
    pause();
    await as.keyboard("{Enter}");
    expect(seen()).toEqual([["55210", "1"]]);
    expect(scanBox()).toHaveValue("");
    await slowly(as, "0000");
    pause();
    await as.keyboard("{Enter}");
    expect(await screen.findByText(/This is not a UPC/)).toBeInTheDocument();
    // It holds nothing else up.
    await scan(as, COLA);
    expect(seen()).toEqual([[COLA, "1"], ["55210", "1"]]);
    await as.click(button("Leave 0000 out"));
    await as.click(button(NEXT));
    await inTheList();
    expect(asked()).toEqual([[
      { code: COLA, by_hand: false }, { code: "55210", by_hand: true }]]);
  });

  it("typed while the list shows items like it, it is a row at once", async () => {
    book[COLA] = { ...ITEM, item_number: "12" };
    const as = await openScan();
    const type = async (upc: string) => {
      await as.clear(scanBox());
      await slowly(as, upc);
      await screen.findByRole("option", { name: /Cola 12oz/ });
    };
    // Its own UPC, a short one that Cola's begins with, its vendor's number.
    await type(COLA);
    pause();
    await as.keyboard("{Enter}");
    expect(seen()).toEqual([[COLA, "1"]]);
    expect(scanBox()).toHaveValue("");
    await scan(as, SMOKES); // nothing was on its way
    await type("0123");
    await as.click(button("Add"));
    await type("12");
    // The list opened under the mouse, which nobody moved.
    await as.hover(screen.getByRole("option", { name: /Cola 12oz/ }));
    pause();
    await as.keyboard("{Enter}");
    expect(seen()).toEqual([["12", "1"], ["0123", "1"], [SMOKES, "1"], [COLA, "1"]]);
    expect(callsTo(calls, ONE)).toHaveLength(0);
  });

  it("in the list, a UPC that only begins like one is asked about first", async () => {
    book[COLA] = ITEM;
    const as = await openScan(COLA);
    await as.click(button(NEXT));
    await inTheList();
    await as.clear(scanBox());
    await slowly(as, "0123");
    await screen.findByRole("option", { name: /Cola 12oz/ });
    pause();
    await as.keyboard("{Enter}");
    expect(await screen.findByText(/No item has exactly this UPC/)).toBeInTheDocument();
    expect(seen()).toHaveLength(1);
  });

  it("typed by hand before the paper is filled in, Next asks for the vendor", async () => {
    const as = user();
    serve();
    renderRouteWithGuard(<PurchaseInvoiceForm />, { path: "/purchase-invoices/new" });
    await screen.findByRole("option", { name: "Frio" });
    await scan(as, COLA); // before anything else
    // What a scanner reads is no vendor's number: the list may open.
    await as.click(button(NEXT));
    await inTheList();
    await as.click(screen.getAllByRole("button", { name: "Back" }).at(-1)!);
    await as.clear(scanBox());
    await slowly(as, "7712");
    pause();
    await as.keyboard("{Enter}");
    await as.click(button(NEXT));
    // Two vendors may have a 7712: whose is it?
    expect(await screen.findByText("Pick the vendor first.")).toBeInTheDocument();
    expect(asked()).toHaveLength(1);
    await typePaper();
    await as.click(button(/^Scan/));
    expect(seen()).toEqual([["7712", "1"], [`Cola 12oz ${COLA}`, "1"]]);
    await as.click(button(NEXT));
    await inTheList();
    expect(callsTo(calls, MANY)[1].body).toMatchObject({ vendor_id: 3 });
  });

  it("an item picked by its name has it on its row", async () => {
    const as = await openScan(COLA);
    const pick = async (words: string, name: RegExp) => {
      expect(scanBox()).toHaveValue("");
      await as.clear(scanBox()); // (user-event remembers the scanner's keys)
      await slowly(as, words);
      await as.click(await screen.findByRole("option", { name }));
    };
    await pick("cigar", /Cigarettes/);
    await waitFor(() => expect(seen()).toEqual([[`Cigarettes ${SMOKES}`, "1"], [COLA, "1"]]));
    // The scanner reads it too: the same one, not another.
    await scan(as, SMOKES);
    expect(quantity("Cigarettes")).toHaveValue("2");
    // Scanned first and then picked: the row that is there.
    await scan(as, CHIPS);
    book[CHIPS] = { ...ITEM, id: 40, pos_code: CHIPS, name: "Chips" };
    await pick("chi", /Chips/);
    await waitFor(() => expect(seen()).toEqual([
      [`Chips ${CHIPS}`, "2"], [`Cigarettes ${SMOKES}`, "2"], [COLA, "1"]]));
    await as.click(button(NEXT));
    await inTheList();
    expect(askedCodes()).toEqual([[COLA]]); // the other is known already
  });

  it("the vendor's own number, typed, is found at Next", async () => {
    heard["7712"] = { item: SMOKES_ITEM };
    const as = await openScan();
    await as.click(scanBox());
    await slowly(as, "7712");
    pause();
    await as.keyboard("{Enter}");
    expect(seen()).toEqual([["7712", "1"]]);
    await as.click(button(NEXT));
    await inTheList();
    expect(callsTo(calls, MANY)[0].body).toEqual({
      codes: [{ code: "7712", by_hand: true }], vendor_id: 3 });
    expect(quantity("Cigarettes")).toHaveValue("1");
  });
});

describe("InvoiceScanStep: Next", () => {
  it("Next asks for all of them at once, each UPC once", async () => {
    const as = await openScan(COLA, SMOKES, COLA, CHIPS, COLA);
    await as.click(button(NEXT));
    await inTheList();
    expect(askedCodes()).toEqual([[COLA, CHIPS, SMOKES]]);
    expect(callsTo(calls, ONE)).toHaveLength(0);
    // Found: its name and cost. Not found: a new item, with its button.
    expect(quantity("Cola 12oz")).toHaveValue("3");
    expect(cost("Cola 12oz")).toHaveValue("20.40");
    expect(button(`${CHIPS}: add as a new item`)).toBeInTheDocument();
    expect(screen.getByText("1 new item to finish")).toBeInTheDocument();
  });

  it("in a store without any item every one is new", async () => {
    book = {};
    const as = await openScan(COLA, SMOKES, CHIPS);
    await as.click(button(NEXT));
    await inTheList();
    expect(screen.getByText("3 new items to finish")).toBeInTheDocument();
    expect(await savedLines(as)).toMatchObject([
      { new_code: CHIPS }, { new_code: SMOKES }, { new_code: COLA }]);
  });

  it("Next with nothing scanned opens the list and asks nothing", async () => {
    const as = await openScan();
    await as.click(button(NEXT));
    await inTheList();
    expect(callsTo(calls, MANY)).toHaveLength(0);
    expect(button("+ Add new item")).toBeInTheDocument();
  });

  it("without internet the scanning goes on, and Next says it could not check", async () => {
    instead = () => { throw new TypeError("Failed to fetch"); };
    const as = await openScan(COLA, COLA);
    await as.click(button(NEXT));
    const why = await screen.findByText(/What you scanned stays here/);
    expect(why).toHaveTextContent(/internet|connection/i);
    expect(seen()).toEqual([[COLA, "2"]]);
    // On with it, and what it said is over.
    await scan(as, SMOKES);
    expect(seen()).toEqual([[SMOKES, "1"], [COLA, "2"]]);
    expect(screen.queryByText(/What you scanned stays here/)).toBeNull();
    instead = null;
    await as.click(button(NEXT));
    await inTheList();
    expect(quantity("Cola 12oz")).toHaveValue("2");
    expect(quantity("Cigarettes")).toHaveValue("1");
  });

  it("what Next could not do is not said on another step", async () => {
    instead = () => { throw new TypeError("Failed to fetch"); };
    const as = await openScan(COLA);
    await as.click(button(NEXT));
    await screen.findByText(/What you scanned stays here/);
    await as.click(button("Back"));
    expect(await screen.findByLabelText(/^Invoice number/)).toHaveValue("INV-1");
    expect(screen.queryByText(/What you scanned stays here/)).toBeNull();
    await as.click(button(/^Scan/));
    expect(seen()).toEqual([[COLA, "1"]]);
    expect(screen.queryByText(/What you scanned stays here/)).toBeNull();
  });

  it("a name nobody sells is not a new item yet, only in the list", async () => {
    const as = await openScan();
    await as.click(scanBox());
    await slowly(as, "gum");
    expect(await screen.findByText(/"gum" is not in your store/)).toBeInTheDocument();
    expect(noButton(/new item/i)).toBeNull();
    await as.clear(scanBox());
    await as.click(button(NEXT));
    await inTheList();
    await slowly(as, "gum");
    expect(await screen.findByRole("button", { name: /"gum" as a new item/i }))
      .toBeInTheDocument();
  });

  it("Next says why the server refused", async () => {
    instead = () => ({ status: 402, body: { detail: "Your trial is over." } });
    const as = await openScan(COLA);
    await as.click(button(NEXT));
    expect(await screen.findByText(/Your trial is over\./)).toBeInTheDocument();
    expect(seen()).toEqual([[COLA, "1"]]);
    expect(button(NEXT)).toBeEnabled();
  });

  it("scanned while Next looks up, it is looked up too", async () => {
    const as = await openScan(COLA);
    const go = hold();
    await as.click(button(NEXT));
    expect(button(NEXT)).toBeDisabled();
    await scan(as, SMOKES, COLA);
    expect(seen()).toEqual([[COLA, "2"], [SMOKES, "1"]]);
    go();
    await inTheList();
    expect(askedCodes()).toEqual([[COLA], [SMOKES]]);
    expect(quantity("Cola 12oz")).toHaveValue("2");
    expect(quantity("Cigarettes")).toHaveValue("1");
  });

  it("who went back meanwhile is not carried on to the list", async () => {
    const as = await openScan(COLA);
    const go = hold();
    await as.click(button(NEXT));
    await as.click(button("Back"));
    await act(async () => { go(); await Promise.resolve(); });
    await waitFor(() => expect(seen()).toEqual([[`Cola 12oz ${COLA}`, "1"]]));
    expect(screen.getByText("Step 1: what the paper says")).toBeInTheDocument();
    await as.click(button(/^Scan/));
    expect(button(NEXT)).toBeEnabled();
  });

  it("a row changed while Next looks up is not filled with the old answer", async () => {
    const as = await openScan(COLA, SMOKES);
    const go = hold();
    await as.click(button(NEXT));
    await as.click(button(`Remove ${SMOKES}`));
    await as.click(button(`Edit the UPC of ${COLA}`));
    await scan(as, CHIPS);
    go();
    await inTheList();
    expect(rows()).toHaveLength(1);
    expect(quantity(CHIPS)).toHaveValue("1");
    expect(screen.queryByText("Cola 12oz")).toBeNull();
    expect(askedCodes()).toEqual([[SMOKES, COLA], [CHIPS]]);
  });

  it("one barcode written two ways is one line after Next", async () => {
    // A can's eight digits, and the twelve on its case.
    written = { "04963406": "049000006346" };
    book["049000006346"] = { ...ITEM, id: 30, pos_code: "049000006346", name: "Cola can" };
    const as = await openScan("04963406", "049000006346", "04963406");
    expect(rows()).toHaveLength(2);
    await as.click(button(NEXT));
    await inTheList();
    expect(rows()).toHaveLength(1);
    expect(quantity("Cola can")).toHaveValue("3");
    // Back, either of them is that row.
    await as.click(button("Back"));
    await scan(as, "04963406", "049000006346");
    expect(seen()).toEqual([["Cola can 049000006346", "5"]]);
  });
});

describe("InvoiceScanStep: Back", () => {
  it("Back keeps all that was typed, and Next asks only for what is new", async () => {
    heard[CHIPS] = { register_item: { name: "CHIPS", department_id: 4, price: 2 } };
    const as = await openScan(COLA, CHIPS);
    await as.click(button(NEXT));
    await inTheList();
    const typedCost = cost("Cola 12oz");
    fireEvent.focus(typedCost);
    fireEvent.change(typedCost, { target: { value: "19.80" } });
    fireEvent.blur(typedCost);
    await as.click(button("Back"));
    expect(seen()).toEqual([[`CHIPS ${CHIPS} New item`, "1"], [`Cola 12oz ${COLA}`, "1"]]);
    expect(noButton("Back")).toBeNull(); // the paper is in the list now
    expect(scanBox()).toHaveFocus();
    await scan(as, COLA, SMOKES);
    await as.click(button(NEXT));
    await inTheList();
    expect(askedCodes()).toEqual([[CHIPS, COLA], [SMOKES]]);
    expect(cost("Cola 12oz")).toHaveValue("19.80");
    expect(quantity("Cola 12oz")).toHaveValue("2");
  });

  it("Back, and a wrong UPC is put right", async () => {
    const as = await openScan(COLA, COLA, COLA);
    await as.click(button(NEXT));
    await inTheList();
    fireEvent.focus(cost("Cola 12oz"));
    fireEvent.change(cost("Cola 12oz"), { target: { value: "55.00" } });
    fireEvent.blur(cost("Cola 12oz"));
    await as.click(button("Back"));
    await as.click(button("Edit the UPC of Cola 12oz"));
    expect(upcBox()).toHaveValue(COLA);
    expect(upcBox()).toHaveFocus();
    await as.clear(upcBox());
    await slowly(as, SMOKES);
    await as.click(button("Done"));
    expect(seen()).toEqual([[SMOKES, "3"]]);
    expect(scanBox()).toHaveFocus();
    await as.click(button(NEXT));
    await inTheList();
    // The figures of the paper stay; the name, the price and how many are
    // in a case are the other's.
    expect(await savedLines(as)).toMatchObject([
      { item_id: SMOKES_ITEM.id, quantity: 3, unit_cost: 55, units_per_case: 10 }]);
  });

  it("a UPC put right to one that is there is one row", async () => {
    const as = await openScan(COLA, COLA, SMOKES);
    await as.click(button(`Edit the UPC of ${SMOKES}`));
    await scan(as, COLA);
    expect(seen()).toEqual([[COLA, "3"]]);
    expect(document.querySelector("[role=status]")).toHaveTextContent(`${COLA}: quantity 3`);
  });

  it("a UPC put right on a row sent back says that row, not the one received", async () => {
    const as = await openScan(COLA, COLA);
    await as.click(button("Sent back"));
    await scan(as, SMOKES);
    await as.click(button("Received"));
    await scan(as, COLA); // the received one is on top
    await as.click(button(`Edit the UPC of ${SMOKES}`));
    await scan(as, COLA);
    expect(seen()).toEqual([[COLA, "3"], [`${COLA} Sent back`, "1"]]);
    expect(document.querySelector("[role=status]"))
      .toHaveTextContent(`${COLA}: quantity 1, sent back`);
    // Another one, which goes into that row.
    await as.click(button("Sent back"));
    await scan(as, CHIPS);
    await as.click(button(`Edit the UPC of ${CHIPS}`));
    await scan(as, COLA);
    expect(seen()).toEqual([[COLA, "3"], [`${COLA} Sent back`, "2"]]);
    expect(document.querySelector("[role=status]"))
      .toHaveTextContent(`${COLA}: quantity 2, sent back`);
  });

  it("an empty UPC box, or a word, is said there, and Next waits", async () => {
    const as = await openScan(COLA);
    await as.click(button(`Edit the UPC of ${COLA}`));
    await as.clear(upcBox());
    await as.click(button("Done"));
    expect(upcBox()).toHaveAccessibleDescription(/This is not a UPC/);
    await slowly(as, "cola");
    await as.click(button(NEXT));
    expect(await screen.findAllByText(/This is not a UPC/)).toHaveLength(2);
    expect(callsTo(calls, MANY)).toHaveLength(0);
    // Typed right, it is over.
    await as.clear(upcBox());
    await slowly(as, SMOKES);
    pause();
    await as.keyboard("{Enter}");
    expect(screen.queryByText(/This is not a UPC/)).toBeNull();
    expect(seen()).toEqual([[SMOKES, "1"]]);
  });

  it("Esc leaves the UPC as it was", async () => {
    const as = await openScan(COLA);
    await as.click(button(`Edit the UPC of ${COLA}`));
    await as.clear(upcBox());
    await slowly(as, "999");
    await as.keyboard("{Escape}");
    expect(seen()).toEqual([[COLA, "1"]]);
    await waitFor(() => expect(button(`Edit the UPC of ${COLA}`)).toHaveFocus());
  });

  it("a scan while the UPC box is open is the UPC of that row", async () => {
    const as = await openScan(COLA, COLA, CHIPS);
    await as.click(button(`Edit the UPC of ${COLA}`));
    await scan(as, SMOKES);
    expect(seen()).toEqual([[CHIPS, "1"], [SMOKES, "2"]]);
    // The next one is a row of its own again.
    expect(scanBox()).toHaveFocus();
    await scan(as, CAN);
    expect(rows()).toHaveLength(3);
  });

  it("the cross takes a row off, and Undo puts it back", async () => {
    const as = await openScan(COLA, SMOKES, SMOKES, CHIPS);
    await as.click(button(`Remove ${SMOKES}`));
    expect(seen()).toEqual([[CHIPS, "1"], [COLA, "1"]]);
    const said = document.querySelector("[role=status]")!;
    expect(said).toHaveTextContent(`${CHIPS}: quantity 1`);
    await as.click(button("Undo"));
    expect(seen()).toEqual([[CHIPS, "1"], [SMOKES, "2"], [COLA, "1"]]);
    // Scanned again before Undo: one row, with both.
    await as.click(button(`Remove ${SMOKES}`));
    await scan(as, SMOKES);
    await as.click(screen.getAllByRole("button", { name: "Undo" }).at(-1)!);
    expect(seen()).toEqual([[SMOKES, "3"], [CHIPS, "1"], [COLA, "1"]]);
    // What the last scan did is said till its row is gone.
    await scan(as, CHIPS);
    await as.click(button(`Remove ${CHIPS}`));
    expect(said).not.toHaveTextContent(CHIPS);
  });

  it("a double click on the cross takes one row", async () => {
    await openScan(COLA, SMOKES, CHIPS);
    // The next row's cross is under the pointer for the second click.
    fireEvent.click(button(`Remove ${CHIPS}`), { detail: 1 });
    fireEvent.click(button(`Remove ${SMOKES}`), { detail: 2 });
    expect(seen()).toEqual([[SMOKES, "1"], [COLA, "1"]]);
  });

  it("Undo of the scan list is over in the list with the costs", async () => {
    const as = await openScan(COLA, SMOKES);
    await as.click(button(`Remove ${SMOKES}`));
    expect(button("Undo")).toBeInTheDocument();
    await as.click(button(NEXT));
    await inTheList();
    await waitFor(() => expect(noButton("Undo")).toBeNull());
  });
});

describe("InvoiceScanStep: the other ways in", () => {
  it("a saved invoice is scanned on to the same way", async () => {
    const as = user();
    serve(invoiceDetail());
    renderRouteWithGuard(<PurchaseInvoiceForm />, {
      path: "/purchase-invoices/:id", at: "/purchase-invoices/5",
    });
    await as.click(await screen.findByRole("button", { name: "Scan many at once" }));
    await scan(as, COLA, SMOKES);
    expect(seen()).toEqual([[SMOKES, "1"], [`Cola 12oz ${COLA}`, "3"]]);
    await as.click(button(NEXT));
    await waitFor(() => expect(cost("Cigarettes")).toHaveValue("60.00"));
    expect(askedCodes()).toEqual([[SMOKES]]);
    expect(quantity("Cola 12oz")).toHaveValue("3");
    // From here "Back" is the way to the scanning.
    expect(noButton("Scan many at once")).toBeNull();
    await as.click(button("Back"));
    expect(button(NEXT)).toBeInTheDocument();
  });

  it("a verified invoice has its way back to the scanning too", async () => {
    const as = user();
    serve(invoiceDetail({ verified_at: "2026-10-01T18:00:00", verified_by: "Ana" }));
    renderRouteWithGuard(<PurchaseInvoiceForm />, {
      path: "/purchase-invoices/:id", at: "/purchase-invoices/5",
    });
    await as.click(await screen.findByRole("button", { name: "Scan many at once" }));
    await as.click(button(NEXT)); // nothing changed
    await screen.findByRole("button", { name: "Close" });
    await as.click(button("Back"));
    await scan(as, SMOKES);
    expect(seen()[0]).toEqual([SMOKES, "1"]);
  });

  it("scanned on the paper step, then By hand: looked up first", async () => {
    const as = user();
    serve();
    renderRouteWithGuard(<PurchaseInvoiceForm />, { path: "/purchase-invoices/new" });
    await screen.findByRole("option", { name: "Frio" });
    await typePaper();
    await scan(as, COLA, COLA); // before anybody said how
    expect(seen()).toEqual([[COLA, "2"]]);
    await as.click(button("Back"));
    expect(screen.getByText("1 item")).toBeInTheDocument();
    await as.click(button(/^By hand/));
    expect(await screen.findByText("Step 2: put the items in, then save")).toBeInTheDocument();
    expect(quantity("Cola 12oz")).toHaveValue("2");
    expect(cost("Cola 12oz")).toHaveValue("20.40");
  });

  it("By hand after it: no box nobody sees is in the way, and what failed fits there", async () => {
    const as = await openScan(COLA);
    await as.click(button(`Edit the UPC of ${COLA}`));
    await as.clear(upcBox());
    await as.click(button("Back"));
    instead = () => { throw new TypeError("Failed to fetch"); };
    await as.click(button(/^By hand/));
    const why = await screen.findByText(/What you scanned stays here/);
    expect(why).not.toHaveTextContent("Next"); // it is not on this step
    instead = null;
    await as.click(button(/^By hand/));
    // The row has the UPC it had.
    await waitFor(() => expect(quantity("Cola 12oz")).toHaveValue("1"));
  });

  it("the page goes to the row that changed, and stays where the person clicked", async () => {
    const to: string[] = [];
    Element.prototype.scrollIntoView = vi.fn(function rows(this: Element) {
      if (this.matches("li")) to.push(this.querySelector("[class*=_code]")?.textContent ?? "");
    });
    const as = await openScan(COLA, CHIPS, SMOKES);
    const change = async (from: string, upc: string) => {
      to.length = 0;
      await as.click(button(`Edit the UPC of ${from}`));
      await as.clear(upcBox());
      await slowly(as, upc);
    };
    await change(COLA, CAN);
    await as.click(button("Done"));
    expect(to).toEqual([CAN]);
    await change(CAN, ROLL);
    await as.click(quantity(CHIPS));
    expect(seen().map(([upc]) => upc)).toEqual([SMOKES, CHIPS, ROLL]);
    expect(to).toEqual([]);
  });

  it("a scan on its way in the list arrives, wherever the person is by then", async () => {
    const as = await openScan(COLA);
    await as.click(button(NEXT));
    await inTheList();
    let go: () => void = () => {};
    const real = globalThis.fetch;
    vi.stubGlobal("fetch", async (...a: Parameters<typeof fetch>) => {
      if (String(a[0]).includes("/products/lookup")) {
        await new Promise<void>((resolve) => { go = resolve; });
      }
      return real(...a);
    });
    await scan(as, SMOKES);
    await as.click(button("Back"));
    expect(rows()).toHaveLength(1);
    await act(async () => { go(); await Promise.resolve(); });
    await waitFor(() => expect(seen()).toEqual([
      [`Cigarettes ${SMOKES}`, "1"], [`Cola 12oz ${COLA}`, "1"]]));
  });

  it("reads in Spanish", async () => {
    const as = await openScan(COLA, COLA);
    act(() => setLanguage("es"));
    expect(await screen.findByText("Cantidad 2")).toBeInTheDocument();
    await as.click(button(`Editar el UPC de ${COLA}`));
    await as.clear(screen.getByLabelText(/^UPC de/));
    await as.click(button("Listo"));
    expect(screen.getByText(/Esto no es un UPC/)).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["invForm.", "item."])).toEqual([]);
  });
});
