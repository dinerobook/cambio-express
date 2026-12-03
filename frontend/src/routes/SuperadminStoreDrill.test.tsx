import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminStoreDrill from "./SuperadminStoreDrill";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// The superadmin store page's round-2 controls: a read-only "View
// as" next to "Sign in as", the comp plan modal + "End comp", and
// the Activity section fed by the store's own audit log.

const api = vi.fn();
const startImpersonation = vi.fn();
const compStore = vi.fn();
const endComp = vi.fn();
const useStoreAuditLog = vi.fn();
const creditStore = vi.fn();
const toggleStoreActive = vi.fn();
const unlinkOwnerFromStore = vi.fn();
const useStoreOwnerLinks = vi.fn();
let featureRows: unknown[] = [];

vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return { ...actual, api: (...args: unknown[]) => api(...args) };
});
vi.mock("../lib/impersonation", () => ({
  startImpersonation: (...args: unknown[]) => startImpersonation(...args),
}));
vi.mock("../api/superadmin", () => ({
  compStore: (...args: unknown[]) => compStore(...args),
  endComp: (...args: unknown[]) => endComp(...args),
  useStoreAuditLog: (...args: unknown[]) => useStoreAuditLog(...args),
  useStoreFeatures: () => ({ data: { rows: featureRows }, isLoading: false, isError: false, refetch: vi.fn() }),
  useStoreOwnerLinks: (...args: unknown[]) => useStoreOwnerLinks(...args),
  creditStore: (...args: unknown[]) => creditStore(...args),
  emailStore: vi.fn(), extendTrial: vi.fn(),
  freezeStore: vi.fn(), linkOwnerToStore: vi.fn(),
  toggleStoreActive: (...args: unknown[]) => toggleStoreActive(...args),
  unfreezeStore: vi.fn(),
  unlinkOwnerFromStore: (...args: unknown[]) => unlinkOwnerFromStore(...args),
  useSuperadminStore: () => ({
    data: { store: {
      id: 7, name: "Cambio Express", slug: "cambio", email: "", phone: "",
      address: "", plan: "trial", business_type: "cstore", federal_tax_rate: 0.01,
    } },
    isLoading: false, isError: false, error: null, refetch: vi.fn(),
  }),
  createSuperadminStore: vi.fn(),
  updateSuperadminStore: vi.fn(),
}));
vi.mock("../api/account", () => ({
  useProfile: () => ({ data: { timezone: "" } }),
}));
vi.mock("../api/featureFlags", () => ({
  clearStoreOverride: vi.fn(), setStoreOverride: vi.fn(),
}));

function drill(overrides: Record<string, unknown> = {}) {
  return {
    store: {
      id: 7, name: "Cambio Express", slug: "cambio", email: "", phone: "",
      address: "", plan: "trial", billing_cycle: "", is_active: true,
      trial_status: "active", created_at: "2026-09-01T00:00:00",
      trial_ends_at: "2026-10-20T00:00:00", canceled_at: "",
      stripe_customer_id: "", frozen: false, frozen_at: "", frozen_reason: "",
      comped: false, comped_at: "", comp_reason: "",
      ...overrides,
    },
    team: [{
      id: 42, username: "maria", full_name: "Maria Lopez", role: "admin",
      email: "", is_active: true, has_2fa: false, last_login_at: "",
    }],
    roster: [], recent_transfers: [],
    stats_30d: { transfer_count: 0, volume: 0, fees: 0 },
  };
}

