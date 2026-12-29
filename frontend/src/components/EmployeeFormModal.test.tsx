import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { EmployeeFormModal } from "./EmployeeFormModal";
import { ToastProvider } from "./ui";
import { ApiError } from "../lib/api";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Employees → Add employee is a popup (owner, 2026-12-04). Pinned: it
// sends the same create body the old page did and closes on success;
// a blank name is caught inline before any call; a refusal stays open
// with the reason; Profile and Payroll are both in the one popup;
// "Can sign in" makes the record and sends its invite (owner,
// 2026-12-09: one person, one record; invitation only); Spanish.

const createEmployee = vi.fn();
const sendInvite = vi.fn();

vi.mock("../api/employees", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/employees")>()),
  createEmployee: (...a: unknown[]) => createEmployee(...a),
}));
vi.mock("../api/invites", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/invites")>()),
  sendInvite: (...a: unknown[]) => sendInvite(...a),
}));
vi.mock("../api/roles", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/roles")>()),
  useAccessRoles: () => ({ data: { roles: [{ id: 5, name: "Cashier" }] } }),
}));
vi.mock("../api/admin", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/admin")>()),
  useAdminUsers: () => ({ data: { rows: [], assignable_roles: ["admin", "employee"] } }),
}));

function signInAs(permissions: string[]) {
  window.localStorage.setItem("db.identity", JSON.stringify({
    user_id: 1, username: "boss@x.com", full_name: "Boss", role: "admin",
    store_id: 3, permissions,
  }));
}

const onClose = vi.fn();

function renderModal() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ToastProvider>
          <EmployeeFormModal onClose={onClose} />
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  createEmployee.mockReset().mockResolvedValue({});
  sendInvite.mockReset().mockResolvedValue({ email: "rosa@x.com" });
  onClose.mockReset();
  window.localStorage.removeItem("db.identity");
});

describe("Add employee popup", () => {
  it("sends the profile and payroll and closes", async () => {
    const user = userEvent.setup();
    renderModal();
    expect(screen.getByRole("dialog", { name: "Add employee" })).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^Full name/), "  Luis Paz ");
    await user.type(screen.getByLabelText("Email"), "luis@x.com");
    await user.selectOptions(screen.getByLabelText("Payroll schedule"), "weekly");
    await user.click(screen.getByRole("button", { name: "Create employee" }));
    await waitFor(() => expect(createEmployee).toHaveBeenCalledWith({
      name: "Luis Paz", hourly_rate: 0, email: "luis@x.com", phone: "",
      address_line1: "", address_line2: "", city: "", state: "", zip_code: "",
      payroll_schedule: "weekly", payroll_enabled: true,
    }));
    expect(await screen.findByText("Employee created.")).toBeInTheDocument();
    expect(onClose).toHaveBeenCalled();
  });

  it("catches a blank name inline before calling the server", async () => {
    const user = userEvent.setup();
    renderModal();
    await user.click(screen.getByRole("button", { name: "Create employee" }));
    expect(await screen.findByText("Enter the employee's full name.")).toBeInTheDocument();
    expect(createEmployee).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("stays open with the server's reason", async () => {
    createEmployee.mockRejectedValue(new ApiError(409, "That email is taken.", null));
    const user = userEvent.setup();
    renderModal();
    await user.type(screen.getByLabelText(/^Full name/), "Luis Paz");
    await user.click(screen.getByRole("button", { name: "Create employee" }));
    expect(await screen.findByText("That email is taken.")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByLabelText(/^Full name/)).toHaveValue("Luis Paz");
  });

  it("asks for the US address, and catches a bad state or ZIP before calling", async () => {
    const user = userEvent.setup();
    renderModal();
    await user.type(screen.getByLabelText(/^Full name/), "Luis Paz");
    // The same block as a login's: line 1, line 2, city, state, ZIP.
    await user.type(screen.getByLabelText(/^Address line 1/), "1 Main St");
    await user.type(screen.getByLabelText(/^City/), "Houston");
    await user.selectOptions(screen.getByLabelText(/^State/), "TX");
    await user.type(screen.getByLabelText(/^ZIP/), "7700");
    await user.click(screen.getByRole("button", { name: "Create employee" }));
    expect(await screen.findByText(/5-digit ZIP/)).toBeInTheDocument();
    expect(createEmployee).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText(/^ZIP/), "1");
    await user.click(screen.getByRole("button", { name: "Create employee" }));
    await waitFor(() => expect(createEmployee).toHaveBeenCalledWith(expect.objectContaining({
      address_line1: "1 Main St", city: "Houston", state: "TX", zip_code: "77001",
    })));
  });

  it("Cancel closes without a call", async () => {
    const user = userEvent.setup();
    renderModal();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalled();
    expect(createEmployee).not.toHaveBeenCalled();
  });
});

