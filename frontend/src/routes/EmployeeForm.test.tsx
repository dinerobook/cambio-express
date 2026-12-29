import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import EmployeeForm from "./EmployeeForm";
import { ApiError } from "../lib/api";
import { renderRouteWithGuard } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Team → an employee's own page (edit). Adding someone is the popup on
// the list (EmployeeFormModal.test.tsx). Pinned: a refusal keeps the
// form; the edit form loads clean; switching tabs keeps the draft and
// never asks (Save stores every tab at once); leaving edited asks.

const useEmployees = vi.fn();
const updateEmployee = vi.fn();
const assignAccessRole = vi.fn();
const sendInvite = vi.fn();
const cancelInvite = vi.fn();
let inviteRows: unknown[] = [];

vi.mock("../api/employees", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/employees")>()),
  useEmployees: () => useEmployees(),
  updateEmployee: (...a: unknown[]) => updateEmployee(...a),
}));
vi.mock("../api/invites", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/invites")>()),
  useStoreInvites: () => ({ data: { rows: inviteRows } }),
  sendInvite: (...a: unknown[]) => sendInvite(...a),
  cancelInvite: (...a: unknown[]) => cancelInvite(...a),
}));
vi.mock("../api/roles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/roles")>()),
  useAccessRoles: () => ({ data: { roles: [
    { id: 5, name: "Cashier", matrix: {} }, { id: 6, name: "Manager", matrix: {} },
  ] } }),
  assignAccessRole: (...a: unknown[]) => assignAccessRole(...a),
}));
const updateAdminUser = vi.fn();
const { adminDetail, adminPerms } = vi.hoisted(() => ({
  adminDetail: {
    data: { user: {
      id: 9, username: "ana@x.com", full_name: "Ana Ruiz", role: "employee",
      is_active: true, created_at: "", email: "ana@x.com",
      has_custom_permissions: false, store_role_id: 5,
      store_role_name: "Cashier", can_manage: true, is_last_admin: false,
    } },
    isLoading: false, isError: false, refetch: () => undefined,
  },
  adminPerms: {
    data: { matrix: {}, has_custom: false, resources: [], actions: [] },
  },
}));
vi.mock("../api/admin", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/admin")>()),
  useAdminUsers: () => ({ data: { rows: [], assignable_roles: ["admin", "employee"] } }),
  updateAdminUser: (...a: unknown[]) => updateAdminUser(...a),
  // Fixed objects: the form hydrates from them in an effect.
  useAdminUser: () => adminDetail,
  useAdminUserPermissions: () => adminPerms,
}));

const ANA = {
  id: 4, name: "Ana Ruiz", is_active: true, hourly_rate: 15,
  hired_on: "2026-01-05", date_of_birth: null, email: "", phone: "",
  address_line1: "", address_line2: "", city: "", state: "", zip_code: "",
  payroll_schedule: "", payroll_enabled: true, login: null,
};

beforeEach(() => {
  useEmployees.mockReturnValue({
    data: { rows: [ANA] }, isLoading: false, isError: false,
    refetch: vi.fn(),
  });
  updateEmployee.mockReset().mockResolvedValue({});
  sendInvite.mockReset().mockResolvedValue({});
  cancelInvite.mockReset().mockResolvedValue(undefined);
  inviteRows = [];
  window.localStorage.removeItem("db.identity");
});

const renderEdit = () =>
  renderRouteWithGuard(<EmployeeForm />, { path: "/employees/:id/edit", at: "/employees/4/edit" });

