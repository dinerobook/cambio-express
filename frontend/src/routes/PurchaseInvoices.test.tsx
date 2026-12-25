import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import PurchaseInvoices from "./PurchaseInvoices";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";
import type { InvoiceList, InvoiceRow } from "../api/catalog";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Vendor invoice log. Pinned: rows render with money via fmtMoney2,
// Mark paid / Reopen flip the status (paid carries a paid_on date),
// the add / row actions are hidden without purchases.update, and a
// failed load shows ErrorState with Retry.

const updateInvoice = vi.fn();
const deleteInvoice = vi.fn();
const refetch = vi.fn();
const invoicesHook = vi.fn();
let state: { data?: InvoiceList; isLoading: boolean; isError: boolean };

vi.mock("../api/catalog", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/catalog")>();
  return {
    ...real,
    useInvoices: (p: unknown) => { invoicesHook(p); return { ...state, refetch }; },
    useVendors: () => ({ data: { vendors: [{ id: 3, name: "McLane" }] } }),
    updateInvoice: (...a: unknown[]) => updateInvoice(...a),
    deleteInvoice: (...a: unknown[]) => deleteInvoice(...a),
  };
});

function inv(id: number, num: string, over: Partial<InvoiceRow> = {}): InvoiceRow {
  return {
    id, invoice_number: num, vendor_id: 3, vendor_name: "McLane",
    invoice_date: "2026-10-01", due_date: null, line_count: 4, notes: "",
    other: 0, paid_on: null, paid_from_register: false, status: "open", subtotal: 1200, tax: 34.5,
    total: 1234.5, ...over,
  };
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/purchase-invoices"]}>
          <Routes>
            <Route path="/purchase-invoices" element={<PurchaseInvoices />} />
            <Route path="/purchase-invoices/:id" element={<p>invoice form</p>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

const rowOf = (num: string) => screen.getByText(num).closest("tr")!;

describe("PurchaseInvoices", () => {
  beforeEach(() => {
    updateInvoice.mockReset();
    updateInvoice.mockResolvedValue({});
    deleteInvoice.mockReset();
    deleteInvoice.mockResolvedValue({});
    refetch.mockReset();
    invoicesHook.mockReset();
    localStorage.removeItem("db.page_size.purchase-invoices");
    setCurrentIdentity(TEST_ADMIN);
    state = {
      data: {
        rows: [inv(1, "INV-100"), inv(2, "INV-200", { status: "paid", paid_on: "2026-10-05" })],
        total: 2, page: 1, total_pages: 1,
      },
      isLoading: false, isError: false,
    };
  });

  it("lists invoices with money and status", () => {
    renderPage();
    const open = rowOf("INV-100");
    expect(open).toHaveTextContent("$1,234.50");
    expect(within(open).getByText("Open")).toBeInTheDocument();
    expect(within(rowOf("INV-200")).getByText("Paid Oct 5, 2026")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "+ Add invoice" })).toBeInTheDocument();
  });

  it("asks the day and whether the register paid it, then marks it paid", async () => {
    renderPage();
    await userEvent.click(within(rowOf("INV-100")).getByRole("button", { name: "Mark paid" }));
    const dialog = await screen.findByRole("dialog");
    expect(updateInvoice).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("checkbox"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark paid" }));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledWith(1, {
      status: "paid", paid_on: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
      paid_from_register: true,
    }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("reopens a paid invoice", async () => {
    renderPage();
    await userEvent.click(within(rowOf("INV-200")).getByRole("button", { name: "Reopen" }));
    await waitFor(() => expect(updateInvoice).toHaveBeenCalledWith(2, { status: "open" }));
  });

  it("keeps the popup open and says why a payment was refused", async () => {
    updateInvoice.mockRejectedValue(new ApiError(409, "Invoice is locked.", null));
    renderPage();
    await userEvent.click(within(rowOf("INV-100")).getByRole("button", { name: "Mark paid" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark paid" }));
    expect(await within(dialog).findByText("Invoice is locked.")).toBeInTheDocument();
  });

  it("opens the edit form from Edit", async () => {
    renderPage();
    await userEvent.click(rowOf("INV-100"));
    expect(await screen.findByText("invoice form")).toBeInTheDocument();
  });

  it("hides Add and the row actions without purchases.update", () => {
    setCurrentIdentity({ ...TEST_ADMIN, role: "employee", permissions: ["purchases.read"] });
    renderPage();
    expect(screen.queryByRole("link", { name: "+ Add invoice" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark paid" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Actions" })).not.toBeInTheDocument();
  });

  it("offers Delete to purchases.delete only, the right the server asks", () => {
    // Neither the price book's boxes nor Purchases Edit deletes here.
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["purchases.read", "purchases.update", "catalog.read", "catalog.update", "catalog.delete"],
    });
    const { unmount } = renderPage();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    unmount();
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["purchases.read", "purchases.delete"],
    });
    renderPage();
    const row = within(rowOf("INV-100"));
    expect(row.getByRole("button", { name: "Delete" })).toBeInTheDocument();
    expect(row.queryByRole("button", { name: "Mark paid" })).not.toBeInTheDocument();
  });

  it("shows the empty state", () => {
    state = { data: { rows: [], total: 0, page: 1, total_pages: 0 }, isLoading: false, isError: false };
    renderPage();
    expect(screen.getByText("No invoices yet")).toBeInTheDocument();
  });

  it("shows ErrorState with a working Retry", async () => {
    state = { isLoading: false, isError: true };
    renderPage();
    expect(screen.getByRole("alert")).toHaveTextContent("Could not load invoices.");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  // Deleting drops the invoice and its lines, so it goes through a confirm.
  it("asks for confirmation before deleting an invoice", async () => {
    signInAs({ also: ["purchases.delete"] });
    renderPage();
    await userEvent.click(within(rowOf("INV-100")).getByRole("button", { name: "Delete" }));
    expect(deleteInvoice).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteInvoice).toHaveBeenCalledWith(1));
  });

  it("asks for newest invoices first, 50 a page, and sorts by a header", async () => {
    renderPage();
    expect(invoicesHook).toHaveBeenLastCalledWith(expect.objectContaining({
      sort: "date", dir: "desc", page: 1, perPage: 50,
    }));
    await userEvent.click(screen.getByRole("button", { name: /^Total/ }));
    expect(invoicesHook).toHaveBeenLastCalledWith(
      expect.objectContaining({ sort: "total", dir: "desc", page: 1 }),
    );
  });

  it("pages a long log with the shared pager", async () => {
    state.data = { ...state.data!, total: 140, total_pages: 3 };
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(invoicesHook).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2 }));
    await userEvent.selectOptions(screen.getByLabelText("Rows per page"), "25");
    expect(invoicesHook).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, perPage: 25 }));
  });

  it("opens an invoice by its row, from the keyboard too", async () => {
    renderPage();
    screen.getByRole("button", { name: "Open invoice INV-200" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByText("invoice form")).toBeInTheDocument();
  });

  it("a reader's rows do not open the edit form", () => {
    setCurrentIdentity({ ...TEST_ADMIN, role: "employee", permissions: ["purchases.read"] });
    renderPage();
    expect(screen.queryByRole("button", { name: "Open invoice INV-100" })).not.toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    signInAs({ also: ["purchases.delete"] });
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: /Compras/ })).toBeInTheDocument();
    expect(rowOf("INV-100")).toHaveTextContent("Abierta");
    expect(rowOf("INV-200")).toHaveTextContent(/Pagada/);
    expect(screen.getByRole("columnheader", { name: /^# de factura/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Proveedor/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Fecha/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Vence/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Líneas/ })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["inv."])).toEqual([]);
    await userEvent.click(within(rowOf("INV-100")).getByRole("button", { name: "Eliminar" }));
    const dialog = await screen.findByRole("dialog", { name: "¿Eliminar esta factura?" });
    expect(dialog).toHaveTextContent("¿Eliminar la factura INV-100 y sus líneas?");
  });
});
