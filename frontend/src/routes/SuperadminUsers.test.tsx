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
import { clickRowAction, rowActionNames } from "../test/rowActions";

// Platform user admin: every account-level lever a superadmin has
// (disable, reset password / 2FA, impersonate, revoke sessions).
// A login's role is not changed here any more: the store's Admin or
// the superadmin's store page does it (owner, 2026-12-08). Pinned: each lever goes through a confirm first,
// superadmin rows carry no actions, the temp password is shown
// once, impersonation starts in the right mode, and refusals are
// visible.

const fns = {
  toggleUserActive: vi.fn(),
  resetUser2FA: vi.fn(),
  forcePasswordReset: vi.fn(),
  revokeUserSessions: vi.fn(),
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
  };
});
vi.mock("../lib/impersonation", async (importOriginal) => {
  const real = await importOriginal<typeof import("../lib/impersonation")>();
  return { ...real, startImpersonation: (...a: unknown[]) => startImpersonation(...a) };
});

function user(id: number, username: string, over: Partial<SuperadminUserRow> = {}): SuperadminUserRow {
  return {
    id, username, full_name: username.toUpperCase(), email: `${username}@x.com`,
    role: "admin", store_id: 4, store_name: "North", other_store_names: [], is_active: true,
    has_2fa: false, last_login_at: "", created_at: "2026-01-01T00:00:00", ...over,
  };
}

