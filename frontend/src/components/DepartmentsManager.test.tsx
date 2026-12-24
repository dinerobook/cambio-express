import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { seedSuggestionQuery, seedTypesQuery } from "../test/departmentTypes";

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
// the field; the list searches by name and number and filters by In or
// Out. The form asks two things about the money (owner, 2026-12-23): In
// or Out, and is a commission kept. The name fills them in; the type,
// the Daily book line and the P&L follow and are only shown.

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
  useDepartmentSuggestion: (name: string) => seedSuggestionQuery(name),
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
  commission_rate: null as number | null,
  answered: true, needs: null as string | null, wrong_way: false, is_negative_sales: false,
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

const IN = "In: money comes in";
const OUT = "Out: money goes out";
/** The In or Out card. */
const answer = (box: HTMLElement, name: string) => (
  within(box).getByRole("radio", { name: new RegExp(`^${name}`) })
);

/** Press the form's button once the name has been looked up. */
async function press(box: HTMLElement, name: string) {
  const button = within(box).getByRole("button", { name });
  await waitFor(() => expect(button).toBeEnabled());
  await userEvent.click(button);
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
    expect(screen.getByRole("button", { name: "Open Tobacco" })).toBeInTheDocument();
  });

  it("says Change on each row, and it opens the department", async () => {
    // Owner, 2026-12-23: this list says it in a word (UI-STANDARDS §7).
    departments = [TOBACCO];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Change" }));
    expect(await screen.findByRole("dialog", { name: "Edit Tobacco" })).toBeInTheDocument();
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
    await press(dialog, "Add department");
    expect(await within(dialog).findByText("That name is taken.")).toBeInTheDocument();
  });

  it("lists the setup fields like the register has them", () => {
    departments = [TOBACCO, LOTTERY];
    renderManager();
    expect(screen.getAllByRole("columnheader").map((h) => (h.textContent ?? "").replace(/[↕▲▼]/g, ""))).toEqual(
      ["POS no", "Department", "In or Out", "Tax", "Min age", "NACS", ""],
    );
    const lottery = screen.getByText("LOTTERY").closest("tr")!;
    expect(within(lottery).getByText("14")).toBeInTheDocument();
    expect(within(lottery).getByText("In")).toBeInTheDocument();
    expect(within(lottery).getByText("Non-taxable")).toBeInTheDocument();
    expect(within(lottery).getByText("18+")).toBeInTheDocument();
    expect(screen.getByText("2 departments")).toBeInTheDocument();
  });

  it("searches by name or register number and filters by In or Out", async () => {
    departments = [TOBACCO, {
      ...LOTTERY, name: "LOTTERY PAID OUT", department_type: "lottery_cash",
    }];
    renderManager();
    const search = screen.getByRole("searchbox", { name: "Search departments" });
    await userEvent.type(search, "14");
    expect(screen.queryByText("Tobacco")).not.toBeInTheDocument();
    expect(screen.getByText("LOTTERY PAID OUT")).toBeInTheDocument();
    await userEvent.clear(search);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Filter by In or Out" }), "in");
    expect(screen.getByText("Tobacco")).toBeInTheDocument();
    expect(screen.queryByText("LOTTERY PAID OUT")).not.toBeInTheDocument();
    expect(screen.getByText("1 department")).toBeInTheDocument();
  });

  it("picks In or Out from the name, and the rest follows", async () => {
    departments = [TOBACCO];
    renderManager();
    const dialog = await openAdd();
    // Nothing typed, nothing picked for them.
    for (const radio of within(dialog).getAllByRole("radio")) expect(radio).not.toBeChecked();
    expect(within(dialog).getAllByRole("radio")).toHaveLength(2);
    await userEvent.type(within(dialog).getByLabelText("Name"), "LOTTO");
    await waitFor(() => expect(answer(dialog, IN)).toBeChecked());
    expect(within(dialog).getByText("Picked from the name. Change it if it is wrong."))
      .toBeInTheDocument();
    // Lotto is never taxed (its type's rule, owner 2026-12-10): no box.
    expect(within(dialog).queryByRole("checkbox", { name: "Taxable (sales tax applies)" })).toBeNull();
    expect(within(dialog).getByText("This is never taxed.")).toBeInTheDocument();
    // The commission is ticked with the usual 5 (owner, 2026-12-23).
    expect(within(dialog).getByRole("checkbox", { name: "We keep a commission" })).toBeChecked();
    expect(within(dialog).getByRole("textbox", { name: /^Commission/ })).toHaveValue("5");
    await userEvent.type(within(dialog).getByLabelText(/^POS dept no/), "13");
    await userEvent.selectOptions(within(dialog).getByLabelText("Minimum age"), "18");
    await userEvent.type(within(dialog).getByLabelText(/^NACS product code/), "510");
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      name: "LOTTO", sort_order: 0, department_type: "lotto_sell", commission_rate: 0.05,
      is_taxable: false, nacs_code: "510", pos_codes: ["13"],
      parent_id: null, min_age: 18, tax_rate: null,
      // Lotto keeps no inventory by default and has no margin.
      track_inventory: false, is_negative_sales: false, retail_margin: null,
    })));
  });

  it("never saves what a half-typed name said", async () => {
    renderManager();
    const dialog = await openAdd();
    const name = within(dialog).getByLabelText("Name");
    await userEvent.type(name, "LOTTO");
    await waitFor(() => expect(answer(dialog, IN)).toBeChecked());
    await userEvent.type(name, " PAID OUT");
    // Still being looked up: no saving it as sold.
    expect(within(dialog).getByRole("button", { name: "Add department" })).toBeDisabled();
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      name: "LOTTO PAID OUT", department_type: "lotto_cash", commission_rate: 0,
    })));
  });

  it("keeps the person's answer over the name's, with the type that fits the name", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "LOTTO");
    await waitFor(() => expect(answer(dialog, IN)).toBeChecked());
    await userEvent.click(answer(dialog, OUT));
    // Prizes paid keep no commission: no box.
    expect(within(dialog).queryByRole("checkbox", { name: "We keep a commission" })).toBeNull();
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      department_type: "lotto_cash",
    })));
  });

  it("asks when the name does not say", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "PHONE CARDS");
    expect(await within(dialog).findByText("The name does not say. Please choose one."))
      .toBeInTheDocument();
    await press(dialog, "Add department");
    expect(within(dialog).getByText("Choose In or Out.")).toBeInTheDocument();
    expect(createDepartment).not.toHaveBeenCalled();
    await userEvent.click(answer(dialog, IN));
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      department_type: "other_money",
    })));
  });

  it("takes a department whose money goes out", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "COUPONS");
    await userEvent.click(answer(dialog, OUT));
    // Money going out is not taxed, and keeps no commission.
    expect(within(dialog).getByRole("checkbox", { name: "Taxable (sales tax applies)" })).not.toBeChecked();
    expect(within(dialog).queryByRole("checkbox", { name: "We keep a commission" })).toBeNull();
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      name: "COUPONS", department_type: "misc", is_negative_sales: true, commission_rate: 0,
    })));
  });

  it("puts a check cashed on its own type, not on the store's sales", async () => {
    // Cash handed over for a check comes back from the bank: taken off
    // the sales it would make the P&L wrong.
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "CHECK CASH");
    await waitFor(() => expect(answer(dialog, OUT)).toBeChecked());
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      department_type: "money_paid_out", is_negative_sales: false,
    })));
  });

  it("saves 0% as money that is all handed on", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "GROCERY");
    await waitFor(() => expect(answer(dialog, IN)).toBeChecked());
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "We keep a commission" }));
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Commission/ }), "0");
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      department_type: "other_money", commission_rate: 0,
    })));
  });

  it("offers a commission, off, on store sales, and saves the percent typed", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), "GIFT CARDS");
    await waitFor(() => expect(answer(dialog, IN)).toBeChecked());
    const keep = within(dialog).getByRole("checkbox", { name: "We keep a commission" });
    expect(keep).not.toBeChecked();
    await userEvent.click(keep);
    await press(dialog, "Add department");
    expect(within(dialog).getByText("Enter your percent from 0 to 100, like 5, or untick the box.")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Commission/ }), "3.5");
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      department_type: "commission_sale", commission_rate: 0.035,
    })));
  });

  it("keeps a commission department one when it is opened and saved", async () => {
    departments = [{
      ...BASE, id: 8, name: "Gift cards", department_type: "commission_sale",
      commission_rate: 0.1, pos_codes: ["21"],
    }];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open Gift cards" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("checkbox", { name: "We keep a commission" })).toBeChecked();
    await press(dialog, "Save changes");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(8, expect.objectContaining({
      department_type: "commission_sale", commission_rate: 0.1,
    })));
  });

  it("leaves a saved answer and percent alone when only the name changes", async () => {
    departments = [{ ...LOTTERY, commission_rate: 0.06 }];
    renderManager();
    expect(screen.getByText("6% commission")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open LOTTERY" }));
    const dialog = await screen.findByRole("dialog");
    const name = within(dialog).getByLabelText("Name");
    await userEvent.clear(name);
    await userEvent.type(name, "Snacks");
    await press(dialog, "Save changes");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(7, expect.objectContaining({
      name: "Snacks", department_type: "lottery_sell", commission_rate: 0.06,
    })));
  });

  it("flags one the register sends the other way", async () => {
    departments = [{ ...LOTTERY, wrong_way: true }];
    renderManager();
    expect(screen.getByText("Check this")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open LOTTERY" }));
    expect(within(await screen.findByRole("dialog")).getByText(/mostly sends this one as a minus/))
      .toBeInTheDocument();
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
    // The register's number and name are filled in, and the name says what it is.
    expect(within(dialog).getByLabelText("Name")).toHaveValue("MONEY ORDER");
    expect(within(dialog).getByLabelText(/^POS dept no/)).toHaveValue("4");
    await waitFor(() => expect(answer(dialog, IN)).toBeChecked());
    await press(dialog, "Add department");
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
    await press(dialog, "Add department");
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
    await press(dialog, "Add department");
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
    await press(dialog, "Save changes");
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
    await press(dialog, "Add department");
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
    await press(dialog, "Add department");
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
    await press(dialog, "Save changes");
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
      within(dialog).getByLabelText(/^POS dept no/), answer(dialog, IN)]) {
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
      ["N.º POS", "Departamento", "Entra o sale", "Impuesto", "Edad mín.", "NACS", ""],
    );
    const row = screen.getByText("Tobacco").closest("tr")!;
    expect(within(row).getByText("Entra")).toBeInTheDocument();
    expect(within(row).getByText("Gravable")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Abrir Tobacco" }));
    const dialog = await screen.findByRole("dialog", { name: "Editar Tobacco" });
    expect(within(dialog).getByLabelText(/^Departamento principal/)).toHaveDisplayValue("Ninguno (principal)");
    expect(within(dialog).getByLabelText("Edad mínima")).toHaveDisplayValue("21+");
    expect(englishLeftovers(dialog, ["dept."])).toEqual([]);
  });
});

