import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import RolesAccess from "./RolesAccess";
import RoleEdit from "./RoleEdit";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { tipText } from "../test/tips";

// Team → Roles & access. Two things are worth pinning:
//   1. The roles list counts people correctly across built-in
//      roles, saved roles and hand-set access, so nobody silently
//      falls out of the picture.
//   2. Editing a saved role changes what its members can do RIGHT
//      NOW, so the save must NAME the people first, and must not
//      nag when the role has nobody in it.

const row = (on: Partial<Record<string, boolean>>) => ({
  create: false, read: false, update: false, delete: false, ...on,
});

const rolesResponse = {
  resources: ["transfers", "monthly", "day_lock"],
  actions: ["create", "read", "update", "delete"],
  roles: [
    {
      id: 1, name: "Shift lead", member_count: 2, updated_at: null,
      matrix: {
        transfers: row({ read: true }), monthly: row({}), day_lock: row({}),
      },
    },
    {
      id: 2, name: "Nobody's role", member_count: 0, updated_at: null,
      matrix: { transfers: row({}), monthly: row({}), day_lock: row({}) },
    },
    // Employee is an ordinary saved role (owner, 2026-12-08).
    {
      id: 3, name: "Employee", member_count: 0, updated_at: null,
      matrix: {
        transfers: row({ create: true, read: true }), monthly: row({}),
        day_lock: row({ update: true }),
      },
    },
  ],
};

const builtinResponse = {
  roles: ["admin", "employee"],
  editable_roles: ["employee"],
  resources: ["transfers", "monthly", "day_lock"],
  actions: ["create", "read", "update", "delete"],
  matrix: {
    admin: {
      transfers: row({ create: true, read: true, update: true, delete: true }),
      monthly: row({ read: true }),
      day_lock: row({ update: true }),
    },
    employee: {
      transfers: row({ create: true, read: true }),
      monthly: row({}),
      day_lock: row({ update: true }),
    },
  },
  has_overrides: [],
};

const usersResponse = {
  rows: [
    // An employee login that follows no role yet.
    { id: 10, username: "amber", full_name: "Amber", role: "employee",
      is_active: true, has_custom_permissions: false, store_role_id: null },
    // In a saved role (overlay present, but owned by the role).
    { id: 11, username: "ben", full_name: "Ben", role: "employee",
      is_active: true, has_custom_permissions: true, store_role_id: 1 },
    // Hand-set grid, no role.
    { id: 12, username: "carla", full_name: "Carla", role: "employee",
      is_active: true, has_custom_permissions: true, store_role_id: null },
  ],
};

const fetchRoleMembers = vi.fn();
const updateAccessRole = vi.fn();
const deleteAccessRole = vi.fn();
const saveBuiltinRole = vi.fn();

vi.mock("../api/roles", async (importOriginal) => ({
  roleLabel: (await importOriginal<typeof import("../api/roles")>()).roleLabel,
  useAccessRoles: () => ({
    data: rolesResponse, isLoading: false, isError: false, isSuccess: true,
  }),
  useBuiltinRoles: () => ({
    data: builtinResponse, isLoading: false, isError: false,
  }),
  fetchRoleMembers: (...args: unknown[]) => fetchRoleMembers(...args),
  updateAccessRole: (...args: unknown[]) => updateAccessRole(...args),
  createAccessRole: vi.fn(),
  deleteAccessRole: (...args: unknown[]) => deleteAccessRole(...args),
  assignAccessRole: vi.fn(),
  saveBuiltinRole: (...args: unknown[]) => saveBuiltinRole(...args),
  resetBuiltinRole: vi.fn(),
}));

vi.mock("../lib/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/auth")>()),
  refreshToken: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("../api/admin", () => ({
  useAdminUsers: () => ({ data: usersResponse }),
  useAdminUserPermissions: () => ({ data: undefined }),
}));

