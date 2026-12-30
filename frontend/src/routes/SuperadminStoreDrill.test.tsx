import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminStoreDrill from "./SuperadminStoreDrill";
import { ToastProvider } from "../components/ui";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { actionLabel, resourceLabel } from "../components/PermissionMatrixTable";
import { clickRowAction } from "../test/rowActions";
import { tipText } from "../test/tips";

// The superadmin store page (roles plan part 7): the header acts on
// the whole store (email, edit, freeze, disable); five tabs below it.
// Overview, the store at a glance; Modules, one accordion per part of
// the store's work with a tile per switch; Roles, one accordion per
// saved role; Users, the store's own logins and the people from other
// stores; Billing, the plan, comp, credit and trial.
// The store's own records (transfers, employees, activity) are not
// here: the superadmin signs in as the store to read them (owner,
// 2026-12-04).

const api = vi.fn();
const startImpersonation = vi.fn();
const compStore = vi.fn();
const endComp = vi.fn();
const creditStore = vi.fn();
const toggleStoreActive = vi.fn();
const createStoreRole = vi.fn();
const updateStoreRole = vi.fn();
const deleteStoreRole = vi.fn();
const assignStoreRole = vi.fn();
const unassignStoreRole = vi.fn();
const deleteStoreUser = vi.fn();
const setStoreOverride = vi.fn();
const clearStoreOverride = vi.fn();
let featureRows: unknown[] = [];
let memberRows: unknown[] = [];
let inviteRows: unknown[] = [];
// The store's Admin role (owner, 2026-12-10): Departments Delete is
// open but off by default.
const adminRole = {
  resources: ["departments", "users"],
  actions: { departments: ["create", "update", "delete"], users: ["create", "read", "update", "delete"] },
  open: [
    "departments.create", "departments.delete", "departments.update",
    "users.create", "users.delete", "users.read", "users.update",
  ],
  held: [
    "departments.create", "departments.update",
    "users.create", "users.delete", "users.read", "users.update",
  ],
  off_by_default: ["departments.delete"],
  changed: [] as string[],
};
const saveStoreAdminRole = vi.fn();
const sendStoreInvite = vi.fn();
const cancelStoreInvite = vi.fn();

vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return { ...actual, api: (...args: unknown[]) => api(...args) };
});
vi.mock("../lib/impersonation", () => ({
  startImpersonation: (...args: unknown[]) => startImpersonation(...args),
}));
vi.mock("../api/superadmin", async (importOriginal) => {
  // The roles list is the real hook: it goes through the mocked `api`
  // below, so a test sees whether the roles were asked for at all.
  const real = await importOriginal<typeof import("../api/superadmin")>();
  return {
  useStoreRoles: real.useStoreRoles,
  storeRolesKey: real.storeRolesKey,
  storeAdminRoleKey: real.storeAdminRoleKey,
  useStoreAdminRole: () => ({
    data: adminRole, isLoading: false, isError: false, error: null, refetch: vi.fn(),
  }),
  saveStoreAdminRole: (...args: unknown[]) => saveStoreAdminRole(...args),
  createStoreRole: (...args: unknown[]) => createStoreRole(...args),
  updateStoreRole: (...args: unknown[]) => updateStoreRole(...args),
  deleteStoreRole: (...args: unknown[]) => deleteStoreRole(...args),
  assignStoreRole: (...args: unknown[]) => assignStoreRole(...args),
  unassignStoreRole: (...args: unknown[]) => unassignStoreRole(...args),
  sendStoreInvite: (...args: unknown[]) => sendStoreInvite(...args),
  cancelStoreInvite: (...args: unknown[]) => cancelStoreInvite(...args),
  storeInvitesKey: (id: unknown) => ["superadmin", "store", id, "invites"],
  useSuperadminStoreInvites: () => ({
    data: { rows: inviteRows }, isLoading: false, isError: false, refetch: vi.fn(),
  }),
  deleteStoreUser: (...args: unknown[]) => deleteStoreUser(...args),
  compStore: (...args: unknown[]) => compStore(...args),
  endComp: (...args: unknown[]) => endComp(...args),
  useStoreFeatures: () => ({ data: { rows: featureRows }, isLoading: false, isError: false, refetch: vi.fn() }),
  useStoreMembers: () => ({
    data: { rows: memberRows }, isLoading: false, isError: false,
    isSuccess: true, error: null, refetch: vi.fn(),
  }),
  storeMembersKey: (id: unknown) => ["superadmin", "store", id, "members"],
  creditStore: (...args: unknown[]) => creditStore(...args),
  emailStore: vi.fn(), extendTrial: vi.fn(),
  freezeStore: vi.fn(),
  toggleStoreActive: (...args: unknown[]) => toggleStoreActive(...args),
  unfreezeStore: vi.fn(),
  useSuperadminStore: () => ({
    data: { store: {
      id: 7, name: "Cambio Express", slug: "cambio", email: "", phone: "",
      address: "", plan: "trial", business_type: "cstore", federal_tax_rate: 0.01,
    } },
    isLoading: false, isError: false, error: null, refetch: vi.fn(),
  }),
  createSuperadminStore: vi.fn(),
  updateSuperadminStore: vi.fn(),
  };
});
vi.mock("../api/account", () => ({
  useProfile: () => ({ data: { timezone: "" } }),
}));
vi.mock("../api/featureFlags", () => ({
  clearStoreOverride: (...args: unknown[]) => clearStoreOverride(...args),
  setStoreOverride: (...args: unknown[]) => setStoreOverride(...args),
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
    team: teamRows.map((u) => ({ ...u })),
  };
}

const MARIA = {
  id: 42, username: "maria", full_name: "Maria Lopez", role: "admin",
  email: "", is_active: true, has_2fa: false, last_login_at: "",
  store_role_id: null as number | null, store_role_name: null as string | null,
};
let teamRows: (typeof MARIA)[] = [];

// GET /superadmin/stores/7/roles: the store's saved roles and the
// boxes its Admin holds (only those may go into a role).
let rolesData: Record<string, unknown>;
const NO_ROLES = { resources: [], actions: [], admin_grants: [], roles: [] };
const rolesCalls = () => api.mock.calls.filter(([p]) => String(p).endsWith("/roles"));

function LocationProbe() {
  return <div data-testid="search">{useLocation().search}</div>;
}

function renderPage(at = "/superadmin/stores/7") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[at]}>
          <Routes>
            <Route path="/superadmin/stores/:id" element={<><SuperadminStoreDrill /><LocationProbe /></>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

/** The page has loaded once the store's name is its title. */
const loaded = () => screen.findByRole("heading", { level: 1, name: "Cambio Express" });

const LUIS = {
  ...MARIA, id: 43, username: "luis", full_name: "Luis Perez", role: "employee",
};
// The Admin holds View and Add on transfers and the fuel setup switch;
// payroll is outside them (its module is off), so no role may get it.
const ROLES = {
  resources: ["transfers", "fuel_setup", "payroll"],
  actions: ["read", "create", "update", "delete"],
  admin_grants: ["transfers.read", "transfers.create", "fuel_setup.update"],
  roles: [],
};
const cashier = {
  id: 3, name: "Cashier", member_count: 1, updated_at: null,
  matrix: { transfers: { read: true, create: false } },
};
const nightShift = {
  id: 4, name: "Night shift", member_count: 2, updated_at: null,
  matrix: { transfers: { read: true } },
};

function feature(key: string, label: string, over: Record<string, unknown> = {}) {
  return {
    key, label, kind: "flag", description: "", default: true,
    override: null, effective: true, ...over,
  };
}

/** The Roles section of the Team tab, once its roles are in. */
async function rolesSection() {
  const heading = await screen.findByRole("heading", { name: "Roles" });
  const section = heading.closest("section")!;
  await waitFor(() => expect(
    within(section).queryAllByText(/^(No roles yet\.|\d+ (person has|people have) it)$/),
  ).not.toHaveLength(0));
  return section;
}

/** One saved role's accordion in the Roles section. */
function roleRow(section: HTMLElement, name: string) {
  return within(section).getByText(name).closest("details")!;
}

/** One person's row in a Users table. */
function personRow(name: string) {
  return screen.getByText(name).closest("tr")!;
}

/** The Users tab once the roles are in (its pickers wait for them). */
async function usersWithRoles() {
  await waitFor(() => expect(screen.getByLabelText("Role for Luis Perez")).not.toBeDisabled());
}

/** A box in the role popup, by area and action. */
function roleBox(dialog: HTMLElement, resource: string, action: string) {
  const label = `${actionLabel(action)} — ${resourceLabel(resource)} (`;
  return within(dialog).queryAllByRole("checkbox")
    .find((el) => el.getAttribute("aria-label")?.startsWith(label)) ?? null;
}

function mockDrill(overrides: Record<string, unknown> = {}) {
  api.mockImplementation((path: string) => {
    if (String(path).endsWith("/drill")) return Promise.resolve(drill(overrides));
    if (String(path).endsWith("/roles")) return Promise.resolve(rolesData);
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
  rolesData = NO_ROLES;
  teamRows = [MARIA];
  featureRows = [];
  memberRows = [];
  inviteRows = [];
  sendStoreInvite.mockReset();
  cancelStoreInvite.mockReset();
  for (const f of [
    createStoreRole, updateStoreRole, deleteStoreRole, assignStoreRole,
    unassignStoreRole, deleteStoreUser, setStoreOverride, clearStoreOverride,
  ]) f.mockReset();
  mockDrill();
});

describe("<SuperadminStoreDrill> impersonation", () => {
  // One kind of session: there is no "View as" (owner, 2026-12-02).
  it("'Sign in as' is the only sign-in button", async () => {
    renderPage("/superadmin/stores/7?tab=team");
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
    renderPage("/superadmin/stores/7?tab=billing");
    await loaded();
    expect(screen.queryByRole("button", { name: "End comp" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Comp plan" }));
    const dialog = await screen.findByRole("dialog");
    // One sentence on the popup; what happens in Stripe opens from its (i).
    expect(within(dialog).queryByText(/collection is paused/)).not.toBeInTheDocument();
    expect(tipText(within(dialog).getByText("Gives the store a paid plan for free."))).toMatch(/collection is paused/);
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
    renderPage("/superadmin/stores/7?tab=billing");
    await loaded();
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
    renderPage("/superadmin/stores/7?tab=billing");
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: "Comp plan" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: /comp this store/i }));
    expect(await within(dialog).findByText("Stripe is not configured.")).toBeInTheDocument();
  });
});

describe("<SuperadminStoreDrill> store records", () => {
  it("shows no transfers, employees or activity: those are read by signing in as the store", async () => {
    renderPage();
    await loaded();
    expect(screen.queryByText(/Recent transfers/)).toBeNull();
    expect(screen.queryByText(/^Employees/)).toBeNull();
    expect(screen.queryByText("Activity")).toBeNull();
    expect(api.mock.calls.some(([path]) => String(path).includes("/audit-log"))).toBe(false);
  });
});

describe("<SuperadminStoreDrill> edit", () => {
  it("edits the store in a popup on this page", async () => {
    renderPage();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit store" });
    expect(within(dialog).getByLabelText(/Business name/)).toHaveValue("Cambio Express");
  });
});

describe("<SuperadminStoreDrill> credit", () => {
  // The amount is a <MoneyInput>; the API still gets whole cents.
  async function openCredit() {
    mockDrill({ stripe_customer_id: "cus_1" });
    renderPage("/superadmin/stores/7?tab=billing");
    await loaded();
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
    await loaded();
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
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: "Disable" }));
    const dialog = await screen.findByRole("dialog", { name: "Disable this store?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Disable store" }));
    expect(await within(dialog).findByText("Store has an open payout.")).toBeInTheDocument();
  });

  it("Enable runs at once (nothing to confirm)", async () => {
    mockDrill({ is_active: false });
    toggleStoreActive.mockResolvedValue({ is_active: true });
    renderPage();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: "Enable" }));
    await waitFor(() => expect(toggleStoreActive).toHaveBeenCalledWith(7));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("<SuperadminStoreDrill> Modules tab", () => {
  // One card per module, add-on or flag, under the part of the
  // store's work it belongs to; the permission grid is gone (owner,
  // 2026-12-08): a role's boxes are made on the Team tab.
  beforeEach(() => {
    featureRows = [
      feature("module_money_services", "Money services", { kind: "module", description: "Send money abroad." }),
      feature("fuel_book", "Fuel book"),
      feature("bank_sync", "Bank sync", { effective: false, default: false }),
      feature("old_flag", "Old flag", { override: false, effective: false }),
      feature("brand_new_flag", "Brand new flag"),
    ];
  });

  const part = (name: string) => screen.getByText(name, { selector: "span" }).closest("details")!;

  it("has five tabs, Overview first; Modules holds a tile per switch under its part", async () => {
    renderPage();
    await loaded();
    expect(screen.getAllByRole("tab").map((el) => el.textContent))
      .toEqual(["Overview", "Modules", "Roles", "Users", "Billing"]);
    expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true");
    // Overview counts the modules switched on.
    expect(screen.getByText("3 of 5 on")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Modules" }));
    // A part with something on opens by itself and says how many.
    expect(part("MSB")).toHaveAttribute("open");
    expect(within(part("MSB")).getByText("1 of 1 on")).toBeInTheDocument();
    expect(part("Money")).not.toHaveAttribute("open");
    expect(within(part("Money")).getByText("0 of 1 on")).toBeInTheDocument();
    expect(within(part("MSB")).getByText("Money services")).toBeInTheDocument();
    expect(within(part("MSB")).getByText("Module")).toBeInTheDocument();
    expect(within(part("MSB")).getByText("Send money abroad.")).toBeInTheDocument();
    expect(within(part("MSB")).getByText("On")).toBeInTheDocument();
    expect(within(part("MSB")).queryByText("Fuel book")).toBeNull();
    expect(within(part("Retail")).getByText("Fuel book")).toBeInTheDocument();
    expect(within(part("Money")).getByText("Bank sync")).toBeInTheDocument();
    expect(within(part("Money")).getByText("Off")).toBeInTheDocument();
    expect(within(part("Money")).getByText("Default for this store: off")).toBeInTheDocument();
    // Store also holds anything no part names, so nothing is hidden.
    expect(within(part("Store")).getByText("Old flag")).toBeInTheDocument();
    expect(within(part("Store")).getByText("Brand new flag")).toBeInTheDocument();
    expect(within(part("Store")).getByText(/Overridden \(default on\)/)).toBeInTheDocument();
    // The team is on another tab.
    expect(screen.queryByText("Maria Lopez")).toBeNull();
  });

  describe("the check cashing computer", () => {
    const computer = { name: "Front counter", last_seen_at: "", next_move_at: "2027-01-10T12:00:00Z" };
    let answer: Record<string, unknown>;
    let refuse: boolean;

    beforeEach(() => {
      featureRows = [feature("check_desk", "Check cashing desk app")];
      answer = computer;
      refuse = false;
      const real = api.getMockImplementation()!;
      api.mockImplementation((path: unknown, ...rest: unknown[]) => {
        if (path === "/api/v2/superadmin/stores/7/check-computer") return Promise.resolve(answer);
        if (path === "/api/v2/superadmin/stores/7/check-computer/allow-move") {
          if (refuse) return Promise.reject(new Error("no"));
          answer = { ...computer, next_move_at: "" };
          return Promise.resolve(answer);
        }
        return real(path, ...rest);
      });
    });

    it("shows where it is and allows one more move", async () => {
      renderPage("/superadmin/stores/7?tab=modules");
      expect(await screen.findByText(/Computer: Front counter/)).toBeInTheDocument();
      expect(screen.getByText(/can move again after/)).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Allow a move now" }));
      expect(await screen.findByText(/can move check cashing to another computer once/)).toBeInTheDocument();
      await waitFor(() => expect(screen.queryByRole("button", { name: "Allow a move now" })).toBeNull());
    });

    it("says so when it could not be allowed", async () => {
      refuse = true;
      renderPage("/superadmin/stores/7?tab=modules");
      await userEvent.click(await screen.findByRole("button", { name: "Allow a move now" }));
      expect(await screen.findByText("Could not allow the move.")).toBeInTheDocument();
    });

    it("has nothing to allow while the store can move by itself", async () => {
      answer = { name: "", last_seen_at: "", next_move_at: "" };
      renderPage("/superadmin/stores/7?tab=modules");
      expect(await screen.findByText("No computer activated yet")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Allow a move now" })).toBeNull();
    });
  });

  it("has no permission grid and never asks for the store's permissions", async () => {
    renderPage("/superadmin/stores/7?tab=modules");
    await loaded();
    await screen.findByText("Fuel book");
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
    expect(screen.queryByRole("button", { name: /save permissions/i })).toBeNull();
    expect(api.mock.calls.some(([p]) => String(p).includes("/permissions"))).toBe(false);
  });

  it("ignores the old ?module= tabs and drops the param on a tab switch", async () => {
    renderPage("/superadmin/stores/7?tab=modules&module=retail");
    await loaded();
    for (const name of ["MSB", "Retail", "Money", "Store"]) {
      expect(screen.queryByRole("tab", { name })).toBeNull();
    }
    // Every part shows, not only Retail.
    expect(part("MSB")).toBeInTheDocument();
    expect(part("Retail")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Users" }));
    expect(screen.getByTestId("search")).toHaveTextContent(/^\?tab=users$/);
    await userEvent.click(screen.getByRole("tab", { name: "Overview" }));
    expect(screen.getByTestId("search")).toBeEmptyDOMElement();
  });

  it("the old ?tab=team link opens Users", async () => {
    renderPage("/superadmin/stores/7?tab=team");
    await loaded();
    expect(screen.getByRole("tab", { name: "Users" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Maria Lopez")).toBeInTheDocument();
  });

  it("a switch turns the module on or off for this store; Reset clears the override", async () => {
    setStoreOverride.mockResolvedValue({});
    clearStoreOverride.mockResolvedValue(undefined);
    renderPage("/superadmin/stores/7?tab=modules");
    await loaded();
    await userEvent.click(screen.getByLabelText("Fuel book for this store"));
    await waitFor(() => expect(setStoreOverride).toHaveBeenCalledWith("fuel_book", 7, false));
    expect(await screen.findByText("Fuel book: off for this store.")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText("Bank sync for this store"));
    await waitFor(() => expect(setStoreOverride).toHaveBeenCalledWith("bank_sync", 7, true));

    await clickRowAction(part("Store"), "Reset to default");
    await waitFor(() => expect(clearStoreOverride).toHaveBeenCalledWith("old_flag", 7));
  });

  it("a staff login without the modules right sees the cards but no switch", async () => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 5, username: "staffer", full_name: "Platform Staff",
      role: "staff", store_id: null, permissions: ["sa_stores.read"],
    }));
    renderPage("/superadmin/stores/7?tab=modules");
    await loaded();
    expect(screen.getByText("Fuel book")).toBeInTheDocument();
    expect(screen.queryByLabelText("Fuel book for this store")).toBeNull();
    expect(screen.queryByRole("button", { name: "Reset to default" })).toBeNull();
  });
});

describe("<SuperadminStoreDrill> Roles and Users tabs", () => {
  beforeEach(() => {
    rolesData = { ...ROLES, roles: [cashier, nightShift] };
    teamRows = [
      MARIA, LUIS,
      { ...LUIS, id: 44, username: "ana", full_name: "Ana Diaz", store_role_id: 3, store_role_name: "Cashier" },
    ];
  });

  it("Roles lists each role closed, with how many hold it; open, who and what it opens", async () => {
    // Payroll was given while the store's Admin held it.
    rolesData = { ...ROLES, roles: [
      { ...cashier, matrix: { ...cashier.matrix, payroll: { update: true } } }, nightShift,
    ] };
    renderPage();
    await loaded();
    expect(rolesCalls()).toHaveLength(0);
    await userEvent.click(screen.getByRole("tab", { name: "Roles" }));
    expect(screen.getByRole("tab", { name: "Roles" })).toHaveAttribute("aria-selected", "true");
    const roles = await rolesSection();
    const cashierRow = roleRow(roles, "Cashier");
    expect(cashierRow).not.toHaveAttribute("open");
    expect(within(cashierRow).getByText("1 person has it")).toBeInTheDocument();
    expect(within(roleRow(roles, "Night shift")).getByText("2 people have it")).toBeInTheDocument();
    expect(rolesCalls()[0][0]).toBe("/api/v2/superadmin/stores/7/roles");
    // Who holds it and what it opens, read off the role.
    expect(cashierRow).toHaveTextContent("Ana Diaz");
    expect(cashierRow).toHaveTextContent(resourceLabel("transfers"));
    expect(within(cashierRow).getByText(actionLabel("read"))).toBeInTheDocument();
    expect(within(cashierRow).queryByText(actionLabel("create"))).toBeNull();
    // A box the store's Admin no longer holds opens nothing.
    expect(cashierRow).not.toHaveTextContent(resourceLabel("payroll"));
    // The module tiles and the people are on other tabs.
    expect(screen.queryByLabelText(/for this store$/)).toBeNull();
    expect(screen.queryByText("Maria Lopez")).toBeNull();
  });

  it("writes the email once", async () => {
    // Owner, 2026-12-28: a login made today signs in with its email.
    teamRows = [
      { ...MARIA, username: "maria@x.com", email: "maria@x.com" },
      { ...LUIS, email: "luis@x.com" },
      { ...LUIS, id: 44, username: "ana", full_name: "Ana Diaz", email: "" },
    ];
    renderPage("/superadmin/stores/7?tab=users");
    expect(await screen.findByText("maria@x.com")).toBeInTheDocument();
    expect(screen.getByText("luis · luis@x.com")).toBeInTheDocument();
    expect(screen.getByText("ana · no email")).toBeInTheDocument();
  });

  it("Users lists the store's own logins with their count", async () => {
    renderPage("/superadmin/stores/7?tab=users");
    expect(await screen.findByText("This store's logins (3)")).toBeInTheDocument();
    expect(screen.getByText("Maria Lopez")).toBeInTheDocument();
    expect(rolesCalls()[0][0]).toBe("/api/v2/superadmin/stores/7/roles");
  });

  it("says so when the store has no roles yet", async () => {
    rolesData = ROLES;
    renderPage("/superadmin/stores/7?tab=roles");
    expect(await screen.findByText("No roles yet.")).toBeInTheDocument();
  });

  it("New role shows only the Admin's boxes, wants a name, and saves only allowed boxes", async () => {
    createStoreRole.mockResolvedValue({ ...cashier, id: 9, name: "Opener", member_count: 0 });
    renderPage("/superadmin/stores/7?tab=roles");
    await rolesSection();
    await userEvent.click(screen.getByRole("button", { name: "New role" }));
    const dialog = await screen.findByRole("dialog", { name: "New role" });

    // Only what the store's Admin holds: payroll's module is off.
    expect(roleBox(dialog, "transfers", "read")).not.toBeNull();
    expect(roleBox(dialog, "transfers", "create")).not.toBeNull();
    expect(roleBox(dialog, "fuel_setup", "update")).not.toBeNull();
    expect(roleBox(dialog, "transfers", "delete")).toBeNull();
    expect(roleBox(dialog, "payroll", "update")).toBeNull();
    expect(within(dialog).queryByText(resourceLabel("payroll"))).toBeNull();
    expect(within(dialog).getAllByRole("checkbox")).toHaveLength(3);

    // No name, no role.
    await userEvent.click(within(dialog).getByRole("button", { name: "Create role" }));
    expect(within(dialog).getByText("Give the role a name.")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Role name/ }), "   ");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create role" }));
    expect(createStoreRole).not.toHaveBeenCalled();

    // Add ticks View with it.
    await userEvent.click(roleBox(dialog, "transfers", "create")!);
    expect(roleBox(dialog, "transfers", "read")).toBeChecked();
    await userEvent.click(roleBox(dialog, "fuel_setup", "update")!);
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Role name/ }), "Opener  ");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create role" }));
    await waitFor(() => expect(createStoreRole).toHaveBeenCalledTimes(1));
    expect(createStoreRole).toHaveBeenCalledWith(7, {
      name: "Opener",
      matrix: { transfers: { create: true, read: true }, fuel_setup: { update: true } },
    });
    expect(await screen.findByText("Role Opener created.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a refused new role keeps the popup open with the reason", async () => {
    const { ApiError } = await import("../lib/api");
    createStoreRole.mockRejectedValue(new ApiError(409, "A role with this name already exists.", null));
    renderPage("/superadmin/stores/7?tab=roles");
    await rolesSection();
    await userEvent.click(screen.getByRole("button", { name: "New role" }));
    const dialog = await screen.findByRole("dialog", { name: "New role" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Role name/ }), "Cashier");
    await userEvent.click(within(dialog).getByRole("button", { name: "Create role" }));
    expect(await within(dialog).findByText("A role with this name already exists.")).toBeInTheDocument();
  });

  it("Edit opens the role with its boxes and saves through updateStoreRole", async () => {
    updateStoreRole.mockResolvedValue({ ...cashier, name: "Head cashier", affected_members: [] });
    renderPage("/superadmin/stores/7?tab=roles");
    const roles = await rolesSection();
    await clickRowAction(roleRow(roles, "Cashier"), "Edit");
    const dialog = await screen.findByRole("dialog", { name: "Edit role" });
    const name = within(dialog).getByRole("textbox", { name: /Role name/ });
    expect(name).toHaveValue("Cashier");
    expect(roleBox(dialog, "transfers", "read")).toBeChecked();
    expect(roleBox(dialog, "transfers", "create")).not.toBeChecked();
    await userEvent.clear(name);
    await userEvent.type(name, "Head cashier");
    await userEvent.click(roleBox(dialog, "transfers", "create")!);
    await userEvent.click(within(dialog).getByRole("button", { name: "Save role" }));
    // Cashier is held by one person: changing its boxes asks first.
    const confirm = await screen.findByRole("dialog", { name: "Change this role's access?" });
    expect(confirm).toHaveTextContent("1 person has this role.");
    expect(updateStoreRole).not.toHaveBeenCalled();
    await clickRowAction(confirm, "Save role");
    await waitFor(() => expect(updateStoreRole).toHaveBeenCalledWith(7, 3, {
      name: "Head cashier", matrix: { transfers: { read: true, create: true } },
    }));
    expect(createStoreRole).not.toHaveBeenCalled();
    expect(await screen.findByText("Role Head cashier saved.")).toBeInTheDocument();
  });

  it("a rename alone sends no boxes and asks nothing (nobody is signed out)", async () => {
    updateStoreRole.mockResolvedValue({ ...cashier, name: "Till", affected_members: [] });
    renderPage("/superadmin/stores/7?tab=roles");
    const roles = await rolesSection();
    await clickRowAction(roleRow(roles, "Cashier"), "Edit");
    const dialog = await screen.findByRole("dialog", { name: "Edit role" });
    const name = within(dialog).getByRole("textbox", { name: /Role name/ });
    await userEvent.clear(name);
    await userEvent.type(name, "Till");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(updateStoreRole).toHaveBeenCalledWith(7, 3, { name: "Till" }));
    expect(screen.queryByRole("dialog", { name: "Change this role's access?" })).toBeNull();
  });

  it("a refused delete says the role was not deleted", async () => {
    // Nobody has it: a held role is unassigned first.
    rolesData = { ...ROLES, roles: [cashier, { ...nightShift, member_count: 0 }] };
    deleteStoreRole.mockRejectedValue(new Error("nope"));
    renderPage("/superadmin/stores/7?tab=roles");
    const roles = await rolesSection();
    await clickRowAction(roleRow(roles, "Night shift"), "Delete");
    const dialog = await screen.findByRole("dialog", { name: "Delete Night shift?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText(/Could not delete the role\.|nope/)).toBeInTheDocument();
  });

  it("Delete asks first; Cancel deletes nothing", async () => {
    // Nobody has it: a held role is unassigned first.
    rolesData = { ...ROLES, roles: [cashier, { ...nightShift, member_count: 0 }] };
    deleteStoreRole.mockResolvedValue({ ok: true });
    renderPage("/superadmin/stores/7?tab=roles");
    const roles = await rolesSection();
    await clickRowAction(roleRow(roles, "Night shift"), "Delete");
    let dialog = await screen.findByRole("dialog", { name: "Delete Night shift?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(deleteStoreRole).not.toHaveBeenCalled();

    await clickRowAction(roleRow(roles, "Night shift"), "Delete");
    dialog = await screen.findByRole("dialog", { name: "Delete Night shift?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteStoreRole).toHaveBeenCalledWith(7, 4));
    expect(await screen.findByText("Role Night shift deleted.")).toBeInTheDocument();
  });

  it("gives a saved role, makes someone Admin, and takes a role away", async () => {
    // Owner, 2026-12-09: "admin ka bhi role dikhao".
    assignStoreRole
      .mockResolvedValueOnce({ user_id: 43, store_role_id: 4, store_role_name: "Night shift" })
      .mockResolvedValueOnce({ user_id: 43, store_role_id: null, store_role_name: null })
      .mockResolvedValueOnce({ user_id: 44, store_role_id: null, store_role_name: null });
    renderPage("/superadmin/stores/7?tab=users");
    await usersWithRoles();
    const maria = screen.getByLabelText("Role for Maria Lopez");
    expect(maria).toHaveValue("admin");
    expect([...(maria as HTMLSelectElement).options].map((o) => o.textContent))
      .toEqual(["Admin", "Cashier", "Night shift"]);

    const luis = screen.getByLabelText("Role for Luis Perez");
    expect(luis).toHaveValue("");
    expect([...(luis as HTMLSelectElement).options].map((o) => o.textContent))
      .toEqual(["No role", "Admin", "Cashier", "Night shift"]);
    await userEvent.selectOptions(luis, "saved:4");
    await waitFor(() => expect(assignStoreRole).toHaveBeenCalledWith(
      7, 43, { role: "employee", role_id: 4 },
    ));
    expect(await screen.findByText("Luis Perez now has the role Night shift.")).toBeInTheDocument();
    await userEvent.selectOptions(luis, "admin");
    await waitFor(() => expect(assignStoreRole).toHaveBeenCalledWith(7, 43, { role: "admin" }));
    expect(await screen.findByText("Luis Perez is now an Admin of this store.")).toBeInTheDocument();

    const ana = screen.getByLabelText("Role for Ana Diaz");
    expect(ana).toHaveValue("saved:3");
    await userEvent.selectOptions(ana, "");
    await waitFor(() => expect(assignStoreRole).toHaveBeenCalledWith(7, 44, { role_id: null }));
    expect(await screen.findByText(/Ana Diaz has no role now/)).toBeInTheDocument();
  });

  it("taking Admin from the store's only Admin shows the server's refusal", async () => {
    const { ApiError } = await import("../lib/api");
    assignStoreRole.mockRejectedValue(new ApiError(
      409, "A store must keep at least one Admin. Make someone else Admin first.", null,
    ));
    renderPage("/superadmin/stores/7?tab=users");
    await usersWithRoles();
    await userEvent.selectOptions(screen.getByLabelText("Role for Maria Lopez"), "saved:3");
    await waitFor(() => expect(assignStoreRole).toHaveBeenCalledWith(
      7, MARIA.id, { role: "employee", role_id: 3 },
    ));
    expect(await screen.findByText(/A store must keep at least one Admin/)).toBeInTheDocument();
  });

  it("a held role is unassigned first: its Delete waits, Unassign names who has it", async () => {
    unassignStoreRole.mockResolvedValue({ ...cashier, member_count: 0, affected_members: [] });
    renderPage("/superadmin/stores/7?tab=roles");
    const roles = await rolesSection();
    const row = roleRow(roles, "Cashier");
    expect(within(row).getByRole("button", { name: "Delete" })).toBeDisabled();
    expect(row).toHaveTextContent("Unassign it before deleting.");
    await clickRowAction(row, "Unassign");
    const dialog = await screen.findByRole("dialog", { name: "Take Cashier off everyone?" });
    expect(dialog).toHaveTextContent("Ana Diaz");
    expect(unassignStoreRole).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Unassign" }));
    await waitFor(() => expect(unassignStoreRole).toHaveBeenCalledWith(7, 3));
    expect(await screen.findByText("Role Cashier taken off everyone.")).toBeInTheDocument();
  });

  it("deletes a person after asking; the role comes off on the server first", async () => {
    deleteStoreUser.mockResolvedValue({ deleted: "luis" });
    renderPage("/superadmin/stores/7?tab=users");
    await usersWithRoles();
    await clickRowAction(personRow("Luis Perez"), "Delete");
    const dialog = await screen.findByRole("dialog", { name: "Delete Luis Perez?" });
    expect(dialog).toHaveTextContent(/role is taken off first/);
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(deleteStoreUser).not.toHaveBeenCalled();
    await clickRowAction(personRow("Luis Perez"), "Delete");
    const again = await screen.findByRole("dialog", { name: "Delete Luis Perez?" });
    await clickRowAction(again, "Delete");
    await waitFor(() => expect(deleteStoreUser).toHaveBeenCalledWith(7, 43));
    expect(await screen.findByText("Luis Perez deleted.")).toBeInTheDocument();
  });

  it("a role the store once gave its Admin shows and can be taken off", async () => {
    teamRows = [{ ...MARIA, store_role_id: 3, store_role_name: "Cashier" }, LUIS];
    assignStoreRole.mockResolvedValue({ user_id: MARIA.id, store_role_id: null, store_role_name: null });
    renderPage("/superadmin/stores/7?tab=users");
    await usersWithRoles();
    const row = personRow("Maria Lopez");
    expect(within(row).getByRole("combobox")).toHaveValue("admin");
    expect(within(row).getByText("Cashier", { selector: "span" })).toBeInTheDocument();
    await clickRowAction(row, "Remove role");
    await waitFor(() => expect(assignStoreRole).toHaveBeenCalledWith(7, MARIA.id, { role_id: null }));
  });
});

describe("<SuperadminStoreDrill> audit 2026-12-17 fixes", () => {
  it("a module group stays open when its last switch is turned off", async () => {
    featureRows = [feature("fuel_book", "Fuel book")];
    // The refreshed answer has nothing on in the group any more.
    setStoreOverride.mockImplementation(async () => {
      featureRows = [feature("fuel_book", "Fuel book", { effective: false, override: false })];
      return {};
    });
    renderPage("/superadmin/stores/7?tab=modules");
    await loaded();
    const group = screen.getByText("Fuel book", { selector: "div" }).closest("details")!;
    expect(group).toHaveAttribute("open");
    await userEvent.click(screen.getByLabelText("Fuel book for this store"));
    await waitFor(() => expect(setStoreOverride).toHaveBeenCalledWith("fuel_book", 7, false));
    expect(await screen.findByText("Fuel book: off for this store.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Fuel book for this store")).not.toBeChecked());
    expect(screen.getByText("Fuel book", { selector: "div" }).closest("details")).toHaveAttribute("open");
  });

  it("offers Credit only to a store with a Stripe customer", async () => {
    renderPage("/superadmin/stores/7?tab=billing");
    await loaded();
    expect(screen.queryByRole("button", { name: "Credit account" })).not.toBeInTheDocument();
  });

  it("a blank email says what is missing instead of doing nothing", async () => {
    const { emailStore } = await import("../api/superadmin");
    renderPage();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: "Email admin" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(/Subject/), "   ");
    await userEvent.click(within(dialog).getByRole("button", { name: "Send email" }));
    expect(within(dialog).getByText("Type a subject.")).toBeInTheDocument();
    expect(within(dialog).getByText("Type a message.")).toBeInTheDocument();
    expect(emailStore).not.toHaveBeenCalled();
  });

  it("Unassign asks in red", async () => {
    rolesData = { ...ROLES, roles: [cashier] };
    teamRows = [MARIA, { ...LUIS, store_role_id: 3, store_role_name: "Cashier" }];
    renderPage("/superadmin/stores/7?tab=roles");
    const roles = await rolesSection();
    await clickRowAction(roleRow(roles, "Cashier"), "Unassign");
    const dialog = await screen.findByRole("dialog", { name: "Take Cashier off everyone?" });
    expect(within(dialog).getByRole("button", { name: "Unassign" }).className).toMatch(/danger/);
  });

  it("Invite offers Admin only with the store roles right", async () => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 5, username: "staffer", full_name: "Platform Staff", role: "staff", store_id: null,
      permissions: ["sa_stores.read", "sa_users.read", "sa_users.update", "sa_store_permissions.read"],
    }));
    rolesData = { ...ROLES, roles: [cashier] };
    renderPage("/superadmin/stores/7?tab=users");
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: "Invite" }));
    const dialog = await screen.findByRole("dialog", { name: "Invite someone" });
    const role = within(dialog).getByRole("combobox", { name: /Role/ });
    await waitFor(() => expect([...(role as HTMLSelectElement).options].map((o) => o.textContent))
      .toEqual(["Choose a role", "Cashier"]));
  });

  it("no Invite at all when there is nothing the caller may give", async () => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 5, username: "staffer", full_name: "Platform Staff", role: "staff", store_id: null,
      permissions: ["sa_stores.read", "sa_users.read", "sa_users.update"],
    }));
    renderPage("/superadmin/stores/7?tab=users");
    await screen.findByText("Maria Lopez");
    expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  });
});

