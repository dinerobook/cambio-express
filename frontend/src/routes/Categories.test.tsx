import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import Categories from "./Categories";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Setup → Categories (owner, 2026-12-16/18): one list of every P&L
// category, built in and the store's own, each with its sub-categories.
// Pinned here:
//   - built-in lines and the store's own, in their half, subs under
//     their parent; an unnamed blank slot is left out;
//   - rename a built-in line (empty / the shipped name = reset), hide
//     and show it;
//   - add a top-level category (section picked) or a sub-category (the
//     parent's half, parent sent); rename, archive (confirmed), restore;
//   - a refusal shows the server's reason;
//   - no `monthly.update`: no Add and no row actions;
//   - Spanish.

const updateMonthlyLabels = vi.fn();
const createPLCategory = vi.fn();
const renamePLCategory = vi.fn();
const setPLCategoryArchived = vi.fn();
const applyStarterCategories = vi.fn();

const line = (over: Record<string, unknown>) => ({
  label: "", default_label: "", is_custom: false, section: "Expenses",
  is_slot: false, bank_taggable: true, hidden: false, field: "", ...over,
});
const cat = (over: Record<string, unknown>) => ({
  id: 1, slug: "plc_1", name: "", section: "expense", archived: false,
  in_use: 0, parent: "", ...over,
});

const LABELS = {
  lines: [
    line({ field: "rebates_commissions", default_label: "Rebates / commissions",
      label: "Rebates / commissions", section: "Income" }),
    line({ field: "money_order_rent", default_label: "Money order rent",
      label: "Money order rent" }),
    line({ field: "emaginenet_tech", default_label: "EmagineNet / tech",
      label: "EmagineNet / tech", hidden: true }),
    line({ field: "other_expense_1", default_label: "Other expense 1",
      label: "Other expense 1", is_slot: true }),
  ],
};
const CATS = {
  enabled: true,
  rows: [
    cat({ id: 4, slug: "plc_4", name: "Utilities", in_use: 3 }),
    cat({ id: 5, slug: "plc_5", name: "Electricity", parent: "plc_4", in_use: 2 }),
    cat({ id: 6, slug: "plc_6", name: "Back room", parent: "money_order_rent" }),
    cat({ id: 7, slug: "plc_7", name: "Old ice", archived: true }),
  ],
};

vi.mock("../api/monthly", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/monthly")>();
  return {
    ...real,
    useMonthlyLabels: () => ({ data: LABELS, isLoading: false, isError: false }),
    usePLCategories: () => ({ data: CATS, isLoading: false, isError: false }),
    updateMonthlyLabels: (...a: unknown[]) => updateMonthlyLabels(...a),
    createPLCategory: (...a: unknown[]) => createPLCategory(...a),
    renamePLCategory: (...a: unknown[]) => renamePLCategory(...a),
    setPLCategoryArchived: (...a: unknown[]) => setPLCategoryArchived(...a),
    useStarterTypes: () => ({
      data: { types: [
        { key: "msb", count: 9 }, { key: "cstore", count: 17 },
        { key: "gas_station", count: 20 }, { key: "grocery", count: 0 },
      ] },
      isLoading: false,
    }),
    applyStarterCategories: (...a: unknown[]) => applyStarterCategories(...a),
  };
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider><MemoryRouter><Categories /></MemoryRouter></ToastProvider>
    </QueryClientProvider>,
  );
}

const rowOf = (name: string) => screen.getByText(name).closest("tr")!;

async function action(name: string, label: string) {
  const row = rowOf(name);
  const direct = within(row).queryByRole("button", { name: label });
  if (direct) return userEvent.click(direct);
  await userEvent.click(within(row).getByRole("button", { name: /more actions/i }));
  await userEvent.click(await screen.findByRole("menuitem", { name: label }));
}

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  applyStarterCategories.mockReset();
  applyStarterCategories.mockResolvedValue({ added: ["Rent", "Water"], skipped: 1 });
  for (const f of [updateMonthlyLabels, createPLCategory, renamePLCategory, setPLCategoryArchived]) {
    f.mockReset();
    f.mockResolvedValue({ lines: [], category: { name: "Saved" } });
  }
});
afterEach(() => setLanguage("en"));