describe("Add employee popup: Can sign in", () => {
  it("makes the record and sends its invite with the role", async () => {
    signInAs(["users.create", "users.update", "users.read"]);
    createEmployee.mockResolvedValue({ id: 12, name: "Rosa Diaz" });
    const user = userEvent.setup();
    renderModal();
    await user.type(screen.getByLabelText(/^Full name/), "Rosa Diaz");
    await user.click(screen.getByRole("checkbox", { name: "Can sign in to DineroBook" }));
    // An invitation needs an email and a role.
    await user.click(screen.getByRole("button", { name: "Create employee" }));
    expect(await screen.findByText("Enter their email: the invitation goes there.")).toBeInTheDocument();
    expect(screen.getAllByText("Choose a role").length).toBeGreaterThan(0);
    expect(createEmployee).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText(/^Email/), "rosa@x.com");
    await user.selectOptions(screen.getByLabelText(/^Role/), "saved:5");
    await user.click(screen.getByRole("button", { name: "Create employee" }));
    await waitFor(() => expect(sendInvite).toHaveBeenCalledWith({
      email: "rosa@x.com", role: "employee", store_role_id: 5, store_employee_id: 12,
    }));
    expect(await screen.findByText("Saved Rosa Diaz. Invitation sent to rosa@x.com.")).toBeInTheDocument();
    expect(onClose).toHaveBeenCalled();
  });

  it("keeps the record when the invite is refused, and says why", async () => {
    signInAs(["users.create", "users.update", "users.read"]);
    createEmployee.mockResolvedValue({ id: 12, name: "Rosa Diaz" });
    sendInvite.mockRejectedValue(new ApiError(409, "This person already works at this store.", null));
    const user = userEvent.setup();
    renderModal();
    await user.type(screen.getByLabelText(/^Full name/), "Rosa Diaz");
    await user.click(screen.getByRole("checkbox", { name: "Can sign in to DineroBook" }));
    await user.type(screen.getByLabelText(/^Email/), "rosa@x.com");
    await user.selectOptions(screen.getByLabelText(/^Role/), "admin");
    await user.click(screen.getByRole("button", { name: "Create employee" }));
    expect(await screen.findByText(
      "Saved Rosa Diaz, but the invitation was not sent: This person already works at this store.",
    )).toBeInTheDocument();
    expect(onClose).toHaveBeenCalled();
  });

  it("is not offered without Users Add, and nothing is typed as a password", () => {
    signInAs(["users.update", "users.read"]);
    renderModal();
    expect(screen.queryByRole("checkbox", { name: "Can sign in to DineroBook" })).toBeNull();
    expect(screen.queryByLabelText(/password/i)).toBeNull();
  });
});

describe("Add employee popup in Spanish", () => {
  it("says everything in Spanish", async () => {
    setLanguage("es");
    signInAs(["users.create", "users.update", "users.read"]);
    const user = userEvent.setup();
    renderModal();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Puede iniciar sesión en DineroBook" }));
    expect(englishLeftovers(document.body, ["employee.", "common.", "userForm.", "invite."])).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Crear empleado" }));
    expect(await screen.findByText("Escriba el nombre completo del empleado.")).toBeInTheDocument();
  });
});
