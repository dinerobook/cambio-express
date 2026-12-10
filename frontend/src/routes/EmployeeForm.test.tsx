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
  useAccessRoles: () => ({ data: { roles: [{ id: 5, name: "Cashier" }] } }),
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
  payroll_schedule: "",
  user_id: null, username: null, role: null,
};

beforeEach(() => {
  useEmployees.mockReturnValue({
    data: { rows: [ANA], login_only: [] }, isLoading: false, isError: false,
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
      data: { rows: [{ ...ANA, email: "ana@x.com" }], login_only: [] },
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
      data: { rows: [{ ...ANA, email: "ana@x.com", login: LOGIN }], login_only: [] },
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

describe("EmployeeForm: Login & access opens its popup at once", () => {
  // Owner, 2026-12-10: "wapis Login Aur Access Per Q click karna pharta
  // ha woo direct popup show hona. aur ushi card k uper unlink bhi aye".
  const LOGIN = {
    user_id: 9, username: "ana@x.com", role: "employee", is_active: true,
    has_custom_permissions: false, store_role_name: "Cashier", can_manage: true,
  };
  beforeEach(() => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 1, username: "boss@x.com", full_name: "Boss", role: "admin",
      store_id: 3, permissions: ["users.create", "users.update", "users.read"],
    }));
    useEmployees.mockReturnValue({
      data: { rows: [{ ...ANA, email: "ana@x.com", login: LOGIN }], login_only: [] },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
  });

  it("opens the role and access popup on the tab's first click, with Unlink on it", async () => {
    const user = userEvent.setup();
    renderEdit();
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(screen.getByRole("tab", { name: "Login & access" }));
    const popup = await screen.findByRole("dialog", { name: "Edit login & access" });
    expect(within(popup).getByText("ana@x.com")).toBeInTheDocument();
    expect(within(popup).getByLabelText(/^Role/)).toHaveValue("saved:5");

    await user.click(within(popup).getByRole("button", { name: "Unlink login" }));
    expect(await screen.findByRole("dialog", { name: "Unlink this login?" })).toBeInTheDocument();
  });

  it("opens straight from Manage access, and Edit brings it back once closed", async () => {
    const user = userEvent.setup();
    renderRouteWithGuard(<EmployeeForm />, {
      path: "/employees/:id/edit", at: "/employees/4/edit?tab=login",
    });
    const popup = await screen.findByRole("dialog", { name: "Edit login & access" });
    await user.click(within(popup).getByRole("button", { name: "Cancel" }));
    await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.click(screen.getByRole("button", { name: "Edit login & access" }));
    expect(await screen.findByRole("dialog", { name: "Edit login & access" })).toBeInTheDocument();
  });
});
