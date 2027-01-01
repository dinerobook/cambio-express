import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import DeveloperFiles from "./DeveloperFiles";
import { callsTo, mockFetch, type MockRequest } from "../test/fetchMock";
import { renderRoute } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { openFilters, pickFilter } from "../test/filters";

// The store's Developer tab: only while a superadmin is signed in as
// the store. It starts on all the files, newest first, the filters
// reach the API, a row opens its file, and anyone not impersonating
// is sent home without a single files request.

const impersonating = {
  store_name: "Luck Stop", features: [], permissions: [],
  impersonation: { by_user_id: 1, by_name: "Platform", read_only: true },
};

const broken = {
  id: 7, filename: "PJR3402603031228513195298.xml", kind: "unknown",
  event_kind: "", business_date: null, received_at: "2026-03-03T18:28:51",
  partly: false, imported: false, reason: "Not well-formed XML.",
  repeat: "", repeat_of_id: null, repeat_of_file: "",
};
const sale = {
  id: 8, filename: "PJR3402603031230003195302.xml", kind: "journal",
  event_kind: "sale", business_date: "2026-03-02",
  received_at: "2026-03-03T18:30:00", partly: false, imported: true, reason: "",
  repeat: "", repeat_of_id: null, repeat_of_file: "",
};

const printed = {
  id: 9, filename: "StoreClose20260302230614.pdf", kind: "pdf",
  event_kind: "", business_date: null, received_at: "2026-03-03T18:31:00",
  partly: false, imported: false, reason: "",
  repeat: "", repeat_of_id: null, repeat_of_file: "",
};

const list = (over: Record<string, unknown> = {}) => ({
  rows: [broken], total: 1, page: 1, total_pages: 1,
  summary: {
    files: 1240, not_imported: 1, different_content: 0,
    last_received_at: "2026-03-03T18:30:00",
  },
  store_id: 1, store_name: "Luck Stop", ...over,
});

