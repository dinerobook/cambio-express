import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import PriceBook from "./PriceBook";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Price book items tab. Pinned here:
//   - Money on the item form is typed into <MoneyInput>s and reaches
//     the API as the same numbers the old number inputs sent.
//   - Editing an item prefills its money and sends it back unchanged.
//   - A refused save shows the server's reason; a failed load offers
//     Retry.
//   - Someone who can only look items up gets no add / edit controls.
//   - A scanned code fills the empty name / size from the shared
//     catalog (Enter from a scanner never submits), and a code the
//     store already sells offers to open that item instead.

//   - Saves confirm with a toast; the register export is a kit
//     download link.
//   - Vendors is a <DataTable>: the row opens the vendor.
//   - An item or a vendor is deleted, never switched off: Delete needs
//     catalog.delete, off by default, and asks first.

const useItems = vi.fn();
const useVendors = vi.fn();
const createItem = vi.fn();
const updateItem = vi.fn();
const updateVendor = vi.fn();
const deleteItem = vi.fn();
const deleteVendor = vi.fn();
const lookupScanCode = vi.fn();

vi.mock("../api/catalog", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/catalog")>();
  return {
    ...real,
    useItems: (...a: unknown[]) => useItems(...a),
    useVendors: (...a: unknown[]) => useVendors(...a),
    createItem: (...a: unknown[]) => createItem(...a),
    updateItem: (...a: unknown[]) => updateItem(...a),
    updateVendor: (...a: unknown[]) => updateVendor(...a),
    deleteItem: (...a: unknown[]) => deleteItem(...a),
    deleteVendor: (...a: unknown[]) => deleteVendor(...a),
    lookupScanCode: (...a: unknown[]) => lookupScanCode(...a),
  };
});

const VENDOR = {
  id: 4, name: "Frito-Lay", contact_name: "Ana", phone: "555-0100",
  email: "", account_number: "FL-77", notes: "",
  item_count: 12,
};

vi.mock("../api/dayclose", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/dayclose")>();
  return {
    ...real,
    useDepartments: () => ({ data: { departments: [] }, isLoading: false }),
  };
});

const ITEM = {
  id: 9, pos_code: "012345678905", pos_code_format: "upc",
  name: "Cola 12oz", department_id: null, department_name: "",
  vendor_id: null, vendor_name: "", price: 1.99, cost: 0.85,
  is_taxable: true, is_ebt: false, item_number: "",
  size: "12oz", case_size: 24, case_cost: 20.4, case_discount: null,
  source: "manual", product_id: 3,
};

function lookup(over: Record<string, unknown> = {}) {
  return {
    code: "049000006346", kind: "gtin", gtin: "00049000006346", note: "",
    item: null, product: null, ...over,
  };
}

function listOf(rows: unknown[]) {
  return {
    data: { rows, total: rows.length, page: 1, total_pages: 1 },
    isLoading: false, isError: false, refetch: vi.fn(),
  };
}

function renderPage(at = "/price-book") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[at]}>
          <PriceBook />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

/** <MoneyInput> wraps its own label, prefix and hint in one <label>,
 *  so match the label by how it starts. */
function money(label: string) {
  return screen.getByLabelText(new RegExp(`^${label}`));
}

