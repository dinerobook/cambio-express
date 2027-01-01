import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import PriceBook from "./PriceBook";
import { ToastProvider } from "../components/ui";
import { setCurrentIdentity } from "../lib/auth";
import { Elsewhere } from "../test/Elsewhere";
import { ITEM } from "../test/priceBookItem";
import { signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { pickFilter } from "../test/filters";

// The Price book's lists. Pinned here:
//   - A row opens the item's own page (ItemPage.test.tsx), Add a popup
//     (AddItemModal.test.tsx).
//   - Someone who can only look items up gets no add / edit controls.
//   - Categories, price groups and a vendor's count open their items
//     (ItemListPage.test.tsx).
//   - Everything is deleted, never switched off: Delete needs
//     catalog.delete, off by default, and asks first.

const useItems = vi.fn();
const useVendors = vi.fn();
const updateVendor = vi.fn();
const deleteItem = vi.fn();
const deleteVendor = vi.fn();
const deleteCategory = vi.fn();
const savePriceGroup = vi.fn();

vi.mock("../api/catalog", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/catalog")>();
  return {
    ...real,
    useItems: (...a: unknown[]) => useItems(...a),
    useVendors: (...a: unknown[]) => useVendors(...a),
    usePriceChecks: () => idle({ costs_up: [], at_register: [] }),
    useStock: () => idle({
      rows: [], total: 0, page: 1, total_pages: 1, low_count: 0,
      total_value: 0, sales_through: null,
    }),
    useCategories: () => idle({ categories: [CATEGORY] }),
    usePriceGroups: () => idle({ price_groups: [GROUP] }),
    updateVendor: (...a: unknown[]) => updateVendor(...a),
    deleteItem: (...a: unknown[]) => deleteItem(...a),
    deleteVendor: (...a: unknown[]) => deleteVendor(...a),
    deleteCategory: (...a: unknown[]) => deleteCategory(...a),
    savePriceGroup: (...a: unknown[]) => savePriceGroup(...a),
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

const CATEGORY = { id: 6, name: "Soda", item_count: 2 };
const GROUP = { id: 5, name: "Soda 20 oz", item_count: 6, price: 2.29 };

function idle(data: unknown) {
  return { data, isLoading: false, isError: false, refetch: vi.fn() };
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
          <Routes>
            <Route path="/price-book" element={<PriceBook />} />
            <Route path="*" element={<Elsewhere />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("PriceBook", () => {
  beforeEach(() => {
    useItems.mockReset();
    localStorage.removeItem("db.page_size.price-book");
    setCurrentIdentity(TEST_ADMIN);
    useItems.mockReturnValue(listOf([ITEM]));
    deleteCategory.mockReset().mockResolvedValue({ ok: true });
    savePriceGroup.mockReset().mockResolvedValue(GROUP);
    useVendors.mockReset();
    useVendors.mockReturnValue({
      data: { vendors: [] }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    updateVendor.mockReset();
    updateVendor.mockResolvedValue({ vendor: VENDOR });
    deleteItem.mockReset().mockResolvedValue({ ok: true });
    deleteVendor.mockReset().mockResolvedValue({ ok: true });
  });

  it("switches nothing off, and offers no Delete until the box is given", async () => {
    useVendors.mockReturnValue({
      data: { vendors: [VENDOR] }, isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage();
    for (const tab of ["Items", "Categories", "Price groups", "Vendors"]) {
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
    expect(within(dialog).getByLabelText(/^Vendor name/)).toHaveValue("Frito-Lay");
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

  it("someone who cannot change a price sees no prices to check", () => {
    signInAs({ without: ["catalog.update"] });
    renderPage("/price-book?tab=checks");
    expect(screen.queryByRole("tab", { name: "Prices to check" })).toBeNull();
    expect(screen.getByRole("tab", { name: "Items" })).toHaveAttribute("aria-selected", "true");
  });

  it("has no Departments tab: departments live in Setup", () => {
    // Owner, 2026-11-19: departments are set up in one place,
    // Setup → Departments; the Price book only picks one per item.
    renderPage();
    const tabs = screen.getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabs).toEqual([
      "Items", "Stock", "Prices to check 0", "Categories", "Price groups", "Vendors",
    ]);
  });

  it("lists items with their price and cost", () => {
    renderPage();
    const row = screen.getByText("Cola 12oz").closest("tr")!;
    expect(within(row).getByText("$1.99")).toBeInTheDocument();
    expect(within(row).getByText("$0.85")).toBeInTheDocument();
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
    renderPage("/price-book?add=1");
    expect(screen.getByText("Cola 12oz")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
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
    await userEvent.click(screen.getByRole("button", { name: /^Retail price/ }));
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

  it("+ Add item opens the popup over the list, and an old address does too", async () => {
    const { unmount } = renderPage();
    await userEvent.click(screen.getByRole("button", { name: "+ Add item" }));
    expect(screen.getByRole("dialog", { name: "Add item" })).toBeInTheDocument();
    expect(screen.getByLabelText(/^Scan an item/)).toHaveFocus();
    expect(screen.getByText("Cola 12oz")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "+ Add item" })).toHaveFocus();
    unmount();
    // Where /price-book/new leads (App.tsx).
    renderPage("/price-book?add=1");
    expect(screen.getByRole("dialog", { name: "Add item" })).toBeInTheDocument();
  });

  it("on another tab the button opens that tab's popup alone", async () => {
    renderPage("/price-book?tab=categories");
    await userEvent.click(screen.getAllByRole("button", { name: "+ Add category" })[0]);
    expect(await screen.findByRole("dialog", { name: "Add category" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Add item" })).toBeNull();
  });

  it("opens an item on its page, by keyboard too", async () => {
    renderPage();
    screen.getByRole("button", { name: "Edit Cola 12oz" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByText("Navigated to /price-book/9")).toBeInTheDocument();
  });

  it("reads the tax the register charges, its own or the department's", () => {
    useItems.mockReturnValue(listOf([
      ITEM, { ...ITEM, id: 10, name: "Bread", is_taxable: null, taxed: false },
    ]));
    renderPage();
    expect(screen.getByText("Cola 12oz").closest("tr")).toHaveTextContent("Taxable");
    expect(screen.getByText("Bread").closest("tr")).not.toHaveTextContent("Taxable");
  });

  it("an empty price book shows no filters, but does not take them off while a list loads", () => {
    const empty = { ...listOf([]), data: { rows: [], total: 0, page: 1, total_pages: 1 } };
    useItems.mockReturnValue(empty);
    const { unmount } = renderPage();
    expect(screen.queryByRole("searchbox")).toBeNull();
    unmount();
    // Every filter was just taken off: the old answer, of nothing, still stands.
    useItems.mockReturnValue({ ...empty, isPlaceholderData: true });
    renderPage();
    expect(screen.getByRole("searchbox")).toBeInTheDocument();
  });

  it("filters by category", async () => {
    renderPage();
    await pickFilter("Category", "Soda");
    expect(useItems).toHaveBeenLastCalledWith(expect.objectContaining({ categoryId: "6" }));
  });

  it("opens a category or price group on its own page, with its items", async () => {
    for (const [tab, name, at] of [
      ["categories", "Soda", "/price-book/categories/6"],
      ["groups", "Soda 20 oz", "/price-book/groups/5"],
    ]) {
      const page = renderPage(`/price-book?tab=${tab}`);
      await userEvent.click(screen.getByRole("button", { name: `Open ${name}` }));
      expect(screen.getByText(`Navigated to ${at}`)).toBeInTheDocument();
      page.unmount();
    }
  });

  it("a new price group has no price to type yet, and opens to be filled", async () => {
    renderPage("/price-book?tab=groups");
    expect(screen.getByText("Soda 20 oz").closest("tr")).toHaveTextContent("$2.29");
    await userEvent.click(screen.getByRole("button", { name: "+ Add price group" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Add price group" }));
    expect(dialog.queryByLabelText(/^Retail price of every item/)).toBeNull();
    await userEvent.type(dialog.getByLabelText(/^Price group name/), "Chips");
    await userEvent.click(dialog.getByRole("button", { name: "Add price group" }));
    await waitFor(() => expect(savePriceGroup).toHaveBeenCalledWith(null, { name: "Chips" }));
    expect(await screen.findByText("Navigated to /price-book/groups/5")).toBeInTheDocument();
  });

  it("a vendor's count opens its items", () => {
    useVendors.mockReturnValue(idle({ vendors: [VENDOR] }));
    renderPage("/price-book?tab=vendors");
    expect(screen.getByRole("link", { name: "See the items of Frito-Lay" }))
      .toHaveAttribute("href", "/price-book?vendor_id=4");
  });

  it("deletes a category after asking; its items stay", async () => {
    signInAs({ also: ["catalog.delete"] });
    renderPage("/price-book?tab=categories");
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Delete Soda?" }));
    expect(dialog.getByText("Its items stay, with no category.")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteCategory).toHaveBeenCalledWith(6));
  });

  it("reads in Spanish on every tab", async () => {
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: /Lista de precios/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^UPC/ })).toBeInTheDocument();
    for (const tab of ["Artículos", "Existencias", /^Precios por revisar/, "Categorías", "Grupos de precio", "Proveedores"]) {
      await userEvent.click(screen.getByRole("tab", { name: tab }));
      expect(englishLeftovers(document.body, ["pb.", "itemList.", "item.", "stock.", "checks."])).toEqual([]);
    }
  });
});