let permissions: Record<string, unknown>;
const NO_OVERRIDES = {
  store_id: 7, store_name: "Cambio Express", roles: ["admin"], editable_roles: [],
  resources: [], actions: [], matrix: {}, has_overrides: [],
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/superadmin/stores/7"]}>
          <Routes>
            <Route path="/superadmin/stores/:id" element={<SuperadminStoreDrill />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

function mockDrill(overrides: Record<string, unknown> = {}) {
  api.mockImplementation((path: string) => {
    if (String(path).endsWith("/drill")) return Promise.resolve(drill(overrides));
    if (String(path).endsWith("/permissions")) return Promise.resolve(permissions);
    if (String(path).endsWith("/permissions/reset")) return Promise.resolve(NO_OVERRIDES);
    return Promise.reject(new Error(`unexpected ${path}`));
  });
}

beforeEach(() => {
  window.localStorage.setItem("db.identity", JSON.stringify({
    user_id: 1, username: "superadmin", full_name: "Platform Admin",
    role: "superadmin", store_id: null, permissions: [],
  }));
  api.mockReset();
  startImpersonation.mockReset();
  compStore.mockReset();
  endComp.mockReset();
  useStoreAuditLog.mockReset();
  creditStore.mockReset();
  toggleStoreActive.mockReset();
  unlinkOwnerFromStore.mockReset();
  permissions = NO_OVERRIDES;
  featureRows = [];
  useStoreOwnerLinks.mockReset().mockReturnValue({
    data: { rows: [] }, isLoading: false, isError: false, refetch: vi.fn(),
  });
  useStoreAuditLog.mockReturnValue({
    data: { rows: [], total: 0, page: 1, per_page: 50, total_pages: 1 },
    isLoading: false, isError: false, refetch: vi.fn(),
  });
  mockDrill();
});

describe("<SuperadminStoreDrill> impersonation", () => {
  // The page navigates away on success, so each mode gets its own
  // render (the buttons stay busy once one has fired).
  it("'View as' starts a read-only session", async () => {
    renderPage();
    await screen.findByText("Maria Lopez");
    await userEvent.click(screen.getByRole("button", { name: "View as" }));
    expect(startImpersonation).toHaveBeenCalledWith(42, "read_only");
  });

  it("'Sign in as' starts a full session", async () => {
    renderPage();
    await screen.findByText("Maria Lopez");
    await userEvent.click(screen.getByRole("button", { name: "Sign in as" }));
    expect(startImpersonation).toHaveBeenCalledWith(42, "full");
  });
});

describe("<SuperadminStoreDrill> comp plan", () => {
  it("comps the store with the chosen plan and reason", async () => {
    compStore.mockResolvedValue({
      ok: true, plan: "basic", billing_cycle: "comp", comped: true,
      comped_at: "2026-10-08T00:00:00", comp_reason: "Design partner",
      stripe_paused: false, stripe_resumed: false,
    });
    renderPage();
    await screen.findByText("Maria Lopez");
    expect(screen.queryByRole("button", { name: "End comp" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Comp plan" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText("Plan"), "basic");
    await userEvent.type(within(dialog).getByLabelText(/reason/i), "Design partner");
    await userEvent.click(within(dialog).getByRole("button", { name: /comp this store/i }));
    await waitFor(() => expect(compStore).toHaveBeenCalledWith(7, { plan: "basic", reason: "Design partner" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("a comped store shows the comp and offers to end it", async () => {
    mockDrill({ plan: "pro", comped: true, comped_at: "2026-10-01T00:00:00", comp_reason: "Make-good", stripe_customer_id: "cus_1" });
    endComp.mockResolvedValue({
      ok: true, plan: "pro", billing_cycle: "monthly", comped: false,
      comped_at: "", comp_reason: "", stripe_paused: false, stripe_resumed: true,
    });
    renderPage();
    await screen.findByText("Maria Lopez");
    expect(screen.getByText(/stripe collection is paused/i)).toBeInTheDocument();
    expect(screen.getByText(/reason: make-good/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Comp plan" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "End comp" }));
    // Asks first; Cancel ends nothing.
    let dialog = await screen.findByRole("dialog", { name: "End this store's comp?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(endComp).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "End comp" }));
    dialog = await screen.findByRole("dialog", { name: "End this store's comp?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "End comp" }));
    await waitFor(() => expect(endComp).toHaveBeenCalledWith(7));
    expect(await screen.findByText(/billing resumed on the pro plan/i)).toBeInTheDocument();
  });

  it("shows the server's reason when the comp is refused", async () => {
    const { ApiError } = await import("../lib/api");
    compStore.mockRejectedValue(new ApiError(503, "Stripe is not configured.", null));
    renderPage();
    await screen.findByText("Maria Lopez");
    await userEvent.click(screen.getByRole("button", { name: "Comp plan" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: /comp this store/i }));
    expect(await within(dialog).findByText("Stripe is not configured.")).toBeInTheDocument();
  });
});

describe("<SuperadminStoreDrill> activity", () => {
  it("lists the store's audit rows and drives the filters into the query", async () => {
    useStoreAuditLog.mockReturnValue({
      data: {
        rows: [{
          ts: "2026-10-08T14:00:00", user_name: "cashier (via superadmin Platform Admin)",
          user_role: "employee", action: "update", target_type: "transfer",
          target_id: "41", target_label: "Transfer #41", summary: "fee 5 → 6",
          source: "operator",
        }],
        total: 1, page: 1, per_page: 50, total_pages: 1,
      },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage();
    await screen.findByText("Maria Lopez");
    expect(screen.getByText("cashier (via superadmin Platform Admin)")).toBeInTheDocument();
    expect(useStoreAuditLog).toHaveBeenLastCalledWith(7, { page: 1, target: "", action: "", perPage: 50 });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Activity action" }), "lock");
    await waitFor(() => expect(useStoreAuditLog).toHaveBeenLastCalledWith(7, { page: 1, target: "", action: "lock", perPage: 50 }));
  });
});

describe("<SuperadminStoreDrill> edit", () => {
  it("edits the store in a popup on this page", async () => {
    renderPage();
    await screen.findByText("Maria Lopez");
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit store" });
    expect(within(dialog).getByLabelText(/Business name/)).toHaveValue("Cambio Express");
  });
});

describe("<SuperadminStoreDrill> credit", () => {
  // The amount is a <MoneyInput>; the API still gets whole cents.
  async function openCredit() {
    renderPage();
    await screen.findByText("Maria Lopez");
    await userEvent.click(screen.getByRole("button", { name: "Credit account" }));
    return screen.findByRole("dialog");
  }

  it("sends the typed dollars as cents", async () => {
    creditStore.mockResolvedValue({ amount_cents: 1250 });
    const dialog = await openCredit();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Amount/ }), "12.5");
    await userEvent.click(within(dialog).getByRole("button", { name: "Issue credit" }));
    await waitFor(() => expect(creditStore).toHaveBeenCalledWith(7, 1250, ""));
    expect(await screen.findByText("Credited $12.50 to Cambio Express.")).toBeInTheDocument();
  });

  it("refuses a credit over the $5,000 cap without calling the API", async () => {
    const dialog = await openCredit();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Amount/ }), "5000.01");
    await userEvent.click(within(dialog).getByRole("button", { name: "Issue credit" }));
    expect(await within(dialog).findByText("A single credit is capped at $5,000.")).toBeInTheDocument();
    expect(creditStore).not.toHaveBeenCalled();
  });
});

describe("<SuperadminStoreDrill> destructive actions ask first", () => {
  it("Disable store confirms; Cancel leaves it enabled", async () => {
    toggleStoreActive.mockResolvedValue({ is_active: false });
    renderPage();
    await screen.findByText("Maria Lopez");
    await userEvent.click(screen.getByRole("button", { name: "Disable" }));
    let dialog = await screen.findByRole("dialog", { name: "Disable this store?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(toggleStoreActive).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Disable" }));
    dialog = await screen.findByRole("dialog", { name: "Disable this store?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Disable store" }));
    await waitFor(() => expect(toggleStoreActive).toHaveBeenCalledWith(7));
    expect(await screen.findByText("Store disabled.")).toBeInTheDocument();
  });

  it("Disable shows a refusal inside the dialog", async () => {
    const { ApiError } = await import("../lib/api");
    toggleStoreActive.mockRejectedValue(new ApiError(409, "Store has an open payout.", null));
    renderPage();
    await screen.findByText("Maria Lopez");
    await userEvent.click(screen.getByRole("button", { name: "Disable" }));
    const dialog = await screen.findByRole("dialog", { name: "Disable this store?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Disable store" }));
    expect(await within(dialog).findByText("Store has an open payout.")).toBeInTheDocument();
  });

  it("Enable runs at once (nothing to confirm)", async () => {
    mockDrill({ is_active: false });
    toggleStoreActive.mockResolvedValue({ is_active: true });
    renderPage();
    await screen.findByText("Maria Lopez");
    await userEvent.click(screen.getByRole("button", { name: "Enable" }));
    await waitFor(() => expect(toggleStoreActive).toHaveBeenCalledWith(7));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("Disconnect owner confirms; Cancel keeps the link", async () => {
    unlinkOwnerFromStore.mockResolvedValue({});
    useStoreOwnerLinks.mockReturnValue({
      data: { rows: [{
        owner_id: 77, username: "boss", full_name: "Big Boss",
        is_active: true, linked_at: "",
      }] },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage();
    await screen.findByText("Big Boss");
    await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    let dialog = await screen.findByRole("dialog", { name: "Disconnect boss?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(unlinkOwnerFromStore).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    dialog = await screen.findByRole("dialog", { name: "Disconnect boss?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(unlinkOwnerFromStore).toHaveBeenCalledWith(7, 77));
  });

  it("Reset role permissions confirms; Cancel resets nothing", async () => {
    permissions = {
      ...NO_OVERRIDES, roles: ["employee"], editable_roles: ["employee"],
      matrix: { employee: {} }, has_overrides: ["employee"],
    };
    renderPage();
    await screen.findByText("Maria Lopez");
    const resets = () => api.mock.calls.filter(([p]) => String(p).endsWith("/reset"));
    await userEvent.click(await screen.findByRole("button", { name: "Reset to defaults" }));
    let dialog = await screen.findByRole("dialog", { name: "Reset employee permissions?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(resets()).toHaveLength(0);

    await userEvent.click(screen.getByRole("button", { name: "Reset to defaults" }));
    dialog = await screen.findByRole("dialog", { name: "Reset employee permissions?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Reset to defaults" }));
    await waitFor(() => expect(resets()).toHaveLength(1));
    expect(resets()[0][1]).toMatchObject({ method: "POST", json: { role: "employee" } });
  });

  it("a toggled permission shows Unsaved changes; Save sends it and clears the bar", async () => {
    permissions = {
      ...NO_OVERRIDES, roles: ["employee"], editable_roles: ["employee"],
      resources: ["transfers"], actions: ["read"],
      matrix: { employee: { transfers: { read: false } } }, has_overrides: [],
    };
    renderPage();
    await screen.findByText("Maria Lopez");
    const box = (await screen.findAllByRole("checkbox"))[0];
    expect(screen.queryByText("Unsaved changes")).toBeNull();
    await userEvent.click(box);
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save permissions" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith(
      "/api/v2/superadmin/stores/7/permissions",
      { method: "PUT", json: { matrix: { employee: { transfers: { read: true } } } } },
    ));
    await waitFor(() => expect(screen.queryByText("Unsaved changes")).toBeNull());
  });

describe("<SuperadminStoreDrill> in Spanish", () => {
  beforeEach(() => { setLanguage("es"); });

  it("shows a frozen, comped store with its team, transfers, modules and owners in Spanish", async () => {
    api.mockImplementation((path: string) => {
      if (String(path).endsWith("/drill")) {
        const d = drill({
          plan: "pro", billing_cycle: "monthly", comped: true, comped_at: "2026-10-01T00:00:00",
          comp_reason: "Socio", stripe_customer_id: "cus_1", frozen: true,
          frozen_at: "2026-10-02T00:00:00", frozen_reason: "Disputa", trial_status: "grace",
        });
        d.team.push({ ...d.team[0], id: 43, username: "luis", full_name: "Luis", is_active: false });
        return Promise.resolve({
          ...d,
          roster: [{ id: 1, name: "Rosa", is_active: true }, { id: 2, name: "Pepe", is_active: false }],
          recent_transfers: [
            { id: 1, send_date: "2026-10-03", sender_name: "Ana", recipient_name: "Juan", company: "Intermex", send_amount: 200, status: "Sent" },
            { id: 2, send_date: "2026-10-04", sender_name: "", recipient_name: "", company: "", send_amount: 50, status: "Cancelled" },
            { id: 3, send_date: "2026-10-05", sender_name: "", recipient_name: "", company: "", send_amount: 75, status: "OnHold" },
          ],
        });
      }
      if (String(path).endsWith("/permissions")) return Promise.resolve(permissions);
      return Promise.reject(new Error(`unexpected ${path}`));
    });
    featureRows = [
      { key: "transfers", label: "Transfers", kind: "module", description: "", default: true, override: null, effective: true },
      { key: "bank_sync", label: "bank_sync", kind: "flag", description: "", default: false, override: true, effective: true },
    ];
    useStoreOwnerLinks.mockReturnValue({
      data: { rows: [{ owner_id: 9, username: "dueno", full_name: "", linked_at: "2026-09-02T00:00:00", is_active: false }] },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    useStoreAuditLog.mockReturnValue({
      data: { rows: [], total: 1, page: 1, per_page: 50, total_pages: 1 },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage();
    await screen.findByText("Maria Lopez");
    expect(screen.getByText("Pro (cortesía)")).toBeInTheDocument();
    expect(screen.getByText(/Esta tienda está/)).toHaveTextContent("Motivo: Disputa.");
    expect(screen.getByText(/Esta tienda tiene el plan Pro/)).toHaveTextContent("El cobro de Stripe está en pausa.");
    expect(screen.getByText("período de gracia")).toBeInTheDocument();
    expect(screen.getByText("mensual")).toBeInTheDocument();
    expect(screen.getByText("Enviado")).toBeInTheDocument();
    expect(screen.getByText("Cancelado")).toBeInTheDocument();
    // A status the SPA doesn't list shows as sent.
    expect(screen.getByText("OnHold")).toBeInTheDocument();
    expect(screen.getByText("Módulo")).toBeInTheDocument();
    expect(screen.getByText("Interruptor de la plataforma")).toBeInTheDocument();
    expect(screen.getByText(/Cambiado \(predeterminado: desactivado\)/)).toBeInTheDocument();
    expect(screen.getByText("Dueños (1)")).toBeInTheDocument();
    expect(screen.getByText("1 evento")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saDrill.", "common.", "role.", "plan."])).toEqual([]);
  });

  it("an unknown trial status and plan show as sent", async () => {
    mockDrill({ plan: "enterprise", trial_status: "paused" });
    renderPage();
    await screen.findByText("Maria Lopez");
    expect(screen.getByText("paused")).toBeInTheDocument();
    expect(screen.getByText("Enterprise")).toBeInTheDocument();
  });

  it("words every popup and its toasts in Spanish", async () => {
    compStore.mockResolvedValue({
      ok: true, plan: "basic", billing_cycle: "comp", comped: true,
      comped_at: "", comp_reason: "", stripe_paused: true, stripe_resumed: false,
    });
    toggleStoreActive.mockResolvedValue({ ok: true, is_active: false });
    renderPage();
    await screen.findByText("Maria Lopez");
    for (const [button, title] of [
      ["Escribir al administrador", "Escribir al administrador de Cambio Express"],
      ["Dar crédito", "Crédito para Cambio Express"],
      ["Congelar", "Congelar Cambio Express"],
    ]) {
      await userEvent.click(screen.getByRole("button", { name: button }));
      const dialog = await screen.findByRole("dialog", { name: title });
      expect(englishLeftovers(dialog, ["saDrill.", "common."])).toEqual([]);
      await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));
    }
    await userEvent.click(screen.getByRole("button", { name: "Dar crédito" }));
    const credit = await screen.findByRole("dialog", { name: "Crédito para Cambio Express" });
    await userEvent.type(within(credit).getByRole("textbox", { name: /Monto/ }), "5000.01");
    await userEvent.click(within(credit).getByRole("button", { name: "Dar crédito" }));
    expect(await within(credit).findByText("Un solo crédito no puede pasar de $5,000.")).toBeInTheDocument();
    await userEvent.click(within(credit).getByRole("button", { name: "Cancelar" }));

    await userEvent.click(screen.getByRole("button", { name: "Plan de cortesía" }));
    const comp = await screen.findByRole("dialog", { name: "Cortesía para Cambio Express" });
    expect(englishLeftovers(comp, ["saDrill.", "common.", "plan."])).toEqual([]);
    await userEvent.click(within(comp).getByRole("button", { name: "Dar la cortesía" }));
    expect(await screen.findByText("Cortesía en Basic: el cobro de Stripe está en pausa.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Desactivar" }));
    const confirm = await screen.findByRole("dialog", { name: "¿Desactivar esta tienda?" });
    expect(confirm).toHaveTextContent("Todos los usuarios de Cambio Express quedan bloqueados");
    await userEvent.click(within(confirm).getByRole("button", { name: "Desactivar la tienda" }));
    expect(await screen.findByText("Tienda desactivada.")).toBeInTheDocument();
  });
});
});

describe("<SuperadminStoreDrill> as platform staff", () => {
  // A staff login sees only the controls its staff role grants; the
  // server refuses the rest anyway (no access, no control).
  beforeEach(() => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 5, username: "staffer", full_name: "Platform Staff",
      role: "staff", store_id: null,
      permissions: ["sa_stores.read", "sa_store_credit.update", "sa_impersonate_view.update"],
    }));
  });

  it("shows the granted controls and hides the rest", async () => {
    renderPage();
    await screen.findByText("Maria Lopez");
    expect(screen.getByRole("button", { name: "Credit account" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "View as" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Freeze" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Email admin" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign in as" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Disable" })).not.toBeInTheDocument();
    // No store permission grid without its read right.
    expect(api.mock.calls.some(([p]) => String(p).endsWith("/permissions"))).toBe(false);
  });
});
