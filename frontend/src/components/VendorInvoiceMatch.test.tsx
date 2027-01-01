import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AnswerCell, NextStep, RowPanel } from "./ReconcileParts";
import { VendorInvoiceModal } from "./VendorInvoiceMatch";
import { ToastProvider } from "./ui";
import { purchasesChanged } from "../api/catalog";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import type { BankTransactionRow, VendorInvoiceRef, VendorPayment } from "../api/bankSync";

// The bank row that paid a vendor's invoice (owner, 2026-12-31): asked
// on the row, in place of "Ignore" (Catalog SCENARIOS "The bank row that
// paid it"). What fits is the server's to say; here is who is asked what.

const api = {
  joinVendorInvoices: vi.fn(), rejectVendorInvoices: vi.fn(), uncategorizeTransaction: vi.fn(),
};
const CATEGORIES = { groups: [{ label: "Retail", options: [{ slug: "rec_1", label: "Rent" }] }] };
const payments = vi.fn();
const toPick = vi.fn();
const vendors = vi.fn();
const features = vi.fn<() => string[]>();

vi.mock("../api/account", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/account")>()),
  useSessionStatus: () => ({ data: { features: features() } }),
}));
vi.mock("../api/bankSync", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/bankSync")>()),
  joinVendorInvoices: (...a: unknown[]) => api.joinVendorInvoices(...a),
  rejectVendorInvoices: (...a: unknown[]) => api.rejectVendorInvoices(...a),
  uncategorizeTransaction: (...a: unknown[]) => api.uncategorizeTransaction(...a),
  useBankCategories: () => ({ data: CATEGORIES }),
  useVendorPayments: () => payments(),
  useVendorInvoicesToPick: (...a: unknown[]) => toPick(...a),
}));
vi.mock("../api/catalog", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/catalog")>()),
  useVendors: () => vendors(),
}));
vi.mock("./BankCategoryCell", () => ({ BankCategoryCell: () => <span>category picker</span> }));
vi.mock("../routes/BankMatching", () => ({ BooksCell: () => <span>books cell</span> }));

const invoice = (id: number, total: number, over: Partial<VendorInvoiceRef> = {}): VendorInvoiceRef => ({
  id, invoice_number: String(4400 + id), invoice_date: "2026-11-10", total,
  status: "open", paid_how: "", check_number: "", ...over,
} as VendorInvoiceRef);
const pays = (...invoices: VendorInvoiceRef[]): VendorPayment => ({
  vendor_id: 3, vendor_name: "Frio Distributing", same_check: false, invoices,
  total: invoices.reduce((sum, inv) => sum + inv.total, 0),
} as VendorPayment);
const ONE = pays(invoice(17, 500));
const COKE = { ...pays(invoice(18, 500, { status: "paid", paid_how: "check" })), vendor_id: 4, vendor_name: "Coca-Cola" };

function row(over: Partial<BankTransactionRow> = {}): BankTransactionRow {
  return {
    id: 7, posted_at: "2026-11-13T10:00:00", bank_date: "2026-11-13", description: "CHECK 1042",
    account_id: 1, account_label: "Bank", category_slug: "", amount: -500, amount_cents: -50_000,
    booked_on: null, answer: "to_review", review_reason: "vendor_invoice",
    vendor_payment: ONE, vendor_choices: 1, ...over,
  } as BankTransactionRow;
}
const plain = (over: Partial<BankTransactionRow> = {}) => row({
  review_reason: "no_rule", vendor_payment: null, vendor_choices: 0, ...over,
});

let qc: QueryClient;
const page = (ui: React.ReactNode) => (
  <QueryClientProvider client={qc}>
    <ToastProvider><MemoryRouter>{ui}</MemoryRouter></ToastProvider>
  </QueryClientProvider>
);
const wrap = (ui: React.ReactNode) => render(page(ui));
const without = (...drop: string[]) => setCurrentIdentity({
  ...TEST_ADMIN, permissions: TEST_ADMIN.permissions.filter((p) => !drop.includes(p)),
});
const found = (data: unknown, over = {}) => ({
  data, isLoading: false, isError: false, error: null, refetch: vi.fn(),
  isFetchedAfterMount: true, ...over,
});
const step = (r: BankTransactionRow) => (
  <NextStep
    row={r} groups={[]} labels={new Map()} bookable={new Set()}
    smallCents={500} onChanged={() => {}} onMakeRule={() => {}}
  />
);
const button = (name: string) => screen.getByRole("button", { name });
/** The page's list, read a second time only once `until` is done. */
function List({ until }: { until: Promise<unknown> }) {
  const reads = useRef(0);
  const { data } = useQuery({
    queryKey: ["bank", "transactions"],
    queryFn: async () => {
      reads.current += 1;
      if (reads.current > 1) await until;
      return reads.current;
    },
  });
  return <p>list read {data}</p>;
}
/** A row somebody else answered: gone once the list is read again. */
function Leaves({ children }: { children: React.ReactNode }) {
  const reads = useRef(0);
  const { data } = useQuery({
    queryKey: ["bank", "transactions"],
    queryFn: () => { reads.current += 1; return reads.current; },
  });
  return data === 1 ? children : null;
}
const FIND = "Find the vendor's invoice";

