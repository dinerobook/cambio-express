import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { seedTypesQuery } from "../test/departmentTypes";

import DepartmentsManager from "./DepartmentsManager";
import { ToastProvider } from "./ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// The store's department setup (Account → Departments). Pinned: the empty catalog offers
// Add department and Import, never a ready-made list; a department
// deletes only with the Delete box; a
// refused save shows inside the popup; the Modisoft-style setup
// fields (register number, type, tax, age, NACS) are sent as typed;
// a register number already held by another department is caught at
// the field; the list searches by name and number and filters by type.

const createDepartment = vi.fn();
const updateDepartment = vi.fn();
const deleteDepartment = vi.fn();
let departments: unknown[] = [];
let missing: unknown[] = [];
// The Chart of accounts, null = a store without the register feed.
let accounts: unknown = null;

vi.mock("../api/account", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/account")>()),
  useSessionStatus: () => ({ data: { features: accounts ? ["register_day_book"] : [] } }),
}));
vi.mock("../api/storebook", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/storebook")>()),
  useStoreBookAccounts: (enabled = true) => ({ data: enabled ? accounts ?? undefined : undefined }),
}));

vi.mock("../api/dayclose", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/dayclose")>()),
  useDepartmentTypes: () => seedTypesQuery(),
  useDepartments: () => ({ data: { departments }, isLoading: false, isError: false, refetch: vi.fn() }),
  useMissingDepartmentNumbers: () => ({ data: { numbers: missing } }),
  createDepartment: (...a: unknown[]) => createDepartment(...a),
  updateDepartment: (...a: unknown[]) => updateDepartment(...a),
  deleteDepartment: (...a: unknown[]) => deleteDepartment(...a),
}));

const BASE = {
  parent_id: null, parent_name: "", sort_order: 10, is_active: true,
  department_type: "merchandise", is_taxable: true, tax_rate: null as number | null,
  min_age: null,
  nacs_code: "", pos_codes: [] as string[],
  book_line: "merchandise", book_line_from_type: true,
};
const TOBACCO = { ...BASE, id: 4, name: "Tobacco", min_age: 21, nacs_code: "400", pos_codes: ["9"] };
const LOTTERY = {
  ...BASE, id: 7, name: "LOTTERY", department_type: "lottery_sell",
  is_taxable: false, min_age: 18, nacs_code: "510", pos_codes: ["14"],
};

function renderManager(
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <DepartmentsManager />
      </ToastProvider>
    </QueryClientProvider>,
  );
}

async function openAdd() {
  // An empty list offers it in its card too; the header's is first.
  await userEvent.click(screen.getAllByRole("button", { name: "+ Add department" })[0]);
  return screen.findByRole("dialog", { name: "Add a department" });
}

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  missing = [];
  accounts = null;
  createDepartment.mockReset().mockResolvedValue({});
  updateDepartment.mockReset().mockResolvedValue({});
  deleteDepartment.mockReset().mockResolvedValue(undefined);
  departments = [];
});

