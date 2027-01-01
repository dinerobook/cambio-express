import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { seedSuggestionQuery, seedTypesQuery } from "../test/departmentTypes";

import DepartmentsManager from "./DepartmentsManager";
import { ToastProvider } from "./ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { pickFilter } from "../test/filters";

// The store's department setup (Setup → Departments). Pinned: the empty
// catalog offers Add department, the default departments and Import, and
// nothing is made before a press; a department
// deletes only with the Delete box; a
// refused save shows inside the popup; the Modisoft-style setup
// fields (register number, type, tax, age, NACS) are sent as typed;
// a register number already held by another department is caught at
// the field; the list searches by name and number and filters by type.
// The form asks one of five types (owner, 2026-12-23), each with its
// own box: Taxable for Merchandise, the commission for Lottery and
// Service. The name fills them in, and says so when the pick looks
// wrong. In or Out is the Chart of accounts', never asked here.

const createDepartment = vi.fn();
const updateDepartment = vi.fn();
const readDepartments = vi.fn();
const deleteDepartment = vi.fn();
const addDefaultDepartments = vi.fn();
const FUEL_DEFAULT = {
  key: "fuel", name: "Fuel", type_group: "fuel", side: "in", pos_codes: ["1024"],
  fixed: true, register_name: null, existing_name: null, deleted: false,
};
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
  useDefaultDepartments: () => ({
    data: { departments: [FUEL_DEFAULT], places: true }, isError: false, refetch: vi.fn(),
  }),
  addDefaultDepartments: (...a: unknown[]) => addDefaultDepartments(...a),
  createDepartment: (...a: unknown[]) => createDepartment(...a),
  updateDepartment: (...a: unknown[]) => updateDepartment(...a),
  readDepartments: () => readDepartments(),
  deleteDepartment: (...a: unknown[]) => deleteDepartment(...a),
}));

const BASE = {
  type_group: "merchandise", department_type: "merchandise",
  is_taxable: true, tax_rate: null as number | null,
  min_age: null,
  nacs_code: "", pos_codes: [] as string[],
  book_line: "merchandise", waiting: false,
  commission_rate: null as number | null, commission_since: null as string | null,
  is_discountable: false, is_department_key: false, is_coupon_key: false,
  on_till_report: false, is_ebt: false,
  answered: true, needs: null as string | null, wrong_way: false, is_negative_sales: false,
};
const TOBACCO = { ...BASE, id: 4, name: "Tobacco", min_age: 21, nacs_code: "400", pos_codes: ["9"] };
const LOTTERY = {
  ...BASE, id: 7, name: "LOTTERY", type_group: "lottery", department_type: "lottery_sell",
  is_taxable: false, min_age: 18, nacs_code: "510", pos_codes: ["14"],
};