describe("EmployeeForm", () => {
  it("keeps the form and shows the refusal", async () => {
    updateEmployee.mockRejectedValue(new ApiError(403, "You can't edit this employee.", null));
    const user = userEvent.setup();
    renderEdit();
    await user.type(screen.getByLabelText(/^Full name/), " Jr");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("You can't edit this employee.")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Full name/)).toHaveValue("Ana Ruiz Jr");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("loads an edit clean; a tab switch keeps the draft and does not ask", async () => {
    const user = userEvent.setup();
    const { router } = renderEdit();
    expect(screen.getByLabelText(/^Full name/)).toHaveValue("Ana Ruiz");
    expect(screen.queryByText("Unsaved changes")).toBeNull();
    expect(screen.getByText("Save changes stores every tab at once.")).toBeInTheDocument();

    await user.type(screen.getByLabelText(/^Full name/), " Jr");
    await user.click(screen.getByRole("tab", { name: "Payroll" }));
    expect(router.state.location.search).toBe("?tab=payroll");
    expect(screen.queryByRole("button", { name: "Leave" })).toBeNull();
    await user.click(screen.getByRole("tab", { name: "Profile" }));
    expect(screen.getByLabelText(/^Full name/)).toHaveValue("Ana Ruiz Jr");
  });

  it("asks before Cancel or the sidebar leaves an edited employee", async () => {
    const user = userEvent.setup();
    const { router } = renderEdit();
    await user.type(screen.getByLabelText(/^Full name/), " Jr");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(await screen.findByRole("button", { name: "Keep editing" }));
    act(() => { void router.navigate("/dashboard"); });
    await user.click(await screen.findByRole("button", { name: "Leave" }));
    expect(await screen.findByText("Navigated to /dashboard")).toBeInTheDocument();
  });
});

describe("EmployeeForm in Spanish", () => {
  it("shows every tab, its error and the save button in Spanish", async () => {
    setLanguage("es");
    const user = userEvent.setup();
    renderEdit();
    expect(await screen.findByRole("heading", { name: "Editar empleado" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["employee.", "common."])).toEqual([]);
    await user.clear(screen.getByLabelText(/^Nombre completo/));
    await user.click(screen.getByRole("button", { name: "Guardar cambios" }));
    expect(await screen.findByText("Escriba el nombre completo del empleado.")).toBeInTheDocument();
    expect(updateEmployee).not.toHaveBeenCalled();

    await user.click(screen.getByRole("tab", { name: "Nómina" }));
    const schedule = screen.getByLabelText("Frecuencia de pago");
    // The stored value stays English; the words are Spanish.
    expect(within(schedule).getByRole("option", { name: "Semanal" })).toHaveValue("weekly");
    expect(englishLeftovers(document.body, ["employee.", "common."])).toEqual([]);

    await user.click(screen.getByRole("tab", { name: "Acceso y permisos" }));
    expect(screen.getByText(/Sin acceso vinculado/)).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["employee.", "common."])).toEqual([]);
  });
});