describe("<DepartmentsManager>", () => {
  it("offers Add department and Import on an empty catalog, no ready-made list", async () => {
    // Owner, 2026-12-16: "starter departments ki list nahi rakhni bhai,
    // import ya add department ka option de diya hai".
    renderManager();
    expect(screen.getByText("No departments yet")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "+ Add department" })).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: "Import from Modisoft" })).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /starter/i })).toBeNull();
    await openAdd();
    expect(createDepartment).not.toHaveBeenCalled();
  });

  // Owner, 2026-12-10: no Active / Inactive; Add, Edit and Delete,
  // with Delete off for a store's Admin until the platform gives it.
  it("has no Delete without the Delete box, and no Active switch", () => {
    departments = [TOBACCO];
    renderManager();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Deactivate|Show inactive/ })).toBeNull();
    // The row opens the department (UI-STANDARDS §7): no Edit item too.
    expect(screen.getByRole("button", { name: "Open Tobacco" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it("deletes a department after asking, with the Delete box", async () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: [...(TEST_ADMIN.permissions ?? []), "departments.delete"],
    });
    departments = [TOBACCO];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const ask = await screen.findByRole("dialog", { name: "Delete Tobacco?" });
    await userEvent.click(within(ask).getByRole("button", { name: "Cancel" }));
    expect(deleteDepartment).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const again = await screen.findByRole("dialog", { name: "Delete Tobacco?" });
    await userEvent.click(within(again).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteDepartment).toHaveBeenCalledWith(4));
  });

  it("adds with the Add box alone, and opens no editor without Edit", () => {
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["day_close.read", "departments.create"] });
    departments = [TOBACCO];
    renderManager();
    expect(screen.getByRole("button", { name: "+ Add department" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open Tobacco" })).toBeNull();
  });

  it("shows a refused save inside the popup", async () => {
    createDepartment.mockRejectedValue(new ApiError(409, "That name is taken.", null));
    departments = [TOBACCO];
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "Tobacco");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add department" }));
    expect(await within(dialog).findByText("That name is taken.")).toBeInTheDocument();
  });

  it("lists the setup fields like the register has them", () => {
    departments = [TOBACCO, LOTTERY];
    renderManager();
    expect(screen.getAllByRole("columnheader").map((h) => (h.textContent ?? "").replace(/[↕▲▼]/g, ""))).toEqual(
      ["POS no", "Department", "Type", "Tax", "Min age", "NACS", ""],
    );
    const lottery = screen.getByText("LOTTERY").closest("tr")!;
    expect(within(lottery).getByText("14")).toBeInTheDocument();
    expect(within(lottery).getByText("Lottery sales")).toBeInTheDocument();
    expect(within(lottery).getByText("Non-taxable")).toBeInTheDocument();
    expect(within(lottery).getByText("18+")).toBeInTheDocument();
    expect(screen.getByText("2 departments")).toBeInTheDocument();
  });

  it("searches by name or register number and filters by type", async () => {
    departments = [TOBACCO, LOTTERY];
    renderManager();
    const search = screen.getByRole("searchbox", { name: "Search departments" });
    await userEvent.type(search, "14");
    expect(screen.queryByText("Tobacco")).not.toBeInTheDocument();
    expect(screen.getByText("LOTTERY")).toBeInTheDocument();
    await userEvent.clear(search);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Filter by type" }), "merchandise");
    expect(screen.getByText("Tobacco")).toBeInTheDocument();
    expect(screen.queryByText("LOTTERY")).not.toBeInTheDocument();
    expect(screen.getByText("1 department")).toBeInTheDocument();
  });

  it("creates a department with its register number, type, tax and age", async () => {
    departments = [TOBACCO];
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "LOTTO");
    await userEvent.type(within(dialog).getByLabelText(/^POS dept no/), "13");
    expect(within(dialog).getByRole("checkbox", { name: "Taxable (sales tax applies)" })).toBeChecked();
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Type/), "lotto_sell");
    // Lotto is never taxed (its type's rule, owner 2026-12-10): no box.
    expect(within(dialog).queryByRole("checkbox", { name: "Taxable (sales tax applies)" })).toBeNull();
    expect(within(dialog).getByText("This type is never taxed.")).toBeInTheDocument();
    expect(within(dialog).getByText("Lotto (draw game) tickets sold.")).toBeInTheDocument();
    await userEvent.selectOptions(within(dialog).getByLabelText("Minimum age"), "18");
    await userEvent.type(within(dialog).getByLabelText(/^NACS product code/), "510");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add department" }));
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      name: "LOTTO", sort_order: 0, department_type: "lotto_sell",
      is_taxable: false, nacs_code: "510", pos_codes: ["13"],
      parent_id: null, min_age: 18, tax_rate: null,
      // Lotto keeps no inventory by default and has no margin.
      track_inventory: false, is_negative_sales: false, retail_margin: null,
    })));
  });

  it("lists a number the register sold under and sets it up from it", async () => {
    departments = [TOBACCO];
    missing = [{
      code: "4", name: "MONEY ORDER", first_day: "2026-12-01",
      last_day: "2026-12-09", last_amount: 371,
    }];
    renderManager();
    const region = screen.getByRole("region", { name: "Sold on the register, not set up" });
    expect(within(region).getByText("MONEY ORDER")).toBeInTheDocument();
    expect(within(region).getByText("$371.00 on Dec 9, 2026")).toBeInTheDocument();
    await userEvent.click(within(region).getByRole("button", { name: "Set up department number 4" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a department" });
    // The register's number and name are filled in; the store picks the type.
    expect(within(dialog).getByLabelText("Name")).toHaveValue("MONEY ORDER");
    expect(within(dialog).getByLabelText(/^POS dept no/)).toHaveValue("4");
    // Nothing is picked for them: a quick Save asks for the type.
    expect(within(dialog).getByLabelText(/^Type/)).toHaveValue("");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add department" }));
    expect(within(dialog).getByText("Choose what this department sells.")).toBeInTheDocument();
    expect(createDepartment).not.toHaveBeenCalled();
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Type/), "money_order");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add department" }));
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      name: "MONEY ORDER", department_type: "money_order", pos_codes: ["4"],
    })));
  });

  it("shows no such list without the Add box", () => {
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["day_close.read", "departments.update"] });
    missing = [{ code: "4", name: "X", first_day: "2026-12-01", last_day: "2026-12-09", last_amount: 1 }];
    departments = [TOBACCO];
    renderManager();
    expect(screen.queryByRole("button", { name: "Set up department number 4" })).toBeNull();
  });

  it("catches a register number another department already has", async () => {
    departments = [TOBACCO];
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "CIGAR");
    await userEvent.type(within(dialog).getByLabelText(/^POS dept no/), "3, 9");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add department" }));
    expect(await within(dialog).findByText("9 already belongs to Tobacco.")).toBeInTheDocument();
    expect(createDepartment).not.toHaveBeenCalled();
  });

  it("puts the server's register-number refusal under that field", async () => {
    // Another person tied the number to a department after this list
    // loaded: the server's 409 lands on the field, not in a banner.
    createDepartment.mockRejectedValue(
      new ApiError(409, "POS dept no 3 already belongs to 'CIGAR'.", null),
    );
    departments = [TOBACCO];
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "CIGAR 2");
    await userEvent.type(within(dialog).getByLabelText(/^POS dept no/), "3");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add department" }));
    expect(await within(dialog).findByText(/already belongs to 'CIGAR'/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("saves an edit as the complete register-number list and clears the age", async () => {
    departments = [TOBACCO];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open Tobacco" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Tobacco" });
    const pos = within(dialog).getByLabelText(/^POS dept no/);
    expect(pos).toHaveValue("9");
    await userEvent.type(pos, ", 27");
    await userEvent.selectOptions(within(dialog).getByLabelText("Minimum age"), "");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(4, expect.objectContaining({
      name: "Tobacco", sort_order: 10, department_type: "merchandise",
      is_taxable: true, nacs_code: "400", pos_codes: ["9", "27"],
      parent_id: 0, min_age: 0, tax_rate: 0,
      // 0 clears the margin and the ring limits.
      retail_margin: 0, min_ring_cents: 0, max_ring_cents: 0,
    })));
  });

  // Owner, 2026-11-20: ticking Taxable shows an empty "Tax rate (%)"
  // box for the department's own rate; the rate travels as a fraction.
  it("shows an empty tax rate box for a taxable department and saves it", async () => {
    renderManager();
    const dialog = await openAdd();
    const rate = within(dialog).getByRole("textbox", { name: "Tax rate (%)" });
    expect(rate).toHaveValue("");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Grocery");
    await userEvent.type(rate, "8.25");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add department" }));
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(
      expect.objectContaining({ name: "Grocery", is_taxable: true, tax_rate: 0.0825 }),
    ));
  });

  it("hides the rate box when the department is not taxable", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Taxable (sales tax applies)" }));
    expect(within(dialog).queryByRole("textbox", { name: "Tax rate (%)" })).not.toBeInTheDocument();
  });

  it("refuses a rate that isn't 0 to 100", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "Deli");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Tax rate (%)" }), "125");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add department" }));
    expect(await within(dialog).findByText("Enter a rate from 0 to 100, like 8.25.")).toBeInTheDocument();
    expect(createDepartment).not.toHaveBeenCalled();
  });

  it("shows a saved rate in the list and the form, and clears it when emptied", async () => {
    departments = [{ ...TOBACCO, tax_rate: 0.0825 }];
    renderManager();
    expect(screen.getByText("Taxable · 8.25%")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open Tobacco" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Tobacco" });
    const rate = within(dialog).getByRole("textbox", { name: "Tax rate (%)" });
    expect(rate).toHaveValue("8.25");
    await userEvent.clear(rate);
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(
      4, expect.objectContaining({ tax_rate: 0 }),
    ));
  });

  // A first-time user sees the fields a department needs; the seldom
  // changed ones are folded away, closed (2026-12-17).
  it("folds the seldom used settings away, closed", async () => {
    departments = [TOBACCO];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open Tobacco" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Tobacco" });
    const more = within(dialog).getByText("More settings").closest("details")!;
    expect(more).not.toHaveAttribute("open");
    // Inside: the yes / no settings, the ring limits and Organize.
    expect(within(more).getByRole("checkbox", { name: "Track inventory" })).toBeInTheDocument();
    expect(within(more).getByLabelText(/^Parent department/)).toBeInTheDocument();
    // Outside: what a department needs.
    for (const box of [within(dialog).getByLabelText("Name"),
      within(dialog).getByLabelText(/^POS dept no/), within(dialog).getByLabelText(/^Type/)]) {
      expect(more.contains(box)).toBe(false);
    }
  });

  it("makes the Daily book, the chart of accounts and the bell fetch again after a change", async () => {
    setCurrentIdentity({
      ...TEST_ADMIN,
      permissions: [...(TEST_ADMIN.permissions ?? []), "departments.delete"],
    });
    departments = [TOBACCO];
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidate = vi.spyOn(qc, "invalidateQueries");
    renderManager(qc);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const ask = await screen.findByRole("dialog", { name: "Delete Tobacco?" });
    await userEvent.click(within(ask).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteDepartment).toHaveBeenCalledWith(4));
    const keys = invalidate.mock.calls.map(([f]) => JSON.stringify(f?.queryKey));
    expect(keys).toEqual(expect.arrayContaining([
      JSON.stringify(["dayclose"]), JSON.stringify(["storebook"]),
      JSON.stringify(["notifications", "bell"]),
    ]));
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    const { unmount } = renderManager();
    expect(screen.getByText("Todavía no hay departamentos")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["dept."])).toEqual([]);
    unmount();

    departments = [TOBACCO];
    renderManager();
    expect(screen.getAllByRole("columnheader").map((h) => (h.textContent ?? "").replace(/[↕▲▼]/g, ""))).toEqual(
      ["N.º POS", "Departamento", "Tipo", "Impuesto", "Edad mín.", "NACS", ""],
    );
    const row = screen.getByText("Tobacco").closest("tr")!;
    expect(within(row).getByText("Mercancía")).toBeInTheDocument();
    expect(within(row).getByText("Gravable")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Abrir Tobacco" }));
    const dialog = await screen.findByRole("dialog", { name: "Editar Tobacco" });
    expect(within(dialog).getByLabelText(/^Departamento principal/)).toHaveDisplayValue("Ninguno (principal)");
    expect(within(dialog).getByLabelText("Edad mínima")).toHaveDisplayValue("21+");
    expect(englishLeftovers(dialog, ["dept."])).toEqual([]);
  });
});

