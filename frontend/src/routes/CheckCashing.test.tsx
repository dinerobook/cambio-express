import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import CheckCashingSettings from "./CheckCashingSettings";
import CheckCompanies from "./CheckCompanies";
import CheckCompanyForm from "./CheckCompanyForm";
import CheckCustomerForm from "./CheckCustomerForm";
import CheckCustomers from "./CheckCustomers";
import type {
  CheckCompanyDetail, CheckCustomerDetail, CheckSettings,
} from "../api/checkCashing";
import { CHECK_HOME, filterNavForRole } from "../components/navConfig";
import { setLanguage } from "../i18n";
import { canAccess } from "../lib/access";
import { ApiError } from "../lib/api";
import { englishLeftovers } from "../test/i18n";
import { renderRoute, signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";
import { tipText } from "../test/tips";

// Check cashing (standalone module behind the store's `check_desk`
// switch): the sidebar group and route rights, the two lists, the
// customer and company profiles (who may change status and fee, the
// required ID, removing an ID asks first), and the store settings.
// Every page is checked in Spanish too.

const api = vi.hoisted(() => ({
  useCheckDevice: vi.fn(),
  switchOffCheckDevice: vi.fn(),
  useCheckSettings: vi.fn(),
  saveCheckSettings: vi.fn(),
  useCheckCustomers: vi.fn(),
  useCheckCustomer: vi.fn(),
  createCheckCustomer: vi.fn(),
  updateCheckCustomer: vi.fn(),
  addCheckCustomerId: vi.fn(),
  updateCheckCustomerId: vi.fn(),
  deleteCheckCustomerId: vi.fn(),
  useCheckCompanies: vi.fn(),
  useCheckCompany: vi.fn(),
  createCheckCompany: vi.fn(),
  updateCheckCompany: vi.fn(),
  deleteCheckParty: vi.fn(),
  useCheckActivity: vi.fn(),
  voidCheck: vi.fn(),
  uploadCheckPicture: vi.fn(),
  useCheckPictureBlob: vi.fn(),
}));

vi.mock("../api/checkCashing", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/checkCashing")>()),
  ...api,
}));

const CASHIER = [
  "check_cashing_checks.read", "check_cashing.create", "check_cashing.read", "check_cashing.update",
];
const MANAGER = [...CASHIER, "check_cashing_manage.update"];

function signIn(permissions: string[]) {
  signInAs({ permissions: [...TEST_ADMIN.permissions, ...permissions] });
}

const ok = <T,>(data: T) => ({
  data, isLoading: false, isError: false, error: null, isFetching: false,
  refetch: vi.fn(),
});

const NO_CTR = {
  legal_name: "", ein: "", street: "", city: "", state: "", zip_code: "",
  contact_name: "", contact_phone: "", msb_registration: "", gto_enabled: false, ofac_enabled: false,
};

const settings: CheckSettings = {
  default_fee_kind: "percent", default_fee_value: 2,
  base_charge: null, base_charge_under: null, expired_id_mode: "warn",
  daily_limit: null, ...NO_CTR,
};

const customer: CheckCustomerDetail = {
  id: 7, full_name: "Ana Ruiz", dob: "1990-04-01", phone_country: "+1",
  phone_number: "3055550142", address: "1 Main St", status: "normal",
  status_reason: "", fee_kind: null, fee_value: null, notes: "",
  home_store_name: "", created_at: "2026-11-01T10:00:00Z",
  tin_type: "", tin_masked: "", occupation: "", city: "", state: "", zip_code: "",
  country: "US", gender: "", ctr_missing: ["tin", "occupation", "city", "state", "zip_code"],
  ids: [
    {
      id: 11, id_type: "drivers_license", id_number: "D1234567", issuer: "TX",
      expires_on: "2030-01-01", expired: false,
    },
    {
      id: 12, id_type: "passport", id_number: "P998877", issuer: "Mexico",
      expires_on: "2020-01-01", expired: true,
    },
  ],
} as CheckCustomerDetail;

const company: CheckCompanyDetail = {
  id: 3, name: "Acme Payroll", routing_number: "021000021", account_number: "123456789",
  address: "", phone: "", status: "trusted", status_reason: "", fee_kind: "flat",
  fee_value: 3, notes: "", home_store_name: "",
} as CheckCompanyDetail;

