import { useState } from "react";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import PurchaseInvoices from "./PurchaseInvoices";
import type { InvoiceCounts, InvoiceList, VendorOwed } from "../api/catalog";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { todayIso } from "../lib/datetime";
import { englishLeftovers } from "../test/i18n";
import { invoiceRow } from "../test/purchaseInvoice";
import { renderRoute, signInAs } from "../test/renderRoute";

// The list of vendor invoices. Pinned here:
//   - Each tab asks the server its own question and says how many.
//   - What is owed is listed per vendor and paid for several invoices
//     at once; Undo takes that payment back.
//   - Every control shows only to the box the server asks for it.

const deleteInvoice = vi.fn();
const payInvoices = vi.fn();
const unpayInvoices = vi.fn();
const refetch = vi.fn();
const purchasesChanged = vi.fn();
const invoicesHook = vi.fn();
const fetchInvoicesPage = vi.fn();
const NONE: InvoiceCounts = { all: 0, to_verify: 0, not_paid: 0, cash: 0, check: 0, bank: 0 };

type Answer<T> = { data?: T; isLoading?: boolean; isError?: boolean };
let list: Answer<InvoiceList>;
let owed: Answer<{ rows: VendorOwed[]; total: number }>;
let readAgain = () => {};
let unpaid: Answer<{ rows: InvoiceList["rows"]; total: number }>;

vi.mock("../api/catalog", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/catalog")>();
  return {
    ...real,
    useInvoices: (p: unknown) => { invoicesHook(p); return { ...list, refetch }; },
    fetchInvoicesPage: (...a: unknown[]) => fetchInvoicesPage(...a),
    useVendorsOwed: (on: boolean) => ({ ...(on ? owed : {}), refetch }),
    useUnpaidInvoices: () => {
      const [, again] = useState(0);
      readAgain = () => again((n) => n + 1);
      return { ...unpaid, refetch };
    },
    deleteInvoice: (...a: unknown[]) => deleteInvoice(...a),
    payInvoices: (...a: unknown[]) => payInvoices(...a),
    unpayInvoices: (...a: unknown[]) => unpayInvoices(...a),
    purchasesChanged: (...a: unknown[]) => purchasesChanged(...a),
  };
});

vi.mock("../api/account", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/account")>();
  return { ...real, useSessionStatus: () => ({ data: undefined }) };
});

const OPEN = invoiceRow({
  id: 1, invoice_number: "INV-100", vendor_name: "McLane", due_date: "2026-10-20",
  total: 1234.5, new_items: 2,
});
const PAID = invoiceRow({
  id: 2, invoice_number: "INV-200", vendor_name: "McLane", status: "paid",
  paid_how: "check", check_number: "1042", paid_on: "2026-10-05",
  verified_at: "2026-10-05T15:00:00Z",
});
const MCLANE: VendorOwed = {
  vendor_id: 3, vendor_name: "McLane", invoices: 3, total: 1150, next_due: "2026-10-20",
};

const ALL_UNPAID = (): typeof unpaid => ({
  data: {
    rows: [
      OPEN,
      invoiceRow({ id: 7, invoice_number: "INV-7", total: 15.5 }),
      invoiceRow({ id: 8, invoice_number: "CM-8", total: -100 }),
    ],
    total: 3,
  },
});

const open = (at = "/purchase-invoices") =>
  renderRoute(<PurchaseInvoices />, { path: "/purchase-invoices", at });
const rowOf = (text: string) => screen.getByText(text).closest("tr")!;
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const tab = (name: RegExp) => screen.getByRole("tab", { name });
const lastQuery = () => invoicesHook.mock.calls.at(-1)![0];

beforeEach(() => {
  setLanguage("en");
  signInAs();
  localStorage.removeItem("db.page_size.purchase-invoices");
  for (const f of [deleteInvoice, payInvoices, unpayInvoices]) f.mockReset().mockResolvedValue({ ok: true });
  refetch.mockReset();
  purchasesChanged.mockReset();
  invoicesHook.mockReset();
  list = {
    data: {
      rows: [OPEN, PAID], total: 2, page: 1, total_pages: 1,
      counts: { ...NONE, all: 2, to_verify: 1, not_paid: 1, check: 1 },
    },
  };
  owed = { data: { rows: [MCLANE], total: 1150 } };
  unpaid = ALL_UNPAID();
});