beforeEach(() => {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  setCurrentIdentity(TEST_ADMIN);
  features.mockReturnValue(["module_price_book"]);
  Object.values(api).forEach((f) => f.mockReset().mockResolvedValue({}));
  payments.mockReturnValue(found({ joined: null, choices: [] }));
  vendors.mockReturnValue(found({ vendors: [{ id: 3, name: "Frio Distributing" }, { id: 4, name: "Coca-Cola" }] }));
  toPick.mockReset().mockReturnValue(found({
    invoices: [invoice(1, 300), invoice(2, 250, { status: "paid", paid_how: "check", check_number: "1042" }), invoice(3, -50)],
    total: 3,
  }));
});
afterEach(() => setLanguage("en"));

describe("the question on the row", () => {
  it("one invoice fits: Yes joins it, and Undo is on the message", async () => {
    wrap(step(row()));
    expect(screen.getByText("Did this pay invoice 4417 of Frio Distributing?")).toBeInTheDocument();
    expect(screen.queryByText("category picker")).not.toBeInTheDocument();
    await userEvent.click(button("Yes, this invoice"));
    expect(api.joinVendorInvoices).toHaveBeenCalledWith(7, [17]);
    expect(await screen.findByText("Done. Invoice 4417 is paid.")).toBeInTheDocument();
    await userEvent.click(button("Undo"));
    expect(api.uncategorizeTransaction).toHaveBeenCalledWith(7);
    expect(await screen.findByText("Undone. The invoice is as it was before, and the bank transaction is in Needs you.")).toBeInTheDocument();
  });

  it("one check for several invoices is one question", async () => {
    wrap(step(row({ vendor_payment: pays(invoice(1, 300), invoice(2, 250), invoice(3, -50)) })));
    expect(screen.getByText("Did this pay invoices 4401, 4402, 4403 of Frio Distributing?")).toBeInTheDocument();
    await userEvent.click(button("Yes, these 3 invoices"));
    expect(api.joinVendorInvoices).toHaveBeenCalledWith(7, [1, 2, 3]);
    expect(await screen.findByText("Done. 3 invoices are paid.")).toBeInTheDocument();
    await userEvent.click(button("Undo"));
    expect(await screen.findByText("Undone. The invoices are as they were before, and the bank transaction is in Needs you.")).toBeInTheDocument();
  });

  it("money that came in is asked about as money back", async () => {
    wrap(step(row({ amount: 50, amount_cents: 5_000, vendor_payment: pays(invoice(3, -50)) })));
    expect(screen.getByText("Is this Frio Distributing's money back for invoice 4403?")).toBeInTheDocument();
    await userEvent.click(button("Yes, this invoice"));
    expect(await screen.findByText(
      "Done. This is the money back for invoice 4403.")).toBeInTheDocument();
  });

  it("No is remembered by the server, and has nothing to undo", async () => {
    wrap(step(row()));
    await userEvent.click(button("No, something else"));
    expect(api.rejectVendorInvoices).toHaveBeenCalledWith(7);
    expect(await screen.findByText("Got it, not that invoice.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
  });

  it("No, and a rule that waited took the row: says where it went", async () => {
    api.rejectVendorInvoices.mockResolvedValue({ transaction: { category_slug: "rec_1" } });
    wrap(step(row()));
    await userEvent.click(button("No, something else"));
    expect(await screen.findByText("Got it. The bank transaction is on Rent now.")).toBeInTheDocument();
  });

  it("a second click while the first is on its way saves once", async () => {
    let answer: (v: unknown) => void = () => {};
    api.joinVendorInvoices.mockReturnValue(new Promise((ok) => { answer = ok; }));
    wrap(step(row()));
    const yes = button("Yes, this invoice");
    await userEvent.dblClick(yes);
    await userEvent.click(button("No, something else"));
    expect(api.joinVendorInvoices).toHaveBeenCalledTimes(1);
    expect(api.rejectVendorInvoices).not.toHaveBeenCalled();
    answer({});
    expect(await screen.findByText(/^Done\./)).toBeInTheDocument();
  });

  it("stays shut until the list is read again, so nobody answers twice", async () => {
    let read: (v: unknown) => void = () => {};
    wrap(<><List until={new Promise((ok) => { read = ok; })} />{step(row())}</>);
    await screen.findByText("list read 1");
    await userEvent.click(button("Yes, this invoice"));
    expect(await screen.findByText(/^Done\./)).toBeInTheDocument();
    expect(button("No, something else")).toBeDisabled();
    read({});
    await waitFor(() => expect(button("No, something else")).toBeEnabled());
  });

  it("refused: the reason is still there when the row leaves the list", async () => {
    api.joinVendorInvoices.mockRejectedValue(
      new ApiError(409, 'Invoice "4417" has its bank transaction already.', null));
    wrap(<Leaves><>{step(row())}</></Leaves>);
    await userEvent.click(await screen.findByRole("button", { name: "Yes, this invoice" }));
    expect(await screen.findByText('Invoice "4417" has its bank transaction already.')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText(/^Did this pay/)).not.toBeInTheDocument());
    expect(screen.getByText('Invoice "4417" has its bank transaction already.')).toBeInTheDocument();
  });

  it("several fit: see them, and pick the one", async () => {
    payments.mockReturnValue(found({ joined: null, choices: [{ ...ONE, same_check: true }, COKE] }));
    wrap(step(row({ vendor_choices: 2 })));
    expect(screen.getByText("More than one vendor invoice fits this amount.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Yes/ })).not.toBeInTheDocument();
    await userEvent.click(button("Which invoice is it?"));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("CHECK 1042")).toBeInTheDocument();
    const rows = within(dialog).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent(/Frio Distributing: 4417.*Same check number.*Nov 10, 2026 · Not paid yet · \$500\.00/);
    expect(rows[1]).toHaveTextContent(/Coca-Cola: 4418.*Nov 10, 2026 · Check · \$500\.00/);
    await userEvent.click(within(rows[1]).getByRole("button", { name: "Yes, this invoice" }));
    expect(api.joinVendorInvoices).toHaveBeenCalledWith(7, [18]);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

describe("who is asked", () => {
  it("nothing fits: money out has the picker and a way to the invoice", () => {
    wrap(step(plain()));
    expect(screen.getByText("category picker")).toBeInTheDocument();
    expect(button(FIND)).toBeInTheDocument();
  });

  it("money in is not asked on the row; its opened row has the way", () => {
    wrap(<>{step(plain({ amount: 50, amount_cents: 5_000 }))}</>);
    expect(screen.queryByRole("button", { name: FIND })).not.toBeInTheDocument();
    wrap(<RowPanel row={plain({ amount: 50, amount_cents: 5_000 })} matching={false} />);
    expect(button(FIND)).toBeInTheDocument();
  });

  it("an ACH pull is nobody's invoice", () => {
    const pull = plain({
      review_reason: "ach_amount_off",
      ach_pull: {
        schedule_id: 3, company: "Intermex", stream: "transfers", scheduled_on: "2026-11-09",
        state: "review", expected_cents: 120_000, days: [],
      },
    } as unknown as Partial<BankTransactionRow>);
    wrap(<>{step(pull)}<RowPanel row={pull} matching={false} /></>);
    expect(screen.queryByRole("button", { name: FIND })).not.toBeInTheDocument();
  });

  it.each([
    ["Purchases is switched off", () => features.mockReturnValue(["module_money_services"])],
    ["who may not look at Purchases", () => without("purchases.read")],
    ["who may not change Purchases", () => without("purchases.update")],
    ["who may only look at the bank", () => without("bank_sync.update")],
  ])("%s: no button, also not on a row that fits", (_who, set) => {
    set();
    wrap(<>{step(plain())}{step(row())}<RowPanel row={plain({ answer: "tag" })} matching={false} /></>);
    expect(screen.queryByRole("button", { name: /invoice|something else/i })).not.toBeInTheDocument();
  });

  it("who may not change Purchases says what else it was, or leaves it", () => {
    without("purchases.update");
    wrap(step(row()));
    expect(screen.getByText("Did this pay invoice 4417 of Frio Distributing?")).toBeInTheDocument();
    expect(screen.getByText(/^If yes, someone who can change Purchases answers it\./)).toBeInTheDocument();
    expect(screen.getByText("category picker")).toBeInTheDocument();
  });

  it("who may only look is not told what to do", () => {
    without("bank_sync.update");
    wrap(step(row()));
    expect(screen.queryByText(/^If yes, someone/)).not.toBeInTheDocument();
  });
});

describe("ticking a vendor's invoices", () => {
  const open = async (over: Partial<BankTransactionRow> = {}) => {
    wrap(step(plain(over)));
    await userEvent.click(button(FIND));
    return screen.getByRole("dialog");
  };
  const pick = (name: string) => userEvent.selectOptions(screen.getByLabelText(/^Vendor/), name);

  it("until they come to the bank's amount, what was sent back taken off", async () => {
    const dialog = await open();
    expect(toPick).toHaveBeenLastCalledWith(7, null);
    expect(within(dialog).getByRole("button", { name: "Tick an invoice" })).toBeDisabled();
    await pick("Frio Distributing");
    expect(toPick).toHaveBeenLastCalledWith(7, 3);
    const ticks = within(dialog).getAllByRole("checkbox");
    expect(within(dialog).getByText(/Check 1042/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Sent back/)).toBeInTheDocument();
    await userEvent.click(ticks[0]);
    expect(within(dialog).getByText("$200.00 more to tick")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Yes, this invoice" })).toBeDisabled();
    await userEvent.click(ticks[1]);
    expect(within(dialog).getByText("$50.00 too much")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Yes, these 2 invoices" })).toBeDisabled();
    await userEvent.click(ticks[2]);
    expect(within(dialog).getByText("$500.00 of $500.00")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, these 3 invoices" }));
    expect(api.joinVendorInvoices).toHaveBeenCalledWith(7, [1, 2, 3]);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("money that came back is a paper sent back", async () => {
    toPick.mockReturnValue(found({ invoices: [invoice(3, -50), invoice(4, -20)] }));
    wrap(<RowPanel row={plain({ amount: 50, amount_cents: 5_000 })} matching={false} />);
    await userEvent.click(button(FIND));
    await pick("Frio Distributing");
    const ticks = screen.getAllByRole("checkbox");
    await userEvent.click(ticks[1]);
    expect(screen.getByText("$30.00 more to tick")).toBeInTheDocument();
    await userEvent.click(ticks[1]);
    await userEvent.click(ticks[0]);
    await userEvent.click(button("Yes, this invoice"));
    expect(api.joinVendorInvoices).toHaveBeenCalledWith(7, [3]);
  });

  it("another vendor starts with nothing ticked; the same list read again keeps the ticks", async () => {
    const dialog = await open();
    await pick("Frio Distributing");
    await userEvent.click(within(dialog).getAllByRole("checkbox")[0]);
    // Somebody enters one and deletes another meanwhile: the ticks stay
    // on their invoices, and one that is gone counts no more.
    toPick.mockReturnValue(found({ invoices: [invoice(9, 10), invoice(1, 300)] }));
    await userEvent.click(within(dialog).getAllByRole("checkbox")[1]);
    const [added, kept] = within(dialog).getAllByRole("checkbox");
    expect(added).not.toBeChecked();
    expect(kept).toBeChecked();
    expect(within(dialog).getByText("$300.00 of $500.00")).toBeInTheDocument();
    await pick("Coca-Cola");
    for (const box of within(dialog).getAllByRole("checkbox")) expect(box).not.toBeChecked();
  });

  it("when something starts to fit meanwhile, what was ticked stays", async () => {
    const { rerender } = wrap(step(plain()));
    await userEvent.click(button(FIND));
    await pick("Frio Distributing");
    await userEvent.click(screen.getAllByRole("checkbox")[0]);
    payments.mockReturnValue(found({ joined: null, choices: [ONE] }));
    rerender(page(step(plain())));
    expect(screen.getAllByRole("checkbox")[0]).toBeChecked();
    expect(screen.getByText("$300.00 of $500.00")).toBeInTheDocument();
  });

  it("says so when the vendor has more of them than are listed", async () => {
    toPick.mockReturnValue(found({ invoices: [invoice(1, 300)], total: 240 }));
    const dialog = await open();
    await pick("Frio Distributing");
    expect(within(dialog).getByText("The 1 nearest to the bank's day, of 240.")).toBeInTheDocument();
  });

  it("opens on the vendor, and Cancel gives the cursor back to the button", async () => {
    const dialog = await open();
    expect(within(dialog).getByLabelText(/^Vendor/)).toHaveFocus();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(button(FIND)).toHaveFocus());
  });

  it("refused: says why and keeps what was ticked", async () => {
    api.joinVendorInvoices.mockRejectedValue(new ApiError(409, "Pick the invoices of one vendor.", null));
    const dialog = await open({ amount: -300, amount_cents: -30_000 });
    await pick("Frio Distributing");
    await userEvent.click(within(dialog).getAllByRole("checkbox")[0]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, this invoice" }));
    expect(await within(dialog).findByText("Pick the invoices of one vendor.")).toBeInTheDocument();
    expect(within(dialog).getAllByRole("checkbox")[0]).toBeChecked();
  });

  it("no invoice of the vendor, or none at all: the next step is a button", async () => {
    toPick.mockReturnValue(found({ invoices: [] }));
    const dialog = await open();
    await pick("Coca-Cola");
    expect(within(dialog).getByText("No invoice of this vendor to pick.")).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: /Add invoice/ }))
      .toHaveAttribute("href", "/purchase-invoices/new");
  });

  it("a store with no invoice yet is told so, with no vendor to pick", async () => {
    vendors.mockReturnValue(found({ vendors: [] }));
    const dialog = await open();
    expect(within(dialog).queryByLabelText(/^Vendor/)).not.toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: /Add invoice/ })).toBeInTheDocument();
  });

  it("the only vendor is picked already", async () => {
    vendors.mockReturnValue(found({ vendors: [{ id: 4, name: "Coca-Cola" }] }));
    await open();
    expect(toPick).toHaveBeenLastCalledWith(7, 4);
  });
});

describe("Which invoice is it?", () => {
  const open = (onClose = vi.fn()) => {
    payments.mockReturnValue(found({ joined: null, choices: [ONE, pays(invoice(19, 500))] }));
    wrap(<VendorInvoiceModal row={row()} onClose={onClose} />);
    return onClose;
  };

  it("None of these is the No", async () => {
    const onClose = open();
    await userEvent.click(button("None of these"));
    expect(api.rejectVendorInvoices).toHaveBeenCalledWith(7);
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("Another invoice opens the list, on the vendor they are all of", async () => {
    open();
    const dialog = screen.getByRole("dialog");
    await userEvent.click(button("Another invoice"));
    // The same popup: it does not blink, and the cursor is in it.
    expect(screen.getByRole("dialog")).toBe(dialog);
    expect(screen.getByLabelText(/^Vendor/)).toHaveValue("3");
    expect(screen.getByLabelText(/^Vendor/)).toHaveFocus();
    expect(screen.getAllByRole("checkbox")).toHaveLength(3);
  });

  it("an old answer is not shown: it waits for the new one", () => {
    payments.mockReturnValue(found({ joined: null, choices: [ONE] }, { isFetchedAfterMount: false }));
    wrap(<VendorInvoiceModal row={row()} onClose={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Yes, this invoice" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "None of these" })).not.toBeInTheDocument();
  });

  it("Cancel saves nothing", async () => {
    const onClose = open();
    await userEvent.click(button("Cancel"));
    expect(onClose).toHaveBeenCalled();
    expect(api.rejectVendorInvoices).not.toHaveBeenCalled();
  });

  it("stays open with the reason when it is refused", async () => {
    api.joinVendorInvoices.mockRejectedValue(new ApiError(409, "The bank cancelled this transaction.", null));
    const onClose = open();
    await userEvent.click(screen.getAllByRole("button", { name: "Yes, this invoice" })[0]);
    expect(await screen.findByText("The bank cancelled this transaction.")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("refused: what fits is asked again at once, the page behind it on closing", async () => {
    // The row would leave the page, and the popup with its reason.
    const stale = (key: unknown[]) => qc.getQueryState(key)?.isInvalidated;
    qc.setQueryData(["bank", "transactions"], {});
    qc.setQueryData(["bank", "vendor-invoices", 1, 7], {});
    api.joinVendorInvoices.mockRejectedValue(new ApiError(409, "The bank cancelled this transaction.", null));
    open();
    await userEvent.click(screen.getAllByRole("button", { name: "Yes, this invoice" })[0]);
    await screen.findByText("The bank cancelled this transaction.");
    expect([stale(["bank", "vendor-invoices", 1, 7]), stale(["bank", "transactions"])]).toEqual([true, false]);
    await userEvent.click(button("Cancel"));
    expect(stale(["bank", "transactions"])).toBe(true);
  });

  it.each(["payments", "vendors", "invoices"])("offers a retry when the %s fail to load", async (what) => {
    const refetch = vi.fn();
    const failed = found(undefined, { isError: true, error: new ApiError(500, "boom", null), refetch });
    ({ payments, vendors, invoices: toPick })[what]!.mockReturnValue(failed);
    wrap(<VendorInvoiceModal row={plain()} onClose={vi.fn()} />);
    await userEvent.click(button("Retry"));
    expect(refetch).toHaveBeenCalled();
  });
});

describe("a joined row", () => {
  const joined = (over: Partial<BankTransactionRow> = {}) => row({
    answer: "vendor_invoice", review_reason: "", category_slug: "vendor_invoice", vendor_choices: 0,
    vendor_payment: pays(...[1, 2, 3, 4, 5].map((id) => invoice(id, 100, {
      status: "paid", paid_how: "check", check_number: "1042",
    }))), ...over,
  });

  it("says whose it is, and how many more there are", () => {
    wrap(<AnswerCell row={joined()} />);
    expect(screen.getByText("Vendor invoice")).toBeInTheDocument();
    expect(screen.getByText("Frio Distributing: 4401, 4402, 4403 + 2")).toBeInTheDocument();
  });

  it("opened: each invoice once, with its link, and Undo", async () => {
    wrap(<RowPanel row={joined()} matching />);
    for (const n of [1, 2, 3, 4, 5]) {
      expect(screen.getByRole("link", { name: `440${n}` })).toHaveAttribute("href", `/purchase-invoices/${n}`);
    }
    expect(screen.getAllByText(/4401/)).toHaveLength(1);
    expect(screen.getByText("5 invoices · Check 1042 · $500.00")).toBeInTheDocument();
    expect(screen.queryByText("books cell")).not.toBeInTheDocument();
    await userEvent.click(button("Undo"));
    expect(api.uncategorizeTransaction).toHaveBeenCalledWith(7);
  });

  it("several that fit are not one: the opened row names none, and asks once", () => {
    wrap(<RowPanel row={row({ vendor_choices: 2 })} matching={false} />);
    expect(screen.getAllByText("More than one vendor invoice fits this amount.")).toHaveLength(1);
    expect(screen.queryByText("4417")).not.toBeInTheDocument();
  });

  it("no Undo for who may not change the invoice", () => {
    without("purchases.update");
    wrap(<RowPanel row={joined()} matching />);
    expect(screen.getByText("4401")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
  });
});

describe("what is read again", () => {
  const stale = (key: unknown[]) => qc.getQueryState(key)?.isInvalidated;

  it("an answer: the bank, the invoices, and the invoice somebody had open", async () => {
    for (const key of [["bank", "x"], ["catalog", "invoices"], ["catalog", "invoice", 17]]) qc.setQueryData(key, {});
    wrap(step(row()));
    await userEvent.click(button("Yes, this invoice"));
    await waitFor(() => expect(stale(["catalog", "invoice", 17])).toBe(true));
    expect([stale(["bank", "x"]), stale(["catalog", "invoices"])]).toEqual([true, true]);
  });

  it("an invoice saved: Reconcile, which asks about it then", () => {
    qc.setQueryData(["bank", "transactions"], {});
    purchasesChanged(qc);
    expect(stale(["bank", "transactions"])).toBe(true);
  });
});

it("reads in Spanish", async () => {
  setLanguage("es");
  payments.mockReturnValue(found({ joined: null, choices: [ONE, COKE] }));
  wrap(<>
    {step(row())}{step(row({ id: 8, vendor_choices: 2 }))}{step(plain())}
    <RowPanel row={row({ answer: "vendor_invoice", review_reason: "" })} matching />
    <VendorInvoiceModal row={row()} onClose={vi.fn()} />
  </>);
  const keys = ["vendorPaid.", "reconcile.", "match.", "inv."];
  expect(englishLeftovers(document.body, keys)).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Otra factura" }));
  expect(englishLeftovers(document.body, keys)).toEqual([]);
});