const cashedRow = {
  id: 40, store_name: "Main St", store_day: "2026-11-09", created_at: "2026-11-09T15:00:00Z",
  customer_id: 7, customer_name: "Ana Ruiz", company_id: 3, company_name: "Acme Payroll",
  check_number: "1001", check_date: null, amount: 500, fee: 10, cash: 490,
  status: "cashed" as const, reason: "", void_reason: "", cashier_name: "Admin",
  warnings: [], approved: false, can_void: true, can_edit: false, can_delete: false,
};

const activity = {
  stats: [
    { scope: "store" as const, count: 2, total: 800, biggest: 500, average: 400,
      last_day: "2026-11-09", last_amount: 500, declined: 1, voided: 0 },
    { scope: "all" as const, count: 3, total: 1000, biggest: 500, average: 333.33,
      last_day: "2026-11-09", last_amount: 500, declined: 1, voided: 0 },
  ],
  recent: [
    cashedRow,
    { ...cashedRow, id: 39, status: "declined" as const, reason: "Altered amount",
      fee: 0, cash: 0, can_void: false },
  ],
};

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  api.useCheckDevice.mockReturnValue(ok({
    state: "this", name: "Front counter", activated_at: "2026-11-09T10:00:00Z",
    activated_by: "Admin", last_seen_at: "2026-11-09T10:00:00Z",
  }));
  signIn(MANAGER);
  api.useCheckSettings.mockReturnValue(ok(settings));
  api.useCheckCustomer.mockReturnValue(ok(undefined));
  api.useCheckCompany.mockReturnValue(ok(undefined));
  api.useCheckActivity.mockReturnValue(ok(activity));
  api.useCheckPictureBlob.mockImplementation((id?: number | null) => (
    ok(id != null ? new Blob(["x"], { type: "image/jpeg" }) : undefined)
  ));
  URL.createObjectURL = vi.fn(() => "blob:picture");
  URL.revokeObjectURL = vi.fn();
  api.useCheckCustomers.mockReturnValue(ok({
    rows: [{
      id: 7, full_name: "Ana Ruiz", phone_country: "+1", phone_number: "3055550142",
      id_summary: "••••4567", has_expired_id: true, status: "blocked",
      home_store_name: "",
    }],
    total: 1, page: 1, total_pages: 1,
  }));
  api.useCheckCompanies.mockReturnValue(ok({
    rows: [{
      id: 3, name: "Acme Payroll", routing_number: "021000021", account_last4: "6789",
      status: "trusted", home_store_name: "",
    }],
    total: 1, page: 1, total_pages: 1,
  }));
});