describe("PriceBook", () => {
  beforeEach(() => {
    useItems.mockReset();
    localStorage.removeItem("db.page_size.price-book");
    setCurrentIdentity(TEST_ADMIN);
    useItems.mockReturnValue(listOf([ITEM]));
    createItem.mockReset();
    createItem.mockResolvedValue({ item: ITEM });
    updateItem.mockReset();
    updateItem.mockResolvedValue({ item: ITEM });
    lookupScanCode.mockReset();
    lookupScanCode.mockResolvedValue(lookup());
    useVendors.mockReset();
    useVendors.mockReturnValue({
      data: { vendors: [] }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    updateVendor.mockReset();
    updateVendor.mockResolvedValue({ vendor: VENDOR });
    deleteItem.mockReset().mockResolvedValue({ ok: true });
    deleteVendor.mockReset().mockResolvedValue({ ok: true });
  });

  it("toasts a saved item", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "Edit Cola 12oz" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Cola 12oz saved.")).toBeInTheDocument();
  });

  it("switches nothing off, and offers no Delete until the box is given", async () => {
    useVendors.mockReturnValue({
      data: { vendors: [VENDOR] }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage();
    for (const tab of ["Items", "Vendors"]) {
      await userEvent.click(screen.getByRole("tab", { name: tab }));
      expect(screen.queryByRole("checkbox", { name: "Show inactive" })).toBeNull();
      expect(screen.queryByRole("columnheader", { name: "Status" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    }
  });

  it("deletes an item after asking", async () => {
    signInAs({ also: ["catalog.delete"] });
    renderPage();
    const row = within(screen.getByText("Cola 12oz").closest("tr")!);
    await userEvent.click(row.getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Delete Cola 12oz?" }));
    expect(dialog.getByText(/Past sales and invoices keep their figures/)).toBeInTheDocument();
    expect(deleteItem).not.toHaveBeenCalled();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteItem).toHaveBeenCalledWith(ITEM.id));
    expect(await screen.findByText("Cola 12oz deleted.")).toBeInTheDocument();
  });

  it("deletes a vendor after asking, and says a refusal in the dialog", async () => {
    signInAs({ also: ["catalog.delete"] });
    useVendors.mockReturnValue({
      data: { vendors: [VENDOR] }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    deleteVendor.mockRejectedValueOnce(new Error("boom"));
    renderPage("/price-book?tab=vendors");
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Delete Frito-Lay?" }));
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    expect(await dialog.findByRole("alert")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(deleteVendor).toHaveBeenLastCalledWith(4);
  });

  it("downloads the register export from one kit link", () => {
    renderPage();
    const link = screen.getByRole("link", { name: "Export for register" });
    expect(link).toHaveAttribute("href", "/api/v2/posimport/naxml/pricebook-export");
    expect(link).toHaveAttribute("download");
    expect(link.querySelector("button")).toBeNull();
  });

  it("vendors: the row opens the vendor, saves toast", async () => {
    useVendors.mockReturnValue({
      data: { vendors: [VENDOR] }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("tab", { name: "Vendors" }));
    const row = screen.getByText("Frito-Lay").closest("tr")!;
    expect(within(row).getByText("FL-77")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Actions" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "Edit Frito-Lay" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Frito-Lay" });
    expect(within(dialog).getByLabelText("Vendor name")).toHaveValue("Frito-Lay");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateVendor).toHaveBeenCalledWith(
      4, expect.objectContaining({ name: "Frito-Lay", account_number: "FL-77" }),
    ));
    expect(await screen.findByText("Vendor Frito-Lay saved.")).toBeInTheDocument();
  });

  it("opens on the vendors when the address says so", () => {
    renderPage("/price-book?tab=vendors");
    expect(screen.getByRole("tab", { name: "Vendors" })).toHaveAttribute("aria-selected", "true");
  });

  it("has Items and Vendors tabs only: departments live in Setup", () => {
    // Owner, 2026-11-19: departments are set up in one place,
    // Setup → Departments; the Price book only picks one per item.
    renderPage();
    const tabs = screen.getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabs).toEqual(["Items", "Vendors"]);
  });

  it("lists items with their price and cost", () => {
    renderPage();
    const row = screen.getByText("Cola 12oz").closest("tr")!;
    expect(within(row).getByText("$1.99")).toBeInTheDocument();
    expect(within(row).getByText("$0.85")).toBeInTheDocument();
  });

  it("adds an item with the typed money as numbers", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "+ Add item" }));
    await user.type(screen.getByLabelText(/^Scan code/), "049000000443");
    await user.type(screen.getByLabelText("Item name"), "Water 1L");
    await user.type(screen.getByLabelText("Case size"), "12");
    await user.type(money("Case cost"), "15");
    // 15 / 12 → the 4-decimal unit-cost hint under the case cost.
    expect(screen.getByText("Unit cost from case: $1.2500")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Use case" }));
    expect(money("Unit cost")).toHaveValue("1.25");
    await user.type(money("Retail price"), "2.49");
    await user.click(screen.getByRole("button", { name: "Add item" }));

    await waitFor(() => expect(createItem).toHaveBeenCalledTimes(1));
    expect(createItem).toHaveBeenCalledWith(expect.objectContaining({
      pos_code: "049000000443",
      name: "Water 1L",
      price: 2.49,
      cost: 1.25,
      case_size: 12,
      case_cost: 15,
    }));
    // The server's answer names the item in the toast.
    expect(await screen.findByText("Cola 12oz added to the price book.")).toBeInTheDocument();
  });

  it("fills the name and size from the shared catalog on a scan", async () => {
    lookupScanCode.mockResolvedValue(lookup({
      product: {
        id: 3, gtin: "00049000006346", name: "Coke 20oz", brand: "",
        size: "20oz", nacs_code: "", is_verified: false,
      },
    }));
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "+ Add item" }));
    // A scanner types the code and presses Enter.
    await user.type(screen.getByLabelText(/^Scan code/), "049000006346{Enter}");
    expect(lookupScanCode).toHaveBeenCalledWith("049000006346");
    await waitFor(() => expect(screen.getByLabelText("Item name")).toHaveValue("Coke 20oz"));
    expect(screen.getByLabelText("Item size (optional)")).toHaveValue("20oz");
    expect(screen.getByText("Name and size filled in from the shared product catalog.")).toBeInTheDocument();
    expect(screen.getByLabelText("Item name")).toHaveFocus();
    expect(createItem).not.toHaveBeenCalled();
  });

  it("never overwrites a typed name; offers the shared one instead", async () => {
    lookupScanCode.mockResolvedValue(lookup({
      product: {
        id: 3, gtin: "00049000006346", name: "Coke 20oz", brand: "",
        size: "", nacs_code: "", is_verified: false,
      },
    }));
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "+ Add item" }));
    await user.type(screen.getByLabelText("Item name"), "My cola");
    await user.type(screen.getByLabelText(/^Scan code/), "049000006346");
    await user.tab();
    expect(await screen.findByText("Shared catalog name: Coke 20oz")).toBeInTheDocument();
    expect(screen.getByLabelText("Item name")).toHaveValue("My cola");
    await user.click(screen.getByRole("button", { name: "Use it" }));
    expect(screen.getByLabelText("Item name")).toHaveValue("Coke 20oz");
  });

  it("a changed code takes back only what the lookup filled in", async () => {
    lookupScanCode.mockResolvedValue(lookup({
      product: {
        id: 3, gtin: "00049000006346", name: "Coke 20oz", brand: "",
        size: "20oz", nacs_code: "", is_verified: false,
      },
    }));
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "+ Add item" }));
    await user.type(screen.getByLabelText(/^Scan code/), "049000006346{Enter}");
    await waitFor(() => expect(screen.getByLabelText("Item name")).toHaveValue("Coke 20oz"));
    await user.clear(screen.getByLabelText("Item size (optional)"));
    await user.type(screen.getByLabelText("Item size (optional)"), "24-pack");
    await user.type(screen.getByLabelText(/^Scan code/), "9");
    expect(screen.getByLabelText("Item name")).toHaveValue("");
    expect(screen.getByLabelText("Item size (optional)")).toHaveValue("24-pack");
  });

  it("a code the store already sells opens that item instead", async () => {
    lookupScanCode.mockResolvedValue(lookup({ item: ITEM }));
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "+ Add item" }));
    await user.type(screen.getByLabelText(/^Scan code/), "12345678905{Enter}");
    expect(await screen.findByText(
      "Already in your price book: Cola 12oz (012345678905).",
    )).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Edit it" }));
    expect(await screen.findByRole("dialog", { name: "Edit Cola 12oz" })).toBeInTheDocument();
  });

  it("sends the case discount and takes it off the unit cost", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "+ Add item" }));
    await user.type(screen.getByLabelText(/^Scan code/), "7");
    await user.type(screen.getByLabelText("Item name"), "Ice");
    await user.type(screen.getByLabelText("Case size"), "10");
    await user.type(money("Case cost"), "12");
    await user.type(money("Case discount"), "2");
    expect(screen.getByText("Unit cost from case: $1.0000")).toBeInTheDocument();
    await user.type(money("Retail price"), "2.99");
    await user.click(screen.getByRole("button", { name: "Add item" }));
    await waitFor(() => expect(createItem).toHaveBeenCalledTimes(1));
    expect(createItem).toHaveBeenCalledWith(expect.objectContaining({
      case_cost: 12, case_discount: 2,
    }));
  });

  it("requires a retail price", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "+ Add item" }));
    expect(money("Retail price")).toBeRequired();
    expect(money("Unit cost")).not.toBeRequired();
  });

  it("edits an item and sends its money back unchanged", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: /^Edit / }));
    expect(money("Retail price")).toHaveValue("1.99");
    expect(money("Unit cost")).toHaveValue("0.85");
    expect(money("Case cost")).toHaveValue("20.40");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(updateItem).toHaveBeenCalledTimes(1));
    expect(updateItem).toHaveBeenCalledWith(9, expect.objectContaining({
      price: 1.99, cost: 0.85, case_size: 24, case_cost: 20.4,
    }));
  });

  it("shows a margin only when the item has a cost", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: /^Edit / }));
    // $1.99 against $0.85: 57.29%.
    expect(screen.getByText("Margin: 57.29%")).toBeInTheDocument();
    await user.clear(money("Unit cost"));
    expect(screen.queryByText(/^Margin:/)).not.toBeInTheDocument();
    expect(screen.getByText("Add a unit cost to see the margin.")).toBeInTheDocument();
  });

  it("clearing the case cost sends 0, the server's clear", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: /^Edit / }));
    await user.clear(money("Case cost"));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateItem).toHaveBeenCalledTimes(1));
    expect(updateItem).toHaveBeenCalledWith(9, expect.objectContaining({
      case_cost: 0,
    }));
  });

  it("shows the server's reason when a save is refused", async () => {
    createItem.mockRejectedValue(
      new ApiError(409, "That scan code is already in the price book.", null),
    );
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "+ Add item" }));
    await user.type(screen.getByLabelText(/^Scan code/), "012345678905");
    await user.type(screen.getByLabelText("Item name"), "Dup");
    await user.type(money("Retail price"), "1");
    await user.click(screen.getByRole("button", { name: "Add item" }));
    expect(
      await screen.findByText("That scan code is already in the price book."),
    ).toBeInTheDocument();
  });

  it("a failed load offers a Retry that refetches", async () => {
    const refetch = vi.fn();
    useItems.mockReturnValue({
      data: undefined, isLoading: false, isError: true, refetch,
    });
    renderPage();
    expect(screen.getByText("Could not load the price book.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it("gives someone who can only look items up no add or edit controls", () => {
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["catalog.read"] });
    renderPage();
    expect(screen.getByText("Cola 12oz")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Add item" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Edit / })).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Actions" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit Cola 12oz" })).toBeNull();
  });

  it("asks for name A→Z, 50 a page, and sorts by a header", async () => {
    renderPage();
    expect(useItems).toHaveBeenLastCalledWith(expect.objectContaining({
      sort: "name", dir: "asc", page: 1, perPage: 50,
    }));
    await userEvent.click(screen.getByRole("button", { name: /^Price/ }));
    expect(useItems).toHaveBeenLastCalledWith(
      expect.objectContaining({ sort: "price", dir: "desc", page: 1 }),
    );
  });

  it("pages a long price book with the shared pager", async () => {
    useItems.mockReturnValue({ ...listOf([ITEM]), data: { rows: [ITEM], total: 400, page: 1, total_pages: 8 } });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(useItems).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2 }));
    await userEvent.selectOptions(screen.getByLabelText("Rows per page"), "100");
    expect(useItems).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1, perPage: 100 }));
  });

  it("opens the item editor from its row, by keyboard too", async () => {
    renderPage();
    screen.getByRole("button", { name: "Edit Cola 12oz" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(money("Retail price")).toHaveValue("1.99");
  });

  it("reads in Spanish: items, the item popup and vendors", async () => {
    useItems.mockReturnValue(listOf([{ ...ITEM, pos_code_format: "plu" }]));
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: /Lista de precios/ })).toBeInTheDocument();
    const row = screen.getByText("Cola 12oz").closest("tr")!;
    expect(row).toHaveTextContent("Gravable");
    expect(row).toHaveTextContent("PLU");
    expect(screen.getByRole("columnheader", { name: /^Código de barras/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Artículo/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Departamento/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Costo/ })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["pb."])).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "+ Agregar artículo" }));
    const dialog = await screen.findByRole("dialog", { name: "Agregar un artículo" });
    expect(within(dialog).getByLabelText("Tipo de código")).toHaveDisplayValue("UPC (escaneado)");
    expect(within(dialog).getByText("Acepta EBT / SNAP")).toBeInTheDocument();
    expect(englishLeftovers(dialog, ["pb."])).toEqual([]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));
    await userEvent.click(screen.getByRole("tab", { name: "Proveedores" }));
    expect(await screen.findByText("Todavía no hay proveedores")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["pb."])).toEqual([]);
  });
});