describe("Categories", () => {
  it("lists built-in lines and the store's own in their half, subs under their parent", () => {
    renderPage();
    const [income, expenses] = screen.getAllByRole("table");
    expect(income).toHaveTextContent("Rebates / commissions");
    expect(expenses).not.toHaveTextContent("Rebates / commissions");
    const names = within(expenses).getAllByRole("row").slice(1)
      .map((r) => r.querySelector("td")?.textContent);
    expect(names).toEqual([
      "Money order rent", "Back room", "EmagineNet / techHidden",
      "Utilities", "Electricity", "Old iceArchived",
    ]);
    // An unnamed blank slot is a placeholder, not a category.
    expect(screen.queryByText("Other expense 1")).toBeNull();
    expect(within(rowOf("Electricity")).getByText("Sub-category")).toBeInTheDocument();
    expect(within(rowOf("Money order rent")).getByText("Built in")).toBeInTheDocument();
    expect(within(rowOf("Utilities")).getByText("Yours")).toBeInTheDocument();
    expect(rowOf("Utilities")).toHaveTextContent("3 transactions");
  });

  it("renames a built-in line, and the shipped name resets it", async () => {
    renderPage();
    await action("Money order rent", "Rename");
    const box = screen.getByRole("textbox");
    await userEvent.clear(box);
    await userEvent.type(box, "Rent");
    await userEvent.click(screen.getByRole("button", { name: "Save name" }));
    expect(updateMonthlyLabels).toHaveBeenCalledWith({ money_order_rent: "Rent" });
    await action("Money order rent", "Rename");
    await userEvent.click(screen.getByRole("button", { name: "Save name" }));
    expect(updateMonthlyLabels).toHaveBeenLastCalledWith({ money_order_rent: "" });
  });

  it("hides a line and shows a hidden one", async () => {
    renderPage();
    await action("Money order rent", "Hide");
    expect(updateMonthlyLabels).toHaveBeenCalledWith({}, { money_order_rent: true });
    await action("EmagineNet / tech", "Show");
    expect(updateMonthlyLabels).toHaveBeenLastCalledWith({}, { emaginenet_tech: false });
    // A hidden line takes no new sub-category.
    const row = rowOf("EmagineNet / tech");
    expect(within(row).queryByRole("button", { name: /more actions/i })).toBeNull();
    expect(within(row).queryByRole("button", { name: "Add sub-category" })).toBeNull();
  });

  it("adds a top-level category with its section", async () => {
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Add category" }));
    await userEvent.type(screen.getByRole("textbox"), "Ice");
    await userEvent.selectOptions(screen.getByRole("combobox"), "income");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Add category" }));
    expect(createPLCategory).toHaveBeenCalledWith("Ice", "income", undefined);
  });

  it("adds a sub-category in its parent's half, under a line or a category", async () => {
    renderPage();
    await action("Money order rent", "Add sub-category");
    expect(screen.getByRole("dialog")).toHaveTextContent("Add a sub-category under Money order rent");
    // No section to pick: the parent's.
    expect(screen.queryByRole("combobox")).toBeNull();
    await userEvent.type(screen.getByRole("textbox"), "Front");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Add category" }));
    expect(createPLCategory).toHaveBeenCalledWith("Front", "expense", "money_order_rent");
    await action("Utilities", "Add sub-category");
    await userEvent.type(screen.getByRole("textbox"), "Water");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Add category" }));
    expect(createPLCategory).toHaveBeenLastCalledWith("Water", "expense", "plc_4");
  });

  it("a sub-category takes no sub-category of its own", async () => {
    renderPage();
    const row = rowOf("Electricity");
    const more = within(row).queryByRole("button", { name: /more actions/i });
    if (more) await userEvent.click(more);
    expect(screen.queryByRole("menuitem", { name: "Add sub-category" })).toBeNull();
    expect(within(row).queryByRole("button", { name: "Add sub-category" })).toBeNull();
  });

  it("renames, archives after a confirm and restores the store's own", async () => {
    renderPage();
    await action("Utilities", "Rename");
    await userEvent.clear(screen.getByRole("textbox"));
    await userEvent.type(screen.getByRole("textbox"), "Power");
    await userEvent.click(screen.getByRole("button", { name: "Save name" }));
    expect(renamePLCategory).toHaveBeenCalledWith(4, "Power");
    await action("Utilities", "Archive");
    expect(setPLCategoryArchived).not.toHaveBeenCalled();
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Archive" }));
    expect(setPLCategoryArchived).toHaveBeenCalledWith(4, true);
    await action("Old ice", "Restore");
    expect(setPLCategoryArchived).toHaveBeenLastCalledWith(7, false);
  });

  it("shows the server's reason when a save is refused", async () => {
    createPLCategory.mockRejectedValue(
      new ApiError(422, "The store already has a category with that name.", {
        detail: { field: "name", message: "The store already has a category with that name." },
      }),
    );
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Add category" }));
    await userEvent.type(screen.getByRole("textbox"), "Utilities");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Add category" }));
    await waitFor(() => expect(screen.getByRole("dialog")).toHaveTextContent(/already has a category/));
  });

  it("without monthly.update: no Add and no row actions", () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: TEST_ADMIN.permissions.filter((p) => p !== "monthly.update"),
    });
    renderPage();
    expect(screen.queryByRole("button", { name: "Add category" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add starting categories" })).toBeNull();
    expect(within(rowOf("Utilities")).queryByRole("button")).toBeNull();
  });

  it("adds the starting categories of every kind of business ticked", async () => {
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Add starting categories" }));
    const dialog = screen.getByRole("dialog");
    const apply = within(dialog).getByRole("button", { name: "Add categories" });
    expect(apply).toBeDisabled();
    // A kind with no list cannot be ticked.
    expect(within(dialog).getByRole("checkbox", { name: /Grocery store/ })).toBeDisabled();
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /Convenience store · 17 categories/ }));
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /Money services/ }));
    await userEvent.click(apply);
    expect(applyStarterCategories).toHaveBeenCalledWith(["cstore", "msb"]);
    expect(await screen.findByText("2 categories added.")).toBeInTheDocument();
  });

  it("says so when the store already has them all", async () => {
    applyStarterCategories.mockResolvedValue({ added: [], skipped: 9 });
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Add starting categories" }));
    await userEvent.click(screen.getByRole("checkbox", { name: /Money services/ }));
    await userEvent.click(screen.getByRole("button", { name: "Add categories" }));
    expect(await screen.findByText("You already have all of these.")).toBeInTheDocument();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    renderPage();
    expect(englishLeftovers(document.body, ["cats.", "storeCat."])).toEqual([]);
  });
});