// Owner, 2026-12-23: where the money goes follows from In or Out and is
// only said, with what the P&L does. A line that does not exist yet is
// shown as new and made only by the person's Save; the place is changed
// on the Chart of accounts page.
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

describe("what follows from In or Out", () => {
  /** The words under the two questions: [Daily book, Retail P&L]. */
  const said = (box: HTMLElement) => (
    within(box).getAllByRole("definition").map((d) => d.textContent)
  );
  async function add(name: string) {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText("Name"), name);
    return dialog;
  }

  it("is not shown without the register feed", async () => {
    const dialog = await add("Grocery");
    await waitFor(() => expect(answer(dialog, IN)).toBeChecked());
    expect(within(dialog).queryByRole("definition")).not.toBeInTheDocument();
  });

  it("leaves out the line for a person without the Chart of accounts box", async () => {
    accounts = chart();
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["departments.create", "departments.update"],
    });
    const dialog = await add("Grocery");
    await waitFor(() => expect(said(dialog)).toEqual(["All of it is your income"]));
  });

  it("says where store sales go, and sends nothing extra", async () => {
    accounts = chart();
    const dialog = await add("Grocery");
    await waitFor(() => expect(said(dialog)).toEqual([
      "In · Store sales (Taxable / Non tax)", "All of it is your income",
    ]));
    // Only said: no list to pick a line from.
    expect(within(dialog).queryByRole("button", { name: /Change where/ })).toBeNull();
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledTimes(1));
    expect(createDepartment.mock.calls[0][0]).not.toHaveProperty("book_line");
  });

  it("follows the commission as it is typed", async () => {
    accounts = chart();
    const dialog = await add("LOTTERY");
    await waitFor(() => expect(said(dialog)).toEqual([
      "In · Lottery sales (new line)", "Only your 5% is your income",
    ]));
    const percent = within(dialog).getByRole("textbox", { name: /^Commission/ });
    await userEvent.clear(percent);
    await userEvent.type(percent, "6");
    expect(said(dialog)[1]).toBe("Only your 6% is your income");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "We keep a commission" }));
    expect(said(dialog)[1]).toBe("None of it is your income");
  });

  it("takes a coupon off the sales, and leaves a prize or a check alone", async () => {
    accounts = chart();
    const dialog = await add("COUPONS");
    await userEvent.click(answer(dialog, OUT));
    await waitFor(() => expect(said(dialog)).toEqual([
      "Out · Payouts (new line)", "Taken off your sales",
    ]));
    const name = within(dialog).getByLabelText("Name");
    await userEvent.clear(name);
    await userEvent.type(name, "LOTTERY PAID OUT");
    await waitFor(() => expect(said(dialog)).toEqual([
      "Out · Lottery paid out (new line)", "Does not change it",
    ]));
    await userEvent.clear(name);
    await userEvent.type(name, "CHECK CASH");
    await waitFor(() => expect(said(dialog)).toEqual([
      "Out · Money paid out for others (new line)", "Does not change it",
    ]));
  });

  it("shows a line it does not have as new, and makes it with the save", async () => {
    accounts = chart();
    const dialog = await add("LOTTERY PAID OUT");
    await waitFor(() => expect(answer(dialog, OUT)).toBeChecked());
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledTimes(1));
    expect(createDepartment.mock.calls[0][0]).toMatchObject({
      department_type: "lottery_cash", book_line: "new", book_line_name: "Lottery paid out",
    });
  });

  it("uses the line of that name the store already has", async () => {
    accounts = chart([line("line:9", { name: "lottery sales", category: "liability" })]);
    const dialog = await add("LOTTERY");
    await waitFor(() => expect(said(dialog)[0]).toBe("In · lottery sales"));
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledTimes(1));
    expect(createDepartment.mock.calls[0][0]).toMatchObject({ book_line: "line:9" });
  });

  it("follows the type's own line once the store has it", async () => {
    accounts = chart([line("line:9", { name: "Scratch", type_key: "lottery_sell", category: "liability" })]);
    const dialog = await add("LOTTERY");
    await waitFor(() => expect(said(dialog)[0]).toBe("In · Scratch"));
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledTimes(1));
    expect(createDepartment.mock.calls[0][0]).not.toHaveProperty("book_line");
  });

  it("keeps the place picked on the Chart of accounts page", async () => {
    accounts = chart([line("line:9", { name: "Scratch", category: "revenue" })]);
    departments = [{ ...LOTTERY, book_line: "line:9", book_line_from_type: false }];
    renderManager();
    // The list says it too.
    const row = screen.getByText("LOTTERY").closest("tr")!;
    expect(within(row).getByText("Scratch")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open LOTTERY" }));
    const dialog = await screen.findByRole("dialog");
    // The line's own kind of money counts, not the type's.
    expect(said(dialog)).toEqual(["In · Scratch", "All of it is your income"]);
    await press(dialog, "Save changes");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledTimes(1));
    expect(updateDepartment.mock.calls[0][1]).not.toHaveProperty("book_line");
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    try {
      accounts = chart();
      renderManager();
      await userEvent.click(screen.getAllByRole("button", { name: /Agregar departamento/ })[0]);
      const dialog = await screen.findByRole("dialog");
      await userEvent.type(within(dialog).getByLabelText("Nombre"), "LOTTO");
      await waitFor(() => expect(answer(dialog, "Entra: el dinero entra")).toBeChecked());
      expect(within(dialog).getByText("Solo su 5 % es ingreso suyo")).toBeInTheDocument();
      expect(englishLeftovers(dialog, ["dept.way.", "dept.pl.", "dept.commission.", "dept.result."]))
        .toEqual([]);
    } finally {
      setLanguage("en");
    }
  });
});