describe("<SuperadminStoreDrill> in Spanish", () => {
  beforeEach(() => { setLanguage("es"); });

  it("shows a frozen, comped store with its team and modules in Spanish", async () => {
    teamRows = [
      MARIA,
      { ...MARIA, id: 43, username: "luis", full_name: "Luis", role: "employee", is_active: false },
    ];
    rolesData = { ...ROLES, roles: [cashier] };
    mockDrill({
      plan: "pro", billing_cycle: "monthly", comped: true, comped_at: "2026-10-01T00:00:00",
      comp_reason: "Socio", stripe_customer_id: "cus_1", frozen: true,
      frozen_at: "2026-10-02T00:00:00", frozen_reason: "Disputa", trial_status: "grace",
    });
    featureRows = [
      feature("module_money_services", "Money services", { kind: "module" }),
      feature("check_desk", "check_desk", { default: false, override: true }),
      feature("fuel_book", "Fuel book"),
      feature("bank_sync", "Bank sync"),
      feature("old_flag", "Old flag", { effective: false }),
    ];
    renderPage();
    await loaded();
    expect(screen.getByText("Pro (cortesía)")).toBeInTheDocument();
    expect(screen.getByText(/Esta tienda está/)).toHaveTextContent("Motivo: Disputa.");
    expect(screen.getByText(/Esta tienda tiene el plan Pro/)).toHaveTextContent("El cobro de Stripe está en pausa.");
    // Five tabs; Overview is open.
    expect(screen.getAllByRole("tab").map((el) => el.textContent))
      .toEqual(["Resumen", "Módulos", "Roles", "Usuarios", "Facturación"]);
    expect(screen.getByRole("tab", { name: "Resumen" })).toHaveAttribute("aria-selected", "true");
    expect(englishLeftovers(document.body, ["saDrill.", "common.", "role.", "plan."])).toEqual([]);

    // Billing: the plan, the cycle and the trial.
    await userEvent.click(screen.getByRole("tab", { name: "Facturación" }));
    expect(screen.getByText("período de gracia")).toBeInTheDocument();
    expect(screen.getByText("mensual")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saDrill.", "common.", "role.", "plan."])).toEqual([]);

    // Modules: the tiles under the four parts.
    await userEvent.click(screen.getByRole("tab", { name: "Módulos" }));
    for (const part of ["MSB", "Tienda", "Dinero", "General de la tienda"]) {
      expect(screen.getByText(part, { selector: "span" })).toBeInTheDocument();
    }
    expect(screen.getByText("Módulo")).toBeInTheDocument();
    expect(screen.getAllByText("Interruptor de la plataforma").length).toBeGreaterThan(0);
    expect(screen.getByText(/Cambiado \(predeterminado: desactivado\)/)).toBeInTheDocument();
    expect(screen.getAllByText("Activado").length).toBeGreaterThan(0);
    expect(screen.getByText("Desactivado")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saDrill.", "common.", "role.", "plan."])).toEqual([]);

    // The Roles tab: each role, who has it and what it opens.
    await userEvent.click(screen.getByRole("tab", { name: "Roles" }));
    const roles = (await screen.findByRole("heading", { name: "Roles de acceso" })).closest("section")!;
    // A role's name is typed by a person: never translated.
    expect(await within(roles).findByText("Cashier")).toBeInTheDocument();
    expect(within(roles).getByText("1 persona lo tiene")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saDrill.", "common.", "role.", "plan.", "perm."])).toEqual([]);

    // The Users tab: the store's logins and each Employee's role.
    await userEvent.click(screen.getByRole("tab", { name: "Usuarios" }));
    expect(screen.getByText("Maria Lopez")).toBeInTheDocument();
    expect(await screen.findByLabelText("Rol de Luis")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Sin rol" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saDrill.", "common.", "role.", "plan."])).toEqual([]);

    await userEvent.click(screen.getByRole("tab", { name: "Roles" }));

    // And the role popup.
    await userEvent.click(screen.getByRole("button", { name: "Nuevo rol" }));
    const dialog = await screen.findByRole("dialog", { name: "Nuevo rol" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Crear rol" }));
    expect(within(dialog).getByText("Ponga un nombre al rol.")).toBeInTheDocument();
    expect(englishLeftovers(dialog, ["saDrill.", "common.", "perm.", "userForm.area"])).toEqual([]);
  });

  it("an unknown trial status and plan show as sent", async () => {
    mockDrill({ plan: "enterprise", trial_status: "paused" });
    renderPage("/superadmin/stores/7?tab=billing");
    await loaded();
    expect(screen.getByText("paused")).toBeInTheDocument();
    expect(screen.getByText("Enterprise")).toBeInTheDocument();
  });

  it("words every popup and its toasts in Spanish", async () => {
    compStore.mockResolvedValue({
      ok: true, plan: "basic", billing_cycle: "comp", comped: true,
      comped_at: "", comp_reason: "", stripe_paused: true, stripe_resumed: false,
    });
    toggleStoreActive.mockResolvedValue({ ok: true, is_active: false });
    mockDrill({ stripe_customer_id: "cus_1" });
    renderPage("/superadmin/stores/7?tab=billing");
    await loaded();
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
    await clickRowAction(credit, "Dar crédito");
    expect(await within(credit).findByText("Un solo crédito no puede pasar de $5,000.")).toBeInTheDocument();
    await clickRowAction(credit, "Cancelar");

    await userEvent.click(screen.getByRole("button", { name: "Plan de cortesía" }));
    const comp = await screen.findByRole("dialog", { name: "Cortesía para Cambio Express" });
    expect(englishLeftovers(comp, ["saDrill.", "common.", "plan."])).toEqual([]);
    await clickRowAction(comp, "Dar la cortesía");
    expect(await screen.findByText("Cortesía en Basic: el cobro de Stripe está en pausa.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Desactivar" }));
    const confirm = await screen.findByRole("dialog", { name: "¿Desactivar esta tienda?" });
    expect(confirm).toHaveTextContent("Todos los usuarios de Cambio Express quedan bloqueados");
    await clickRowAction(confirm, "Desactivar la tienda");
    expect(await screen.findByText("Tienda desactivada.")).toBeInTheDocument();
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
    mockDrill({ stripe_customer_id: "cus_1" });
    renderPage("/superadmin/stores/7?tab=billing");
    await loaded();
    expect(screen.getByRole("button", { name: "Credit account" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Freeze" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Email admin" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign in as" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Disable" })).not.toBeInTheDocument();
  });

  it("without the store roles right: no Roles tab, no roles request, no role picker", async () => {
    teamRows = [MARIA, LUIS];
    renderPage("/superadmin/stores/7?tab=roles");
    await loaded();
    // A Roles link it may not open lands on Overview.
    expect(screen.queryByRole("tab", { name: "Roles" })).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true");
    await userEvent.click(screen.getByRole("tab", { name: "Users" }));
    await screen.findByText("Maria Lopez");
    expect(screen.getByText("Luis Perez")).toBeInTheDocument();
    // Sign in as needs its own right.
    expect(screen.queryByRole("button", { name: "Sign in as" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Roles" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New role" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Role for Luis Perez")).not.toBeInTheDocument();
    expect(rolesCalls()).toHaveLength(0);
    // Deleting a person needs the Users right.
    expect(within(personRow("Luis Perez")).queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("with the roles read right only: sees the roles but changes nothing", async () => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 5, username: "staffer", full_name: "Platform Staff",
      role: "staff", store_id: null,
      permissions: ["sa_stores.read", "sa_store_permissions.read"],
    }));
    teamRows = [MARIA, LUIS, { ...LUIS, id: 44, username: "ana", full_name: "Ana Diaz", store_role_id: 3, store_role_name: "Cashier" }];
    rolesData = { ...ROLES, roles: [cashier, nightShift] };
    renderPage("/superadmin/stores/7?tab=roles");
    const roles = await rolesSection();
    expect(within(roles).getByText("Cashier")).toBeInTheDocument();
    expect(within(roles).getByText("Night shift")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New role" })).not.toBeInTheDocument();
    for (const name of ["Edit", "Unassign", "Delete"]) {
      expect(within(roles).queryByRole("button", { name })).not.toBeInTheDocument();
    }
    // No picker: the role an Employee has shows as a pill.
    await userEvent.click(screen.getByRole("tab", { name: "Users" }));
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(within(personRow("Ana Diaz")).getByText("Cashier")).toBeInTheDocument();
    expect(within(personRow("Luis Perez")).queryByText("No role")).not.toBeInTheDocument();
  });
});

describe("<SuperadminStoreDrill> invites from the store page", () => {
  // Owner, 2026-12-09: "user bana sake store page k ander ... role aur
  // email invitation". Email + the store's Admin or one of its roles;
  // the person accepts, nobody types a password.
  const waiting = {
    id: 21, email: "rosa@x.com", role: "employee", store_role_id: 3,
    role_name: "Cashier", invited_by_name: "DineroBook",
    created_at: "2026-12-09T10:00:00", expires_at: "2026-12-12T10:00:00",
    status: "pending",
  };

  beforeEach(() => {
    rolesData = { ...ROLES, roles: [cashier, nightShift] };
    teamRows = [MARIA];
  });

  it("invites an email with one of the store's roles", async () => {
    sendStoreInvite.mockResolvedValue({ ...waiting, email: "new@x.com" });
    renderPage("/superadmin/stores/7?tab=users");
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: "Invite" }));
    const dialog = await screen.findByRole("dialog", { name: "Invite someone" });
    const role = within(dialog).getByRole("combobox", { name: /Role/ });
    await waitFor(() => expect([...(role as HTMLSelectElement).options].map((o) => o.textContent))
      .toEqual(["Choose a role", "Admin (full access)", "Cashier", "Night shift"]));
    // Nothing typed, nothing sent.
    await userEvent.click(within(dialog).getByRole("button", { name: "Send invite" }));
    expect(sendStoreInvite).not.toHaveBeenCalled();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Email/ }), "new@x.com");
    await userEvent.selectOptions(role, "saved:3");
    await userEvent.click(within(dialog).getByRole("button", { name: "Send invite" }));
    await waitFor(() => expect(sendStoreInvite).toHaveBeenCalledWith(7, {
      email: "new@x.com", role: "employee", store_role_id: 3,
    }));
    expect(await screen.findByText("Invite sent to new@x.com")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("lists the open invites; Invite again resends, Cancel asks first", async () => {
    inviteRows = [waiting];
    sendStoreInvite.mockResolvedValue(waiting);
    cancelStoreInvite.mockResolvedValue(undefined);
    renderPage("/superadmin/stores/7?tab=users");
    expect(await screen.findByText("Invites (1)")).toBeInTheDocument();
    const row = screen.getByText("rosa@x.com").closest("tr")!;
    expect(row).toHaveTextContent("DineroBook");
    await clickRowAction(row, "Invite again");
    await waitFor(() => expect(sendStoreInvite).toHaveBeenCalledWith(7, {
      email: "rosa@x.com", role: "employee", store_role_id: 3,
    }));
    await clickRowAction(row, "Cancel invite");
    const confirm = await screen.findByRole("dialog", { name: "Cancel this invite?" });
    await clickRowAction(confirm, "Cancel invite");
    await waitFor(() => expect(cancelStoreInvite).toHaveBeenCalledWith(7, 21));
  });

  it("shows no invites section while there is none, and no Invite without Users Edit", async () => {
    window.localStorage.setItem("db.identity", JSON.stringify({
      user_id: 5, username: "staffer", full_name: "Platform Staff",
      role: "staff", store_id: null,
      permissions: ["sa_stores.read", "sa_users.read"],
    }));
    renderPage("/superadmin/stores/7?tab=users");
    await screen.findByText("Maria Lopez");
    expect(screen.queryByText(/^Invites \(/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Invite" })).toBeNull();
  });
});

describe("<SuperadminStoreDrill> the store's Admin role", () => {
  // Owner, 2026-12-10: "admin ka bolo ya owner ka role bolo toh woo
  // super admin edit kar sake"; departments Delete off until given.
  it("shows the Admin role on the Roles tab and saves its boxes", async () => {
    saveStoreAdminRole.mockReset().mockResolvedValue({
      ...adminRole,
      held: [...adminRole.held, "departments.delete"],
      changed: ["departments.delete"],
    });
    const user = userEvent.setup();
    renderPage("/superadmin/stores/7?tab=roles");
    const section = await rolesSection();
    const admin = roleRow(section, "Admin");
    // What it opens, read off the boxes the Admin holds.
    expect(admin).toHaveTextContent(resourceLabel("departments"));
    await user.click(within(admin).getByText("Admin"));
    await user.click(within(admin).getByRole("button", { name: "Edit" }));
    const popup = await screen.findByRole("dialog", { name: "Edit the Admin role" });
    const del = within(popup).getByRole("checkbox", {
      name: new RegExp(`^${actionLabel("delete")} — ${resourceLabel("departments")}`),
    });
    expect(del).not.toBeChecked();
    await user.click(del);
    await user.click(within(popup).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saveStoreAdminRole).toHaveBeenCalled());
    const [storeId, grants] = saveStoreAdminRole.mock.calls[0] as [number, string[]];
    expect(storeId).toBe(7);
    expect([...grants].sort()).toEqual([...adminRole.held, "departments.delete"].sort());
  });
});