describe("the list", () => {
  it("says how each was paid, whether it is verified, and what it is", () => {
    open();
    const first = rowOf("INV-100");
    expect(first).toHaveTextContent("Not paid yet");
    expect(first).toHaveTextContent("Due Oct 20, 2026");
    expect(first).toHaveTextContent("To verify");
    expect(first).toHaveTextContent("2 new items to finish");
    expect(first).toHaveTextContent("$1,234.50");
    expect(rowOf("INV-200")).toHaveTextContent("Check 1042");
    expect(rowOf("INV-200")).toHaveTextContent("Verified");
  });

  it("free goods only: nothing to pay, and no due date", () => {
    list.data!.rows = [invoiceRow({
      invoice_number: "FREE", total: 0, paper_total: 0, due_date: "2026-10-20",
    })];
    open();
    expect(rowOf("FREE")).toHaveTextContent("Nothing to pay");
    expect(rowOf("FREE")).not.toHaveTextContent("Due");
  });

  it("saved before its costs were typed: what is owed is not known yet", () => {
    list.data!.rows = [
      invoiceRow({ invoice_number: "BARE", total: 0, paper_total: null, due_date: "2026-10-20" }),
      invoiceRow({
        id: 6, invoice_number: "DONE", total: 0, paper_total: null,
        verified_at: "2026-10-02T15:00:00Z",
      }),
    ];
    open();
    expect(rowOf("BARE")).toHaveTextContent("No total yet");
    expect(rowOf("BARE")).toHaveTextContent("Due");
    expect(rowOf("DONE")).toHaveTextContent("Nothing to pay");
  });

  it("asks for the newest first, a page at a time, and sorts by a header", async () => {
    list.data = { ...list.data!, total: 140, total_pages: 3 };
    open();
    expect(lastQuery()).toMatchObject({ tab: "", sort: "date", dir: "desc", page: 1, perPage: 50 });
    await userEvent.click(button(/^Total/));
    expect(lastQuery()).toMatchObject({ sort: "total", dir: "desc" });
    await userEvent.click(button(/Next/));
    expect(lastQuery()).toMatchObject({ page: 2 });
  });

  it("a tab is a question to the server, with how many it holds", async () => {
    open();
    expect(tab(/^To verify/)).toHaveTextContent("1");
    // What waits for somebody stands out, the others do not.
    const waits = (name: RegExp) => tab(name).querySelector("[data-todo]") != null;
    expect([/^All/, /^To verify/, /^Not paid/, /^Check/].map(waits)).toEqual([false, true, true, false]);
    await userEvent.click(tab(/^Check/));
    expect(lastQuery()).toMatchObject({ tab: "check", page: 1 });
    await userEvent.click(tab(/^To verify/));
    expect(lastQuery()).toMatchObject({ tab: "to_verify" });
    expect(screen.getByText("New goods go in the stock at Verify.")).toBeInTheDocument();
  });

  it("a tab there is not is All; an empty one says what that means", async () => {
    list.data = { ...list.data!, rows: [], total: 0 };
    open("/purchase-invoices?tab=nonsense");
    expect(lastQuery()).toMatchObject({ tab: "" });
    await userEvent.click(tab(/^Cash/));
    expect(screen.getByText("No invoice was paid this way.")).toBeInTheDocument();
    await userEvent.click(tab(/^To verify/));
    expect(screen.getByText("Everything is verified.")).toBeInTheDocument();
  });

  it("opens an invoice by its row, from the keyboard too", async () => {
    open();
    button("Open invoice McLane INV-200").focus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByText("Navigated to /purchase-invoices/2")).toBeInTheDocument();
  });

  it("hands its tab along, so the invoice can go back to it", async () => {
    open("/purchase-invoices?tab=check");
    await userEvent.click(rowOf("INV-200"));
    expect(await screen.findByText("Navigated to /purchase-invoices/2"))
      .toHaveAttribute("data-state", JSON.stringify({ list: "?tab=check" }));
  });

  it("an empty store is told the first step, not shown empty tabs", () => {
    list = { data: { rows: [], total: 0, page: 1, total_pages: 0, counts: NONE } };
    open();
    expect(screen.getByText("No invoices yet")).toBeInTheDocument();
    // In the page header, where it always is, and as the next step.
    expect(screen.getAllByRole("link", { name: "+ Add invoice" })).toHaveLength(2);
    expect(screen.queryByRole("tab", { name: /^To verify/ })).toBeNull();
  });

  it("a search that finds nothing keeps the box to change it", () => {
    list = { data: { rows: [], total: 0, page: 1, total_pages: 0, counts: NONE } };
    open("/purchase-invoices?q=zzz");
    expect(screen.getByText("No invoices match")).toBeInTheDocument();
    expect(screen.getByLabelText("Search")).toHaveValue("zzz");
  });

  it("some days only: the list, the address and the CSV ask for them", async () => {
    open();
    expect(lastQuery()).toMatchObject({ start: "", end: "" });
    await userEvent.click(button("Invoice dates: All dates"));
    await userEvent.click(button("Today"));
    const today = todayIso();
    await waitFor(() => expect(lastQuery()).toMatchObject({ start: today, end: today, page: 1 }));
    expect(button(/^Invoice dates:/)).toHaveTextContent("Today");
    fetchInvoicesPage.mockResolvedValue({ rows: [], total: 0 });
    await userEvent.click(button("Export CSV"));
    await waitFor(() => expect(fetchInvoicesPage)
      .toHaveBeenCalledWith(expect.objectContaining({ start: today, end: today, page: 1 })));
    await userEvent.click(button(/^Invoice dates:/));
    await userEvent.click(button("All dates"));
    await waitFor(() => expect(lastQuery()).toMatchObject({ start: "", end: "" }));
  });

  it("no invoice in those days: says to choose others, never that there is none at all", () => {
    list = { data: { rows: [], total: 0, page: 1, total_pages: 0, counts: NONE } };
    open("/purchase-invoices?start=2026-01-01&end=2026-01-31");
    expect(screen.getByText("No invoices match")).toBeInTheDocument();
    expect(screen.getByText('Choose other dates, or "All dates".')).toBeInTheDocument();
    expect(button(/^Invoice dates:/)).toHaveTextContent("Jan 1, 2026 – Jan 31, 2026");
  });

  it("a search in some days finds nothing: other words, or all dates", () => {
    list = { data: { rows: [], total: 0, page: 1, total_pages: 0, counts: NONE } };
    open("/purchase-invoices?q=pepsi&start=2026-01-01&end=2026-01-31");
    expect(screen.getByText('Try other words, or choose "All dates".')).toBeInTheDocument();
  });

  it.each(["start=2026-01-01", "start=x&end=2026-01-31"])("half a range in the address is all dates: %s", (search) => {
    open(`/purchase-invoices?${search}`);
    expect(lastQuery()).toMatchObject({ start: "", end: "" });
  });

  it("a failed load offers Retry", async () => {
    list = { isError: true };
    open();
    expect(screen.getByRole("alert")).toHaveTextContent("Could not load invoices.");
    await userEvent.click(button("Retry"));
    expect(refetch).toHaveBeenCalled();
  });
});

