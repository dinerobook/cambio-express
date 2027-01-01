import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminAnnouncements from "./SuperadminAnnouncements";
import { ApiError } from "../lib/api";
import { setCurrentIdentity } from "../lib/auth";
import { utcToZonedInput } from "../lib/datetime";
import { TEST_ADMIN } from "../test/setup";
import type { AnnouncementRow } from "../api/announcements";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

// Platform banners (and optional email to every opted-in user).
// Pinned: superadmin only; the create body (trimmed message, level,
// how long it shows, broadcast, audience); "Specific stores" with none
// picked is refused client-side; a schedule turns the email off and a
// half-typed or past one is refused; Post can't post twice; the email
// says how many it really reached; toggle flips is_active; delete goes
// through a confirm; refusals show.

const createAnnouncement = vi.fn();
const toggleAnnouncement = vi.fn();
const deleteAnnouncement = vi.fn();
const refetch = vi.fn();
const recipientCount = vi.fn();
let state: {
  data?: { rows: AnnouncementRow[]; total: number };
  isLoading: boolean; isError: boolean; error?: unknown;
};

vi.mock("../api/announcements", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/announcements")>();
  return {
    ...real,
    useAnnouncements: () => ({ ...state, refetch }),
    useAnnouncementRecipientCount: (ids: number[], enabled: boolean) =>
      recipientCount(ids, enabled),
    createAnnouncement: (...a: unknown[]) => createAnnouncement(...a),
    toggleAnnouncement: (...a: unknown[]) => toggleAnnouncement(...a),
    deleteAnnouncement: (...a: unknown[]) => deleteAnnouncement(...a),
  };
});
vi.mock("../api/superadmin", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/superadmin")>();
  return {
    ...real,
    useSuperadminStores: () => ({
      data: {
        rows: [
          { store_id: 4, name: "North", slug: "north", plan: "pro" },
          { store_id: 5, name: "South", slug: "south", plan: "trial" },
        ],
        total: 2,
      },
      isLoading: false, isError: false,
    }),
  };
});

function ann(id: number, message: string, over: Partial<AnnouncementRow> = {}): AnnouncementRow {
  return {
    id, message, level: "info", is_active: true, is_visible: true,
    created_at: "2026-10-01T00:00:00", created_by: 1, expires_at: "",
    starts_at: "", broadcast_requested: false, broadcast_sent_at: "",
    broadcast_sent_count: null, broadcast_recipient_count: null,
    target_store_ids: [], target_store_names: [], ...over,
  };
}

