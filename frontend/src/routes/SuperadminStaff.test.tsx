import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminStaff from "./SuperadminStaff";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { ApiError } from "../lib/api";
import { englishLeftovers } from "../test/i18n";
import { signInAs } from "../test/renderRoute";

// Platform staff: the superadmin (or a staff user allowed to) adds
// staff logins and gives each a role; a staff user gives only roles
// inside their own permissions.

const fetchList = vi.fn();
const fetchRoles = vi.fn();
const fetchAreas = vi.fn();
const createStaff = vi.fn();
const updateStaff = vi.fn();
const deleteStaff = vi.fn();

vi.mock("../api/staff", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/staff")>()),
  useStaffList: () => useQuery({ queryKey: ["s", "list"], queryFn: () => fetchList(), retry: false }),
  useStaffRoles: () => useQuery({ queryKey: ["s", "roles"], queryFn: () => fetchRoles(), retry: false }),
  useStaffAreas: () => useQuery({ queryKey: ["s", "areas"], queryFn: () => fetchAreas(), retry: false }),
  createStaff: (...a: unknown[]) => createStaff(...a),
  updateStaff: (...a: unknown[]) => updateStaff(...a),
  deleteStaff: (...a: unknown[]) => deleteStaff(...a),
}));

const SUPPORT = { id: 1, name: "Support", grants: ["sa_tickets.read"], members: 1, created_by_name: "Owner", can_delete: false, can_edit: true, is_mine: false };
const BILLING = { id: 2, name: "Billing", grants: ["sa_billing.read"], members: 0, created_by_name: "Owner", can_delete: true, can_edit: true, is_mine: false };
const ALI = {
  id: 10, username: "ali", full_name: "Ali Khan", email: "ali@staff.test", is_active: true,
  role_id: 1, role_name: "Support", created_by_name: "Owner", last_login_at: null,
  can_manage: true, can_delete: true, goes_with: ["Zara Malik"],
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/superadmin/staff"]}>
          <SuperadminStaff />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  signInAs({ role: "superadmin", store_id: null, permissions: [] });
  fetchList.mockReset().mockResolvedValue({ staff: [ALI] });
  fetchRoles.mockReset().mockResolvedValue({ roles: [SUPPORT, BILLING] });
  fetchAreas.mockReset().mockResolvedValue({ groups: [], mine: [], is_superadmin: true });
  createStaff.mockReset();
  updateStaff.mockReset();
  deleteStaff.mockReset();
});
afterEach(() => setLanguage("en"));