function renderAt(path: string) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/team/roles" element={<RolesAccess />} />
            <Route path="/team/roles/by-area" element={<RolesAccess view="area" />} />
            <Route path="/team/roles/:roleId" element={<RoleEdit />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  deleteAccessRole.mockReset();
  fetchRoleMembers.mockReset();
  updateAccessRole.mockReset();
  saveBuiltinRole.mockReset();
  saveBuiltinRole.mockResolvedValue(builtinResponse);
  fetchRoleMembers.mockResolvedValue({
    role_id: 1, name: "Shift lead",
    members: [{ id: 10, name: "Amber" }, { id: 11, name: "Ben" }],
  });
  updateAccessRole.mockResolvedValue({
    ...rolesResponse.roles[0],
    affected_members: [{ id: 10, name: "Amber" }, { id: 11, name: "Ben" }],
  });
});

describe("Roles & access list", () => {
  it("shows the built-in Admin and the saved roles with who is in each", () => {
    renderAt("/team/roles");
    // Employee is a saved role now, not a built-in one.
    const employee = screen.getByText("Employee").closest("tr")!;
    expect(within(employee).queryByText("Built-in")).not.toBeInTheDocument();
    expect(within(employee).getByText("Delete")).toBeInTheDocument();
    const lead = screen.getByText("Shift lead").closest("tr")!;
    expect(within(lead).getByText("2 people")).toBeInTheDocument();
    expect(within(lead).getByText("1 of 3")).toBeInTheDocument();
  });

  it("lists people without a role so they aren't forgotten", () => {
    renderAt("/team/roles");
    const section = screen.getByText("People without a role")
      .closest("section") ?? document.body;
    // Carla has a hand-set grid; Amber follows no role yet.
    expect(within(section).getByText("Carla")).toBeInTheDocument();
    expect(within(section).getByText("Custom")).toBeInTheDocument();
    expect(within(section).getByText("Amber")).toBeInTheDocument();
    expect(within(section).getByText("No role")).toBeInTheDocument();
    expect(within(section).queryByText("Ben")).not.toBeInTheDocument();
    expect(within(section).getAllByText("Save as role")).toHaveLength(2);
    expect(within(section).queryByText(/access set just for them/)).not.toBeInTheDocument();
    expect(tipText(section as HTMLElement)).toMatch(/access set just for them/);
  });

  it("opens every role from its row; a built-in role has no Delete", () => {
    renderAt("/team/roles");
    // The row opens the role (UI-STANDARDS §7 "Opening a row"); the
    // role's own page decides edit or view.
    expect(screen.getByRole("button", { name: "Open Admin" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Employee" })).toBeInTheDocument();
    const admin = screen.getByText("Admin").closest("tr")!;
    expect(within(admin).queryByText("Delete")).not.toBeInTheDocument();
    expect(within(admin).getByText("Duplicate")).toBeInTheDocument();
  });

  it("draws every area against every role on the by-area tab", () => {
    renderAt("/team/roles/by-area");
    expect(
      screen.getByLabelText("Shift lead, Money transfers, View: yes"),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Shift lead, Money transfers, Delete: no"),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Admin, Money transfers, Delete: yes"),
    ).toBeInTheDocument();
  });
});

describe("a box the store's Admin no longer holds", () => {
  // Given to the role while the store was set up, then taken back.
  const lead = rolesResponse.roles[0] as { matrix: Record<string, ReturnType<typeof row>> };
  beforeEach(() => {
    Object.assign(rolesResponse, {
      resources: [...builtinResponse.resources, "custom_fields"],
      admin_grants: [
        "transfers.create", "transfers.read", "transfers.update",
        "monthly.read", "day_lock.update",
      ],
    });
    lead.matrix.custom_fields = row({ update: true });
    lead.matrix.transfers = row({ read: true, delete: true });
  });
  afterEach(() => {
    Object.assign(rolesResponse, {
      resources: builtinResponse.resources, admin_grants: undefined,
    });
    delete lead.matrix.custom_fields;
    lead.matrix.transfers = row({ read: true });
  });

  it("is not counted among the areas of a role that has it", () => {
    renderAt("/team/roles");
    const line = screen.getByText("Shift lead").closest("tr")!;
    expect(within(line).getByText("1 of 3")).toBeInTheDocument();
  });

  it("reads as shut on the by-area tab", () => {
    renderAt("/team/roles/by-area");
    expect(screen.getByLabelText("Shift lead, Money transfers, View: yes")).toBeInTheDocument();
    expect(screen.queryByLabelText("Shift lead, Money transfers, Delete: yes")).toBeNull();
    expect(screen.queryByLabelText(/Custom fields/)).toBeNull();
  });
});

describe("Deleting a saved role", () => {
  it("a role someone still has says who and offers no Delete", async () => {
    // Owner, 2026-12-04: a role still given to someone is not deleted.
    renderAt("/team/roles");
    const lead = screen.getByText("Shift lead").closest("tr")!;
    await userEvent.click(within(lead).getByText("Delete"));
    expect(
      await screen.findByText(/This role is still given to Ben\./),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete role" }))
      .not.toBeInTheDocument();
    expect(deleteAccessRole).not.toHaveBeenCalled();
  });

  it("an empty role asks, then deletes", async () => {
    deleteAccessRole.mockResolvedValue({ deleted: "Nobody's role" });
    renderAt("/team/roles");
    const empty = screen.getByText("Nobody's role").closest("tr")!;
    await userEvent.click(within(empty).getByText("Delete"));
    await userEvent.click(
      await screen.findByRole("button", { name: "Delete role" }),
    );
    await waitFor(() => expect(deleteAccessRole).toHaveBeenCalledWith(2));
  });
});

describe("Editing a saved role", () => {
  it("names the affected people before saving an edit", async () => {
    const user = userEvent.setup();
    renderAt("/team/roles/1");
    await user.click(
      await screen.findByLabelText("Edit — Money transfers (Shift lead)"),
    );
    await user.click(screen.getByText("Save role"));

    // The confirmation must say WHO; a bare count is not one.
    expect(await screen.findByText(/Amber, Ben/)).toBeInTheDocument();
    expect(screen.getByText(/signed out/)).toBeInTheDocument();
    // …and nothing is saved until it is confirmed.
    expect(updateAccessRole).not.toHaveBeenCalled();

    await user.click(screen.getByText("Save and update them"));
    await waitFor(() => expect(updateAccessRole).toHaveBeenCalledTimes(1));
  });

  it("does not ask for confirmation on a role with no members", async () => {
    const user = userEvent.setup();
    renderAt("/team/roles/2");
    await user.click(
      await screen.findByLabelText("View — Monthly P&L (Nobody's role)"),
    );
    await user.click(screen.getByText("Save role"));

    await waitFor(() => expect(updateAccessRole).toHaveBeenCalledTimes(1));
    expect(
      screen.queryByText("This changes people's access"),
    ).not.toBeInTheDocument();
  });
});

// "Lock / unlock days" — one switch on the role, so a store admin can
// let employees edit a day without letting them re-open a locked one.
describe("The Lock / unlock days switch", () => {
  it("is one box on the role, with no View / Create / Delete", async () => {
    renderAt("/team/roles/3");
    expect(
      await screen.findByLabelText("Edit — Lock / unlock days (Employee)"),
    ).toBeChecked();
    for (const a of ["View", "Create", "Delete"]) {
      expect(
        screen.queryByLabelText(`${a} — Lock / unlock days (Employee)`),
      ).not.toBeInTheDocument();
    }
  });

  it("turning it off for employees saves just that switch off", async () => {
    const user = userEvent.setup();
    renderAt("/team/roles/3");
    await user.click(
      await screen.findByLabelText("Edit — Lock / unlock days (Employee)"),
    );
    await user.click(screen.getByText("Save role"));
    await waitFor(() => expect(updateAccessRole).toHaveBeenCalledTimes(1));
    const [roleId, { matrix }] = updateAccessRole.mock.calls[0];
    expect(roleId).toBe(3);
    // No implied View on a switch; the other rows are untouched.
    expect(matrix.day_lock).toEqual(row({}));
    expect(matrix.transfers).toEqual(row({ create: true, read: true }));
  });

  it("turning it on in a saved role does not tick a View box", async () => {
    const user = userEvent.setup();
    renderAt("/team/roles/2");
    await user.click(
      await screen.findByLabelText("Edit — Lock / unlock days (Nobody's role)"),
    );
    await user.click(screen.getByText("Save role"));
    await waitFor(() => expect(updateAccessRole).toHaveBeenCalledTimes(1));
    expect(updateAccessRole.mock.calls[0][1].matrix.day_lock).toEqual(
      row({ update: true }),
    );
  });

  it("is always on for Admin and cannot be changed there", async () => {
    renderAt("/team/roles/admin");
    const box = await screen.findByLabelText(
      "Edit — Lock / unlock days (Admin)",
    );
    expect(box).toBeChecked();
    expect(box).toBeDisabled();
  });

  it("shows one letter on the by-area tab", () => {
    renderAt("/team/roles/by-area");
    expect(
      screen.getByLabelText("Employee, Lock / unlock days, Edit: yes"),
    ).toBeInTheDocument();
    expect(
      screen.queryByLabelText("Employee, Lock / unlock days, View: no"),
    ).not.toBeInTheDocument();
  });
});

// Spanish (UI-STANDARDS §10): role names, counts, both tabs and the
// confirmation read in Spanish; saved role names and people stay as
// typed.
describe("Roles & access in Spanish", () => {
  beforeEach(() => { setLanguage("es"); });
  const P = ["roles.", "roleEdit.", "perm.", "common.", "role.", "userForm."];
  // The fixture's saved roles are named "Shift lead", "Nobody's
  // role" and "Employee": a saved role's name is data, which stays as
  // typed in every language (a store renames its starter roles).
  const leftovers = () => englishLeftovers(document.body, P)
    .filter((w) => !["Shift lead", "role", "Employee"].includes(w));

  it("lists the roles with Spanish names and counts", () => {
    renderAt("/team/roles");
    const lead = screen.getByText("Shift lead").closest("tr")!;
    expect(within(lead).getByText("2 personas")).toBeInTheDocument();
    expect(within(lead).getByText("1 de 3")).toBeInTheDocument();
    expect(screen.getByText("Administrador")).toBeInTheDocument();
    expect(leftovers()).toEqual([]);
  });

  it("draws the by-area grid with Spanish areas and a Spanish legend", () => {
    renderAt("/team/roles/by-area");
    expect(screen.getByLabelText("Shift lead, Envíos de dinero, Ver: sí")).toBeInTheDocument();
    expect(screen.getByLabelText("Shift lead, Envíos de dinero, Eliminar: no")).toBeInTheDocument();
    // Editar and Eliminar would share "E"; delete gets its own letter.
    expect(screen.getByText(/C crear · V ver · E editar · X eliminar/)).toBeInTheDocument();
    expect(leftovers()).toEqual([]);
  });

  it("names the affected people in Spanish before saving", async () => {
    const user = userEvent.setup();
    renderAt("/team/roles/1");
    await user.click(await screen.findByLabelText("Editar — Envíos de dinero (Shift lead)"));
    await user.click(screen.getByText("Guardar rol"));
    expect(await screen.findByText(
      "Al guardar se actualiza el acceso de 2 personas: Amber, Ben. Se cerrará su sesión para que el cambio tome efecto.",
    )).toBeInTheDocument();
    expect(leftovers()).toEqual([]);
  });
});
