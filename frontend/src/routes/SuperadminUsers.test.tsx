import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminUsers from "./SuperadminUsers";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import type { SuperadminUserRow } from "../api/superadmin";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Platform user admin: every account-level lever a superadmin has
// (disable, reset password / 2FA, impersonate, revoke sessions,
// change role). Pinned: each lever goes through a confirm first,
// superadmin rows carry no actions, the temp password is shown
// once, impersonation starts in the right mode, and refusals are
// visible.

const fns = {
  toggleUserActive: vi.fn(),
  resetUser2FA: vi.fn(),
  forcePasswordReset: vi.fn(),
  revokeUserSessions: vi.fn(),
  changeUserRole: vi.fn(),
};
const startImpersonation = vi.fn();
const useSuperadminUsers = vi.fn();
const refetch = vi.fn();
let state: {
  data?: { rows: SuperadminUserRow[]; total: number; page: number; total_pages: number };
  isLoading: boolean; isError: boolean; error?: unknown;
};

vi.mock("../api/superadmin", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/superadmin")>();
  return {
    ...real,
    useSuperadminStores: () => ({
      data: { rows: [{ store_id: 4, name: "North" }], total: 1 },
    }),
    useSuperadminUsers: (opts: unknown) => { useSuperadminUsers(opts); return { ...state, refetch }; },
    toggleUserActive: (...a: unknown[]) => fns.toggleUserActive(...a),
    resetUser2FA: (...a: unknown[]) => fns.resetUser2FA(...a),
    forcePasswordReset: (...a: unknown[]) => fns.forcePasswordReset(...a),
    revokeUserSessions: (...a: unknown[]) => fns.revokeUserSessions(...a),
    changeUserRole: (...a: unknown[]) => fns.changeUserRole(...a),
  };
});
vi.mock("../lib/impersonation", async (importOriginal) => {
  const real = await importOriginal<typeof import("../lib/impersonation")>();
  return { ...real, startImpersonation: (...a: unknown[]) => startImpersonation(...a) };
});

function user(id: number, username: string, over: Partial<SuperadminUserRow> = {}): SuperadminUserRow {
  return {
    id, username, full_name: username.toUpperCase(), email: `${username}@x.com`,
    role: "admin", store_id: 4, store_name: "North", is_active: true,
    has_2fa: false, last_login_at: "", created_at: "2026-01-01T00:00:00", ...over,
  };
}

function LocationProbe() {
  return <div data-testid="search">{useLocation().search}</div>;
}

function renderPage(at = "/superadmin/users") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[at]}>
          <SuperadminUsers />
          <LocationProbe />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

const rowOf = (name: string) => screen.getByText(name).closest("tr")!;

async function pick(rowName: string, action: string) {
  await userEvent.click(within(rowOf(rowName)).getByRole("button", { name: action }));
  return screen.findByRole("dialog");
}

