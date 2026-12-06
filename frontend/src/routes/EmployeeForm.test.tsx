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

vi.mock("../api/employees", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/employees")>()),
  useEmployees: () => useEmployees(),
  updateEmployee: (...a: unknown[]) => updateEmployee(...a),
}));

const ANA = {
  id: 4, name: "Ana Ruiz", is_active: true, hourly_rate: 15,
  hired_on: "2026-01-05", date_of_birth: null, email: "", phone: "",
  address_line1: "", address_line2: "", payroll_schedule: "",
  user_id: null, username: null, role: null,
};

beforeEach(() => {
  useEmployees.mockReturnValue({
    data: { rows: [ANA], login_only: [] }, isLoading: false, isError: false,
    refetch: vi.fn(),
  });
  updateEmployee.mockReset().mockResolvedValue({});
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