describe("Developer tab — the store's files", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.removeItem("db.page_size.developer-files");
  });

  it("starts on all the files, and says why one did not import", async () => {
    const calls = mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": { body: list({ rows: [broken, sale] }) },
    });
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    const row = (await screen.findByText(broken.filename)).closest("tr")!;
    expect(screen.getByText(sale.filename).closest("tr")!).toHaveTextContent("Imported");
    // No filter is on.
    expect(screen.getByRole("button", { name: "Filters" })).toBeInTheDocument();
    expect(row).toHaveTextContent("Not imported");
    expect(row).toHaveTextContent("Not well-formed XML.");
    expect(row).toHaveTextContent("Unreadable");
    expect(screen.getByText("1,240")).toBeInTheDocument();
    expect(screen.getByText(/Luck Stop · Store ID 1/)).toBeInTheDocument();
    const sent = calls.filter((c) => c.url.pathname === "/api/v2/developer/files").at(-1)!;
    expect(sent.url.searchParams.get("status")).toBeNull();
    expect(sent.url.searchParams.get("sort")).toBe("received");
    expect(sent.url.searchParams.get("direction")).toBe("desc");
  });

  it("a PDF is kept, not a file that failed", async () => {
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": { body: list({ rows: [printed] }) },
    });
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    const row = (await screen.findByText(printed.filename)).closest("tr")!;
    expect(row).toHaveTextContent("PDF");
    expect(row).toHaveTextContent("Kept");
    expect(row).not.toHaveTextContent(/imported|Unreadable/i);
  });

  it("a store with no files yet is told where they come from", async () => {
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": {
        body: list({
          rows: [], total: 0,
          summary: {
            files: 0, not_imported: 0, different_content: 0, last_received_at: null,
          },
        }),
      },
    });
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    expect(await screen.findByText("No BOOutBox files yet")).toBeInTheDocument();
    expect(screen.getByText(/once DineroBook Manager is connected/)).toBeInTheDocument();
    expect(screen.queryByText("No files match")).not.toBeInTheDocument();
  });

  it("shows a repeated transaction with other content and links its first file", async () => {
    const repeat = {
      ...sale, id: 9, filename: "PJR-again.xml",
      repeat: "different", repeat_of_id: 8, repeat_of_file: sale.filename,
    };
    const calls = mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": {
        body: list({
          rows: [repeat],
          summary: {
            files: 1240, not_imported: 0, different_content: 1,
            last_received_at: "2026-03-03T18:30:00",
          },
        }),
      },
    });
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    const row = (await screen.findByText("PJR-again.xml")).closest("tr")!;
    expect(within(row).getByText("Same transaction, different content")).toBeInTheDocument();
    const link = within(row).getByRole("link", { name: `Repeats ${sale.filename}` });
    expect(link).toHaveAttribute("href", expect.stringContaining("/developer/files/8"));
    expect(screen.getAllByText("Same transaction, different content").length).toBeGreaterThanOrEqual(2);

    await pickFilter("Status", "different");
    await waitFor(() => {
      const sent = calls.filter((c) => c.url.pathname === "/api/v2/developer/files").at(-1)!;
      expect(sent.url.searchParams.get("status")).toBe("different");
    });
  });

  it("sends the filters and opens a file from its row", async () => {
    const calls = mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": { body: list({ rows: [sale] }) },
    });
    const user = userEvent.setup();
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    await screen.findByText(sale.filename);
    const last = () => calls.filter((c) => c.url.pathname === "/api/v2/developer/files").at(-1)!;

    await pickFilter("Status", "not_imported");
    await waitFor(() => expect(last().url.searchParams.get("status")).toBe("not_imported"));
    await user.click(screen.getByRole("button", { name: /^Remove filter: Status/ }));
    await waitFor(() => expect(last().url.searchParams.get("status")).toBeNull());
    await pickFilter("Type", "movement");
    await waitFor(() => expect(last().url.searchParams.get("kind")).toBe("movement"));
    await user.type(screen.getByLabelText("Search files"), "well-formed");
    await waitFor(() => expect(last().url.searchParams.get("q")).toBe("well-formed"));

    const row = screen.getByText(sale.filename).closest("tr")!;
    expect(row).toHaveTextContent("Sale");
    expect(row).toHaveTextContent("Imported");
    screen.getByRole("button", { name: `Open ${sale.filename}` }).focus();
    await user.keyboard("{Enter}");
    expect(await screen.findByText(/Navigated to \/developer\/files\/8/)).toBeInTheDocument();
  });

  it("sends anyone not impersonating home, asking for no files", async () => {
    const calls = mockFetch({
      "GET /api/v2/auth/session-status": { body: { ...impersonating, impersonation: null } },
      "GET /api/v2/developer/files": { body: list() },
    });
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    expect(await screen.findByText(/Navigated to \/dashboard/)).toBeInTheDocument();
    expect(calls.some((c) => c.url.pathname === "/api/v2/developer/files")).toBe(false);
  });

  it("shows a retry when the files fail to load", async () => {
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": { status: 403, body: { detail: "no" } },
    });
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    expect(await screen.findByText("Could not load the files.")).toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": { body: list({ rows: [broken, sale, printed] }) },
    });
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    await screen.findByText(broken.filename);
    expect(screen.getByRole("heading", { name: /Desarrollador/ })).toBeInTheDocument();
    // A sortable heading carries its arrow (↕ ▲ ▼); compare the words.
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent?.replace(/[↕▲▼]/g, "")))
      .toEqual(expect.arrayContaining(["Archivo", "Tipo", "Día de negocio", "Recibido"]));
    expect(screen.getByText(sale.filename).closest("tr")!).toHaveTextContent("Venta");
    expect(within(await openFilters()).getByLabelText("Estado"))
      .toHaveDisplayValue("Todos los archivos");
    expect(englishLeftovers(document.body, ["dev."])).toEqual([]);
  });

  // ── Delete files ──────────────────────────────────────────

  const locks = {
    can_delete: true, open_day: "2026-03-07", unbooked_dates: ["2026-03-05"],
    start: "", end: "", journal: 0, reports: 0, failed: 0, total: 0,
    blocked_dates: [],
  };
  const preview = (req: MockRequest) => {
    const start = req.url.searchParams.get("start") ?? "";
    const end = req.url.searchParams.get("end") ?? "";
    if (!start) return { body: locks };
    return {
      body: {
        ...locks, start, end, journal: 3, reports: 1, failed: 1, total: 5,
      },
    };
  };
  const deleteButton = (dialog: HTMLElement) =>
    within(dialog).getByRole("button", { name: /^Delete \d+ files?$/ });

  it("deletes the files of a range of booked days after showing the count", async () => {
    const calls = mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": { body: list() },
      "GET /api/v2/developer/files/delete-preview": preview,
      "POST /api/v2/developer/files/delete": {
        body: {
          start: "2026-03-01", end: "2026-03-03", deleted: 5,
          journal: 3, reports: 1, failed: 1,
        },
      },
    });
    const user = userEvent.setup();
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    await user.click(await screen.findByRole("button", { name: "Delete files" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Pick a From and a To day to see what would be deleted."))
      .toBeInTheDocument();
    expect(deleteButton(dialog)).toBeDisabled();

    await user.type(within(dialog).getByLabelText("From"), "2026-03-01");
    await user.type(within(dialog).getByLabelText("To"), "2026-03-03");
    expect(await within(dialog).findByText(
      "These files cannot be brought back. Days in this range can never be booked again from the register.",
    )).toBeInTheDocument();
    expect(within(dialog).getByText("Register events").parentElement).toHaveTextContent("3");
    expect(within(dialog).getByText("Day reports").parentElement).toHaveTextContent("1");
    expect(within(dialog).getByText("Failed files").parentElement).toHaveTextContent("1");

    await user.click(within(dialog).getByRole("button", { name: "Delete 5 files" }));
    await waitFor(() => expect(callsTo(calls, "POST /api/v2/developer/files/delete")).toHaveLength(1));
    expect(callsTo(calls, "POST /api/v2/developer/files/delete")[0].body)
      .toEqual({ start: "2026-03-01", end: "2026-03-03" });
    expect(await screen.findByText("5 files deleted.")).toBeInTheDocument();
  });

  it("refuses a typed day that is not booked, or the open day", async () => {
    const calls = mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": { body: list() },
      "GET /api/v2/developer/files/delete-preview": preview,
    });
    const user = userEvent.setup();
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    await user.click(await screen.findByRole("button", { name: "Delete files" }));
    const dialog = await screen.findByRole("dialog");

    await user.type(within(dialog).getByLabelText("From"), "2026-03-05");
    expect(within(dialog).getByText(/is not booked yet/)).toBeInTheDocument();
    await user.clear(within(dialog).getByLabelText("From"));
    await user.type(within(dialog).getByLabelText("From"), "2026-03-01");
    await user.type(within(dialog).getByLabelText("To"), "2026-03-09");
    expect(within(dialog).getByText(/is not booked yet/)).toBeInTheDocument();
    expect(deleteButton(dialog)).toBeDisabled();
    // Only ranges of booked days are ever counted.
    expect(callsTo(calls, "GET /api/v2/developer/files/delete-preview")
      .every((c) => !c.url.searchParams.get("start"))).toBe(true);
  });

  it("shows the server's locked days inside a range", async () => {
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": { body: list() },
      "GET /api/v2/developer/files/delete-preview": (req: MockRequest) => (
        req.url.searchParams.get("start")
          ? { body: { ...locks, total: 9, journal: 9, blocked_dates: ["2026-03-02"] } }
          : { body: locks }
      ),
    });
    const user = userEvent.setup();
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    await user.click(await screen.findByRole("button", { name: "Delete files" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("From"), "2026-03-01");
    await user.type(within(dialog).getByLabelText("To"), "2026-03-03");
    expect(await within(dialog).findByText(/This range holds days that are not booked yet/))
      .toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Delete 9 files" })).toBeDisabled();
  });

  it("has no Delete files for a login that may not delete", async () => {
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": { body: list() },
      "GET /api/v2/developer/files/delete-preview": { body: { ...locks, can_delete: false } },
    });
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    await screen.findByText(broken.filename);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Delete files" })).toBeNull());
  });

  it("reads the delete dialog in Spanish", async () => {
    setLanguage("es");
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/files": { body: list() },
      "GET /api/v2/developer/files/delete-preview": preview,
    });
    const user = userEvent.setup();
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    await user.click(await screen.findByRole("button", { name: "Borrar archivos" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Desde"), "2026-03-01");
    await user.type(within(dialog).getByLabelText("Hasta"), "2026-03-03");
    expect(await within(dialog).findByText("Eventos de la caja")).toBeInTheDocument();
    expect(englishLeftovers(dialog, ["dev."])).toEqual([]);
  });
});
