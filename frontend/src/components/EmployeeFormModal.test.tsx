import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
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
// Spanish.

const createEmployee = vi.fn();

vi.mock("../api/employees", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/employees")>()),
  createEmployee: (...a: unknown[]) => createEmployee(...a),
}));

const onClose = vi.fn();

function renderModal() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <EmployeeFormModal onClose={onClose} />
      </ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  createEmployee.mockReset().mockResolvedValue({});
  onClose.mockReset();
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
      address_line1: "", address_line2: "", payroll_schedule: "weekly",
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

  it("Cancel closes without a call", async () => {
    const user = userEvent.setup();
    renderModal();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalled();
    expect(createEmployee).not.toHaveBeenCalled();
  });
});

describe("Add employee popup in Spanish", () => {
  it("says everything in Spanish", async () => {
    setLanguage("es");
    const user = userEvent.setup();
    renderModal();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["employee.", "common."])).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Crear empleado" }));
    expect(await screen.findByText("Escriba el nombre completo del empleado.")).toBeInTheDocument();
  });
});