describe("EmployeeForm: sign-in by invitation", () => {
  // Owner, 2026-12-09: one person, one record; nobody types a password.
  beforeEach(() => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 1, username: "boss@x.com", full_name: "Boss", role: "admin",
      store_id: 3, permissions: ["users.create", "users.update", "users.read"],
    }));
  });
  const renderSignIn = () => renderRouteWithGuard(<EmployeeForm />, {
    path: "/employees/:id/edit", at: "/employees/4/edit?tab=login",
  });

  it("invites the saved email with the picked role, for this record", async () => {
    useEmployees.mockReturnValue({
      data: { rows: [{ ...ANA, email: "ana@x.com" }] },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    const user = userEvent.setup();
    renderSignIn();
    expect(screen.queryByRole("link", { name: /Create a login/ })).toBeNull();
    const send = screen.getByRole("button", { name: "Send invitation to ana@x.com" });
    await user.click(send);
    expect(await screen.findAllByText("Choose a role")).not.toHaveLength(0);
    expect(sendInvite).not.toHaveBeenCalled();
    await user.selectOptions(screen.getByLabelText(/^Role/), "saved:5");
    await user.click(send);
    expect(sendInvite).toHaveBeenCalledWith({
      email: "ana@x.com", role: "employee", store_role_id: 5, store_employee_id: 4,
    });
  });

  it("asks for an email first when the record has none", () => {
    renderSignIn();
    expect(screen.getByText(/Add their email on the Profile tab and save/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Send invitation/ })).toBeNull();
  });

  it("shows a waiting invitation with Invite again and Cancel", async () => {
    inviteRows = [{
      id: 21, email: "ana@x.com", role: "employee", store_role_id: 5,
      role_name: "Cashier", invited_by_name: "Boss", created_at: "",
      expires_at: "2026-12-12T10:00:00", status: "pending", store_employee_id: 4,
    }];
    const user = userEvent.setup();
    renderSignIn();
    expect(screen.getByText(/Invitation sent\. It waits for them to accept\./)).toBeInTheDocument();
    expect(screen.queryByLabelText(/^Role/)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Invite again" }));
    expect(sendInvite).toHaveBeenCalledWith({
      email: "ana@x.com", role: "employee", store_role_id: 5, store_employee_id: 4,
    });
    await user.click(screen.getByRole("button", { name: "Cancel invite" }));
    const confirm = await screen.findByRole("dialog", { name: "Cancel this invite?" });
    await user.click(within(confirm).getByRole("button", { name: "Cancel invite" }));
    expect(cancelInvite).toHaveBeenCalledWith(21);
  });
});

describe("EmployeeForm: a new password on the Profile card", () => {
  // Owner, 2026-12-09: "profile k card mein new password ki bhi field dalo".
  const LOGIN = {
    user_id: 9, username: "ana@x.com", role: "employee", is_active: true,
    has_custom_permissions: false, store_role_name: "Cashier", can_manage: true,
  };
  beforeEach(() => {
    updateAdminUser.mockReset().mockResolvedValue({});
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 1, username: "boss@x.com", full_name: "Boss", role: "admin",
      store_id: 3, permissions: ["users.create", "users.update", "users.read"],
    }));
  });

  it("sets the login's password with the save; blank keeps it; short is refused", async () => {
    useEmployees.mockReturnValue({
      data: { rows: [{ ...ANA, email: "ana@x.com", login: LOGIN }] },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    const user = userEvent.setup();
    renderEdit();
    const pw = screen.getByLabelText(/^New password/);
    await user.type(pw, "short");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Use at least 8 characters.")).toBeInTheDocument();
    expect(updateEmployee).not.toHaveBeenCalled();
    await user.type(pw, "-enough");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await vi.waitFor(() => expect(updateAdminUser).toHaveBeenCalledWith(9, { password: "short-enough" }));
    expect(updateEmployee).toHaveBeenCalled();
  });

  it("is not shown for a record with no login, or a login the viewer cannot manage", () => {
    renderEdit();
    expect(screen.queryByLabelText(/^New password/)).toBeNull();
  });
});