// Owner, 2026-12-22: what a person has to make, a person makes, in
// Gilbarco and then here. Saving a department makes no line by itself,
// so the form asks where the sales go.
describe("where its sales go on the Daily book", () => {
  const LABEL = "Where do its sales go on the Daily book?";
  const line = (key: string, over: Record<string, unknown> = {}) => ({
    key, name: key, column: "sales", custom: true, hidden: false,
    type_key: null, type_payout: false, in_use: false, ...over,
  });
  const chart = (lines: Record<string, unknown>[] = []) => ({
    layout: [{
      column: "sales", label: "In", sections: [
        { key: "fuel_sales", label: "Fuel sales", fields: [{ key: "fuel_amount", label: "Fuel" }] },
        { key: "store_lines", label: "Your lines", fields: lines.map((l) => ({ key: l.key, label: l.name })) },
      ],
    }],
    lines: [line("fuel_amount", { custom: false }), ...lines],
    targets: ["fuel_amount", ...lines.map((l) => l.key)],
    departments: [], fixed: [], last_close: null, payment_types: [],
  });

  it("is not asked without the register feed or the Chart of accounts box", async () => {
    renderManager();
    let dialog = await openAdd();
    expect(within(dialog).queryByLabelText(LABEL)).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    accounts = chart();
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["departments.create", "departments.update"],
    });
    renderManager();
    await userEvent.click(screen.getAllByRole("button", { name: "+ Add department" }).at(-1)!);
    dialog = await screen.findByRole("dialog", { name: "Add a department" });
    expect(within(dialog).queryByLabelText(LABEL)).not.toBeInTheDocument();
  });

  it("follows a type that has a place, and sends nothing extra", async () => {
    accounts = chart();
    renderManager();
    const dialog = await openAdd();
    const select = within(dialog).getByLabelText(LABEL);
    expect(select).toHaveValue("type");
    expect(within(select).getByRole("option", {
      name: "Same as its type: Store sales (Taxable / Non tax)",
    })).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Grocery");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add department" }));
    await waitFor(() => expect(createDepartment).toHaveBeenCalledTimes(1));
    expect(createDepartment.mock.calls[0][0]).not.toHaveProperty("book_line");
  });

  it("asks when the type has no line, and makes the one the person names", async () => {
    accounts = chart();
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "LOTTERY");
    await userEvent.selectOptions(within(dialog).getByLabelText("Type"), "lottery_sell");
    const select = within(dialog).getByLabelText(LABEL);
    expect(select).toHaveValue("");
    const save = within(dialog).getByRole("button", { name: "Add department" });
    await userEvent.click(save);
    expect(within(dialog).getByText("Choose where its sales go.")).toBeInTheDocument();
    expect(createDepartment).not.toHaveBeenCalled();

    await userEvent.selectOptions(select, "new");
    // The department's own name to start from; blank is refused.
    const name = within(dialog).getByLabelText(/^Name of the new line/);
    expect(name).toHaveValue("LOTTERY");
    await userEvent.clear(name);
    await userEvent.click(save);
    expect(within(dialog).getByText("Name the new line.")).toBeInTheDocument();
    await userEvent.type(name, "Lottery sales");
    await userEvent.click(save);
    await waitFor(() => expect(createDepartment).toHaveBeenCalledTimes(1));
    expect(createDepartment.mock.calls[0][0]).toMatchObject({
      department_type: "lottery_sell", book_line: "new", book_line_name: "Lottery sales",
    });
  });

  it("offers the type's own line once the store has it", async () => {
    accounts = chart([line("line:9", { name: "Lottery", type_key: "lottery_sell" })]);
    renderManager();
    const dialog = await openAdd();
    await userEvent.selectOptions(within(dialog).getByLabelText("Type"), "lottery_sell");
    const select = within(dialog).getByLabelText(LABEL);
    expect(select).toHaveValue("type");
    expect(within(select).getByRole("option", { name: "Same as its type: Lottery" }))
      .toBeInTheDocument();
  });

  it("shows a saved choice and sends it only when changed", async () => {
    accounts = chart([line("line:9", { name: "Scratch" })]);
    departments = [{ ...LOTTERY, book_line: "line:9", book_line_from_type: false }];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open LOTTERY" }));
    const dialog = await screen.findByRole("dialog");
    const select = within(dialog).getByLabelText(LABEL);
    expect(select).toHaveValue("line:9");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledTimes(1));
    expect(updateDepartment.mock.calls[0][1]).not.toHaveProperty("book_line");
    await userEvent.click(screen.getByRole("button", { name: "Open LOTTERY" }));
    const again = await screen.findByRole("dialog");
    await userEvent.selectOptions(within(again).getByLabelText(LABEL), "none");
    await userEvent.click(within(again).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledTimes(2));
    expect(updateDepartment.mock.calls[1][1])
      .toMatchObject({ book_line: "none", book_line_name: null });
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    try {
      accounts = chart();
      renderManager();
      await userEvent.click(screen.getAllByRole("button", { name: /Agregar departamento/ })[0]);
      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).getByLabelText("¿A dónde van sus ventas en el libro diario?"))
        .toBeInTheDocument();
      expect(englishLeftovers(dialog, ["dept.line."])).toEqual([]);
    } finally {
      setLanguage("en");
    }
  });
});