function renderPage(qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <SuperadminAnnouncements />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const rowOf = (msg: string) => screen.getByText(msg).closest("tr")!;

// The form is a popup the header button opens (UI-STANDARDS §2).
async function openForm(label = "+ New announcement") {
  await userEvent.click(screen.getByRole("button", { name: label }));
  return screen.getByRole("dialog");
}

/** A time `hours` from now as the schedule box holds it. */
function boxTime(hours: number): string {
  return utcToZonedInput(new Date(Date.now() + hours * 3_600_000).toISOString());
}

describe("SuperadminAnnouncements", () => {
  beforeEach(() => {
    setCurrentIdentity({ ...TEST_ADMIN, role: "superadmin", store_id: null });
    for (const fn of [createAnnouncement, toggleAnnouncement, deleteAnnouncement]) {
      fn.mockReset();
      fn.mockResolvedValue({});
    }
    refetch.mockReset();
    recipientCount.mockReset();
    recipientCount.mockImplementation((_ids: number[], enabled: boolean) => (
      { data: enabled ? { count: 12 } : undefined }
    ));
    state = {
      data: {
        rows: [
          ann(1, "Maintenance Friday"),
          ann(2, "Old notice", {
            is_active: false, is_visible: false,
            broadcast_requested: true, broadcast_sent_at: "",
            target_store_ids: [4], target_store_names: ["North"],
          }),
        ],
        total: 2,
      },
      isLoading: false, isError: false,
    };
  });

  it("is closed to anyone but a superadmin", () => {
    setCurrentIdentity(TEST_ADMIN);
    renderPage();
    expect(screen.getByText("Superadmin scope required.")).toBeInTheDocument();
  });

  it("lists banners with status, audience and the email's state", () => {
    renderPage();
    const live = rowOf("Maintenance Friday");
    expect(within(live).getByText("Showing now")).toBeInTheDocument();
    expect(within(live).getByText("All stores")).toBeInTheDocument();
    expect(within(live).getByText("Information")).toBeInTheDocument();
    expect(within(live).getByText("Until turned off")).toBeInTheDocument();
    const old = rowOf("Old notice");
    expect(within(old).getByText("Turned off")).toBeInTheDocument();
    expect(within(old).getByText("1 store")).toBeInTheDocument();
    // Asked for long ago and never finished: not "pending" forever.
    expect(within(old).getByText("Not sent")).toBeInTheDocument();
  });

  it("says how many emails really went out", () => {
    const justNow = new Date().toISOString();
    state.data!.rows = [
      ann(3, "Sending one", { broadcast_requested: true, created_at: justNow }),
      ann(4, "Partly sent", {
        broadcast_requested: true, broadcast_sent_at: "2026-10-02T00:00:00",
        broadcast_sent_count: 9, broadcast_recipient_count: 12,
      }),
      ann(5, "All failed", {
        broadcast_requested: true,
        broadcast_sent_count: 0, broadcast_recipient_count: 12,
      }),
      ann(6, "Before counts", {
        broadcast_requested: true, broadcast_sent_at: "2026-10-02T00:00:00",
      }),
    ];
    renderPage();
    expect(within(rowOf("Sending one")).getByText("Sending…")).toBeInTheDocument();
    expect(within(rowOf("Partly sent")).getByText("Sent to 9 of 12")).toBeInTheDocument();
    expect(within(rowOf("All failed")).getByText("Not sent: 0 of 12")).toBeInTheDocument();
    expect(within(rowOf("Before counts")).getByText(/^Sent · /)).toBeInTheDocument();
  });

  it("shows ErrorState with a working Retry", async () => {
    state = { isLoading: false, isError: true, error: new ApiError(500, "List failed", null) };
    renderPage();
    expect(screen.getByRole("alert")).toHaveTextContent("List failed");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("posts a global banner with the form's values, then closes", async () => {
    renderPage();
    await openForm();
    const post = screen.getByRole("button", { name: "Post announcement" });
    expect(post).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Message"), "  Rates updated  ");
    await userEvent.selectOptions(screen.getByLabelText("Kind of message"), "warning");
    await userEvent.selectOptions(screen.getByLabelText("Show for"), "7");
    await userEvent.click(screen.getByRole("checkbox", { name: /Also email/ }));
    // The button says who the email reaches before anything is sent.
    expect(recipientCount).toHaveBeenLastCalledWith([], true);
    await userEvent.click(screen.getByRole("button", { name: "Post and email 12 people" }));
    await waitFor(() => expect(createAnnouncement).toHaveBeenCalledWith({
      message: "Rates updated", level: "warning", expires_days: 7, broadcast: true,
      start_at_iso: "", target_store_ids: [],
    }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("previews the banner as stores will see it", async () => {
    renderPage();
    const dialog = await openForm();
    expect(within(dialog).getByText("Your message shows here.")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText("Message"), "Closed Monday");
    await userEvent.selectOptions(within(dialog).getByLabelText("Kind of message"), "error");
    const preview = within(dialog).getAllByText("Closed Monday")
      .find((el) => el.closest("[role=alert]"));
    expect(preview).toBeTruthy();
  });

  it("posts once however fast Post is clicked", async () => {
    let finish!: () => void;
    createAnnouncement.mockImplementation(() => new Promise<void>((r) => { finish = r; }));
    renderPage();
    await openForm();
    await userEvent.type(screen.getByLabelText("Message"), "Hi");
    const post = screen.getByRole("button", { name: "Post announcement" });
    fireEvent.click(post);
    fireEvent.click(post);
    fireEvent.submit(post.closest("form")!);
    await waitFor(() => expect(createAnnouncement).toHaveBeenCalledTimes(1));
    finish();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(createAnnouncement).toHaveBeenCalledTimes(1);
  });

  it("refreshes the banner over every page after a post", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const spy = vi.spyOn(qc, "invalidateQueries");
    renderPage(qc);
    await openForm();
    await userEvent.type(screen.getByLabelText("Message"), "Hi");
    await userEvent.click(screen.getByRole("button", { name: "Post announcement" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ["announcements", "active"] }));
    expect(spy).toHaveBeenCalledWith({ queryKey: ["announcements", "list"] });
  });

  it("turns the email off with a reason while a start time is set", async () => {
    renderPage();
    await openForm();
    const email = screen.getByRole("checkbox", { name: /Also email/ });
    await userEvent.click(email);
    expect(email).toBeChecked();
    fireEvent.change(screen.getByLabelText("Start later (optional)"), {
      target: { value: boxTime(3) },
    });
    expect(email).toBeDisabled();
    expect(email).not.toBeChecked();
    expect(screen.getByText(/The email goes only with a banner posted now/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Message"), "Later");
    await userEvent.click(screen.getByRole("button", { name: "Post announcement" }));
    await waitFor(() => expect(createAnnouncement).toHaveBeenCalledWith(
      expect.objectContaining({ broadcast: false }),
    ));
    expect(createAnnouncement.mock.calls[0][0].start_at_iso).not.toBe("");
  });

  it("refuses a half-typed start time, without calling the API", async () => {
    renderPage();
    await openForm();
    await userEvent.type(screen.getByLabelText("Message"), "Hi");
    // A browser reads a box with only part of a date as "" and
    // flags it badInput.
    const box = screen.getByLabelText("Start later (optional)") as HTMLInputElement;
    Object.defineProperty(box, "validity", {
      value: { ...box.validity, badInput: true, valid: false },
    });
    await userEvent.click(screen.getByRole("button", { name: "Post announcement" }));
    expect(await screen.findByText("Finish the date and the time, or clear it to post now."))
      .toBeInTheDocument();
    expect(createAnnouncement).not.toHaveBeenCalled();
  });

  it("refuses a start time already past", async () => {
    renderPage();
    await openForm();
    await userEvent.type(screen.getByLabelText("Message"), "Hi");
    fireEvent.change(screen.getByLabelText("Start later (optional)"), {
      target: { value: boxTime(-2) },
    });
    await userEvent.click(screen.getByRole("button", { name: "Post announcement" }));
    expect(await screen.findByText(/That time has passed/)).toBeInTheDocument();
    expect(createAnnouncement).not.toHaveBeenCalled();
  });

  it("refuses 'Specific stores' with none picked, without calling the API", async () => {
    renderPage();
    await openForm();
    await userEvent.type(screen.getByLabelText("Message"), "Hi");
    await userEvent.click(screen.getByRole("radio", { name: "Specific stores" }));
    await userEvent.click(screen.getByRole("button", { name: "Post announcement" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Pick at least one store");
    expect(createAnnouncement).not.toHaveBeenCalled();
  });

  it("targets only the picked stores, and counts their people", async () => {
    renderPage();
    await openForm();
    await userEvent.type(screen.getByLabelText("Message"), "Hi South");
    await userEvent.click(screen.getByRole("radio", { name: "Specific stores" }));
    await userEvent.click(screen.getByRole("checkbox", { name: /South/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /Also email/ }));
    expect(recipientCount).toHaveBeenLastCalledWith([5], true);
    await userEvent.click(screen.getByRole("button", { name: "Post and email 12 people" }));
    await waitFor(() => expect(createAnnouncement).toHaveBeenCalledWith(
      expect.objectContaining({ target_store_ids: [5] }),
    ));
  });

  it("shows a refused post and keeps the message", async () => {
    createAnnouncement.mockRejectedValue(new ApiError(422, "Message too long.", null));
    renderPage();
    await openForm();
    await userEvent.type(screen.getByLabelText("Message"), "Hello");
    await userEvent.click(screen.getByRole("button", { name: "Post announcement" }));
    expect(await screen.findByText("Message too long.")).toBeInTheDocument();
    expect(screen.getByLabelText("Message")).toHaveValue("Hello");
  });

  it("toggles a banner to the opposite state", async () => {
    renderPage();
    await userEvent.click(within(rowOf("Old notice")).getByRole("button", { name: "Turn on" }));
    await waitFor(() => expect(toggleAnnouncement).toHaveBeenCalledWith(2, true));
  });

  it("deletes only after the confirm", async () => {
    renderPage();
    await userEvent.click(within(rowOf("Maintenance Friday")).getByRole("button", { name: "Delete" }));
    expect(deleteAnnouncement).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteAnnouncement).toHaveBeenCalledWith(1));
  });

  // A refused delete keeps the dialog open, so the refusal must show inside it.
  it("shows a refused delete inside the still-open dialog", async () => {
    deleteAnnouncement.mockRejectedValue(new ApiError(409, "Broadcast in progress.", null));
    renderPage();
    await userEvent.click(within(rowOf("Maintenance Friday")).getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteAnnouncement).toHaveBeenCalled());
    expect(await within(screen.getByRole("dialog")).findByText("Broadcast in progress."))
      .toBeInTheDocument();
  });

  it("Cancel closes the popup and posts nothing", async () => {
    renderPage();
    const dialog = await openForm();
    await userEvent.type(within(dialog).getByLabelText("Message"), "Rates updated");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(createAnnouncement).not.toHaveBeenCalled();
  });

  it("reads in Spanish: the form, store picker and history", async () => {
    state.data!.rows.push(ann(3, "Odd level", { level: "critical" }));
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: "Anuncios" })).toBeInTheDocument();
    expect(within(rowOf("Maintenance Friday")).getByText("Visible ahora")).toBeInTheDocument();
    expect(within(rowOf("Maintenance Friday")).getByText("Información")).toBeInTheDocument();
    expect(within(rowOf("Maintenance Friday")).getByText("Todas las tiendas")).toBeInTheDocument();
    const old = rowOf("Old notice");
    expect(within(old).getByText("Apagado")).toBeInTheDocument();
    expect(within(old).getByText("1 tienda")).toBeInTheDocument();
    expect(within(old).getByText("No enviado")).toBeInTheDocument();
    // A level the SPA doesn't list shows as sent.
    expect(within(rowOf("Odd level")).getByText("critical")).toBeInTheDocument();
    await openForm("+ Nuevo anuncio");
    await userEvent.click(screen.getByRole("radio", { name: "Tiendas específicas" }));
    expect(screen.getByRole("checkbox", { name: /South Prueba/ })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saAnn."])).toEqual([]);
    await userEvent.type(screen.getByLabelText("Mensaje"), "Hola");
    await userEvent.click(screen.getByRole("button", { name: "Publicar anuncio" }));
    expect(await screen.findByText("Elija al menos una tienda o cambie a Todas las tiendas.")).toBeInTheDocument();
  });
});

describe("SuperadminAnnouncements as platform staff", () => {
  beforeEach(() => {
    setCurrentIdentity({
      ...TEST_ADMIN, role: "staff", store_id: null,
      permissions: ["sa_announcements.read", "sa_announcements.create", "sa_announcements.update"],
    });
    recipientCount.mockReset();
    recipientCount.mockReturnValue({ data: undefined });
    state = {
      data: { rows: [ann(1, "Maintenance Friday")], total: 1 },
      isLoading: false, isError: false,
    };
  });

  it("posts and toggles, without the email or delete", async () => {
    renderPage();
    await openForm();
    expect(screen.getByRole("button", { name: "Post announcement" })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /Also email/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    const row = rowOf("Maintenance Friday");
    expect(within(row).getByRole("button", { name: "Turn off" })).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });
});