describe("what is owed", () => {
  it("lists vendors with what is owed, and opens one to its invoices", async () => {
    // Its credit takes up its bill: nothing of it is due.
    owed.data!.rows.push({ vendor_id: 5, vendor_name: "Frito", invoices: 2, total: 0, next_due: "2026-10-01" });
    open("/purchase-invoices?tab=not_paid");
    expect(screen.getByText(/You owe/, { selector: "p" })).toHaveTextContent(
      "You owe $1,150.00, next due Oct 20, 2026.",
    );
    expect(rowOf("McLane")).toHaveTextContent("3 invoices");
    expect(button("Pay Frito")).toBeInTheDocument();
    await userEvent.click(button("Show the invoices of McLane"));
    expect(rowOf("CM-8")).toHaveTextContent("Sent back");
    await userEvent.click(rowOf("CM-8"));
    expect(await screen.findByText("Navigated to /purchase-invoices/8")).toBeInTheDocument();
  });

  it("a search there looks for one invoice, and its box keeps the cursor", async () => {
    open("/purchase-invoices?tab=not_paid");
    const box = screen.getByLabelText("Search");
    await userEvent.type(box, "INV-1");
    await waitFor(() => expect(lastQuery()).toMatchObject({ q: "INV-1", tab: "not_paid" }));
    expect(await screen.findByText("INV-200")).toBeInTheDocument();
    expect(box).toBeInTheDocument();
    expect(box).toHaveFocus();
  });

  it("some days there ask for invoices, not for vendors", () => {
    open("/purchase-invoices?tab=not_paid&start=2026-10-01&end=2026-10-31");
    expect(lastQuery()).toMatchObject({ tab: "not_paid", start: "2026-10-01", end: "2026-10-31" });
    expect(screen.getByText("INV-200")).toBeInTheDocument();
  });

  it("one that was searched for is paid from there, only that one ticked", async () => {
    list = { data: { ...list.data!, rows: [OPEN] } };
    open("/purchase-invoices?tab=not_paid&q=INV-100");
    // The list of a moment ago: the others are read behind the popup.
    unpaid = { data: { rows: [OPEN], total: 1 } };
    // What the store owes in all is not what is listed.
    expect(screen.queryByText(/You owe/, { selector: "p" })).toBeNull();
    await userEvent.click(within(rowOf("INV-100")).getByRole("button", { name: "Pay McLane INV-100" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Pay McLane" }));
    unpaid = ALL_UNPAID();
    act(() => readAgain());
    expect(dialog.queryByText(/Not paid back yet/)).toBeNull();
    expect(dialog.getAllByRole("checkbox").map((c) => (c as HTMLInputElement).checked))
      .toEqual([true, false, false]);
    // The credit of the same vendor may come off it.
    await userEvent.click(dialog.getByRole("checkbox", { name: /CM-8/ }));
    await userEvent.click(dialog.getByRole("button", { name: "Save, $1,134.50 paid" }));
    await waitFor(() => expect(payInvoices).toHaveBeenCalledWith(
      expect.objectContaining({ invoice_ids: [1, 8], total: 1134.5 }),
    ));
    expect(await screen.findByText("2 invoices of McLane paid.")).toBeInTheDocument();
  });

  it("a credit that was searched for is got back; who may only look has no button", async () => {
    const credit = invoiceRow({ id: 8, invoice_number: "CM-8", vendor_name: "McLane", total: -100 });
    list = { data: { ...list.data!, rows: [credit] } };
    const { unmount } = open("/purchase-invoices?tab=not_paid&q=CM-8");
    await userEvent.click(button("Got it back: McLane CM-8"));
    const dialog = within(await screen.findByRole("dialog", { name: "McLane owes you" }));
    expect(dialog.getByRole("button", { name: "Save, $100.00 received" })).toBeEnabled();
    unmount();
    signInAs({ without: ["purchases.update"] });
    open("/purchase-invoices?tab=not_paid&q=CM-8");
    expect(screen.queryByRole("button", { name: /Got it back/ })).toBeNull();
  });

  it("one check pays the ticked ones, what went back comes off it", async () => {
    open("/purchase-invoices?tab=not_paid");
    await userEvent.click(button("Pay McLane"));
    const dialog = within(await screen.findByRole("dialog", { name: "Pay McLane" }));
    expect(dialog.getByRole("button", { name: "Save, $1,150.00 paid" })).toBeEnabled();
    expect(dialog.getAllByText(/Sent back/)).toHaveLength(1); // of the three
    await userEvent.click(dialog.getByRole("checkbox", { name: /INV-7/ }));
    await userEvent.type(dialog.getByLabelText("Check number (optional)"), "1043");
    await userEvent.dblClick(dialog.getByRole("button", { name: "Save, $1,134.50 paid" }));
    await waitFor(() => expect(payInvoices).toHaveBeenCalledTimes(1));
    expect(payInvoices).toHaveBeenCalledWith({
      invoice_ids: [1, 8], paid_how: "check", check_number: "1043",
      paid_on: todayIso(), paid_from_register: false, total: 1134.5,
    });
    expect(await screen.findByText("2 invoices of McLane paid.")).toBeInTheDocument();
    expect(purchasesChanged).toHaveBeenCalledTimes(1); // the list is read anew
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(button("Undo"));
    await waitFor(() => expect(unpayInvoices).toHaveBeenCalledWith([1, 8]));
    await waitFor(() => expect(purchasesChanged).toHaveBeenCalledTimes(2));
  });

  it("cash asks which cash; no invoice or no day is no payment", async () => {
    open("/purchase-invoices?tab=not_paid");
    await userEvent.click(button("Pay McLane"));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Cash" }));
    await userEvent.selectOptions(dialog.getByLabelText(/^Which cash/), "Other cash");
    fireEvent.change(dialog.getByLabelText("Paid on"), { target: { value: "2026-1" } });
    expect(dialog.getByText("Pick the day.")).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: /^Save/ })).toBeDisabled();
    fireEvent.change(dialog.getByLabelText("Paid on"), { target: { value: "2026-10-06" } });
    for (const tick of dialog.getAllByRole("checkbox")) await userEvent.click(tick);
    expect(dialog.getByRole("button", { name: "Tick an invoice" })).toBeDisabled();
    // Nor by Enter in a box.
    expect(fireEvent.submit(dialog.getByLabelText("Paid on").closest("form")!)).toBe(false);
    expect(payInvoices).not.toHaveBeenCalled();
    await userEvent.click(dialog.getAllByRole("checkbox")[1]);
    await userEvent.click(dialog.getByRole("button", { name: "Save, $15.50 paid" }));
    await waitFor(() => expect(payInvoices).toHaveBeenCalledWith({
      invoice_ids: [7], paid_how: "cash", check_number: "",
      paid_on: "2026-10-06", paid_from_register: false, total: 15.5,
    }));
  });

  it("from the bank: no check number, and no cash of the register", async () => {
    open("/purchase-invoices?tab=not_paid");
    await userEvent.click(button("Pay McLane"));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.type(dialog.getByLabelText("Check number (optional)"), "1043");
    await userEvent.click(dialog.getByRole("button", { name: "Bank" }));
    await userEvent.click(dialog.getByRole("button", { name: /^Save/ }));
    await waitFor(() => expect(payInvoices).toHaveBeenCalledWith(expect.objectContaining({
      paid_how: "bank", check_number: "", paid_from_register: false,
    })));
  });

  it("says so when a vendor has more than fit in the popup", async () => {
    const user = userEvent.setup();
    const { unmount } = open("/purchase-invoices?tab=not_paid");
    await user.click(button("Pay McLane"));
    expect(await screen.findByRole("dialog")).not.toHaveTextContent("The first");
    unmount();
    unpaid.data!.total = 1240;
    open("/purchase-invoices?tab=not_paid");
    await user.click(button("Pay McLane"));
    expect(await screen.findByRole("dialog"))
      .toHaveTextContent("The first 3 of 1,240. Pay these, then the rest.");
  });

  it("a refused payment keeps the popup and says why", async () => {
    payInvoices.mockRejectedValue(new ApiError(409, "The month is closed.", null));
    open("/purchase-invoices?tab=not_paid");
    await userEvent.click(button("Pay McLane"));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: /^Save/ }));
    expect(await dialog.findByText("The month is closed.")).toBeInTheDocument();
    // Paid or corrected by somebody else: what it lists is read again.
    expect(refetch).toHaveBeenCalled();
    // Tried once more, and it goes; the old reason is gone meanwhile.
    let answer = () => {};
    payInvoices.mockReturnValue(new Promise<void>((done) => { answer = done; }));
    await userEvent.click(dialog.getByRole("button", { name: /^Save/ }));
    await waitFor(() => expect(payInvoices).toHaveBeenCalledTimes(2));
    // Not a second time while it is on its way.
    expect(dialog.getByRole("button", { name: /^Save/ })).toBeDisabled();
    expect(dialog.queryByText("The month is closed.")).toBeNull();
    answer();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    // A payment that cannot be taken back says why.
    unpayInvoices.mockRejectedValue(new ApiError(409, "Somebody changed it.", null));
    await userEvent.click(button("Undo"));
    expect(await screen.findByText("Somebody changed it.")).toBeInTheDocument();
  });

  it("deleting one says what stays: more of it when it is in the stock already", async () => {
    for (const [row, said] of [
      [OPEN, /and its lines\? This cannot/], [PAID, /Your stock and what its items cost stay/],
      [invoiceRow({ ...PAID, verified_at: null, was_verified: true }), /Your stock and what its items cost stay/],
    ] as const) {
      list.data!.rows = [row];
      signInAs({ also: ["purchases.delete"] });
      const { unmount } = open();
      await userEvent.click(screen.getByRole("button", { name: /^Delete/ }));
      expect(await screen.findByRole("dialog")).toHaveTextContent(said);
      unmount();
    }
  });

  it("a vendor who owes the store pays it, and is no part of what the store owes", async () => {
    const credit = { vendor_id: 4, vendor_name: "Frito", invoices: 1, total: -13.2, next_due: null };
    unpaid = { data: { rows: [invoiceRow({ id: 9, invoice_number: "CM-9", total: -13.2 })], total: 1 } };
    owed = { data: { rows: [MCLANE, credit], total: 1136.8 } };
    const { unmount } = open("/purchase-invoices?tab=not_paid");
    expect(screen.getByText(/You owe/, { selector: "p" })).toHaveTextContent("You owe $1,150.00");
    unmount();

    owed = { data: { rows: [credit], total: -13.2 } };
    open("/purchase-invoices?tab=not_paid");
    expect(screen.getByText(/Your vendors owe you/)).toHaveTextContent("Your vendors owe you $13.20.");
    expect(rowOf("Frito")).toHaveTextContent("They owe you");
    expect(button("Got it back: Frito").textContent).toBe("Got it back");
    await userEvent.click(button("Got it back: Frito"));
    const dialog = within(await screen.findByRole("dialog", { name: "Frito owes you" }));
    expect(dialog.getByRole("group", { name: "How did they pay you?" })).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Save, $13.20 received" }));
    await waitFor(() => expect(payInvoices).toHaveBeenCalledTimes(1));
  });

  it("says so when nothing is owed", () => {
    owed = { data: { rows: [], total: 0 } };
    open("/purchase-invoices?tab=not_paid");
    expect(screen.getByText("Nothing to pay")).toBeInTheDocument();
    expect(screen.queryByText(/You owe/, { selector: "p" })).toBeNull();
  });
});

