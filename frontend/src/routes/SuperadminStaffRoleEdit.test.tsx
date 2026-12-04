import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminStaffRoleEdit from "./SuperadminStaffRoleEdit";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { signInAs } from "../test/renderRoute";

// One staff role: its name and the superadmin features it allows. A
// staff user sees and ticks only the boxes they hold; the rest of
// the role stays as it is.

const fetchAreas = vi.fn();
const fetchRole = vi.fn();
const createStaffRole = vi.fn();
const updateStaffRole = vi.fn();

vi.mock("../api/staff", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/staff")>()),
  useStaffAreas: () => useQuery({ queryKey: ["s", "areas"], queryFn: () => fetchAreas(), retry: false }),
  useStaffRole: (id: number | null) => useQuery({
    enabled: id != null, queryKey: ["s", "role", id], queryFn: () => fetchRole(id), retry: false,
  }),
  createStaffRole: (...a: unknown[]) => createStaffRole(...a),
  updateStaffRole: (...a: unknown[]) => updateStaffRole(...a),
}));

const GROUPS = [
  { group: "stores", areas: [
    { area: "sa_stores", actions: ["read", "create", "update"] },
    { area: "sa_store_freeze", actions: ["update"] },
  ] },
  { group: "insight", areas: [{ area: "sa_billing", actions: ["read"] }] },
];
const STORE_AREAS = [
  { area: "transfers", actions: ["create", "read", "update", "delete"] },
  { area: "daily_book", actions: ["create", "read", "update", "delete"] },
];
const ALL_STORE = STORE_AREAS.flatMap((a) => a.actions.map((x) => `${a.area}.${x}`));

function areasOf(mine: string[], isSuperadmin: boolean, mineStore: string[] = []) {
  return {
    groups: GROUPS, mine, is_superadmin: isSuperadmin,
    store_areas: STORE_AREAS, mine_store: isSuperadmin ? ALL_STORE : mineStore,
  };
}

function detail(
  grants: string[], over: Record<string, unknown> = {}, storeGrants: string[] = [],
) {
  return {
    role: {
      id: 5, name: "Mesa", grants, store_grants: storeGrants, members: 1,
      created_by_name: "Owner",
      can_delete: false, is_mine: false, ...over,
    },
    member_list: [{ id: 10, username: "ali", full_name: "Ali Khan" }],
  };
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/superadmin/staff/roles/:roleId" element={<SuperadminStaffRoleEdit />} />
            <Route path="/superadmin/staff/roles" element={<p>Roles list</p>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  signInAs({ role: "superadmin", store_id: null, permissions: [] });
  fetchAreas.mockReset().mockResolvedValue(areasOf([], true));
  fetchRole.mockReset().mockResolvedValue(detail(["sa_stores.read"]));
  createStaffRole.mockReset();
  updateStaffRole.mockReset();
});
afterEach(() => setLanguage("en"));

describe("SuperadminStaffRoleEdit", () => {
  it("makes a role from the boxes ticked, View coming with any write", async () => {
    createStaffRole.mockResolvedValue(detail(["sa_stores.read", "sa_stores.update"], { name: "Store desk" }));
    renderAt("/superadmin/staff/roles/new");
    await userEvent.type(await screen.findByLabelText(/^Role name/), "Store desk");
    await userEvent.click(screen.getByRole("checkbox", { name: /^Edit — Stores/ }));
    expect(screen.getByRole("checkbox", { name: /^View — Stores/ })).toBeChecked();
    // A single power has only its one box.
    expect(screen.queryByRole("checkbox", { name: /^View — Freeze or unfreeze a store/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Create role" }));
    await waitFor(() => expect(createStaffRole).toHaveBeenCalledWith(
      "Store desk", ["sa_stores.read", "sa_stores.update"], [],
    ));
    expect(await screen.findByText("Roles list")).toBeInTheDocument();
  });

  it("asks for a name before saving", async () => {
    renderAt("/superadmin/staff/roles/new");
    await userEvent.click(await screen.findByRole("button", { name: "Create role" }));
    expect(screen.getByText("Give the role a name.")).toBeInTheDocument();
    expect(createStaffRole).not.toHaveBeenCalled();
  });

  it("shows a staff user only the boxes they hold, and keeps the rest", async () => {
    signInAs({ role: "staff", store_id: null, permissions: ["sa_staff_roles.read", "sa_staff_roles.update", "sa_stores.read"] });
    fetchAreas.mockResolvedValue(areasOf(["sa_stores.read", "sa_staff_roles.read", "sa_staff_roles.update"], false));
    fetchRole.mockResolvedValue(detail(["sa_billing.read", "sa_stores.read"]));
    updateStaffRole.mockResolvedValue(detail(["sa_billing.read"]));
    renderAt("/superadmin/staff/roles/5");
    expect(await screen.findByText(/This role also has 1 permission you don't have/)).toBeInTheDocument();
    expect(screen.queryByText("Billing")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /^Edit — Stores/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: /^View — Stores/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(updateStaffRole).toHaveBeenCalledWith(5, "Mesa", ["sa_billing.read"], []));
  });

  it("has a Store tab: what members may do signed in as a store user", async () => {
    updateStaffRole.mockResolvedValue(detail(["sa_stores.read"], {}, ["daily_book.read", "daily_book.update"]));
    renderAt("/superadmin/staff/roles/5");
    await userEvent.click(await screen.findByRole("tab", { name: "Store" }));
    expect(screen.getByText(/signed in as a store user/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: /^Edit — MSB daily book/ }));
    expect(screen.getByRole("checkbox", { name: /^View — MSB daily book/ })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(updateStaffRole).toHaveBeenCalledWith(
      5, "Mesa", ["sa_stores.read"], ["daily_book.read", "daily_book.update"],
    ));
  });

  it("shows a staff user only the Store boxes they hold", async () => {
    signInAs({ role: "staff", store_id: null, permissions: ["sa_staff_roles.read", "sa_staff_roles.update"] });
    fetchAreas.mockResolvedValue(areasOf(["sa_staff_roles.read", "sa_staff_roles.update"], false, ["daily_book.read"]));
    fetchRole.mockResolvedValue(detail([], {}, ["transfers.read"]));
    renderAt("/superadmin/staff/roles/5?tab=store");
    expect(await screen.findByRole("checkbox", { name: /^View — MSB daily book/ })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /— Money transfers/ })).not.toBeInTheDocument();
    expect(screen.getByText(/This role also has 1 permission you don't have/)).toBeInTheDocument();
  });

  it("never lets anyone edit their own role", async () => {
    fetchRole.mockResolvedValue(detail(["sa_stores.read"], { is_mine: true }));
    renderAt("/superadmin/staff/roles/5");
    expect(await screen.findByText("This is your own role. Someone else has to change it.")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /^View — Stores/ })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save role" })).not.toBeInTheDocument();
  });

  it("speaks Spanish", async () => {
    setLanguage("es");
    renderAt("/superadmin/staff/roles/5");
    await screen.findByText("Ali Khan");
    expect(englishLeftovers(document.body, ["staffRoles.", "perm."])).toEqual([]);
  });
});
