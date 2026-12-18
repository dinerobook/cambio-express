import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import Dashboard from "./Dashboard";
import SuperadminAuditLog from "./SuperadminAuditLog";
import SuperadminBilling from "./SuperadminBilling";
import SuperadminDashboard from "./SuperadminDashboard";
import { StoreFormModal } from "../components/StoreFormModal";
import { callsTo, mockFetch, type MockHandler } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// The platform pages. Each reads platform-wide data, so pin that the
// server's figures render, that a failed load offers a retry, that a
// store login fetches nothing, and the writes here (pause a store's
// retention clock, create / edit a store in its popup) on success
// and refusal.

vi.mock("react-chartjs-2", () => ({
  Line: () => <div data-testid="chart" />,
  Bar: () => <div data-testid="chart" />,
  Doughnut: () => <div data-testid="chart" />,
}));

beforeEach(() => { signInAs({ role: "superadmin", store_id: null, permissions: [] }); });
afterEach(() => { vi.unstubAllGlobals(); });

function failThenServe(body: unknown) {
  const state = { fail: true };
  const handler: MockHandler = () => (state.fail
    ? { status: 500, body: { detail: "Database unavailable." } }
    : { body });
  return { state, handler };
}

describe("SuperadminDashboard", () => {
  const DASH = {
    total_stores: 1500, active_count: 1200, trial_count: 100, paid_count: 1100,
    inactive_count: 300,
  };

  it("shows the five store counts", async () => {
    mockFetch({ "GET /api/v2/superadmin/dashboard": { body: DASH } });
    renderRoute(<SuperadminDashboard />);
    const tile = async (label: string) =>
      (await screen.findByText(label)).parentElement as HTMLElement;
    expect(within(await tile("Total stores")).getByText("1,500")).toBeInTheDocument();
    expect(within(await tile("Stores turned on")).getByText("1,200")).toBeInTheDocument();
    expect(within(await tile("On a trial")).getByText("100")).toBeInTheDocument();
    expect(within(await tile("On a paid plan")).getByText("1,100")).toBeInTheDocument();
    expect(within(await tile("Cancelled")).getByText("300")).toBeInTheDocument();
  });

  it("opens the Stores list narrowed to what each tile counts", async () => {
    mockFetch({ "GET /api/v2/superadmin/dashboard": { body: DASH } });
    renderRoute(<SuperadminDashboard />);
    await screen.findByText("1,500");
    const hrefOf = (label: string) =>
      screen.getByText(label).closest("a")?.getAttribute("href");
    expect(hrefOf("Total stores")).toBe("/superadmin/stores");
    expect(hrefOf("Stores turned on")).toBe("/superadmin/stores?status=on");
    expect(hrefOf("On a trial")).toBe("/superadmin/stores?plan=trial");
    expect(hrefOf("On a paid plan")).toBe("/superadmin/stores?plan=paid");
    expect(hrefOf("Cancelled")).toBe("/superadmin/stores?plan=inactive");
  });

  it("shows no revenue, signups, churn, volume or activity (owner, 2026-12-04)", async () => {
    mockFetch({ "GET /api/v2/superadmin/dashboard": { body: DASH } });
    renderRoute(<SuperadminDashboard />);
    await screen.findByText("1,500");
    for (const gone of [/MRR/, /ARR/, /New \(30d\)/, /Churn/, /volume/i, /Signup/, /Plan breakdown/, /Recent activity/]) {
      expect(screen.queryByText(gone)).toBeNull();
    }
    expect(screen.queryAllByTestId("chart")).toHaveLength(0);
  });

  it("offers a retry on a failed load", async () => {
    const { state, handler } = failThenServe(DASH);
    mockFetch({ "GET /api/v2/superadmin/dashboard": handler });
    renderRoute(<SuperadminDashboard />);
    expect(await screen.findByText("Database unavailable.")).toBeInTheDocument();
    state.fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("1,500")).toBeInTheDocument();
  });

  it("fetches nothing for a store admin", async () => {
    signInAs({ role: "admin" });
    const calls = mockFetch({});
    renderRoute(<SuperadminDashboard />);
    await new Promise((r) => setTimeout(r, 20));
    expect(calls).toHaveLength(0);
  });
});