describe("who may do what", () => {
  it("a reader reads and opens one: no Add, no Pay", async () => {
    signInAs({ role: "employee", permissions: ["purchases.read"] });
    const { unmount } = open();
    expect(screen.queryByRole("link", { name: "+ Add invoice" })).toBeNull();
    await userEvent.click(button("Open invoice McLane INV-100"));
    expect(await screen.findByText(/purchase-invoices\/1/)).toBeInTheDocument();
    unmount();
    list.data!.counts.to_verify = 1;
    const toVerify = open("/purchase-invoices?tab=to_verify");
    expect(screen.getByText("New goods go in the stock at Verify.")).toBeInTheDocument();
    expect(screen.queryByText(/Open one and check it/)).toBeNull();
    toVerify.unmount();
    open("/purchase-invoices?tab=not_paid");
    expect(screen.queryByRole("button", { name: /^Pay/ })).toBeNull();
  });

  it("Delete is its own box, and asks first", async () => {
    const { unmount } = open();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    unmount();
    signInAs({ also: ["purchases.delete"] });
    open();
    await userEvent.click(within(rowOf("INV-200")).getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete this invoice?" });
    // A verified one: neither its goods nor its costs go with it.
    expect(dialog).toHaveTextContent(
      "It will not count in the Retail P&L. Your stock and what its items cost stay as they are.",
    );
    expect(deleteInvoice).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteInvoice).toHaveBeenCalledWith(2));
    await waitFor(() => expect(purchasesChanged).toHaveBeenCalledTimes(1));
  });
});

it.each(["/purchase-invoices", "/purchase-invoices?tab=not_paid"])("reads in Spanish: %s", async (at) => {
  signInAs({ also: ["purchases.delete"] });
  setLanguage("es");
  open(at);
  expect(screen.getByRole("heading", { name: /Compras/ })).toBeInTheDocument();
  if (at.includes("not_paid")) {
    await userEvent.click(button("Mostrar las facturas de McLane"));
    await userEvent.click(button("Pagar a McLane"));
  } else {
    await userEvent.click(within(rowOf("INV-100")).getByRole("button", { name: "Eliminar" }));
  }
  await screen.findByRole("dialog");
  expect(englishLeftovers(document.body, ["inv."])).toEqual([]);
});