describe("EmployeeForm: Login & access is on the tab's own card", () => {
  // Owner, 2026-12-23: the role and access show on the card of the tab,
  // never in a popup, and no button is needed to open them.
  const LOGIN = {
    user_id: 9, username: "ana@x.com", role: "employee", is_active: true,
    has_custom_permissions: false, store_role_name: "Cashier", can_manage: true,
  };
  function withLogin(login: Partial<typeof LOGIN> = {}) {
    useEmployees.mockReturnValue({
      data: { rows: [{ ...ANA, email: "ana@x.com", login: { ...LOGIN, ...login } }] },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
  }
  beforeEach(() => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 1, username: "boss@x.com", full_name: "Boss", role: "admin",
      store_id: 3, permissions: ["users.create", "users.update", "users.read"],
    }));
    updateAdminUser.mockReset().mockResolvedValue({});
    assignAccessRole.mockReset().mockResolvedValue({});
    withLogin();
  });
  const openTab = () => renderRouteWithGuard(<EmployeeForm />, {
    path: "/employees/:id/edit", at: "/employees/4/edit?tab=login",
  });

  it("shows role, active and Unlink on the card: no popup, no Edit button", async () => {
    const user = userEvent.setup();
    renderEdit();
    await user.click(screen.getByRole("tab", { name: "Login & access" }));
    expect(screen.getByText("ana@x.com")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Role/)).toHaveValue("saved:5");
    expect(screen.getByRole("checkbox", { name: "Account is active" })).toBeChecked();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("button", { name: /Edit login/ })).toBeNull();
    expect(screen.getAllByRole("button", { name: "Save changes" })).toHaveLength(1);
    expect(screen.queryByText("Unsaved changes")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Unlink login" }));
    expect(await screen.findByRole("dialog", { name: "Unlink this login?" })).toBeInTheDocument();
  });

  it("keeps a new role over a tab switch and stores it with the page's one Save", async () => {
    const user = userEvent.setup();
    openTab();
    await user.selectOptions(screen.getByLabelText(/^Role/), "saved:6");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Profile" }));
    await user.type(screen.getByLabelText(/^Full name/), " Jr");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await vi.waitFor(() => expect(updateEmployee).toHaveBeenCalled());
    expect(updateEmployee.mock.calls[0]?.[1]).toMatchObject({ name: "Ana Ruiz Jr" });
    expect(updateAdminUser).toHaveBeenCalledWith(9, { role: "employee", is_active: true });
    expect(assignAccessRole).toHaveBeenCalledWith(9, 6);
  });

  it("does not touch the login when only the profile changed", async () => {
    const user = userEvent.setup();
    renderEdit();
    await user.type(screen.getByLabelText(/^Full name/), " Jr");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await vi.waitFor(() => expect(updateEmployee).toHaveBeenCalled());
    expect(updateAdminUser).not.toHaveBeenCalled();
    expect(assignAccessRole).not.toHaveBeenCalled();
  });

  it("goes back to the tab with the words of a refusal, and stores nothing else", async () => {
    updateAdminUser.mockRejectedValue(new ApiError(403, "You can't give this role.", null));
    const user = userEvent.setup();
    openTab();
    await user.selectOptions(screen.getByLabelText(/^Role/), "admin");
    await user.click(screen.getByRole("tab", { name: "Payroll" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("You can't give this role.")).toBeInTheDocument();
    expect(await screen.findByLabelText(/^Role/)).toHaveValue("admin");
    expect(updateEmployee).not.toHaveBeenCalled();
  });

  it("only shows a login the viewer may not change", () => {
    withLogin({ can_manage: false, role: "admin" });
    openTab();
    expect(screen.getByText("ana@x.com")).toBeInTheDocument();
    expect(screen.queryByLabelText(/^Role/)).toBeNull();
  });
});