describe("SuperadminAuditLog", () => {
  const LOG = {
    rows: [{ id: 1, admin_id: 1, admin_name: "root", action: "store.extend_trial",
      target_type: "store", target_id: "7", details: "+14 days", created_at: "2026-10-09T15:00:00" }],
    total: 1, page: 1, total_pages: 1,
  };

  it("lists entries and filters by action as you type", async () => {
    const calls = mockFetch({ "GET /api/v2/superadmin/audit-log": { body: LOG } });
    renderRoute(<SuperadminAuditLog />);
    expect(await screen.findByText("store.extend_trial")).toBeInTheDocument();
    expect(screen.getByText("+14 days")).toBeInTheDocument();
    const box = screen.getByPlaceholderText("Filter by action…");
    await userEvent.type(box, "s");
    await new Promise((r) => setTimeout(r, 450));
    // One character is under the 2-char minimum: no filtered request.
    expect(calls.some((c) => c.url.searchParams.has("action"))).toBe(false);
    await userEvent.type(box, "t");
    // No Enter, no blur: the debounce applies it.
    await vi.waitFor(() => expect(
      calls.some((c) => c.url.searchParams.get("action") === "st"),
    ).toBe(true), { timeout: 2000 });
    expect(box).toHaveFocus();
  });

  it("restores the action filter from the URL", async () => {
    const calls = mockFetch({ "GET /api/v2/superadmin/audit-log": { body: LOG } });
    renderRoute(<SuperadminAuditLog />, { at: "/?action=trial" });
    expect(await screen.findByText("store.extend_trial")).toBeInTheDocument();
    expect(calls[0].url.searchParams.get("action")).toBe("trial");
    expect(screen.getByPlaceholderText("Filter by action…")).toHaveValue("trial");
  });

  it("shows the empty state", async () => {
    mockFetch({ "GET /api/v2/superadmin/audit-log": { body: { ...LOG, rows: [], total: 0 } } });
    renderRoute(<SuperadminAuditLog />);
    expect(await screen.findByText("No audit entries match.")).toBeInTheDocument();
  });

  it("offers a retry on a failed load", async () => {
    const { state, handler } = failThenServe(LOG);
    mockFetch({ "GET /api/v2/superadmin/audit-log": handler });
    renderRoute(<SuperadminAuditLog />);
    expect(await screen.findByText("Database unavailable.")).toBeInTheDocument();
    state.fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("store.extend_trial")).toBeInTheDocument();
  });

  it("refuses a store admin", () => {
    signInAs({ role: "admin" });
    mockFetch({});
    renderRoute(<SuperadminAuditLog />);
    expect(screen.getByText("Superadmin scope required.")).toBeInTheDocument();
  });
});