describe("check cashing sidebar and route rights", () => {
  const checkNav = (role: string, perms: string[], flags: string[]) =>
    filterNavForRole(role, perms, flags, "checks").map((g) => g.title);
  const backOffice = (role: string, perms: string[], flags: string[]) =>
    filterNavForRole(role, perms, flags).flatMap((g) => [g.title, ...g.items.map((i) => i.label)]);

  it("has its own sidebar, only where the store's check_desk switch is on", () => {
    expect(checkNav("admin", MANAGER, [])).toEqual([]);
    expect(checkNav("admin", MANAGER, ["check_desk"]))
      .toEqual(["Cash a check", "Checks", "Customers", "Companies", "Bad checks", "Compliance", "Settings"]);
  });

  it("gives a cashier everything but the settings, and Devices to see the scanner", () => {
    expect(checkNav("employee", CASHIER, ["check_desk"]))
      .toEqual(["Cash a check", "Checks", "Customers", "Companies", "Bad checks", "Devices"]);
    expect(checkNav("employee", [], ["check_desk"])).toEqual([]);
    // Without "Cashed checks" they still cash, and see no list of checks.
    expect(checkNav("employee", CASHIER.slice(1), ["check_desk"]))
      .toEqual(["Cash a check", "Customers", "Companies", "Devices"]);
  });

  it("gives the back office one link into check cashing and none of its pages", () => {
    // Owner, 2026-11-19: the MSB group opens the app ("Check
    // cashing"); the app's own pages stay in its own sidebar.
    const perms = [...MANAGER, "return_checks.read"];
    const flags = ["check_desk", "module_money_services"];
    const intoTheApp = filterNavForRole("admin", perms, flags)
      .flatMap((g) => g.items)
      .filter((i) => i.to === CHECK_HOME || i.to.startsWith(`${CHECK_HOME}/`))
      .map((i) => [i.label, i.to]);
    expect(intoTheApp).toEqual([["Check cashing", CHECK_HOME]]);
    expect(backOffice("admin", perms, flags)).toContain("Returned checks");
  });

  it("guards each route by its right", () => {
    signIn(CASHIER);
    expect(canAccess("/check-cashing")).toBe(true);
    expect(canAccess("/check-cashing/customers")).toBe(true);
    expect(canAccess("/check-cashing/companies/new")).toBe(true);
    expect(canAccess("/check-cashing/bad-checks")).toBe(true);
    expect(canAccess("/check-cashing/settings")).toBe(false);
    expect(canAccess("/check-cashing/settings/devices")).toBe(true);
    signIn(MANAGER);
    expect(canAccess("/check-cashing/settings")).toBe(true);
    expect(canAccess("/check-cashing/settings/devices")).toBe(true);
    signIn([]);
    expect(canAccess("/check-cashing/settings/devices")).toBe(false);
    expect(canAccess("/check-cashing")).toBe(false);
    expect(canAccess("/check-cashing/customers")).toBe(false);
    expect(canAccess("/check-cashing/bad-checks")).toBe(false);
  });
});

describe("lists", () => {
  it("lists customers with a masked ID, the expired flag and CSV export", () => {
    renderRoute(<CheckCustomers />);
    expect(screen.getByText("1 customer")).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getByText("Ana Ruiz")).toBeInTheDocument();
    expect(within(table).getByText("••••4567")).toBeInTheDocument();
    expect(within(table).getByText("ID expired")).toBeInTheDocument();
    expect(within(table).getByText("Blocked")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Export CSV/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New customer" })).toBeInTheDocument();
  });

  it("opens a customer from the row", async () => {
    renderRoute(<CheckCustomers />);
    await userEvent.click(screen.getByRole("button", { name: "Open Ana Ruiz" }));
    expect(screen.getByText("Navigated to /check-cashing/customers/7")).toBeInTheDocument();
  });

  it("lists companies with only the last four of the account", () => {
    renderRoute(<CheckCompanies />);
    const table = screen.getByRole("table");
    expect(within(table).getByText("021000021")).toBeInTheDocument();
    expect(within(table).getByText("••••6789")).toBeInTheDocument();
    expect(within(table).queryByText("123456789")).not.toBeInTheDocument();
  });

  it("hides New customer from someone who may only look", () => {
    signIn(["check_cashing.read"]);
    renderRoute(<CheckCustomers />);
    expect(screen.queryByRole("link", { name: "New customer" })).not.toBeInTheDocument();
  });

  it("is in Spanish", () => {
    setLanguage("es");
    renderRoute(<CheckCustomers />);
    expect(screen.getByText("1 cliente")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["checkCashing."])).toEqual([]);
  });
});