describe("EmployeeForm: a save that only half went through", () => {
  beforeEach(() => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 1, username: "boss@x.com", full_name: "Boss", role: "admin",
      store_id: 3, permissions: ["users.create", "users.update", "users.read"],
    }));
  });
  const signedIn = () => ({
    ...ANA, user_id: 9, login: {
      user_id: 9, username: "ana@x.com", role: "employee", is_active: true,
      can_manage: true, has_custom_permissions: false,
    },
  });
  const show = (row: unknown) => useEmployees.mockReturnValue({
    data: { rows: [row] }, isLoading: false, isError: false, refetch: vi.fn(),
  });

  it("keeps what is typed when the list comes back, and says what was saved", async () => {
    show(signedIn());
    updateAdminUser.mockReset().mockResolvedValue({});
    assignAccessRole.mockReset().mockImplementation(async () => {
      // The list fetched again with the saved role, before the refusal.
      show({ ...signedIn(), phone: "+15125550100" });
    });
    updateEmployee.mockRejectedValue(new ApiError(422, "Enter a valid email address.", null));
    const user = userEvent.setup();
    renderEdit();
    await user.type(screen.getByLabelText(/^Full name/), " Jr");
    await user.click(screen.getByRole("tab", { name: "Login & access" }));
    await user.selectOptions(screen.getByLabelText(/^Role/), "Manager");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(
      "The login and access were saved. The rest was not: Enter a valid email address.",
    )).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Profile" }));
    expect(screen.getByLabelText(/^Full name/)).toHaveValue("Ana Ruiz Jr");
  });

  it("offers no Unlink for a login above the viewer's own", async () => {
    const row = signedIn();
    show({ ...row, login: { ...row.login, role: "admin", can_manage: false } });
    renderEdit();
    await userEvent.click(screen.getByRole("tab", { name: "Login & access" }));
    expect(screen.getByText("ana@x.com")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Unlink/ })).toBeNull();
  });

  it("only shows a person above the viewer", async () => {
    const row = signedIn();
    show({ ...row, login: { ...row.login, role: "admin", can_manage: false } });
    renderEdit();
    expect(screen.getByText(/You can only look at this page: Ana Ruiz/)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Full name/)).toBeDisabled();
    await userEvent.click(screen.getByRole("tab", { name: "Payroll" }));
    expect(screen.getByRole("switch", { name: "This person is on payroll" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
    expect(screen.getByRole("button", { name: "Back" })).toBeEnabled();
  });
});

describe("EmployeeForm: on payroll or not", () => {
  // Owner, 2026-12-28: "agar enable kare toh baki payroll ki field dikhaye".
  const openPayroll = () => renderRouteWithGuard(<EmployeeForm />, {
    path: "/employees/:id/edit", at: "/employees/4/edit?tab=payroll",
  });

  it("shows the payroll boxes only while payroll is on", async () => {
    useEmployees.mockReturnValue({
      data: { rows: [{ ...ANA, payroll_enabled: false, hourly_rate: 0, hired_on: null }] },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    const user = userEvent.setup();
    openPayroll();
    const onPayroll = screen.getByRole("switch", { name: "This person is on payroll" });
    expect(onPayroll).not.toBeChecked();
    expect(screen.queryByLabelText(/^Hourly rate/)).toBeNull();
    expect(screen.queryByLabelText(/^Hired on/)).toBeNull();
    expect(screen.queryByLabelText("Payroll schedule")).toBeNull();
    expect(screen.getByText(
      "Not offered on the Time clock, the Schedule or for a new entry on the Payroll page.",
    )).toBeInTheDocument();
    await user.click(onPayroll);
    expect(screen.getByLabelText(/^Hourly rate/)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Hired on/)).toBeInTheDocument();
    expect(screen.getByLabelText("Payroll schedule")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await vi.waitFor(() => expect(updateEmployee).toHaveBeenCalled());
    expect(updateEmployee.mock.calls[0]?.[1]).toMatchObject({ payroll_enabled: true });
  });

  it("keeps what was typed when payroll is switched off", async () => {
    const user = userEvent.setup();
    openPayroll();
    await user.click(screen.getByRole("switch", { name: "This person is on payroll" }));
    expect(screen.queryByLabelText(/^Hourly rate/)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await vi.waitFor(() => expect(updateEmployee).toHaveBeenCalled());
    expect(updateEmployee.mock.calls[0]?.[1]).toMatchObject({
      payroll_enabled: false, hourly_rate: 15, hired_on: "2026-01-05",
    });
  });
});

describe("EmployeeForm: a person from another store", () => {
  // Their login and their email are theirs; this store says the role.
  const BOB = {
    ...ANA, name: "Bob", email: "bob@b.com", payroll_enabled: false,
    login: {
      user_id: 14, username: "bob@b.com", role: "employee", is_active: true,
      has_custom_permissions: false, store_role_name: "Cashier", store_role_id: 5,
      from_other_store: true, is_last_admin: false, can_manage: true,
    },
  };
  const show = (login: Partial<typeof BOB.login> = {}) => useEmployees.mockReturnValue({
    data: { rows: [{ ...BOB, login: { ...BOB.login, ...login } }] },
    isLoading: false, isError: false, refetch: vi.fn(),
  });
  beforeEach(() => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 1, username: "boss@x.com", full_name: "Boss", role: "admin",
      store_id: 3, permissions: ["users.create", "users.update", "users.read"],
    }));
    updateAdminUser.mockReset().mockResolvedValue({});
    show();
  });

  it("shows their email closed, asks no password, and does not send the email", async () => {
    const user = userEvent.setup();
    renderEdit();
    expect(screen.getByLabelText(/^Email/)).toBeDisabled();
    expect(screen.getByText(
      "They sign in with this email at their own store. Only they can change it.",
    )).toBeInTheDocument();
    expect(screen.queryByLabelText(/^New password/)).toBeNull();
    await user.type(screen.getByLabelText(/^Full name/), " Paz");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await vi.waitFor(() => expect(updateEmployee).toHaveBeenCalled());
    expect(updateEmployee.mock.calls[0]?.[1]).toMatchObject({ name: "Bob Paz" });
    expect(updateEmployee.mock.calls[0]?.[1]).not.toHaveProperty("email");
    expect(updateAdminUser).not.toHaveBeenCalled();
  });

  it("offers Change role and Remove, never Unlink", async () => {
    renderEdit();
    await userEvent.click(screen.getByRole("tab", { name: "Login & access" }));
    expect(screen.getByRole("button", { name: "Change role" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove from this store" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Unlink/ })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Account is active" })).toBeNull();
  });

  it("offers neither for the store's only Admin", async () => {
    show({ role: "admin", is_last_admin: true });
    renderEdit();
    await userEvent.click(screen.getByRole("tab", { name: "Login & access" }));
    expect(screen.getByText("bob@b.com")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Change role" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Remove from this store" })).toBeNull();
  });
});

