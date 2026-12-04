import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminStoreDrill from "./SuperadminStoreDrill";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { resourceLabel } from "../components/PermissionMatrixTable";

// The superadmin store page: Sign in as, the comp plan modal + "End
// comp", credit, edit, modules, owners and permissions. The store's own
// records (transfers, employees, activity) are not here: the superadmin
// signs in as the store to read them (owner, 2026-12-04).

const api = vi.fn();
const startImpersonation = vi.fn();
const compStore = vi.fn();
const endComp = vi.fn();
const creditStore = vi.fn();
const toggleStoreActive = vi.fn();
const unlinkOwnerFromStore = vi.fn();
const useStoreOwnerLinks = vi.fn();
const addStoreMember = vi.fn();
const changeStoreMemberRole = vi.fn();
const removeStoreMember = vi.fn();
let featureRows: unknown[] = [];
let memberRows: unknown[] = [];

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
  useStoreFeatures: () => ({ data: { rows: featureRows }, isLoading: false, isError: false, refetch: vi.fn() }),
  useStoreOwnerLinks: (...args: unknown[]) => useStoreOwnerLinks(...args),
  useStoreMembers: () => ({
    data: { rows: memberRows }, isLoading: false, isError: false,
    isSuccess: true, error: null, refetch: vi.fn(),
  }),
  storeMembersKey: (id: unknown) => ["superadmin", "store", id, "members"],
  addStoreMember: (...args: unknown[]) => addStoreMember(...args),
  changeStoreMemberRole: (...args: unknown[]) => changeStoreMemberRole(...args),
  removeStoreMember: (...args: unknown[]) => removeStoreMember(...args),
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
  creditStore.mockReset();
  toggleStoreActive.mockReset();
  unlinkOwnerFromStore.mockReset();
  permissions = NO_OVERRIDES;
  featureRows = [];
  memberRows = [];
  addStoreMember.mockReset();
  changeStoreMemberRole.mockReset();
  removeStoreMember.mockReset();
  useStoreOwnerLinks.mockReset().mockReturnValue({
    data: { rows: [] }, isLoading: false, isError: false, refetch: vi.fn(),
  });
  mockDrill();
});