describe("SuperadminBilling", () => {
  const BILLING = {
    expiring_soon: [{ store_id: 1, name: "Uno", slug: "uno", plan: "trial",
      email: "uno@x.test", trial_ends_at: "2026-10-20" }],
    in_grace: [],
    retention_queue: [{ store_id: 2, name: "Dos", slug: "dos", plan: "inactive",
      email: "", days_left: 40 }],
    recent_cancels: [],
    webhook_stats: { ok: 10, error: 1 },
  };

  it("renders each queue and the empty ones", async () => {
    mockFetch({ "GET /api/v2/superadmin/billing-overview": { body: BILLING } });
    renderRoute(<SuperadminBilling />);
    expect(await screen.findByText("uno · uno@x.test")).toBeInTheDocument();
    expect(screen.getByText("40 days left")).toBeInTheDocument();
    expect(screen.getByText("No stores in grace period.")).toBeInTheDocument();
    expect(screen.getByText("No cancellations in the last 30 days.")).toBeInTheDocument();
  });

  it("pauses a store's retention clock after confirming", async () => {
    const calls = mockFetch({
      "GET /api/v2/superadmin/billing-overview": { body: BILLING },
      "POST /api/v2/superadmin/stores/2/clear-retention": { body: { ok: true } },
    });
    renderRoute(<SuperadminBilling />);
    await userEvent.click(await screen.findByRole("button", { name: "Pause clock" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Clear the retention timer for "Dos"/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Pause clock" }));
    expect(await screen.findByText("Retention timer cleared for Dos.")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/superadmin/stores/2/clear-retention")).toHaveLength(1);
  });

  it("shows a refused pause", async () => {
    mockFetch({
      "GET /api/v2/superadmin/billing-overview": { body: BILLING },
      "POST /api/v2/superadmin/stores/2/clear-retention": { status: 403, body: { detail: "Superadmin only." } },
    });
    renderRoute(<SuperadminBilling />);
    await userEvent.click(await screen.findByRole("button", { name: "Pause clock" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Pause clock" }));
    expect(await screen.findByText("Superadmin only.")).toBeInTheDocument();
  });

  it("previews the purge and shows a failed preview", async () => {
    let fail = false;
    mockFetch({
      "GET /api/v2/superadmin/billing-overview": { body: BILLING },
      "GET /api/v2/superadmin/retention-dry-run": () => (fail
        ? { status: 500, body: { detail: "Purge preview failed." } }
        : { body: { now: "", store_count: 1, total_child_rows: 1234, stores: [{
            store_id: 2, name: "Dos", slug: "dos", canceled_at: "", data_retention_until: "",
            row_count: 1234, row_counts: { transfers: 1234, batches: 0 } }] } }),
    });
    renderRoute(<SuperadminBilling />);
    await userEvent.click(await screen.findByRole("button", { name: "Preview impact" }));
    expect(await screen.findByText("dos · 1,234 rows (transfers: 1234)")).toBeInTheDocument();
    fail = true;
    await userEvent.click(screen.getByRole("button", { name: "Refresh preview" }));
    expect(await screen.findByText("Purge preview failed.")).toBeInTheDocument();
  });

  it("offers a retry on a failed load", async () => {
    mockFetch({ "GET /api/v2/superadmin/billing-overview": { status: 500, body: {} } });
    renderRoute(<SuperadminBilling />);
    expect(await screen.findByText(/went wrong on our side/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});

describe("Dashboard as superadmin", () => {
  it("sends the superadmin to the platform dashboard without asking for a store summary", () => {
    const calls = mockFetch({});
    renderRoute(<Dashboard />);
    expect(screen.getByText("Navigated to /superadmin/dashboard")).toBeInTheDocument();
    expect(callsTo(calls, "GET /api/v2/dashboard/summary")).toHaveLength(0);
  });
});

describe("StoreFormModal (add / edit store popup)", () => {
  function renderAdd(onClose = vi.fn()) {
    renderRoute(<StoreFormModal onClose={onClose} />, { path: "/superadmin/stores" });
    return onClose;
  }
  function renderEdit(onClose = vi.fn()) {
    renderRoute(<StoreFormModal storeId={7} onClose={onClose} />, {
      path: "/superadmin/stores/:id/drill", at: "/superadmin/stores/7/drill",
    });
    return onClose;
  }

  const STORE = {
    store: { id: 7, store_id: 7, name: "Uno", slug: "uno", email: "uno@x.test", phone: "",
      address: "1 Main", plan: "basic", business_type: "cstore", federal_tax_rate: 0.01 },
  };

  // The first Admin's email: the second Email box (the first is the
  // store's own).
  const adminEmail = () => screen.getAllByLabelText(/^Email/).at(-1)!;

  async function fillCreate() {
    await userEvent.type(screen.getByLabelText(/Business name/), "Cambio Tres");
    await userEvent.type(screen.getByLabelText(/URL slug/), "cambio-tres");
    // The store's first Admin: the same five fields as every new login.
    await userEvent.type(screen.getByLabelText(/^Full name/), "Rosa Diaz");
    await userEvent.type(adminEmail(), "rosa@cambio.test");
    await userEvent.type(screen.getByLabelText(/^Password/), "s3cret-pass!");
  }

  it("creates a store with its first login, toasts, closes and opens the new store", async () => {
    const calls = mockFetch({ "POST /api/v2/superadmin/stores": { body: STORE } });
    const onClose = renderAdd();
    expect(screen.getByRole("dialog", { name: "Add store" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create store" })).toBeDisabled();
    await fillCreate();
    await userEvent.click(screen.getByRole("button", { name: "Create store" }));
    expect(await screen.findByText("Navigated to /superadmin/stores/7/drill")).toBeInTheDocument();
    expect(screen.getByText("Store Cambio Tres created.")).toBeInTheDocument();
    expect(onClose).toHaveBeenCalled();
    expect(callsTo(calls, "POST /api/v2/superadmin/stores")[0].body).toMatchObject({
      name: "Cambio Tres", slug: "cambio-tres", plan: "trial",
      admin_name: "Rosa Diaz", admin_email: "rosa@cambio.test",
      admin_phone: "", admin_address: "", admin_password: "s3cret-pass!",
    });
    expect(callsTo(calls, "POST /api/v2/superadmin/stores")[0].body).not.toHaveProperty("admin_username");
    // The first login of a new store is always its Admin: nothing to pick.
    expect(callsTo(calls, "POST /api/v2/superadmin/stores")[0].body).not.toHaveProperty("initial_role");
  });

  it("puts a field-level 409 next to the field", async () => {
    mockFetch({
      "POST /api/v2/superadmin/stores": {
        status: 409, body: { detail: { field: "slug", message: "That slug is taken." } },
      },
    });
    const onClose = renderAdd();
    await fillCreate();
    await userEvent.click(screen.getByRole("button", { name: "Create store" }));
    expect(await screen.findByText("That slug is taken.")).toBeInTheDocument();
    expect(screen.queryByText(/Navigated to/)).not.toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByLabelText(/URL slug/)).toHaveValue("cambio-tres");
  });

  it("puts a refusal of the Admin's email under that box", async () => {
    mockFetch({
      "POST /api/v2/superadmin/stores": {
        status: 409, body: { detail: { field: "admin_email", message: "Another login already uses this email." } },
      },
    });
    renderAdd();
    await fillCreate();
    await userEvent.click(screen.getByRole("button", { name: "Create store" }));
    // The server's admin_email lands under the Admin's Email box.
    expect(await screen.findByText("Another login already uses this email.")).toBeInTheDocument();
    expect(adminEmail()).toHaveAttribute("aria-invalid", "true");
  });

  it("catches a bad email before calling the server", async () => {
    const calls = mockFetch({});
    renderAdd();
    await fillCreate();
    await userEvent.type(screen.getByLabelText("Email"), "not-an-email");
    // Submit the form directly: the browser's own type=email check
    // would stop a click first; the shared validator is the layer
    // that names the field.
    fireEvent.submit(screen.getByRole("button", { name: "Create store" }).closest("form")!);
    expect(await screen.findByText("Enter a valid email address")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/superadmin/stores")).toHaveLength(0);
  });

  it("edits a store: fills in, saves the changed fields, toasts and closes", async () => {
    const calls = mockFetch({
      "GET /api/v2/superadmin/stores/7": { body: STORE },
      "PATCH /api/v2/superadmin/stores/7": { body: STORE },
    });
    const onClose = renderEdit();
    const name = await screen.findByLabelText(/Business name/);
    expect(screen.getByRole("dialog", { name: "Edit store" })).toBeInTheDocument();
    expect(name).toHaveValue("Uno");
    expect(screen.queryByLabelText(/Admin password/)).not.toBeInTheDocument();
    // The plan is changed on the Billing tab (Comp, End comp, Extend
    // trial), never here (audit 2026-12-17 S1).
    expect(screen.queryByLabelText("Plan")).not.toBeInTheDocument();
    await userEvent.clear(name);
    await userEvent.type(name, "Uno Renamed");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Store updated.")).toBeInTheDocument();
    expect(onClose).toHaveBeenCalled();
    const body = callsTo(calls, "PATCH /api/v2/superadmin/stores/7")[0].body;
    expect(body).toMatchObject({ name: "Uno Renamed", slug: "uno", federal_tax_rate: 0.01 });
    expect(body).not.toHaveProperty("plan");
  });

  it("shows a refused edit", async () => {
    mockFetch({
      "GET /api/v2/superadmin/stores/7": { body: STORE },
      "PATCH /api/v2/superadmin/stores/7": { status: 403, body: { detail: "Superadmin only." } },
    });
    renderEdit();
    await screen.findByDisplayValue("Uno");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Superadmin only.")).toBeInTheDocument();
  });

  it("offers a retry when the store fails to load", async () => {
    const { state, handler } = failThenServe(STORE);
    mockFetch({ "GET /api/v2/superadmin/stores/7": handler });
    renderEdit();
    expect(await screen.findByText("Couldn't load the store. Database unavailable.")).toBeInTheDocument();
    state.fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByDisplayValue("Uno")).toBeInTheDocument();
  });
});

describe("platform pages in Spanish", () => {
  beforeEach(() => { setLanguage("es"); });

  it("reads the audit log in Spanish", async () => {
    mockFetch({ "GET /api/v2/superadmin/audit-log": { body: {
      rows: [{ id: 1, admin_id: 1, admin_name: "root", action: "store.extend_trial",
        target_type: "store", target_id: "7", details: "+14 days", created_at: "2026-10-09T15:00:00" }],
      total: 1, page: 1, total_pages: 1,
    } } });
    renderRoute(<SuperadminAuditLog />);
    expect(await screen.findByText("1 registro")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Registro de auditoría" })).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Filtrar por acción…")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saAudit.", "sa."])).toEqual([]);
  });
});

describe("platform pages in Spanish, part 2", () => {
  beforeEach(() => { setLanguage("es"); });

  it("reads billing in Spanish, the purge preview and popup included", async () => {
    mockFetch({
      "GET /api/v2/superadmin/billing-overview": { body: {
        expiring_soon: [{ store_id: 1, name: "Uno", slug: "uno", plan: "trial",
          email: "uno@x.test", trial_ends_at: "2026-10-20" }],
        in_grace: [],
        retention_queue: [{ store_id: 2, name: "Dos", slug: "dos", plan: "inactive", email: "", days_left: 1 }],
        recent_cancels: [{ store_id: 3, name: "Tres", slug: "tres", plan: "basic", email: "", canceled_at: "2026-10-01" }],
        webhook_stats: {},
      } },
      "GET /api/v2/superadmin/retention-dry-run": { body: { now: "", store_count: 1, total_child_rows: 1,
        stores: [{ store_id: 2, name: "Dos", slug: "dos", canceled_at: "", data_retention_until: "",
          row_count: 1, row_counts: { transfers: 1 } }] } },
    });
    renderRoute(<SuperadminBilling />);
    expect(await screen.findByText("Queda 1 día")).toBeInTheDocument();
    expect(screen.getByText("tres · Basic")).toBeInTheDocument();
    expect(screen.getByText("No hay tiendas en período de gracia.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Ver el impacto" }));
    expect(await screen.findByText("Se borraría 1 tienda (1 fila relacionada)")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saBill."])).toEqual([]);
    await userEvent.click(screen.getAllByRole("button", { name: "Pausar el plazo" })[0]);
    const dialog = await screen.findByRole("dialog", { name: "¿Pausar el plazo de retención?" });
    expect(englishLeftovers(dialog, ["saBill."])).toEqual([]);
  });

  it("reads the dashboard in Spanish", async () => {
    mockFetch({ "GET /api/v2/superadmin/dashboard": { body: {
      total_stores: 15, active_count: 12, trial_count: 1, paid_count: 11, inactive_count: 3,
    } } });
    renderRoute(<SuperadminDashboard />);
    expect(await screen.findByText("Tiendas activadas")).toBeInTheDocument();
    expect(screen.getByText("Tiendas en total")).toBeInTheDocument();
    expect(screen.getByText("En un plan de pago")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saDash.", "saStores."])).toEqual([]);
  });

  it("reads the store popup in Spanish, the first Admin's fields too", async () => {
    const calls = mockFetch({ "POST /api/v2/superadmin/stores": { body: { store: { id: 9 } } } });
    renderRoute(<StoreFormModal onClose={vi.fn()} />, { path: "/superadmin/stores" });
    expect(screen.getByRole("dialog", { name: "Agregar tienda" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Gasolinera" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Prueba" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saForm.", "loginFields."])).toEqual([]);
    await userEvent.type(screen.getByLabelText(/Nombre del negocio/), "Cambio Tres");
    await userEvent.type(screen.getByLabelText(/Identificador para la URL/), "cambio-tres");
    await userEvent.type(screen.getByLabelText(/^Nombre completo/), "Rosa Díaz");
    await userEvent.type(screen.getAllByLabelText(/^Correo electrónico/).at(-1)!, "rosa@cambio.test");
    await userEvent.type(screen.getByLabelText(/^Contraseña/), "s3cret-pass!");
    await userEvent.click(screen.getByRole("button", { name: "Crear tienda" }));
    expect(await screen.findByText("Tienda Cambio Tres creada.")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/superadmin/stores")[0].body).toMatchObject({
      admin_name: "Rosa Díaz", admin_email: "rosa@cambio.test",
    });
  });
});