describe("new customer", () => {
  const at = { path: "/check-cashing/customers/new" };

  it("needs a name and an ID number, then sends the ID with the profile", async () => {
    api.createCheckCustomer.mockResolvedValue({ customer: { ...customer, id: 9 } });
    renderRoute(<CheckCustomerForm />, at);
    const save = screen.getByRole("button", { name: "Add customer" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Full name"), "Ana Ruiz");
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("ID number"), "D1234567");
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() => expect(api.createCheckCustomer).toHaveBeenCalledTimes(1));
    const body = api.createCheckCustomer.mock.calls[0][0];
    expect(body.full_name).toBe("Ana Ruiz");
    expect(body.ids).toEqual([expect.objectContaining({
      id_type: "drivers_license", id_number: "D1234567",
    })]);
    expect(await screen.findByText("Navigated to /check-cashing/customers/9")).toBeInTheDocument();
  });

  it("shows the server's refusal and stays on the page", async () => {
    api.createCheckCustomer.mockRejectedValue(new ApiError(422, "Add at least one ID.", {}));
    renderRoute(<CheckCustomerForm />, at);
    await userEvent.type(screen.getByLabelText("Full name"), "Ana");
    await userEvent.type(screen.getByLabelText("ID number"), "X1");
    await userEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(await screen.findByText("Add at least one ID.")).toBeInTheDocument();
  });

  it("lets a manager set the status and own fee", () => {
    renderRoute(<CheckCustomerForm />, at);
    expect(screen.getByLabelText("Status")).toBeInTheDocument();
    expect(screen.getByLabelText("Own fee")).toBeInTheDocument();
  });

  it("shows a cashier the status and fee without the fields", () => {
    signIn(CASHIER);
    renderRoute(<CheckCustomerForm />, at);
    expect(screen.queryByLabelText("Status")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Own fee")).not.toBeInTheDocument();
    expect(screen.getByText("Own fee: —")).toBeInTheDocument();
  });

  it("is in Spanish", () => {
    setLanguage("es");
    renderRoute(<CheckCustomerForm />, at);
    expect(englishLeftovers(document.body, ["checkCashing."])).toEqual([]);
  });
});

describe("customer profile", () => {
  const at = { path: "/check-cashing/customers/:id", at: "/check-cashing/customers/7" };

  beforeEach(() => {
    api.useCheckCustomer.mockReturnValue(ok({ customer }));
  });

  it("lists the IDs, marks the expired one, and asks before removing", async () => {
    api.deleteCheckCustomerId.mockResolvedValue({ customer });
    renderRoute(<CheckCustomerForm />, at);
    expect(screen.getByText("D1234567")).toBeInTheDocument();
    expect(screen.getByText("ID expired")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Remove ID" })[1]);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Passport P998877/)).toBeInTheDocument();
    expect(api.deleteCheckCustomerId).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove ID" }));
    await waitFor(() => expect(api.deleteCheckCustomerId).toHaveBeenCalledWith(7, 12));
  });

  it("offers no Remove on the last ID", () => {
    api.useCheckCustomer.mockReturnValue(ok({ customer: { ...customer, ids: [customer.ids[0]] } }));
    renderRoute(<CheckCustomerForm />, at);
    expect(screen.queryByRole("button", { name: "Remove ID" })).not.toBeInTheDocument();
    expect(screen.getByText(/always keeps at least one ID/)).toBeInTheDocument();
  });

  it("adds an ID through its own popup", async () => {
    api.addCheckCustomerId.mockResolvedValue({ customer });
    renderRoute(<CheckCustomerForm />, at);
    await userEvent.click(screen.getByRole("button", { name: "Add ID" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("ID number"), " S55 ");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save ID" }));
    await waitFor(() => expect(api.addCheckCustomerId).toHaveBeenCalledWith(
      7, expect.objectContaining({ id_number: "S55" }),
    ));
  });

  it("saves profile edits", async () => {
    api.updateCheckCustomer.mockResolvedValue({ customer: { ...customer, phone_number: "1" } });
    renderRoute(<CheckCustomerForm />, at);
    const save = screen.getByRole("button", { name: "Save changes" });
    fireEvent.change(screen.getByLabelText("Phone"), { target: { value: "1" } });
    await userEvent.click(save);
    await waitFor(() => expect(api.updateCheckCustomer).toHaveBeenCalledWith(
      7, expect.objectContaining({ phone_number: "1", status: "normal" }),
    ));
    expect(await screen.findByText("Customer saved")).toBeInTheDocument();
  });

  it("shows this store's and all stores' totals and the latest checks", () => {
    renderRoute(<CheckCustomerForm />, at);
    expect(api.useCheckActivity).toHaveBeenCalledWith("customers", 7);
    expect(screen.getByText("This store")).toBeInTheDocument();
    expect(screen.getByText("All your stores")).toBeInTheDocument();
    expect(screen.getByText("$1,000.00")).toBeInTheDocument();
    expect(screen.getByText(/Altered amount/)).toBeInTheDocument();
    expect(screen.getAllByText(/Acme Payroll/).length).toBeGreaterThan(0);
  });

  it("voids a check the same day after asking why", async () => {
    api.voidCheck.mockResolvedValue({ check: { ...cashedRow, status: "voided" } });
    renderRoute(<CheckCustomerForm />, at);
    await userEvent.click(screen.getAllByRole("button", { name: /^Open the/ })[0]);
    await userEvent.click(await screen.findByRole("button", { name: "Void" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Void" }));
    expect(within(dialog).getByText("Say why you void this check.")).toBeInTheDocument();
    expect(api.voidCheck).not.toHaveBeenCalled();
    await userEvent.type(within(dialog).getByLabelText("Why void it?"), "Cash came back");
    await userEvent.click(within(dialog).getByRole("button", { name: "Void" }));
    await waitFor(() => expect(api.voidCheck).toHaveBeenCalledWith(40, "Cash came back"));
    expect(await screen.findByText("Check voided.")).toBeInTheDocument();
  });

  it("takes the photo and ID pictures, each saved on its own", async () => {
    api.uploadCheckPicture.mockResolvedValue({
      id: 90, kind: "photo", width: 600, height: 800, size_bytes: 9,
    });
    renderRoute(<CheckCustomerForm />, at);
    expect(screen.getAllByText("No picture")).toHaveLength(5);  // photo + 2 IDs × 2 sides
    const pic = () => new File(["pic"], "p.jpg", { type: "image/jpeg" });
    await userEvent.upload(screen.getByLabelText("Picture file for Customer photo"), pic());
    await waitFor(() => expect(api.uploadCheckPicture).toHaveBeenCalledWith({
      kind: "photo", content_base64: btoa("pic"), customer_id: 7,
    }));
    await userEvent.upload(
      screen.getByLabelText("Picture file for Back of Passport"), pic(),
    );
    await waitFor(() => expect(api.uploadCheckPicture).toHaveBeenLastCalledWith({
      kind: "id_back", content_base64: btoa("pic"), customer_id: 7, id_row_id: 12,
    }));
  });

  it("shows saved pictures, and a check's pictures from its history", async () => {
    api.useCheckCustomer.mockReturnValue(ok({ customer: {
      ...customer, photo_picture_id: 81,
      ids: [{ ...customer.ids[0], front_picture_id: 82, back_picture_id: 83 }, customer.ids[1]],
    } }));
    api.useCheckActivity.mockReturnValue(ok({
      ...activity,
      recent: [{ ...cashedRow, front_picture_id: 84, back_picture_id: 85 }],
    }));
    renderRoute(<CheckCustomerForm />, at);
    await userEvent.click(screen.getByRole("button", { name: "Show Customer photo large" }));
    expect(within(await screen.findByRole("dialog")).getByRole("img", { name: "Customer photo" }))
      .toHaveAttribute("src", "blob:picture");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close" }));
    await userEvent.click(screen.getByRole("button", { name: /^Open the/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("img", { name: "Front of the check" })).toBeInTheDocument();
    expect(within(dialog).getByRole("img", { name: "Back of the check" })).toBeInTheDocument();
    expect(api.useCheckPictureBlob).toHaveBeenCalledWith(85);
  });

  it("deletes the customer for good only with the box, after asking", async () => {
    renderRoute(<CheckCustomerForm />, at).unmount();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    signIn([...CASHIER, "check_cashing.delete"]);
    api.deleteCheckParty
      .mockRejectedValueOnce(new ApiError(409, "This customer has 2 checks.", {}))
      .mockResolvedValueOnce({ ok: true });
    renderRoute(<CheckCustomerForm />, at);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete Ana Ruiz for good?" });
    expect(api.deleteCheckParty).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(await within(dialog).findByText("This customer has 2 checks.")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Navigated to /check-cashing/customers")).toBeInTheDocument();
    expect(api.deleteCheckParty).toHaveBeenLastCalledWith("customers", 7);
  });

  it("deletes a company the same way", async () => {
    signIn(["check_cashing.read", "check_cashing.delete"]);
    api.useCheckCompany.mockReturnValue(ok({ company }));
    api.deleteCheckParty.mockResolvedValue({ ok: true });
    renderRoute(<CheckCompanyForm />, {
      path: "/check-cashing/companies/:id", at: "/check-cashing/companies/3",
    });
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete Acme Payroll for good?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Navigated to /check-cashing/companies")).toBeInTheDocument();
    expect(api.deleteCheckParty).toHaveBeenCalledWith("companies", 3);
  });

  it("is view only without the edit right", () => {
    signIn(["check_cashing.read"]);
    renderRoute(<CheckCustomerForm />, at);
    expect(screen.queryByRole("button", { name: "Camera" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Picture file for/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Full name")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add ID" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit ID" })).not.toBeInTheDocument();
  });

  it("shows a load error with a retry", () => {
    api.useCheckCustomer.mockReturnValue({
      ...ok(undefined), isError: true, error: new ApiError(404, "Customer not found.", {}),
    });
    renderRoute(<CheckCustomerForm />, at);
    expect(screen.getByText("Customer not found.")).toBeInTheDocument();
  });

  it("is in Spanish", () => {
    setLanguage("es");
    renderRoute(<CheckCustomerForm />, at);
    expect(englishLeftovers(document.body, ["checkCashing."])).toEqual([]);
  });
});

describe("company form", () => {
  const at = { path: "/check-cashing/companies/new" };

  it("keeps only digits, wants 9 for routing and both numbers or neither", async () => {
    renderRoute(<CheckCompanyForm />, at);
    await userEvent.type(screen.getByLabelText("Company name"), "Acme");
    const save = screen.getByRole("button", { name: "Add company" });
    expect(save).toBeEnabled();
    await userEvent.type(screen.getByLabelText(/^Routing number/), "02-100");
    expect(screen.getByLabelText(/^Routing number/)).toHaveValue("02100");
    expect(screen.getByText("A routing number has 9 digits.")).toBeInTheDocument();
    expect(screen.getByText(/Enter both the routing and the account number/)).toBeInTheDocument();
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/^Routing number/), "0021");
    await userEvent.type(screen.getByLabelText(/^Account number/), "123456789");
    expect(save).toBeEnabled();
  });

  it("adds the company and opens its profile", async () => {
    api.createCheckCompany.mockResolvedValue({ company: { ...company, id: 5 } });
    renderRoute(<CheckCompanyForm />, at);
    await userEvent.type(screen.getByLabelText("Company name"), " Acme ");
    await userEvent.click(screen.getByRole("button", { name: "Add company" }));
    await waitFor(() => expect(api.createCheckCompany).toHaveBeenCalledWith(
      expect.objectContaining({ name: "Acme", routing_number: "", account_number: "" }),
    ));
    expect(await screen.findByText("Navigated to /check-cashing/companies/5")).toBeInTheDocument();
  });

  it("shows a duplicate refusal from the server", async () => {
    api.createCheckCompany.mockRejectedValue(
      new ApiError(409, "Acme Payroll already has these numbers.", {}),
    );
    renderRoute(<CheckCompanyForm />, at);
    await userEvent.type(screen.getByLabelText("Company name"), "Acme");
    await userEvent.click(screen.getByRole("button", { name: "Add company" }));
    expect(await screen.findByText("Acme Payroll already has these numbers.")).toBeInTheDocument();
  });

  it("shows a cashier the company's status and fee read only", () => {
    signIn(CASHIER);
    api.useCheckCompany.mockReturnValue(ok({ company }));
    renderRoute(<CheckCompanyForm />, { path: "/check-cashing/companies/:id", at: "/check-cashing/companies/3" });
    expect(screen.getByLabelText("Company name")).toHaveValue("Acme Payroll");
    expect(screen.queryByLabelText("Own fee")).not.toBeInTheDocument();
    expect(screen.getByText("Own fee: $3.00")).toBeInTheDocument();
    expect(api.useCheckActivity).toHaveBeenCalledWith("companies", 3);
    expect(screen.getByText("Latest checks")).toBeInTheDocument();
  });

  it("is in Spanish", () => {
    setLanguage("es");
    renderRoute(<CheckCompanyForm />, at);
    expect(englishLeftovers(document.body, ["checkCashing."])).toEqual([]);
  });
});

describe("settings", () => {
  it("saves the default fee with no base charge", async () => {
    api.saveCheckSettings.mockResolvedValue(settings);
    renderRoute(<CheckCashingSettings />);
    await userEvent.selectOptions(screen.getByLabelText(/^When a customer's ID has expired/), "block");
    await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.saveCheckSettings).toHaveBeenCalledWith({
      default_fee_kind: "percent", default_fee_value: 2,
      base_charge: null, base_charge_under: null, expired_id_mode: "block",
      daily_limit: null, ...NO_CTR,
    }));
    expect(await screen.findByText("Settings saved")).toBeInTheDocument();
  });

  it("saves the business details a CTR needs, and the border order switch", async () => {
    api.saveCheckSettings.mockResolvedValue(settings);
    renderRoute(<CheckCashingSettings />);
    const save = screen.getByRole("button", { name: "Save settings" });
    await userEvent.type(screen.getByLabelText("Legal name"), "Cambios Prueba LLC");
    await userEvent.type(screen.getByLabelText(/^EIN/), "12-34");
    expect(screen.getByText("Enter the 9 digits of the EIN.")).toBeInTheDocument();
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/^EIN/), "56789");
    // The CTR filer address is the one US address block (no line 2).
    expect(screen.queryByLabelText(/^Address line 2/)).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/^Address line 1/), "1 Test Ave");
    await userEvent.type(screen.getByLabelText(/^City/), "Laredo");
    await userEvent.selectOptions(screen.getByLabelText(/^State/), "TX");
    await userEvent.type(screen.getByLabelText(/^ZIP code/), "780");
    expect(screen.getByText("Enter 5 or 9 digits.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/^ZIP code/), "40");
    await userEvent.click(screen.getByRole("switch", { name: /Border order/ }));
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() => expect(api.saveCheckSettings).toHaveBeenCalledWith(expect.objectContaining({
      legal_name: "Cambios Prueba LLC", ein: "123456789", street: "1 Test Ave",
      city: "Laredo", state: "TX", zip_code: "78040", gto_enabled: true,
    })));
  });

  it("turns the OFAC name check on", async () => {
    api.saveCheckSettings.mockResolvedValue({ ...settings, ofac_enabled: true });
    renderRoute(<CheckCashingSettings />);
    const check = screen.getByRole("switch", { name: "Check names at Cash a check" });
    expect(check).not.toBeChecked();
    await userEvent.click(check);
    await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.saveCheckSettings).toHaveBeenCalledWith(
      expect.objectContaining({ ofac_enabled: true }),
    ));
  });

  it("a tap on the border order's (i) explains it and never flips the switch", () => {
    renderRoute(<CheckCashingSettings />);
    const gto = screen.getByRole("switch", { name: /Border order/ });
    const tip = tipText(gto.closest("label")!.parentElement!);
    expect(tip).toMatch(/Geographic Targeting Order/);
    expect(gto).not.toBeChecked();
  });

  it("shows the base charge fields only when switched on, and wants both amounts", async () => {
    renderRoute(<CheckCashingSettings />);
    expect(screen.queryByLabelText(/^Base charge/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: /base amount/i }));
    expect(screen.getByLabelText(/^Base charge/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save settings" })).toBeDisabled();
  });

  it("saves a daily limit per customer only when switched on", async () => {
    api.saveCheckSettings.mockResolvedValue({ ...settings, daily_limit: 2500 });
    renderRoute(<CheckCashingSettings />);
    const save = screen.getByRole("button", { name: "Save settings" });
    await userEvent.click(screen.getByRole("switch", { name: /daily limit/i }));
    expect(save).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^Daily limit per customer/), { target: { value: "2500" } });
    fireEvent.blur(screen.getByLabelText(/^Daily limit per customer/));
    await userEvent.click(save);
    await waitFor(() => expect(api.saveCheckSettings).toHaveBeenCalledWith(
      expect.objectContaining({ daily_limit: 2500 }),
    ));
  });

  it("shows the server's refusal", async () => {
    api.saveCheckSettings.mockRejectedValue(new ApiError(403, "You do not have access.", {}));
    renderRoute(<CheckCashingSettings />);
    await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
    expect(await screen.findByText("You do not have access.")).toBeInTheDocument();
  });

  it("is in Spanish", () => {
    setLanguage("es");
    renderRoute(<CheckCashingSettings />);
    expect(englishLeftovers(document.body, ["checkCashing."])).toEqual([]);
  });
});