describe("EmployeeForm: one person, one line", () => {
  beforeEach(() => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 1, username: "boss@x.com", full_name: "Boss", role: "admin",
      store_id: 3, permissions: ["users.create", "users.update", "users.read"],
    }));
  });

  it("says a refused email under the Email box, on its own tab", async () => {
    updateEmployee.mockRejectedValue(new ApiError(409, "Luis already uses this email at this store.", {
      detail: {
        message: "Luis already uses this email at this store.",
        field_errors: { email: "Luis already uses this email at this store." }, employee_id: 8,
      },
    }));
    const user = userEvent.setup();
    renderEdit();
    await user.type(screen.getByLabelText(/^Email/), "luis@x.com");
    await user.click(screen.getByRole("tab", { name: "Payroll" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    const box = await screen.findByLabelText(/^Email/);
    expect(box).toHaveAttribute("aria-invalid", "true");
    expect(box).toHaveValue("luis@x.com");
  });

  it("offers to join only the lines that have no pay of their own", async () => {
    const login = {
      username: "x", role: "employee", is_active: true, has_custom_permissions: false,
      store_role_name: "", store_role_id: null, from_other_store: false,
      is_last_admin: false, can_manage: true,
    };
    const line = (id: number, name: string, more: object, on = false) => ({
      ...ANA, id, name, payroll_enabled: on, login: { ...login, user_id: 100 + id, username: name, ...more },
    });
    useEmployees.mockReturnValue({
      data: { rows: [
        ANA, line(5, "ana_old", {}), line(6, "paid", {}, true),
        line(7, "visitor", { from_other_store: true }), line(8, "above", { can_manage: false }),
      ] },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderEdit();
    await userEvent.click(screen.getByRole("tab", { name: "Login & access" }));
    const names = within(screen.getByLabelText(/^Link an existing login/))
      .getAllByRole("option").map((o) => o.textContent);
    expect(names.slice(1)).toEqual(["ana_old"]);
  });
});