function renderManager(
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ToastProvider>
          <DepartmentsManager />
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const typeBox = (box: HTMLElement) => (
  within(box).getByRole<HTMLSelectElement>("combobox", { name: /^Department Type/ })
);
/** The type picked now, as the box shows it. */
const typeOf = (box: HTMLElement) => typeBox(box).selectedOptions[0]?.textContent;
const NO_TYPE = "— Select —";
const NEGATIVE = "Negative Department (Money Goes Out)";
const negative = (box: HTMLElement) => within(box).getByRole("checkbox", { name: NEGATIVE });
const percentBox = (box: HTMLElement) => (
  within(box).queryByRole("textbox", { name: /^Your Commission/ })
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
  return screen.findByRole("dialog", { name: "Add department" });
}

beforeEach(() => {
  setCurrentIdentity(TEST_ADMIN);
  missing = [];
  accounts = null;
  createDepartment.mockReset().mockResolvedValue({});
  updateDepartment.mockReset().mockResolvedValue({});
  readDepartments.mockReset().mockImplementation(async () => ({ departments }));
  deleteDepartment.mockReset().mockResolvedValue(undefined);
  addDefaultDepartments.mockReset().mockResolvedValue({ created: 1 });
  departments = [];
});

describe("<DepartmentsManager>", () => {
  it("an empty list offers the default departments", async () => {
    // Owner, 2026-12-31: "ek button banao import default department k
    // naam se us ko press karne per sub ban jaye". Until then there was
    // no ready-made list at all (2026-12-16); nothing is made by itself.
    renderManager();
    expect(screen.getByText("No departments yet")).toBeInTheDocument();
    // In the page's head, and again in the card of the empty list.
    for (const name of ["+ Add department", "Import default departments", "Import"]) {
      expect(screen.getAllByRole("button", { name })).toHaveLength(2);
    }
    await userEvent.click(screen.getAllByRole("button", { name: "Import default departments" })[1]);
    const dialog = await screen.findByRole("dialog", { name: "Import default departments" });
    expect(addDefaultDepartments).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Add 1 department" }));
    await waitFor(() => expect(addDefaultDepartments).toHaveBeenCalledWith([
      { key: "fuel", pos_codes: ["1024"] },
    ]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("without Add there is no import and no default departments", () => {
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["day_close.read", "departments.update"] });
    renderManager();
    for (const name of ["+ Add department", "Import default departments", "Import"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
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
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Tobacco 2");
    await userEvent.selectOptions(typeBox(dialog), "Merchandise");
    await press(dialog, "Add department");
    expect(await within(dialog).findByText("That name is taken.")).toBeInTheDocument();
  });

  it("lists the setup fields like the register has them", () => {
    departments = [TOBACCO, { ...LOTTERY, commission_rate: 0.05 }];
    renderManager();
    expect(screen.getAllByRole("columnheader").map((h) => (h.textContent ?? "").replace(/[↕▲▼]/g, ""))).toEqual(
      ["POS No", "Department", "Type", "Tax", "Min Age", "NACS", ""],
    );
    const lottery = screen.getByText("LOTTERY").closest("tr")!;
    expect(within(lottery).getByText("14")).toBeInTheDocument();
    expect(within(lottery).getByText("Lottery")).toBeInTheDocument();
    expect(within(lottery).getByText("5% commission")).toBeInTheDocument();
    expect(within(lottery).getByText("Non Taxable")).toBeInTheDocument();
    expect(within(lottery).getByText("18+")).toBeInTheDocument();
    expect(screen.getByText("2 departments")).toBeInTheDocument();
  });

  it("searches by name or register number and filters by type", async () => {
    departments = [TOBACCO, { ...LOTTERY, name: "LOTTERY PAID OUT", is_negative_sales: true }];
    renderManager();
    expect(screen.getByText("Negative Department")).toBeInTheDocument();
    const search = screen.getByRole("searchbox", { name: "Search" });
    await userEvent.type(search, "14");
    expect(screen.queryByText("Tobacco")).not.toBeInTheDocument();
    expect(screen.getByText("LOTTERY PAID OUT")).toBeInTheDocument();
    await userEvent.clear(search);
    await pickFilter("Type", "merchandise");
    expect(screen.getByText("Tobacco")).toBeInTheDocument();
    expect(screen.queryByText("LOTTERY PAID OUT")).not.toBeInTheDocument();
    expect(screen.getByText("1 department")).toBeInTheDocument();
  });

  it("picks the type from the name, and opens its box", async () => {
    departments = [TOBACCO];
    renderManager();
    const dialog = await openAdd();
    // Five types, nothing typed, nothing picked for them.
    expect(within(typeBox(dialog)).getAllByRole("option").map((o) => o.textContent)).toEqual(
      [NO_TYPE, "Merchandise", "Lottery", "Service", "Fuel", "Misc (Other Income)"],
    );
    expect(typeOf(dialog)).toBe(NO_TYPE);
    expect(within(dialog).queryByRole("group", { name: "Is it taxed?" })).toBeNull();
    expect(percentBox(dialog)).toBeNull();
    // In or Out is the Chart of accounts': not a word of it here.
    expect(within(dialog).queryByText(/Daily book line|In or Out/)).toBeNull();
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "LOTTO");
    await waitFor(() => expect(typeOf(dialog)).toBe("Lottery"));
    expect(within(dialog).getByText("Picked from the name. Change it if it is wrong."))
      .toBeInTheDocument();
    // The lottery is never taxed; its commission starts at the usual 5.
    expect(within(dialog).queryByRole("group", { name: "Is it taxed?" })).toBeNull();
    expect(percentBox(dialog)).toHaveValue("5");
    await userEvent.type(within(dialog).getByLabelText(/^POS Dept No/), "13");
    await userEvent.selectOptions(within(dialog).getByLabelText("Age Restriction"), "18");
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      name: "LOTTO", type_group: "lottery", commission_rate: 0.05,
      is_taxable: false, pos_codes: ["13"],
      min_age: 18, is_negative_sales: false,
    })));
  });

  // Owner, 2026-12-23: every field of Gilbarco's Department Maintenance.
  it("has every field of the register's department screen, with its defaults", async () => {
    renderManager();
    const dialog = await openAdd();
    const nacs = within(dialog).getByLabelText(/^Network Product Code/);
    expect(nacs).toHaveValue("400");
    const ticks = [
      "Food Stampable (EBT)", "Discountable", "May Appear As A Department Key",
      "Is A Coupon Key", "Show On The Till Close Report",
    ];
    for (const name of ticks) {
      const box = within(dialog).getByRole("checkbox", { name });
      expect(box).not.toBeChecked();
      await userEvent.click(box);
    }
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Snacks");
    await userEvent.clear(nacs);
    await userEvent.type(nacs, "434");
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      type_group: "merchandise", nacs_code: "434", is_ebt: true, is_discountable: true,
      is_department_key: true, is_coupon_key: true, on_till_report: true,
    })));
  });

  it("never saves what a half-typed name said", async () => {
    renderManager();
    const dialog = await openAdd();
    const name = within(dialog).getByLabelText(/^Name/);
    await userEvent.type(name, "LOTTO");
    await waitFor(() => expect(typeOf(dialog)).toBe("Lottery"));
    await userEvent.type(name, " PAID OUT");
    // Still being looked up: no saving it as sold.
    expect(within(dialog).getByRole("button", { name: "Add department" })).toBeDisabled();
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledTimes(1));
    expect(createDepartment.mock.calls[0][0]).toMatchObject({
      name: "LOTTO PAID OUT", type_group: "lottery", is_negative_sales: true,
    });
    // Nothing is kept of a prize: no percent is asked or sent.
    expect(createDepartment.mock.calls[0][0]).not.toHaveProperty("commission_rate");
  });

  it("asks when the name does not say, and a service's percent too", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "PHONE CARDS");
    expect(await within(dialog).findByText("The name does not say. Please choose one."))
      .toBeInTheDocument();
    await press(dialog, "Add department");
    expect(within(dialog).getByText("Choose a type.")).toBeInTheDocument();
    await userEvent.selectOptions(typeBox(dialog), "Service");
    await press(dialog, "Add department");
    expect(within(dialog).getByText("Enter your percent from 0 to 100, like 5.")).toBeInTheDocument();
    expect(createDepartment).not.toHaveBeenCalled();
    await userEvent.type(percentBox(dialog)!, "3.5");
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      type_group: "services", commission_rate: 0.035,
    })));
  });

  it("starts a fee at 100 and a money order at 0", async () => {
    renderManager();
    const dialog = await openAdd();
    const name = within(dialog).getByLabelText(/^Name/);
    await userEvent.type(name, "MONEY ORDER");
    await waitFor(() => expect(typeOf(dialog)).toBe("Service"));
    expect(percentBox(dialog)).toHaveValue("0");
    await userEvent.type(name, " FEE");
    await waitFor(() => expect(percentBox(dialog)).toHaveValue("100"));
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      type_group: "services", commission_rate: 1,
    })));
  });

  // "MONEY TRANSFER FEE" under Misc is how another back office got it
  // wrong (owner, 2026-12-23): said by name, the person decides.
  it("says when the type does not look like the name, and lets the person decide", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "MONEY ORDER FEE");
    await waitFor(() => expect(typeOf(dialog)).toBe("Service"));
    expect(within(dialog).queryByText(/This name looks like/)).toBeNull();
    await userEvent.selectOptions(typeBox(dialog), "Misc (Other Income)");
    expect(within(dialog).getByText("This name looks like Service.")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Use Service" }));
    expect(typeOf(dialog)).toBe("Service");
    expect(percentBox(dialog)).toHaveValue("100");
    await userEvent.selectOptions(typeBox(dialog), "Misc (Other Income)");
    expect(percentBox(dialog)).toBeNull();
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledTimes(1));
    expect(createDepartment.mock.calls[0][0]).toMatchObject({ type_group: "misc" });
  });

  it("takes a negative department, and says when the tick looks forgotten", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "CHECK CASH");
    await waitFor(() => expect(negative(dialog)).toBeChecked());
    expect(percentBox(dialog)).toBeNull();
    await userEvent.click(negative(dialog));
    expect(within(dialog).getByText("This name reads like money paid out.")).toBeInTheDocument();
    expect(percentBox(dialog)).toHaveValue("0");
    await userEvent.click(negative(dialog));
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      type_group: "services", is_negative_sales: true,
    })));
  });

  it("leaves a saved answer and percent alone when only the name changes", async () => {
    departments = [{ ...LOTTERY, commission_rate: 0.06 }];
    renderManager();
    expect(screen.getByText("6% commission")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open LOTTERY" }));
    const dialog = await screen.findByRole("dialog");
    const name = within(dialog).getByLabelText(/^Name/);
    await userEvent.clear(name);
    await userEvent.type(name, "Snacks");
    expect(within(dialog).queryByLabelText(/^Starts On/)).toBeNull();
    await press(dialog, "Save changes");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledTimes(1));
    expect(updateDepartment.mock.calls[0][1]).toMatchObject({
      name: "Snacks", type_group: "lottery", commission_rate: 0.06,
    });
    expect(updateDepartment.mock.calls[0][1]).not.toHaveProperty("commission_since");
  });

  it("says a name that is missing or taken beside the box, and sends nothing", async () => {
    departments = [TOBACCO, LOTTERY];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open LOTTERY" }));
    const dialog = await screen.findByRole("dialog");
    const name = within(dialog).getByLabelText(/^Name/);
    await userEvent.clear(name);
    await press(dialog, "Save changes");
    expect(within(dialog).getByText("Type a name.")).toBeInTheDocument();
    await userEvent.type(name, "tobacco");
    await press(dialog, "Save changes");
    expect(name).toHaveAccessibleDescription(/Tobacco/);
    expect(updateDepartment).not.toHaveBeenCalled();
  });

  it("keeps the saved type and tick when the name says nothing for sure", async () => {
    departments = [
      { ...LOTTERY, id: 8, name: "WINNERS", is_negative_sales: true, commission_rate: null },
      { ...BASE, id: 9, name: "KEY COPY", type_group: "services", department_type: "service", commission_rate: 1 },
    ];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open WINNERS" }));
    let dialog = await screen.findByRole("dialog");
    expect(typeOf(dialog)).toBe("Lottery");
    expect(negative(dialog)).toBeChecked();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Open KEY COPY" }));
    dialog = await screen.findByRole("dialog");
    expect(typeOf(dialog)).toBe("Service");
    expect(within(dialog).queryByText(/looks like/i)).toBeNull();
  });

  it("says on the row from which day a percent counts", () => {
    departments = [{ ...LOTTERY, commission_rate: 0.06, commission_since: "2026-11-01" }];
    renderManager();
    expect(screen.getByText("6% commission, from Nov 1, 2026")).toBeInTheDocument();
  });

  // A percent changed today must not move an old month's P&L (owner,
  // 2026-12-23).
  it("asks from which day a changed commission counts", async () => {
    departments = [{ ...LOTTERY, commission_rate: 0.05 }];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open LOTTERY" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.clear(percentBox(dialog)!);
    await userEvent.type(percentBox(dialog)!, "6");
    expect(within(dialog).getByText("The days before keep the old percent.")).toBeInTheDocument();
    const since = within(dialog).getByLabelText(/^Starts On/);
    await userEvent.clear(since);
    await userEvent.type(since, "2026-01-01");
    await press(dialog, "Save changes");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(7, expect.objectContaining({
      commission_rate: 0.06, commission_since: "2026-01-01",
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
    const dialog = await screen.findByRole("dialog", { name: "Add department" });
    // The register's number and name are filled in, and the name says what it is.
    expect(within(dialog).getByLabelText(/^Name/)).toHaveValue("MONEY ORDER");
    expect(within(dialog).getByLabelText(/^POS Dept No/)).toHaveValue("4");
    await waitFor(() => expect(typeOf(dialog)).toBe("Service"));
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(expect.objectContaining({
      name: "MONEY ORDER", type_group: "services", pos_codes: ["4"],
    })));
  });

  const LOTTO_NUMBER = {
    code: "31", name: "Lotto Ticket", first_day: "2026-12-01", last_day: "2026-12-09",
    last_amount: 40, fits: { id: 8, name: "Lotto Sales" },
  };
  const LOTTO = { ...LOTTERY, id: 8, name: "Lotto Sales", pos_codes: [] as string[] };

  it("a number that fits a department asks first", async () => {
    departments = [TOBACCO, LOTTO];
    missing = [LOTTO_NUMBER];
    renderManager();
    const setUp = () => userEvent.click(screen.getByRole("button", { name: "Set up department number 31" }));
    await setUp();
    let dialog = await screen.findByRole("dialog", { name: "Register number 31" });
    expect(dialog).toHaveTextContent("Your register calls it Lotto Ticket.");
    expect(dialog).toHaveTextContent("Is this your Lotto Sales?");
    // No: another one, the form opens with what the register says.
    await userEvent.click(within(dialog).getByRole("button", { name: "No, add a new one" }));
    dialog = await screen.findByRole("dialog", { name: "Add department" });
    expect(within(dialog).getByLabelText(/^Name/)).toHaveValue("Lotto Ticket");
    expect(within(dialog).getByLabelText(/^POS Dept No/)).toHaveValue("31");
    expect(updateDepartment).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    // Yes: only its number is saved, and no second one is made.
    await setUp();
    dialog = await screen.findByRole("dialog", { name: "Register number 31" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, it is" }));
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(8, { pos_codes: ["31"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(createDepartment).not.toHaveBeenCalled();
  });

  it("a number that fits is added to what the department has by now", async () => {
    departments = [LOTTO];
    missing = [LOTTO_NUMBER];
    // Somebody gave it 12 since this page was opened.
    readDepartments.mockResolvedValue({ departments: [{ ...LOTTO, pos_codes: ["12"] }] });
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Set up department number 31" }));
    const dialog = await screen.findByRole("dialog", { name: "Register number 31" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, it is" }));
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(8, { pos_codes: ["12", "31"] }));
  });

  it("says in the popup why the number could not be saved", async () => {
    departments = [LOTTO];
    missing = [LOTTO_NUMBER];
    updateDepartment.mockRejectedValue(
      new ApiError(409, "POS dept no 31 already belongs to 'Beer'.", null),
    );
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Set up department number 31" }));
    const dialog = await screen.findByRole("dialog", { name: "Register number 31" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, it is" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("already belongs to 'Beer'");
  });

  it("without Edit the form opens at once", async () => {
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["day_close.read", "departments.create"] });
    departments = [LOTTO];
    missing = [LOTTO_NUMBER];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Set up department number 31" }));
    expect(await screen.findByRole("dialog", { name: "Add department" })).toBeInTheDocument();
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
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "CIGAR");
    await userEvent.type(within(dialog).getByLabelText(/^POS Dept No/), "3, 9");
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
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "CIGAR 2");
    await userEvent.type(within(dialog).getByLabelText(/^POS Dept No/), "3");
    await press(dialog, "Add department");
    expect(await within(dialog).findByText(/already belongs to 'CIGAR'/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("saves an edit as the complete register-number list and clears the age", async () => {
    departments = [TOBACCO];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open Tobacco" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Tobacco" });
    const pos = within(dialog).getByLabelText(/^POS Dept No/);
    expect(pos).toHaveValue("9");
    await userEvent.type(pos, ", 27");
    await userEvent.selectOptions(within(dialog).getByLabelText("Age Restriction"), "");
    await press(dialog, "Save changes");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(4, expect.objectContaining({
      name: "Tobacco", type_group: "merchandise",
      is_taxable: true, nacs_code: "400", pos_codes: ["9", "27"],
      min_age: 0,
    })));
  });

  // Owner, 2026-12-23: Merchandise opens Taxable / Non Taxable, as the
  // register's tax group; the rate itself is the store's.
  it("saves Taxable or Non Taxable for merchandise", async () => {
    renderManager();
    const dialog = await openAdd();
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Grocery");
    await waitFor(() => expect(typeOf(dialog)).toBe("Merchandise"));
    expect(within(dialog).getByRole("button", { name: "Taxable" }))
      .toHaveAttribute("aria-pressed", "true");
    await userEvent.click(within(dialog).getByRole("button", { name: "Non Taxable" }));
    await press(dialog, "Add department");
    await waitFor(() => expect(createDepartment).toHaveBeenCalledWith(
      expect.objectContaining({ name: "Grocery", is_taxable: false }),
    ));
  });

  it("warns before a new type takes the tax off a saved department", async () => {
    departments = [TOBACCO];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open Tobacco" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.selectOptions(typeBox(dialog), "Fuel");
    expect(within(dialog).getByText("Saving this takes off: Taxable.")).toBeInTheDocument();
    await press(dialog, "Save changes");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(4, expect.objectContaining({
      type_group: "fuel", is_taxable: false,
    })));
  });

  // Owner, 2026-12-23 ("sirf gilbarco wali field rakho"): what the
  // register's screen does not have is not asked, and never sent.
  it("asks and sends nothing Gilbarco's screen does not have", async () => {
    departments = [TOBACCO];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open Tobacco" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Tobacco" });
    expect(dialog.querySelector("details")).toBeNull();
    expect(within(dialog).queryByText(
      /More settings|Track inventory|deli|margin|ring|icon|Parent|Sort order|certain hours/,
    )).toBeNull();
    await press(dialog, "Save changes");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalled());
    expect(Object.keys(updateDepartment.mock.calls[0][1] as object).sort()).toEqual([
      "is_coupon_key", "is_department_key", "is_discountable",
      "is_ebt", "is_negative_sales", "is_taxable", "min_age", "nacs_code", "name",
      "on_till_report", "pos_codes", "tax_rate", "type_group",
    ]);
  });

  // Owner, 2026-12-23: Taxable has a box for how much the tax is.
  it("asks how much the sales tax is, beside Taxable only", async () => {
    departments = [{ ...TOBACCO, tax_rate: 0.0825 }];
    renderManager();
    expect(screen.getByText("Taxable · 8.25%")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open Tobacco" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Tobacco" });
    const rate = () => within(dialog).queryByRole("textbox", { name: /^Sales Tax/ });
    expect(rate()).toHaveValue("8.25");
    await userEvent.clear(rate()!);
    await userEvent.type(rate()!, "825");
    await press(dialog, "Save changes");
    expect(within(dialog).getByText("Enter a number from 0 to 100, like 8.25."))
      .toBeInTheDocument();
    expect(updateDepartment).not.toHaveBeenCalled();
    await userEvent.clear(rate()!);
    await userEvent.type(rate()!, "7.5");
    await press(dialog, "Save changes");
    await waitFor(() => expect(updateDepartment).toHaveBeenLastCalledWith(
      TOBACCO.id, expect.objectContaining({ is_taxable: true, tax_rate: 0.075 }),
    ));
  });

  it("has no percent box, and takes the percent off, when Non Taxable", async () => {
    departments = [{ ...TOBACCO, tax_rate: 0.0825 }];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: "Open Tobacco" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Tobacco" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Non Taxable" }));
    expect(within(dialog).queryByRole("textbox", { name: /^Sales Tax/ })).toBeNull();
    await press(dialog, "Save changes");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(
      TOBACCO.id, expect.objectContaining({ is_taxable: false, tax_rate: 0 }),
    ));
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
    expect(within(dialog).getByLabelText("Restricción de edad")).toHaveDisplayValue("21+");
    expect(englishLeftovers(dialog, ["dept."])).toEqual([]);
  });
});