describe("SuperadminUsers", () => {
  beforeEach(() => {
    setCurrentIdentity({ ...TEST_ADMIN, role: "superadmin", store_id: null, permissions: [] });
    Object.values(fns).forEach((f) => f.mockReset());
    startImpersonation.mockReset();
    useSuperadminUsers.mockReset();
    refetch.mockReset();
    localStorage.removeItem("db.page_size.superadmin-users");
    state = {
      data: {
        rows: [
          user(1, "ana", { has_2fa: true }),
          user(2, "root", { role: "superadmin", store_id: null, store_name: "" }),
          user(3, "luis", { is_active: false, role: "employee" }),
        ],
        total: 3, page: 1, total_pages: 1,
      },
      isLoading: false, isError: false,
    };
  });

  it("lists users and gives superadmin rows no actions", () => {
    renderPage();
    expect(screen.getByText("3 users")).toBeInTheDocument();
    expect(within(rowOf("ANA")).getByText("Enrolled")).toBeInTheDocument();
    expect(within(rowOf("LUIS")).getByText("Inactive")).toBeInTheDocument();
    expect(within(rowOf("ROOT")).queryByRole("button")).not.toBeInTheDocument();
    // Reset 2FA only where 2FA is enrolled.
    expect(within(rowOf("LUIS")).queryByRole("button", { name: "Reset 2FA" })).not.toBeInTheDocument();
    // No CSV export on the Users list (owner, 2026-12-07).
    expect(screen.queryByRole("button", { name: /export/i })).not.toBeInTheDocument();
  });

  it("passes the filters to the query and resets to page 1", async () => {
    renderPage("/superadmin/users?page=3");
    expect(useSuperadminUsers).toHaveBeenLastCalledWith(expect.objectContaining({ page: 3 }));
    await userEvent.selectOptions(screen.getByDisplayValue("All roles"), "admin");
    await userEvent.selectOptions(screen.getByDisplayValue("All stores"), "4");
    expect(useSuperadminUsers).toHaveBeenLastCalledWith({
      q: undefined, role: "admin", store_id: 4, page: 1, perPage: 50,
    });
    expect(screen.getByTestId("search")).toHaveTextContent("role=admin");
    expect(screen.getByTestId("search")).toHaveTextContent("store_id=4");
  });

  it("searches as you type after two characters, not per keystroke", async () => {
    renderPage();
    const box = screen.getByRole("searchbox", { name: "Search users" });
    await userEvent.type(box, "a");
    await new Promise((r) => setTimeout(r, 400));
    expect(useSuperadminUsers).toHaveBeenLastCalledWith(expect.objectContaining({ q: undefined }));
    await userEvent.type(box, "na");
    await waitFor(() => expect(useSuperadminUsers)
      .toHaveBeenLastCalledWith(expect.objectContaining({ q: "ana", page: 1 })));
  });

  it("restores the filters from a shared link", () => {
    renderPage("/superadmin/users?q=luis&role=employee&store_id=4");
    expect(useSuperadminUsers).toHaveBeenLastCalledWith(expect.objectContaining({
      q: "luis", role: "employee", store_id: 4,
    }));
    expect(screen.getByRole("searchbox", { name: "Search users" })).toHaveValue("luis");
  });

  it("pages with the shared pager and rows per page", async () => {
    state.data = { ...state.data!, total: 300, total_pages: 6 };
    renderPage();
    expect(screen.getByText(/of 300$/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(useSuperadminUsers).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2 }));
    await userEvent.selectOptions(screen.getByLabelText("Rows per page"), "100");
    expect(useSuperadminUsers).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 1, perPage: 100 }),
    );
  });

  it("shows ErrorState with a working Retry", async () => {
    state = { isLoading: false, isError: true, error: new ApiError(500, "Users are down", null) };
    renderPage();
    expect(screen.getByRole("alert")).toHaveTextContent("Users are down");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("disables a user only after the confirm", async () => {
    fns.toggleUserActive.mockResolvedValue({ ok: true, is_active: false });
    renderPage();
    const dialog = await pick("ANA", "Disable");
    expect(fns.toggleUserActive).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(fns.toggleUserActive).toHaveBeenCalledWith(1));
    expect(await screen.findByText("User disabled.")).toBeInTheDocument();
  });

  it("cancel leaves the user untouched", async () => {
    renderPage();
    const dialog = await pick("ANA", "Revoke sessions");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(fns.revokeUserSessions).not.toHaveBeenCalled();
  });

  it("shows the temporary password once after a reset", async () => {
    fns.forcePasswordReset.mockResolvedValue({ ok: true, temp_password: "Tmp-9x7Q" });
    renderPage();
    const dialog = await pick("LUIS", "Reset password");
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("Tmp-9x7Q")).toBeInTheDocument();
    expect(fns.forcePasswordReset).toHaveBeenCalledWith(3);
  });

  it("signs in as the person from 'Impersonate' (no view-only option)", async () => {
    startImpersonation.mockResolvedValue(undefined);
    renderPage();
    expect(within(rowOf("ANA")).queryByRole("button", { name: "View as (read-only)" }))
      .not.toBeInTheDocument();
    const dialog = await pick("ANA", "Impersonate");
    await userEvent.click(within(dialog).getByRole("button", { name: "Sign in as user" }));
    await waitFor(() => expect(startImpersonation).toHaveBeenCalledWith(1));
  });

  it("shows a refused action on the page once the dialog closes", async () => {
    fns.revokeUserSessions.mockRejectedValue(new ApiError(404, "User not found.", null));
    renderPage();
    const dialog = await pick("ANA", "Revoke sessions");
    await userEvent.click(within(dialog).getByRole("button", { name: "Revoke sessions" }));
    expect(await screen.findByText("User not found.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("changes a role to the one picked", async () => {
    fns.changeUserRole.mockResolvedValue({ ok: true, role: "admin" });
    renderPage();
    const dialog = await pick("LUIS", "Change role");
    // There is no owner role any more (owner, 2026-12-04).
    expect(within(dialog).getAllByRole("option").map((o) => (o as HTMLOptionElement).value))
      .not.toContain("owner");
    await userEvent.selectOptions(within(dialog).getByRole("combobox"), "admin");
    await userEvent.click(within(dialog).getByRole("button", { name: "Change role" }));
    await waitFor(() => expect(fns.changeUserRole).toHaveBeenCalledWith(3, "admin"));
    expect(await screen.findByText("Role changed to Admin.")).toBeInTheDocument();
  });

  // A refused role change keeps the dialog open, so the refusal must show inside it.
  it("shows a refused role change inside the still-open dialog", async () => {
    fns.changeUserRole.mockRejectedValue(new ApiError(403, "Cannot demote the last admin.", null));
    renderPage();
    const dialog = await pick("ANA", "Change role");
    await userEvent.selectOptions(within(dialog).getByRole("combobox"), "employee");
    await userEvent.click(within(dialog).getByRole("button", { name: "Change role" }));
    await waitFor(() => expect(fns.changeUserRole).toHaveBeenCalled());
    expect(await within(screen.getByRole("dialog")).findByText("Cannot demote the last admin."))
      .toBeInTheDocument();
  });

  it("is the Users tab of the one Users page, beside Team and Team roles", () => {
    renderPage();
    expect(screen.getByRole("heading", { name: "Users" })).toBeInTheDocument();
    for (const [name, to] of [
      ["Users", "/superadmin/users"],
      ["Team", "/superadmin/staff"],
      ["Team roles", "/superadmin/staff/roles"],
    ]) {
      expect(screen.getByRole("tab", { name })).toHaveAttribute("href", to);
    }
    // Store logins only: the superadmin and the team are on Team.
    const roles = [...(screen.getByDisplayValue("All roles") as HTMLSelectElement).options]
      .map((o) => o.value);
    expect(roles).toEqual(["", "admin", "employee", "accountant"]);
    // No separate support login any more (owner, 2026-12-05).
    expect(screen.queryByRole("button", { name: /support/i })).not.toBeInTheDocument();
  });

  describe("in Spanish", () => {
    beforeEach(() => { setLanguage("es"); });

    it("shows the list, the role names and the counts in Spanish", () => {
      renderPage();
      expect(screen.getByText("3 usuarios")).toBeInTheDocument();
      expect(within(rowOf("ANA")).getByText("Configurada")).toBeInTheDocument();
      expect(within(rowOf("LUIS")).getByRole("button", { name: "Activar" })).toBeInTheDocument();
      expect(screen.getByDisplayValue("Todos los roles")).toBeInTheDocument();
      expect(englishLeftovers(document.body, ["saUsers.", "role."])).toEqual([]);
    });

    it("words each confirm and the role change in Spanish", async () => {
      fns.changeUserRole.mockResolvedValue({ ok: true, role: "admin" });
      renderPage();
      let dialog = await pick("ANA", "Entrar como");
      expect(dialog).toHaveTextContent('¿Entrar como "ana"?');
      expect(englishLeftovers(dialog, ["saUsers."])).toEqual([]);
      await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));
      dialog = await pick("LUIS", "Cambiar el rol");
      expect(dialog).toHaveTextContent('Cambiar el rol de "luis" de Empleado a:');
      await userEvent.selectOptions(within(dialog).getByRole("combobox"), "admin");
      expect(englishLeftovers(dialog, ["saUsers.", "role."])).toEqual([]);
      await userEvent.click(within(dialog).getByRole("button", { name: "Cambiar el rol" }));
      expect(await screen.findByText("Rol cambiado a Administrador.")).toBeInTheDocument();
    });

    it("shows a single revoked session with the singular word", async () => {
      fns.revokeUserSessions.mockResolvedValue({ ok: true, revoked_count: 1 });
      renderPage();
      const dialog = await pick("ANA", "Cerrar sesiones");
      await userEvent.click(within(dialog).getByRole("button", { name: "Cerrar sesiones" }));
      expect(await screen.findByText("Se cerró 1 sesión activa.")).toBeInTheDocument();
    });

    it("names the tabs in Spanish", () => {
      renderPage();
      for (const name of ["Usuarios", "Equipo", "Roles del equipo"]) {
        expect(screen.getByRole("tab", { name })).toBeInTheDocument();
      }
      expect(englishLeftovers(document.body, ["users.tab."])).toEqual([]);
    });
  });
});

describe("SuperadminUsers as platform staff", () => {
  beforeEach(() => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "staff", store_id: null,
      permissions: ["sa_users.read", "sa_user_password.update"],
    });
    useSuperadminUsers.mockReset();
    state = {
      data: { rows: [user(1, "ana", { has_2fa: true })], total: 1, page: 1, total_pages: 1 },
      isLoading: false, isError: false,
    };
  });

  it("offers only the actions the staff role grants", () => {
    renderPage();
    const row = rowOf("ANA");
    expect(within(row).getByRole("button", { name: "Reset password" })).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Change role" })).not.toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Disable" })).not.toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Reset 2FA" })).not.toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Impersonate" })).not.toBeInTheDocument();
  });

  it("shows only the tabs the staff role opens", () => {
    renderPage();
    expect(screen.getByRole("tab", { name: "Users" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Team" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Team roles" })).not.toBeInTheDocument();
  });
});
