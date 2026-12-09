import { act, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import AdminUserForm from "./AdminUserForm";
import { callsTo, mockFetch, type MockHandler } from "../test/fetchMock";
import { renderRouteWithGuard } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// A login's page (Employees → a person → Sign-in → Edit sign-in &
// access). Nobody makes a login here any more: a person is added on
// Employees and gets an invite (owner, 2026-12-09). Pinned: saving
// sends the change and returns to Employees without asking; a refusal
// stays on the form with the server's reason; leaving a half-typed
// change asks first.

function routes(extra: Record<string, MockHandler> = {}) {
  return {
    "GET /api/v2/admin/users": { body: { rows: [] } },
    "GET /api/v2/auth/session-status": { body: {} },
    "GET /api/v2/admin/roles": { body: { resources: [], actions: [], roles: [
      { id: 5, name: "Employee", member_count: 0, matrix: {} },
    ] } },
    "GET /api/v2/admin/store-permissions": {
      body: { roles: [], editable_roles: [], resources: [], actions: [], matrix: {}, has_overrides: [] },
    },
    "GET /api/v2/admin/users/9": { body: { user: LUIS } },
    "GET /api/v2/admin/employees": { body: { rows: [], login_only: [] } },
    "GET /api/v2/admin/users/9/permissions": {
      body: { matrix: {}, has_overrides: false, resources: [], actions: [] },
    },
    "POST /api/v2/auth/refresh": { status: 401, body: {} },
    ...extra,
  };
}

const LUIS = {
  id: 9, username: "luis@example.com", full_name: "Luis Paz", role: "employee",
  is_active: true, created_at: "", module_access: null, email: "luis@example.com",
  has_custom_permissions: false, store_role_id: 5,
  store_role_name: "Employee", can_manage: true, is_last_admin: false,
};

afterEach(() => { vi.unstubAllGlobals(); });

const renderEdit = () => renderRouteWithGuard(<AdminUserForm />, {
  path: "/admin/users/:uid/edit", at: "/admin/users/9/edit",
});

describe("AdminUserForm — a login's page", () => {
  it("shows the sign-in and only the role and active: the rest is on the person's page", async () => {
    mockFetch(routes({
      "GET /api/v2/admin/employees": { body: { rows: [{
        id: 12, name: "Luis Paz", login: { user_id: 9 },
      }], login_only: [] } },
    }));
    renderEdit();
    expect(await screen.findByText("luis@example.com")).toBeInTheDocument();
    // Owner, 2026-12-09: the two pages showed the same fields.
    for (const label of [/^Full name/, /^Email/, /^Phone/, /^New password/, /^Address line 1/]) {
      expect(screen.queryByLabelText(label)).toBeNull();
    }
    expect(screen.getByLabelText(/^Role/)).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Luis Paz's employee page" }))
      .toHaveAttribute("href", "/employees/12/edit");
  });

  it("saves the account active switch and returns to Employees without asking", async () => {
    const calls = mockFetch(routes({
      "PATCH /api/v2/admin/users/9": { body: { ...LUIS, is_active: false } },
    }));
    const user = userEvent.setup();
    renderEdit();
    const active = await screen.findByRole("checkbox", { name: "Account is active" });
    await user.click(active);
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Navigated to /employees")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Leave" })).toBeNull();
    const body = callsTo(calls, "PATCH /api/v2/admin/users/9")[0].body as Record<string, unknown>;
    expect(body).toMatchObject({ role: "employee", is_active: false });
    expect(body).not.toHaveProperty("full_name");
    expect(body).not.toHaveProperty("password");
  });

  it("keeps the form and shows the server's refusal", async () => {
    mockFetch(routes({
      "PATCH /api/v2/admin/users/9": { status: 409, body: { detail: "Try again later." } },
    }));
    const user = userEvent.setup();
    renderEdit();
    await user.click(await screen.findByRole("checkbox", { name: "Account is active" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Try again later.")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Account is active" })).not.toBeChecked();
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("asks before Cancel or the sidebar drops a half-typed change", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    const { router } = renderEdit();
    await user.click(await screen.findByRole("checkbox", { name: "Account is active" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(await screen.findByRole("button", { name: "Keep editing" }));
    expect(screen.getByRole("checkbox", { name: "Account is active" })).not.toBeChecked();
    act(() => { void router.navigate("/dashboard"); });
    await user.click(await screen.findByRole("button", { name: "Leave" }));
    expect(await screen.findByText("Navigated to /dashboard")).toBeInTheDocument();
  });
});

describe("AdminUserForm in Spanish", () => {
  it("shows the login's page and its Role picker in Spanish", async () => {
    setLanguage("es");
    mockFetch(routes({
      "GET /api/v2/admin/users": {
        body: { rows: [], assignable_roles: ["admin", "employee"] },
      },
      // A role's name is typed by the store: never translated.
      "GET /api/v2/admin/roles": { body: { resources: [], actions: [], roles: [
        { id: 5, name: "Cajero", member_count: 1, matrix: {} },
      ] } },
      "GET /api/v2/admin/users/9": { body: { user: { ...LUIS, store_role_name: "Cajero" } } },
    }));
    renderEdit();
    expect(await screen.findByText("luis@example.com")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Administrador (acceso total)" })).toHaveValue("admin");
    expect(await screen.findByRole("group", { name: "Roles de esta tienda" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["userForm.", "loginFields.", "common.", "role."])).toEqual([]);
  });
});

describe("AdminUserForm — the store's only Admin", () => {
  it("cannot change the role or switch the login off (owner, 2026-12-04)", async () => {
    const user = {
      id: 7, username: "boss@x.com", full_name: "Boss", role: "admin",
      is_active: true, created_at: "", module_access: null,
      has_custom_permissions: false, store_role_id: null,
      store_role_name: "", can_manage: true, is_last_admin: true,
    };
    mockFetch(routes({
      "GET /api/v2/admin/users/7": { body: { user } },
      "GET /api/v2/admin/users/7/permissions": {
        body: { matrix: {}, has_overrides: false, resources: [], actions: [] },
      },
    }));
    renderRouteWithGuard(<AdminUserForm />, {
      path: "/admin/users/:uid/edit", at: "/admin/users/7/edit",
    });
    expect(await screen.findByText("boss@x.com")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Role/)).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Account is active" })).toBeDisabled();
    expect(screen.getAllByText(/This is the store's only Admin\./).length)
      .toBeGreaterThan(0);
  });
});
