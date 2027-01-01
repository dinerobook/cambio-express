import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminStaffRoles from "./SuperadminStaffRoles";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { englishLeftovers } from "../test/i18n";
import { signInAs } from "../test/renderRoute";

// System → Team → Team roles: the platform's staff roles. A role is
// deleted only when nobody has it (the server says so per row with
// `can_delete`), and only by someone holding sa_staff_roles.delete.

const fetchRoles = vi.fn();
const deleteStaffRole = vi.fn();

vi.mock("../api/staff", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/staff")>()),
  useStaffRoles: () => useQuery({ queryKey: ["staff", "roles"], queryFn: () => fetchRoles(), retry: false }),
  deleteStaffRole: (...a: unknown[]) => deleteStaffRole(...a),
}));

const SUPPORT = { id: 1, name: "Help desk", grants: ["sa_tickets.read", "sa_tickets.update"], members: 3, created_by_name: "Owner", can_delete: false, can_edit: false, is_mine: true };
const BILLING = { id: 2, name: "Billing", grants: ["sa_stores.read", "sa_billing.read", "sa_discounts.read", "sa_tickets.read"], members: 0, created_by_name: "Owner", can_delete: true, can_edit: true, is_mine: false };

const ALL = ["sa_staff_roles.read", "sa_staff_roles.create", "sa_staff_roles.update", "sa_staff_roles.delete"];

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/superadmin/staff/roles"]}>
          <Routes>
            <Route path="/superadmin/staff/roles" element={<SuperadminStaffRoles />} />
            <Route path="/superadmin/staff/roles/:id" element={<div>Role page</div>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

function rowOf(name: string) {
  return within(screen.getByText(name).closest("tr") as HTMLElement);
}

beforeEach(() => {
  signInAs({ role: "superadmin", store_id: null, permissions: [] });
  fetchRoles.mockReset().mockResolvedValue({ roles: [SUPPORT, BILLING] });
  deleteStaffRole.mockReset();
});
afterEach(() => setLanguage("en"));

describe("SuperadminStaffRoles", () => {
  it("lists each role with its people, permissions and who made it", async () => {
    renderPage();
    await screen.findByText("Help desk");
    const support = rowOf("Help desk");
    expect(support.getByText("Your role")).toBeInTheDocument();
    expect(support.getByText("3")).toBeInTheDocument();
    // What the role opens, by feature name, not a bare count.
    expect(support.getByText("Support tickets")).toBeInTheDocument();
    // Two by name, then how many more.
    expect(rowOf("Billing").getByText("Stores, Billing +2")).toBeInTheDocument();
    expect(rowOf("Billing").queryByText("Your role")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Team roles" })).toBeInTheDocument();
  });

  it("opens a role from its row", async () => {
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Open Billing" }));
    expect(await screen.findByText("Role page")).toBeInTheDocument();
  });

  it("offers Delete only on a role nobody has", async () => {
    renderPage();
    await screen.findByText("Help desk");
    expect(rowOf("Help desk").queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    expect(rowOf("Billing").getByRole("button", { name: "Delete" })).toBeInTheDocument();
  });

  it("deletes after asking in a popup", async () => {
    deleteStaffRole.mockResolvedValue(undefined);
    renderPage();
    await screen.findByText("Billing");
    await userEvent.click(rowOf("Billing").getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("Delete the role Billing?")).toBeInTheDocument();
    expect(deleteStaffRole).not.toHaveBeenCalled();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteStaffRole).toHaveBeenCalledWith(2));
    expect(await screen.findByText("The role Billing was deleted.")).toBeInTheDocument();
  });

  it("keeps the role when the popup is cancelled", async () => {
    renderPage();
    await screen.findByText("Billing");
    await userEvent.click(rowOf("Billing").getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(deleteStaffRole).not.toHaveBeenCalled();
  });

  it("shows the server's reason in the popup when a delete is refused", async () => {
    deleteStaffRole.mockRejectedValue(new ApiError(409, "Someone still has this role.", {}));
    renderPage();
    await screen.findByText("Billing");
    await userEvent.click(rowOf("Billing").getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    expect(await dialog.findByText("Someone still has this role.")).toBeInTheDocument();
  });

  it("gives a staff user without the permissions no New role and no Delete", async () => {
    signInAs({ role: "staff", store_id: null, permissions: ["sa_staff_roles.read"] });
    renderPage();
    await screen.findByText("Billing");
    expect(screen.queryByRole("link", { name: "+ New role" })).not.toBeInTheDocument();
    expect(rowOf("Billing").queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("gives a staff user holding the permissions New role and Delete", async () => {
    signInAs({ role: "staff", store_id: null, permissions: ALL });
    renderPage();
    await screen.findByText("Billing");
    expect(screen.getByRole("link", { name: "+ New role" })).toHaveAttribute("href", "/superadmin/staff/roles/new");
    expect(rowOf("Billing").getByRole("button", { name: "Delete" })).toBeInTheDocument();
  });

  it("says so and offers a retry when the list fails to load", async () => {
    fetchRoles.mockRejectedValueOnce(new ApiError(500, "", {}));
    renderPage();
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
    fetchRoles.mockResolvedValue({ roles: [BILLING] });
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Billing")).toBeInTheDocument();
  });

  it("shows an empty state with no roles", async () => {
    fetchRoles.mockResolvedValue({ roles: [] });
    renderPage();
    expect(await screen.findByText("No roles yet")).toBeInTheDocument();
  });

  it("speaks Spanish", async () => {
    setLanguage("es");
    renderPage();
    await screen.findByText("Billing");
    expect(englishLeftovers(document.body, ["staffRoles."])).toEqual([]);
  });
});