describe("SuperadminStaff", () => {
  it("is System → Team, with Team and Team roles as its tabs", async () => {
    renderPage();
    expect(await screen.findByRole("heading", { name: "Team" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Team" })).toHaveAttribute("href", "/superadmin/staff");
    expect(screen.getByRole("tab", { name: "Team roles" })).toHaveAttribute("href", "/superadmin/staff/roles");
    // Store logins are Customers → Users now, not a tab here.
    expect(screen.queryByRole("tab", { name: "Users" })).not.toBeInTheDocument();
  });

  it("names the page and its tabs in Spanish", async () => {
    setLanguage("es");
    renderPage();
    expect(await screen.findByRole("heading", { name: "Equipo" })).toBeInTheDocument();
    for (const name of ["Equipo", "Roles del equipo"]) {
      expect(screen.getByRole("tab", { name })).toBeInTheDocument();
    }
    expect(englishLeftovers(document.body, ["users.tab."])).toEqual([]);
  });

  it("lists each staff login with its role and who added it", async () => {
    renderPage();
    const row = within((await screen.findByText("Ali Khan")).closest("tr") as HTMLElement);
    expect(row.getByText("Support")).toBeInTheDocument();
    expect(row.getByText("Owner")).toBeInTheDocument(); // Made by
    expect(row.getByText(/Never signed in/)).toBeInTheDocument();
  });

  it("adds a staff login, checking each field before sending", async () => {
    createStaff.mockResolvedValue({ staff: [ALI] });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "+ Add team member" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Add team member" }));
    // The same five fields as every new login (owner, 2026-12-06).
    expect(dialog.getByText("Enter the person's full name.")).toBeInTheDocument();
    expect(dialog.getByText("An email address is required. It is how this person signs in.")).toBeInTheDocument();
    expect(dialog.getByText("Use at least 8 characters.")).toBeInTheDocument();
    expect(dialog.getByText("Pick a role.")).toBeInTheDocument();
    expect(dialog.queryByLabelText(/^Username/)).not.toBeInTheDocument();
    expect(createStaff).not.toHaveBeenCalled();

    await userEvent.type(dialog.getByLabelText(/^Full name/), "Sara Ahmed");
    await userEvent.type(dialog.getByLabelText(/^Email/), "sara@staff.test");
    // Phone and address are optional: folded under one line.
    await userEvent.click(dialog.getByText("Phone and address (optional)"));
    await userEvent.type(dialog.getByLabelText(/^Phone/), "555-201-3344");
    await userEvent.type(dialog.getByLabelText(/^Address line 1/), "12 Main St");
    await userEvent.selectOptions(dialog.getByLabelText(/^Role/), "2");
    await userEvent.type(dialog.getByLabelText(/^Password/), "longenough1");
    await userEvent.click(dialog.getByRole("button", { name: "Add team member" }));
    await waitFor(() => expect(createStaff).toHaveBeenCalledWith({
      full_name: "Sara Ahmed", email: "sara@staff.test", phone: "555-201-3344",
      address: "12 Main St", address_line2: "", city: "", state: "", zip_code: "",
      password: "longenough1", role_id: 2,
    }));
    expect(await screen.findByText("Sara Ahmed can now sign in.")).toBeInTheDocument();
  });

  it("offers a staff user only roles inside their own permissions", async () => {
    signInAs({ role: "staff", store_id: null, permissions: ["sa_staff.read", "sa_staff.create", "sa_tickets.read"] });
    fetchAreas.mockResolvedValue({ groups: [], mine: ["sa_staff.read", "sa_staff.create", "sa_tickets.read"], is_superadmin: false });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "+ Add team member" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("option", { name: "Support" })).not.toBeDisabled();
    expect(dialog.getByRole("option", { name: "Billing (has permissions you don't have)" })).toBeDisabled();
    // No Edit or Delete without those permissions.
    await userEvent.keyboard("{Escape}");
    const row = within((await screen.findByText("Ali Khan")).closest("tr") as HTMLElement);
    expect(screen.queryByRole("button", { name: "Open Ali Khan" })).not.toBeInTheDocument();
    expect(row.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("deletes after asking, and says what goes with it", async () => {
    deleteStaff.mockResolvedValue({ staff: [] });
    renderPage();
    const row = within((await screen.findByText("Ali Khan")).closest("tr") as HTMLElement);
    await userEvent.click(row.getByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog"));
    // Who goes with them, by name.
    expect(dialog.getByText(/deleted with them: Zara Malik/)).toBeInTheDocument();
    expect(dialog.getByText(/Stores and their data stay as they are/)).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteStaff).toHaveBeenCalledWith(10));
  });

  it("shows the server's reason when a save is refused", async () => {
    updateStaff.mockRejectedValue(new ApiError(409, "Another login already uses this email.", {}));
    renderPage();
    // The row opens the person (no Edit in its menu).
    await userEvent.click(await screen.findByRole("button", { name: "Open Ali Khan" }));
    const dialog = within(await screen.findByRole("dialog"));
    // An older login also signs in with its username; the form says
    // so, truthfully (the email signs it in too).
    expect(dialog.getByText(/They sign in with this email or with ali/)).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Save changes" }));
    expect(await dialog.findByText("Another login already uses this email.")).toBeInTheDocument();
  });

  it("asks for the role right after the name and email", async () => {
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "+ Add team member" }));
    const dialog = await screen.findByRole("dialog");
    const order = [/^Full name/, /^Email/, /^Role/, /^Password/]
      .map((label) => within(dialog).getByLabelText(label));
    for (let i = 1; i < order.length; i += 1) {
      expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    // The optional fields sit closed under one line.
    const fold = within(dialog).getByText("Phone and address (optional)").closest("details");
    expect(fold).not.toHaveAttribute("open");
    expect(within(fold as HTMLElement).getByLabelText(/^Phone/)).toBeInTheDocument();
  });

  it("shows a real error when the roles cannot load", async () => {
    fetchRoles.mockRejectedValue(new ApiError(500, "Server error", null));
    renderPage();
    expect(await screen.findByText("Server error")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Try again|Retry/ })).toBeInTheDocument();
    expect(screen.queryByText("Ali Khan")).not.toBeInTheDocument();
  });

  it("with no role yet, the empty list opens New role", async () => {
    fetchList.mockResolvedValue({ staff: [] });
    fetchRoles.mockResolvedValue({ roles: [] });
    renderPage();
    expect(await screen.findByText("Every team member needs a role. Make one first.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Make a role" }))
      .toHaveAttribute("href", "/superadmin/staff/roles/new");
    expect(screen.queryByRole("button", { name: "+ Add team member" })).not.toBeInTheDocument();
  });

  it("a login above the viewer's role is shown, never opened or deleted", async () => {
    fetchList.mockResolvedValue({ staff: [{ ...ALI, can_manage: false, can_delete: false }] });
    renderPage();
    const row = within((await screen.findByText("Ali Khan")).closest("tr") as HTMLElement);
    expect(row.getByText("Role above yours")).toBeInTheDocument();
    expect(row.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByText("Ali Khan"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("speaks Spanish", async () => {
    setLanguage("es");
    renderPage();
    await screen.findByText("Ali Khan");
    expect(englishLeftovers(document.body, ["staff.", "loginFields."])).toEqual([]);
  });
});