describe("<SuperadminStoreDrill> impersonation", () => {
  // One kind of session: there is no "View as" (owner, 2026-12-02).
  it("'Sign in as' is the only sign-in button", async () => {
    renderPage();
    await screen.findByText("Maria Lopez");
    expect(screen.queryByRole("button", { name: "View as" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign in as" }));
    expect(startImpersonation).toHaveBeenCalledWith(42);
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

describe("<SuperadminStoreDrill> store records", () => {
  it("shows no transfers, employees or activity: those are read by signing in as the store", async () => {
    renderPage();
    await screen.findByText("Maria Lopez");
    expect(screen.queryByText(/Recent transfers/)).toBeNull();
    expect(screen.queryByText(/^Employees/)).toBeNull();
    expect(screen.queryByText("Activity")).toBeNull();
    expect(api.mock.calls.some(([path]) => String(path).includes("/audit-log"))).toBe(false);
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

  it("shows modules and permissions together, one tab per part, and a change survives a tab switch", async () => {
    permissions = {
      ...NO_OVERRIDES, roles: ["employee"], editable_roles: ["employee"],
      resources: ["transfers", "day_close", "bank_sync", "users", "brand_new_area"], actions: ["read"],
      matrix: { employee: {
        transfers: { read: false }, day_close: { read: false }, bank_sync: { read: false },
        users: { read: false }, brand_new_area: { read: false },
      } },
      has_overrides: [],
    };
    const row = (key: string, label: string, kind = "flag") =>
      ({ key, label, kind, description: "", default: true, override: null, effective: true });
    featureRows = [
      row("module_money_services", "Money services", "module"),
      row("fuel_book", "Fuel book"),
      row("bank_matching", "Bank matched to daily book"),
      row("notification_bell", "Notification bell"),
      row("brand_new_flag", "Brand new flag"),
    ];
    renderPage();
    await screen.findByText("Maria Lopez");
    const box = (resource: string) => screen.queryByLabelText(`View — ${resourceLabel(resource)} (employee)`);
    const only = (labels: string[], resources: string[]) => {
      for (const r of featureRows as { label: string }[]) {
        if (labels.includes(r.label)) expect(screen.getByText(r.label)).toBeInTheDocument();
        else expect(screen.queryByText(r.label)).toBeNull();
      }
      for (const r of ["transfers", "day_close", "bank_sync", "users", "brand_new_area"]) {
        if (resources.includes(r)) expect(box(r)).not.toBeNull();
        else expect(box(r)).toBeNull();
      }
    };

    // MSB opens first.
    expect(screen.getByRole("tab", { name: "MSB" })).toHaveAttribute("aria-selected", "true");
    await waitFor(() => expect(box("transfers")).not.toBeNull());
    only(["Money services"], ["transfers"]);
    await userEvent.click(box("transfers")!);

    await userEvent.click(screen.getByRole("tab", { name: "Retail" }));
    only(["Fuel book"], ["day_close"]);
    await userEvent.click(screen.getByRole("tab", { name: "Money" }));
    only(["Bank matched to daily book"], ["bank_sync"]);
    // Store also holds anything no part names, so nothing is hidden.
    await userEvent.click(screen.getByRole("tab", { name: "Store" }));
    only(["Notification bell", "Brand new flag"], ["users", "brand_new_area"]);

    // The MSB change is still there: one Save sends it.
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save permissions" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith(
      "/api/v2/superadmin/stores/7/permissions",
      { method: "PUT", json: { matrix: { employee: expect.objectContaining({ transfers: { read: true } }) } } },
    ));
  });

describe("<SuperadminStoreDrill> people from other stores", () => {
  const pedro = {
    user_id: 41, username: "pedro@x.com", full_name: "Pedro Ruiz",
    email: "pedro@x.com", role: "employee", is_active: true,
    home_store_id: 3, home_store_name: "Downtown Gas", added_at: "",
  };

  it("lists them with their own store and adds one by username or email", async () => {
    memberRows = [pedro];
    addStoreMember.mockResolvedValue({ rows: [pedro, {
      ...pedro, user_id: 42, username: "ana", full_name: "Ana Diaz",
      email: "ana@x.com", role: "admin",
    }] });
    renderPage();
    expect(await screen.findByText("Pedro Ruiz")).toBeInTheDocument();
    expect(screen.getByText(/From Downtown Gas/)).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Username or email"), " ana@x.com ");
    await userEvent.selectOptions(screen.getByLabelText("Role at this store"), "admin");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(addStoreMember).toHaveBeenCalledWith(7, "ana@x.com", "admin"));
    expect(await screen.findByText("Ana Diaz now works at this store too.")).toBeInTheDocument();
  });

  it("changes the role at this store and asks before removing", async () => {
    memberRows = [pedro];
    changeStoreMemberRole.mockResolvedValue({ rows: [{ ...pedro, role: "admin" }] });
    removeStoreMember.mockResolvedValue({ rows: [] });
    renderPage();
    await screen.findByText("Pedro Ruiz");
    await userEvent.selectOptions(
      screen.getByLabelText("Role of Pedro Ruiz at this store"), "admin",
    );
    await waitFor(() => expect(changeStoreMemberRole).toHaveBeenCalledWith(7, 41, "admin"));

    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    let dialog = await screen.findByRole("dialog", { name: "Remove Pedro Ruiz from this store?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(removeStoreMember).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    dialog = await screen.findByRole("dialog", { name: "Remove Pedro Ruiz from this store?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(removeStoreMember).toHaveBeenCalledWith(7, 41));
  });
});

describe("<SuperadminStoreDrill> in Spanish", () => {
  beforeEach(() => { setLanguage("es"); });

  it("shows a frozen, comped store with its team, modules and owners in Spanish", async () => {
    api.mockImplementation((path: string) => {
      if (String(path).endsWith("/drill")) {
        const d = drill({
          plan: "pro", billing_cycle: "monthly", comped: true, comped_at: "2026-10-01T00:00:00",
          comp_reason: "Socio", stripe_customer_id: "cus_1", frozen: true,
          frozen_at: "2026-10-02T00:00:00", frozen_reason: "Disputa", trial_status: "grace",
        });
        d.team.push({ ...d.team[0], id: 43, username: "luis", full_name: "Luis", is_active: false });
        return Promise.resolve(d);
      }
      if (String(path).endsWith("/permissions")) return Promise.resolve(permissions);
      return Promise.reject(new Error(`unexpected ${path}`));
    });
    featureRows = [
      { key: "module_money_services", label: "Money services", kind: "module", description: "", default: true, override: null, effective: true },
      { key: "check_desk", label: "check_desk", kind: "flag", description: "", default: false, override: true, effective: true },
    ];
    useStoreOwnerLinks.mockReturnValue({
      data: { rows: [{ owner_id: 9, username: "dueno", full_name: "", linked_at: "2026-09-02T00:00:00", is_active: false }] },
      isLoading: false, isError: false, refetch: vi.fn(),
    });
    renderPage();
    await screen.findByText("Maria Lopez");
    expect(screen.getByText("Pro (cortesía)")).toBeInTheDocument();
    expect(screen.getByText(/Esta tienda está/)).toHaveTextContent("Motivo: Disputa.");
    expect(screen.getByText(/Esta tienda tiene el plan Pro/)).toHaveTextContent("El cobro de Stripe está en pausa.");
    expect(screen.getByText("período de gracia")).toBeInTheDocument();
    expect(screen.getByText("mensual")).toBeInTheDocument();
    // The four parts of a store's work, as tabs; MSB is open.
    for (const tab of ["MSB", "Tienda", "Dinero", "General de la tienda"]) {
      expect(screen.getByRole("tab", { name: tab })).toBeInTheDocument();
    }
    expect(screen.getByRole("tab", { name: "MSB" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Módulos y complementos")).toBeInTheDocument();
    expect(screen.getByText("Módulo")).toBeInTheDocument();
    expect(screen.getByText("Interruptor de la plataforma")).toBeInTheDocument();
    expect(screen.getByText(/Cambiado \(predeterminado: desactivado\)/)).toBeInTheDocument();
    expect(screen.getByText("Dueños (1)")).toBeInTheDocument();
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
      permissions: ["sa_stores.read", "sa_store_credit.update"],
    }));
  });

  it("shows the granted controls and hides the rest", async () => {
    renderPage();
    await screen.findByText("Maria Lopez");
    expect(screen.getByRole("button", { name: "Credit account" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Freeze" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Email admin" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign in as" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Disable" })).not.toBeInTheDocument();
    // No store permission grid without its read right.
    expect(api.mock.calls.some(([p]) => String(p).endsWith("/permissions"))).toBe(false);
  });
});