// Owner, 2026-12-23: "22 are done. 3 need you." Only what is unclear is
// asked, one at a time.
describe("the departments that need an answer", () => {
  const PHONE = {
    ...BASE, id: 21, name: "Phone cards", pos_codes: ["31"], answered: false, needs: "kind",
  };
  const PRIZES = {
    ...BASE, id: 22, name: "Lottery Paid Out", pos_codes: ["32"], answered: false, needs: "kind",
  };
  const ask = () => screen.getByRole("region", { name: "Departments that need you" });

  it("asks nothing when every one is settled, or without the Edit box", () => {
    departments = [TOBACCO, LOTTERY];
    const { unmount } = renderManager();
    expect(screen.queryByRole("region", { name: "Departments that need you" })).toBeNull();
    unmount();
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["day_close.read", "departments.create"] });
    departments = [TOBACCO, PHONE];
    renderManager();
    expect(screen.queryByRole("region", { name: "Departments that need you" })).toBeNull();
  });

  it("asks one at a time and goes to the next after a save", async () => {
    departments = [TOBACCO, LOTTERY, PHONE, PRIZES];
    renderManager();
    expect(ask()).toHaveTextContent("2 are done. 2 need you.");
    expect(within(ask()).getByRole("heading", { name: /Phone cards/ })).toHaveTextContent("Number 31");
    expect(within(ask()).queryByText("Lottery Paid Out")).toBeNull();
    // Unclear: nothing is picked, and a quick Save asks.
    for (const radio of within(ask()).getAllByRole("radio")) expect(radio).not.toBeChecked();
    await press(ask(), "Save and next");
    expect(within(ask()).getByText("Choose In or Out.")).toBeInTheDocument();
    expect(updateDepartment).not.toHaveBeenCalled();
    await userEvent.click(answer(ask(), IN));
    await press(ask(), "Save and next");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(21, {
      department_type: "other_money", is_negative_sales: false, commission_rate: 0,
    }));
    // The next one, its answer read from its name, with the focus on it.
    const next = await within(ask()).findByRole("heading", { name: /Lottery Paid Out/ });
    expect(next).toHaveFocus();
    expect(ask()).toHaveTextContent("3 are done. 1 needs you.");
    expect(answer(ask(), OUT)).toBeChecked();
    await press(ask(), "Save and next");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(22, {
      department_type: "lottery_cash", is_negative_sales: false, commission_rate: 0,
    }));
    await waitFor(() => expect(
      screen.queryByRole("region", { name: "Departments that need you" }),
    ).toBeNull());
  });

  it("puts one off with Not now, and offers it again", async () => {
    departments = [PHONE];
    renderManager();
    expect(ask()).toHaveTextContent("1 needs you.");
    expect(ask()).not.toHaveTextContent("done");
    await userEvent.click(within(ask()).getByRole("button", { name: "Not now" }));
    expect(within(ask()).queryByRole("radio")).toBeNull();
    await userEvent.click(within(ask()).getByRole("button", { name: "Answer now" }));
    expect(within(ask()).getByRole("heading", { name: /Phone cards/ })).toBeInTheDocument();
    expect(updateDepartment).not.toHaveBeenCalled();
  });

  it("keeps the one whose save was refused, with the reason", async () => {
    updateDepartment.mockRejectedValue(new ApiError(409, "Somebody changed it.", null));
    departments = [PHONE];
    renderManager();
    await userEvent.click(answer(ask(), IN));
    await press(ask(), "Save and next");
    expect(await within(ask()).findByText("Somebody changed it.")).toBeInTheDocument();
    expect(within(ask()).getByRole("heading", { name: /Phone cards/ })).toBeInTheDocument();
  });

  it("asks a settled one only for the line it has none of", async () => {
    accounts = chart();
    departments = [{
      ...LOTTERY, commission_rate: 0.05, needs: "line", book_line: "none",
    }];
    renderManager();
    expect(within(ask()).getByText("Its sales are on no Daily book line yet.")).toBeInTheDocument();
    expect(answer(ask(), IN)).toBeChecked();
    await press(ask(), "Save and next");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(7, {
      department_type: "lottery_sell", is_negative_sales: false, commission_rate: 0.05,
      book_line: "new", book_line_name: "Lottery sales",
    }));
  });

  it("starts an unsaid commission from the usual percent", async () => {
    departments = [{ ...LOTTERY, answered: false, needs: "commission" }];
    renderManager();
    expect(within(ask()).getByText("Tell us what you keep from its sales.")).toBeInTheDocument();
    expect(within(ask()).getByRole("textbox", { name: /^Commission/ })).toHaveValue("5");
    await userEvent.click(within(ask()).getByRole("checkbox", { name: "We keep a commission" }));
    await press(ask(), "Save and next");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(7, {
      department_type: "lottery_sell", is_negative_sales: false, commission_rate: 0,
    }));
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    departments = [TOBACCO, PHONE];
    renderManager();
    const box = screen.getByRole("region", { name: "Departamentos que lo necesitan" });
    expect(box).toHaveTextContent("1 está listo. 1 lo necesita.");
    expect(englishLeftovers(box, ["dept."])).toEqual([]);
    setLanguage("en");
  });
});
