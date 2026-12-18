import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminBilling from "./SuperadminBilling";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Platform → Billing → Overview. Pinned: every list (the lapsed
// trials and the stores whose data is kept included), a row opens
// its store, each action asks first and refreshes every platform
// view, a refusal stays in the question, the clean-up preview in
// plain words, and the page in Spanish.

beforeEach(() => { signInAs({ role: "superadmin", store_id: null, permissions: [] }); });
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

const BILLING = {
  expiring_soon: [{ store_id: 1, name: "Uno", slug: "uno", plan: "trial",
    email: "uno@x.test", trial_ends_at: "2026-10-20T05:00:00" }],
  in_grace: [],
  trial_ended: [{ store_id: 4, name: "Cuatro", slug: "cuatro", plan: "trial", email: "",
    trial_ends_at: "2026-09-01T05:00:00", grace_ends_at: "2026-09-05T05:00:00" }],
  retention_queue: [{ store_id: 2, name: "Dos", slug: "dos", plan: "inactive",
    email: "", data_retention_until: "2027-03-01T00:00:00", days_left: 40 }],
  data_kept: [{ store_id: 5, name: "Cinco", slug: "cinco", plan: "inactive", email: "",
    canceled_at: "2026-08-01T00:00:00" }],
  recent_cancels: [
    { store_id: 2, name: "Dos", slug: "dos", plan: "inactive", email: "",
      canceled_at: "2026-10-01T15:00:00", data_retention_until: "2027-03-01T00:00:00" },
    { store_id: 6, name: "Seis", slug: "seis", plan: "inactive", email: "",
      canceled_at: "2026-10-02T15:00:00", data_retention_until: null },
  ],
  webhook_stats: { ok: 10, processing_err: 1 },
  retention_days: 180,
};

const DRY_RUN = {
  now: "", store_count: 1, total_child_rows: 1234,
  stores: [{ store_id: 2, name: "Dos", slug: "dos", canceled_at: "",
    data_retention_until: "2026-10-01T00:00:00", row_count: 1234,
    row_counts: { DailyReport: 1200, Transfer: 34, Batch: 0 } }],
};

const card = (title: string) =>
  screen.getByRole("heading", { name: title }).closest("section") as HTMLElement;

describe("SuperadminBilling", () => {
  it("lists every queue, the ended trials and the kept stores among them", async () => {
    mockFetch({ "GET /api/v2/superadmin/billing-overview": { body: BILLING } });
    renderRoute(<SuperadminBilling />);
    expect(await screen.findByText("uno · uno@x.test")).toBeInTheDocument();
    expect(screen.getByText("40 days left")).toBeInTheDocument();
    expect(screen.getByText("No stores in grace period.")).toBeInTheDocument();
    // B3: a lapsed trial has its own list and tile.
    const ended = card("Trial ended");
    expect(within(ended).getByRole("link", { name: "Cuatro" })).toBeInTheDocument();
    expect(within(ended).getByText(/^Ended \w+ \d+, 2026$/)).toBeInTheDocument();
    // B4: a kept store is listed with a way to start the clock again.
    const kept = card("Data kept");
    expect(within(kept).getByRole("link", { name: "Cinco" })).toBeInTheDocument();
    expect(within(kept).getByRole("button", { name: "Start deletion clock" })).toBeInTheDocument();
    // Recent cancellations say when, and what happens to the data.
    const cancels = card("Cancelled in the last 30 days");
    expect(within(cancels).getAllByText(/^Cancelled \w+ \d+, 2026$/)).toHaveLength(2);
    expect(within(cancels).getByText(/^Deleted \w+ \d+, 2027$/)).toBeInTheDocument();
    expect(within(cancels).getByText("Data kept")).toBeInTheDocument();
    expect(within(cancels).queryByText("Inactive")).toBeNull();
    // Webhook statuses in words, never the stored slug.
    expect(screen.getByText("Handled")).toBeInTheDocument();
    expect(screen.getByText("Could not be handled")).toBeInTheDocument();
    expect(screen.queryByText("processing_err")).toBeNull();
  });

  it("opens the store's page from its row", async () => {
    mockFetch({ "GET /api/v2/superadmin/billing-overview": { body: BILLING } });
    renderRoute(<SuperadminBilling />);
    await screen.findByText("uno · uno@x.test");
    await userEvent.click(within(card("Trial ended")).getByRole("link", { name: "Cuatro" }));
    expect(await screen.findByText("Navigated to /superadmin/stores/4/drill")).toBeInTheDocument();
  });

  it("adds 14 days to an ended trial after asking, then refreshes the overview", async () => {
    const calls = mockFetch({
      "GET /api/v2/superadmin/billing-overview": { body: BILLING },
      "POST /api/v2/superadmin/stores/4/extend-trial": { body: {
        ok: true, plan: "trial", trial_ends_at: "2027-01-01T05:00:00",
        grace_ends_at: "2027-01-05T05:00:00", trial_status: "active" } },
    });
    renderRoute(<SuperadminBilling />);
    await screen.findByText("uno · uno@x.test");
    await userEvent.click(within(card("Trial ended")).getByRole("button", { name: "Add 14 days" }));
    const dialog = await screen.findByRole("dialog", { name: "Add 14 days to the trial?" });
    expect(within(dialog).getByText(/Cuatro gets 14 more days/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Add 14 days" }));
    expect(await screen.findByText(/^Cuatro: the trial now ends \w+ \d+, 20\d\d\.$/)).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/superadmin/stores/4/extend-trial")[0].body).toEqual({ days: 14 });
    await vi.waitFor(() =>
      expect(callsTo(calls, "GET /api/v2/superadmin/billing-overview").length).toBeGreaterThan(1));
  });

  it("keeps a store's data after asking", async () => {
    const calls = mockFetch({
      "GET /api/v2/superadmin/billing-overview": { body: BILLING },
      "POST /api/v2/superadmin/stores/2/clear-retention": { body: { ok: true } },
    });
    renderRoute(<SuperadminBilling />);
    await screen.findByText("uno · uno@x.test");
    await userEvent.click(within(card("Data to be deleted")).getByRole("button", { name: "Keep this store's data" }));
    const dialog = await screen.findByRole("dialog", { name: "Keep this store's data?" });
    expect(within(dialog).getByText(/Dos's data will not be deleted/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Keep this store's data" }));
    expect(await screen.findByText("Dos's data will be kept.")).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/superadmin/stores/2/clear-retention")).toHaveLength(1);
  });

  it("shows a refusal inside the question and keeps it open", async () => {
    mockFetch({
      "GET /api/v2/superadmin/billing-overview": { body: BILLING },
      "POST /api/v2/superadmin/stores/2/clear-retention": { status: 403, body: { detail: "Superadmin only." } },
    });
    renderRoute(<SuperadminBilling />);
    await screen.findByText("uno · uno@x.test");
    await userEvent.click(within(card("Data to be deleted")).getByRole("button", { name: "Keep this store's data" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Keep this store's data" }));
    expect(await within(dialog).findByText("Superadmin only.")).toBeInTheDocument();
  });

  it("starts the deletion clock again after a danger question", async () => {
    const calls = mockFetch({
      "GET /api/v2/superadmin/billing-overview": { body: BILLING },
      "POST /api/v2/superadmin/stores/5/restart-retention": { body: {
        ok: true, data_retention_until: "2027-06-15T00:00:00" } },
    });
    renderRoute(<SuperadminBilling />);
    await screen.findByText("uno · uno@x.test");
    await userEvent.click(within(card("Data kept")).getByRole("button", { name: "Start deletion clock" }));
    const dialog = await screen.findByRole("dialog", { name: "Start the deletion clock?" });
    expect(within(dialog).getByText(
      "Cinco's data will be deleted 180 days from today unless the store subscribes again.",
    )).toBeInTheDocument();
    const confirm = within(dialog).getByRole("button", { name: "Start deletion clock" });
    expect(confirm.className).toMatch(/danger/);
    await userEvent.click(confirm);
    expect(await screen.findByText(/^Cinco's data will be deleted on \w+ \d+, 2027\.$/)).toBeInTheDocument();
    expect(callsTo(calls, "POST /api/v2/superadmin/stores/5/restart-retention")).toHaveLength(1);
  });

  it("previews the clean-up in plain words, the tables folded away", async () => {
    let fail = false;
    mockFetch({
      "GET /api/v2/superadmin/billing-overview": { body: BILLING },
      "GET /api/v2/superadmin/retention-dry-run": () => (fail
        ? { status: 500, body: { detail: "Purge preview failed." } }
        : { body: DRY_RUN }),
    });
    renderRoute(<SuperadminBilling />);
    await screen.findByText("uno · uno@x.test");
    expect(screen.queryByText(/purge_expired_stores/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Show what would be deleted" }));
    expect(await screen.findByText("1 store will be deleted at the next clean-up")).toBeInTheDocument();
    expect(screen.getByText(/^Deletion date \w+ \d+, 2026 · 1,234 records$/)).toBeInTheDocument();
    // Per-table counts sit behind "Records by table", in words.
    const fold = screen.getByText("Records by table").closest("details")!;
    expect(fold).not.toHaveAttribute("open");
    expect(within(fold).getByText("Daily report")).toBeInTheDocument();
    expect(within(fold).getByText("1,200")).toBeInTheDocument();
    expect(within(fold).queryByText("Batch")).toBeNull();
    fail = true;
    await userEvent.click(screen.getByRole("button", { name: "Check again" }));
    expect(await screen.findByText("Purge preview failed.")).toBeInTheDocument();
  });

  it("offers a retry on a failed load", async () => {
    mockFetch({ "GET /api/v2/superadmin/billing-overview": { status: 500, body: {} } });
    renderRoute(<SuperadminBilling />);
    expect(await screen.findByText(/went wrong on our side/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("hides the actions from a staff login without their rights", async () => {
    signInAs({ role: "staff", store_id: null, permissions: ["sa_billing.read"] });
    mockFetch({ "GET /api/v2/superadmin/billing-overview": { body: BILLING } });
    renderRoute(<SuperadminBilling />);
    await screen.findByText("uno · uno@x.test");
    expect(screen.queryByRole("button", { name: "Add 14 days" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Keep this store's data" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Start deletion clock" })).toBeNull();
    // No store page either: the name is plain text, not a link.
    expect(screen.queryByRole("link", { name: "Cuatro" })).toBeNull();
    expect(screen.getByText("Cuatro")).toBeInTheDocument();
  });
});

describe("SuperadminBilling in Spanish", () => {
  beforeEach(() => { setLanguage("es"); });

  it("reads the overview, the preview and the questions in Spanish", async () => {
    mockFetch({
      "GET /api/v2/superadmin/billing-overview": { body: { ...BILLING,
        retention_queue: [{ ...BILLING.retention_queue[0], days_left: 1 }] } },
      "GET /api/v2/superadmin/retention-dry-run": { body: DRY_RUN },
    });
    renderRoute(<SuperadminBilling />);
    expect(await screen.findByText("Queda 1 día")).toBeInTheDocument();
    expect(screen.getByText("No hay tiendas en período de gracia.")).toBeInTheDocument();
    expect(screen.getByText("Atendidos")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Mostrar lo que se borraría" }));
    expect(await screen.findByText("Se borrará 1 tienda en la próxima limpieza")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saBill."])).toEqual([]);
    await userEvent.click(screen.getAllByRole("button", { name: "Guardar los datos de esta tienda" })[0]);
    const dialog = await screen.findByRole("dialog", { name: "¿Guardar los datos de esta tienda?" });
    expect(englishLeftovers(dialog, ["saBill."])).toEqual([]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancelar" }));
    await userEvent.click(screen.getByRole("button", { name: "Poner en marcha el plazo" }));
    const restart = await screen.findByRole("dialog", { name: "¿Poner en marcha el plazo de borrado?" });
    expect(within(restart).getByText(/dentro de 180 días/)).toBeInTheDocument();
  });
});