function LocationProbe() {
  const loc = useLocation();
  return (
    <>
      <div data-testid="search">{loc.search}</div>
      <div data-testid="path">{loc.pathname + loc.search}</div>
    </>
  );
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
  await clickRowAction(rowOf(rowName), action);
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
    // No "Change role" on any row any more (owner, 2026-12-08).
    expect(screen.queryByRole("button", { name: "Change role" })).not.toBeInTheDocument();
  });

  it("writes the email once", () => {
    // Owner, 2026-12-28: a login made today signs in with its email, so
    // the username beside it is the same words.
    state.data!.rows = [
      user(1, "ana", { username: "ana@x.com", email: "Ana@x.com" }),
      user(3, "luis"),
      user(4, "noname", { full_name: "", username: "no@x.com", email: "no@x.com" }),
    ];
    renderPage();
    expect(rowOf("ANA").textContent?.match(/ana@x\.com/gi)).toHaveLength(1);
    // An old username is not an email: both are said.
    expect(within(rowOf("LUIS")).getByText("luis · luis@x.com")).toBeInTheDocument();
    expect(screen.getAllByText("no@x.com")).toHaveLength(1);
  });

  it("has one search box and no role or store filter (owner, 2026-12-08)", () => {
    renderPage("/superadmin/users?page=3");
    expect(useSuperadminUsers).toHaveBeenLastCalledWith({ q: undefined, page: 3, perPage: 50 });
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "Search users" }))
      .toHaveAttribute("placeholder", "Name, email, phone, role, address, ZIP, store…");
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

  it("restores the search from a shared link; an old role or store in it is ignored", () => {
    renderPage("/superadmin/users?q=luis&role=employee&store_id=4");
    expect(useSuperadminUsers).toHaveBeenLastCalledWith({ q: "luis", page: 1, perPage: 50 });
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

  it("turns a login off only after a plain, red confirm", async () => {
    fns.toggleUserActive.mockResolvedValue({ ok: true, is_active: false });
    renderPage();
    const dialog = await pick("ANA", "Turn off");
    expect(dialog).toHaveAccessibleName("Turn off ANA?");
    expect(dialog).toHaveTextContent("ANA can't sign in until you turn this login back on.");
    expect(dialog).not.toHaveTextContent(/toggle/i);
    expect(fns.toggleUserActive).not.toHaveBeenCalled();
    const confirm = within(dialog).getByRole("button", { name: "Turn off" });
    expect(confirm.className).toMatch(/danger/);
    await userEvent.click(confirm);
    await waitFor(() => expect(fns.toggleUserActive).toHaveBeenCalledWith(1));
    expect(await screen.findByText("User disabled.")).toBeInTheDocument();
  });

  it("turns a login back on with its own words", async () => {
    fns.toggleUserActive.mockResolvedValue({ ok: true, is_active: true });
    renderPage();
    const dialog = await pick("LUIS", "Turn on");
    expect(dialog).toHaveAccessibleName("Turn on LUIS?");
    expect(dialog).toHaveTextContent("LUIS can sign in again.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Turn on" }));
    await waitFor(() => expect(fns.toggleUserActive).toHaveBeenCalledWith(3));
  });

  it("cancel leaves the user untouched", async () => {
    renderPage();
    const dialog = await pick("ANA", "Revoke sessions");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(fns.revokeUserSessions).not.toHaveBeenCalled();
  });

  it("shows the temporary password once, naming whose it is, until the list changes", async () => {
    fns.forcePasswordReset.mockResolvedValue({ ok: true, temp_password: "Tmp-9x7Q" });
    renderPage();
    const dialog = await pick("LUIS", "Reset password");
    await userEvent.click(within(dialog).getByRole("button", { name: "Reset password" }));
    expect(await screen.findByText("Tmp-9x7Q")).toBeInTheDocument();
    expect(screen.getByText(/Temporary password for LUIS/)).toBeInTheDocument();
    expect(fns.forcePasswordReset).toHaveBeenCalledWith(3);
    // A new search is another list: the password goes.
    await userEvent.type(screen.getByRole("searchbox", { name: "Search users" }), "ana");
    await waitFor(() => expect(screen.queryByText("Tmp-9x7Q")).not.toBeInTheDocument());
  });

  it("signs in as the person from 'Sign in as' (no view-only option)", async () => {
    startImpersonation.mockResolvedValue(undefined);
    renderPage();
    expect(within(rowOf("ANA")).queryByRole("button", { name: "View as (read-only)" }))
      .not.toBeInTheDocument();
    const dialog = await pick("ANA", "Sign in as");
    expect(dialog).toHaveAccessibleName("Sign in as ANA?");
    await userEvent.click(within(dialog).getByRole("button", { name: "Sign in as" }));
    await waitFor(() => expect(startImpersonation).toHaveBeenCalledWith(1));
  });

  it("offers no 'Sign in as' for a turned-off login", async () => {
    renderPage();
    expect(await rowActionNames(rowOf("LUIS"))).not.toContain("Sign in as");
    expect(await rowActionNames(rowOf("ANA"))).toContain("Sign in as");
  });

  it("opens the person's store page on its Users tab from a row click", async () => {
    renderPage();
    await userEvent.click(screen.getByText("ANA"));
    expect(screen.getByTestId("path")).toHaveTextContent("/superadmin/stores/4/drill?tab=users");
  });

  it("names a login's further stores beside its own", () => {
    state.data = {
      rows: [user(5, "both", { other_store_names: ["Store B"] })],
      total: 1, page: 1, total_pages: 1,
    };
    renderPage();
    expect(within(rowOf("BOTH")).getByText("Also at: Store B")).toBeInTheDocument();
  });


  it("shows a refused action on the page once the dialog closes", async () => {
    fns.revokeUserSessions.mockRejectedValue(new ApiError(404, "User not found.", null));
    renderPage();
    const dialog = await pick("ANA", "Revoke sessions");
    await userEvent.click(within(dialog).getByRole("button", { name: "Revoke sessions" }));
    expect(await screen.findByText("User not found.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("is store logins only: the team is its own page, System → Team", () => {
    renderPage();
    expect(screen.getByRole("heading", { name: "Users" })).toBeInTheDocument();
    // Owner, 2026-12-09: Users moved to Customers, Team to System.
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
    // No separate support login any more (owner, 2026-12-05).
    expect(screen.queryByRole("button", { name: /support/i })).not.toBeInTheDocument();
  });

  describe("in Spanish", () => {
    beforeEach(() => { setLanguage("es"); });

    it("shows the list, the role names and the counts in Spanish", () => {
      renderPage();
      expect(screen.getByText("3 usuarios")).toBeInTheDocument();
      expect(within(rowOf("ANA")).getByText("Configurada")).toBeInTheDocument();
      expect(within(rowOf("LUIS")).getByRole("button", { name: "Encender" })).toBeInTheDocument();
      expect(screen.getByRole("searchbox", { name: "Buscar usuarios" }))
        .toHaveAttribute("placeholder", "Nombre, correo, teléfono, rol, dirección, código postal, tienda…");
      expect(englishLeftovers(document.body, ["saUsers.", "role."])).toEqual([]);
    });

    it("words each confirm in Spanish", async () => {
      renderPage();
      let dialog = await pick("ANA", "Entrar como");
      expect(dialog).toHaveTextContent('¿Entrar como "ANA"?');
      expect(dialog).toHaveAccessibleName("¿Entrar como ANA?");
      expect(englishLeftovers(dialog, ["saUsers."])).toEqual([]);
      await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));
      dialog = await pick("LUIS", "Encender");
      expect(englishLeftovers(dialog, ["saUsers."])).toEqual([]);
      await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));
      expect(fns.toggleUserActive).not.toHaveBeenCalled();
    });

    it("shows a single revoked session with the singular word", async () => {
      fns.revokeUserSessions.mockResolvedValue({ ok: true, revoked_count: 1 });
      renderPage();
      const dialog = await pick("ANA", "Cerrar sesiones");
      await userEvent.click(within(dialog).getByRole("button", { name: "Cerrar sesiones" }));
      expect(await screen.findByText("Se cerró 1 sesión activa.")).toBeInTheDocument();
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
    expect(within(row).queryByRole("button", { name: "Turn off" })).not.toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Reset 2FA" })).not.toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Sign in as" })).not.toBeInTheDocument();
  });

  it("shows no Team tabs to a staff role", () => {
    renderPage();
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
  });
});