// Owner, 2026-12-23: a department never takes a Daily book line by
// itself; In or Out is said on the Chart of accounts.
describe("the Daily book", () => {
  const chart = {
    layout: [{
      column: "sales", label: "In",
      sections: [{ key: "store_lines", label: "Your Lines", fields: [{ key: "line:9", label: "Scratch" }] }],
    }],
    lines: [], targets: ["line:9"], departments: [], fixed: [], last_close: null, payment_types: [],
  };

  it("says where each one shows, and points at the Chart of accounts for the rest", () => {
    accounts = chart;
    departments = [
      TOBACCO,
      { ...LOTTERY, book_line: "line:9" },
      { ...LOTTERY, id: 8, name: "LOTTO", book_line: "none", waiting: true },
      { ...LOTTERY, id: 9, name: "DONATIONS", book_line: "none" },
    ];
    renderManager();
    const cell = (name: string) => within(screen.getByText(name).closest("tr")!)
      .getAllByRole("cell")[3].textContent;
    expect(cell("Tobacco")).toBe("Store Sales (Taxable / Non Tax)");
    expect(cell("LOTTERY")).toBe("Scratch");
    expect(cell("LOTTO")).toBe("Waiting");
    expect(cell("DONATIONS")).toBe("Not shown");
    const region = screen.getByRole("region", { name: "Departments not on the Daily book yet" });
    expect(region).toHaveTextContent("1 department is not on the Daily book yet.");
    expect(within(region).getByRole("link", { name: "Open Chart of accounts" }))
      .toHaveAttribute("href", "/account/chart-of-accounts");
  });

  it("says nothing of it without the register feed or the box for it", () => {
    departments = [TOBACCO];
    const { unmount } = renderManager();
    expect(screen.queryByText("Daily book")).toBeNull();
    unmount();
    accounts = chart;
    departments = [{ ...LOTTERY, waiting: true }];
    setCurrentIdentity({
      ...TEST_ADMIN, role: "employee",
      permissions: ["day_close.read", "departments.update"],
    });
    renderManager();
    expect(screen.queryByText("Daily book")).toBeNull();
    expect(screen.queryByRole("link", { name: "Open Chart of accounts" })).toBeNull();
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
    expect(typeOf(ask())).toBe(NO_TYPE);
    await press(ask(), "Save and next");
    expect(within(ask()).getByText("Choose a type.")).toBeInTheDocument();
    expect(updateDepartment).not.toHaveBeenCalled();
    await userEvent.selectOptions(typeBox(ask()), "Service");
    await userEvent.type(percentBox(ask())!, "0");
    await press(ask(), "Save and next");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(21, {
      type_group: "services", is_negative_sales: false, commission_rate: 0,
      is_taxable: false, tax_rate: 0,
    }));
    // The next one, its answer read from its name, with the focus on it.
    const next = await within(ask()).findByRole("heading", { name: /Lottery Paid Out/ });
    expect(next).toHaveFocus();
    expect(ask()).toHaveTextContent("3 are done. 1 needs you.");
    expect(typeOf(ask())).toBe("Lottery");
    expect(negative(ask())).toBeChecked();
    await press(ask(), "Save and next");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(22, {
      type_group: "lottery", is_negative_sales: true,
      is_taxable: false, tax_rate: 0,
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
    expect(within(ask()).queryByRole("combobox")).toBeNull();
    await userEvent.click(within(ask()).getByRole("button", { name: "Answer now" }));
    expect(within(ask()).getByRole("heading", { name: /Phone cards/ })).toBeInTheDocument();
    expect(updateDepartment).not.toHaveBeenCalled();
  });

  it("keeps the one whose save was refused, with the reason", async () => {
    updateDepartment.mockRejectedValue(new ApiError(409, "Somebody changed it.", null));
    departments = [PHONE];
    renderManager();
    await userEvent.selectOptions(typeBox(ask()), "Merchandise");
    await press(ask(), "Save and next");
    expect(await within(ask()).findByText("Somebody changed it.")).toBeInTheDocument();
    expect(within(ask()).getByRole("heading", { name: /Phone cards/ })).toBeInTheDocument();
  });

  it("starts an unsaid commission from the usual percent", async () => {
    departments = [{ ...LOTTERY, answered: false, needs: "commission" }];
    renderManager();
    expect(within(ask()).getByText("Tell us what you keep from its sales.")).toBeInTheDocument();
    expect(percentBox(ask())).toHaveValue("5");
    await press(ask(), "Save and next");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(7, {
      type_group: "lottery", is_negative_sales: false, commission_rate: 0.05,
      is_taxable: false, tax_rate: 0,
    }));
  });

  it("never offers a 0% nobody said for a service from an import", async () => {
    departments = [{
      ...PHONE, type_group: "services", department_type: "commission_sale",
      commission_rate: null,
    }];
    renderManager();
    await userEvent.selectOptions(typeBox(ask()), "Service");
    expect(percentBox(ask())).toHaveValue("");
    await press(ask(), "Save and next");
    expect(updateDepartment).not.toHaveBeenCalled();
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

describe("the department form: the scout, 2026-12-23", () => {
  it("keeps a tick the person set when the type changes", async () => {
    departments = [];
    renderManager();
    await userEvent.click(screen.getAllByRole("button", { name: /Add department/ })[0]);
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(negative(dialog));
    await userEvent.selectOptions(typeBox(dialog), "Lottery");
    expect(negative(dialog)).toBeChecked();
    expect(percentBox(dialog)).toBeNull();
  });

  it("asks for a day that is over before a new percent is saved", async () => {
    departments = [LOTTERY];
    renderManager();
    await userEvent.click(screen.getByRole("button", { name: /Change/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.clear(percentBox(dialog)!);
    await userEvent.type(percentBox(dialog)!, "7");
    const since = within(dialog).getByLabelText("Starts On");
    await userEvent.clear(since);
    await userEvent.type(since, "12/01/2026");
    await press(dialog, "Save changes");
    expect(await within(dialog).findByText("Pick today or a day before it.")).toBeInTheDocument();
    expect(updateDepartment).not.toHaveBeenCalled();
  });

  it("asks the tax with the type, and sends both", async () => {
    departments = [{
      ...BASE, id: 31, name: "Phone cards", pos_codes: ["31"], answered: false, needs: "kind",
    }];
    renderManager();
    const box = screen.getByRole("region", { name: "Departments that need you" });
    await userEvent.selectOptions(typeBox(box), "Merchandise");
    await userEvent.click(within(box).getByRole("button", { name: "Taxable" }));
    await userEvent.type(within(box).getByLabelText(/^Sales Tax/), "8.25");
    await press(box, "Save and next");
    await waitFor(() => expect(updateDepartment).toHaveBeenCalledWith(31, {
      type_group: "merchandise", is_negative_sales: false,
      is_taxable: true, tax_rate: 0.0825,
    }));
  });
});
