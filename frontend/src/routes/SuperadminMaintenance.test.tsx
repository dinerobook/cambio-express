import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminMaintenance from "./SuperadminMaintenance";
import { ToastProvider } from "../components/ui";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { tipText } from "../test/tips";

// The maintenance switch shows a banner to every signed-in person; it
// blocks nothing, and the page says so. Pinned: the page hydrates from
// the server; one button turns it on / off, after a confirm that shows
// the banner (the default sentence when the message is empty), and
// saves at once with the trimmed message; the banner over every page
// is refreshed; a changed message while on has its own Save; a
// refusal shows.

const api = vi.fn();

vi.mock("../lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../lib/api")>();
  return { ...real, api: (...a: unknown[]) => api(...a) };
});

function renderPage(qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter>
          <SuperadminMaintenance />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

type State = { enabled: boolean; message: string };

/** The server: GET answers `get` until a POST lands, then what was
 *  saved (a refetch after a save must not undo it). */
function serve(
  get: () => Promise<State>,
  post?: (body: State) => Promise<State>,
) {
  let saved: State | null = null;
  api.mockImplementation(async (_url: string, opts?: { method?: string; json?: State }) => {
    if (opts?.method === "POST") {
      const out = post ? await post(opts.json!) : opts.json!;
      saved = out;
      return out;
    }
    return saved ?? get();
  });
}

describe("SuperadminMaintenance", () => {
  beforeEach(() => {
    api.mockReset();
    setCurrentIdentity({ ...TEST_ADMIN, role: "superadmin", store_id: null });
  });

  it("hydrates the state and message, and says stores cannot save while it is on", async () => {
    serve(async () => ({ enabled: true, message: "Back at 4 AM" }));
    renderPage();
    expect(await screen.findByText("On: stores cannot save")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Message/)).toHaveValue("Back at 4 AM");
    expect(tipText(screen.getByRole("heading", { level: 1 }))).toMatch(/stores cannot save anything/);
    expect(screen.getByRole("button", { name: "Turn maintenance off" })).toBeInTheDocument();
    // One control: no switch beside a Save button.
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save message" })).not.toBeInTheDocument();
  });

  it("does not fetch for a non-superadmin", () => {
    setCurrentIdentity(TEST_ADMIN);
    serve(async () => ({ enabled: true, message: "" }));
    renderPage();
    expect(api).not.toHaveBeenCalled();
  });

  it("turns it on after a confirm that previews the banner, with the trimmed message", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const spy = vi.spyOn(qc, "invalidateQueries");
    serve(async () => ({ enabled: false, message: "" }));
    renderPage(qc);
    await screen.findByText("Off: everyone works as usual");
    await userEvent.type(screen.getByLabelText(/^Message/), "  Upgrading DB  ");
    await userEvent.click(screen.getByRole("button", { name: "Turn maintenance on" }));
    const dialog = await screen.findByRole("dialog", { name: "Turn maintenance on?" });
    expect(within(dialog).getByText("Upgrading DB")).toBeInTheDocument();
    expect(api).not.toHaveBeenCalledWith("/api/v2/superadmin/maintenance", expect.objectContaining({ method: "POST" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Turn maintenance on" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/v2/superadmin/maintenance", {
      method: "POST", json: { enabled: true, message: "Upgrading DB" },
    }));
    expect(await screen.findByText("Maintenance is on. Stores can look but not save.")).toBeInTheDocument();
    // The banner over every page follows at once.
    expect(spy).toHaveBeenCalledWith({ queryKey: ["maintenance", "status"] });
    expect(await screen.findByText("On: stores cannot save")).toBeInTheDocument();
  });

  it("previews the standard sentence when the message is empty", async () => {
    serve(async () => ({ enabled: false, message: "" }));
    renderPage();
    await screen.findByText("Off: everyone works as usual");
    expect(screen.getByText("The platform is under maintenance.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Turn maintenance on" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("The platform is under maintenance.")).toBeInTheDocument();
  });

  it("turns it off after a confirm", async () => {
    serve(async () => ({ enabled: true, message: "Back soon" }));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Turn maintenance off" }));
    const dialog = await screen.findByRole("dialog", { name: "Turn maintenance off?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Turn maintenance off" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/v2/superadmin/maintenance", {
      method: "POST", json: { enabled: false, message: "Back soon" },
    }));
    expect(await screen.findByText("Maintenance is off. Everyone can save again.")).toBeInTheDocument();
  });

  it("saves a changed message while it is on, keeping it on", async () => {
    serve(async () => ({ enabled: true, message: "Back at 4" }));
    renderPage();
    const box = await screen.findByLabelText(/^Message/);
    await userEvent.clear(box);
    await userEvent.type(box, "Back at 5");
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save message" }));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/api/v2/superadmin/maintenance", {
      method: "POST", json: { enabled: true, message: "Back at 5" },
    }));
    await waitFor(() => expect(screen.queryByText("Unsaved changes")).toBeNull());
  });

  it("shows the server's refusal inside the confirm", async () => {
    serve(
      async () => ({ enabled: false, message: "" }),
      async () => { throw new ApiError(403, "Superadmin only.", null); },
    );
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Turn maintenance on" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Turn maintenance on" }));
    expect(await within(dialog).findByText("Superadmin only.")).toBeInTheDocument();
    expect(screen.getByText("Off: everyone works as usual")).toBeInTheDocument();
  });

  // Saving defaults over an unknown state would turn a live maintenance window off.
  it("shows an ErrorState instead of a default form when loading fails", async () => {
    serve(async () => { throw new ApiError(500, "Server error", null); });
    renderPage();
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Turn maintenance/ })).not.toBeInTheDocument();
  });

  it("reads in Spanish, and toasts the switch in Spanish", async () => {
    serve(async () => ({ enabled: false, message: "" }));
    setLanguage("es");
    renderPage();
    expect(await screen.findByText("Desactivado: todos trabajan como siempre")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Mantenimiento" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saMaint."])).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Activar el mantenimiento" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Activar el mantenimiento" }));
    expect(await screen.findByText("El mantenimiento está activado. Las tiendas pueden ver pero no guardar.")).toBeInTheDocument();
  });
});
