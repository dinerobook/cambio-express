import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import DeveloperBoInBox from "./DeveloperBoInBox";
import DeveloperBoInBoxFile from "./DeveloperBoInBoxFile";
import DeveloperFiles from "./DeveloperFiles";
import { setLanguage } from "../i18n";
import { mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { renderRoute } from "../test/renderRoute";

// The BOInBox tab: what a back office wrote for the store's register.
// Same gate as the BOOutBox tab; nothing here is imported or booked.

const impersonating = {
  store_name: "Luck Stop", features: [], permissions: [],
  impersonation: { by_user_id: 1, by_name: "Platform", read_only: true },
};
const ownLogin = { store_name: "Luck Stop", features: [], permissions: [], impersonation: null };

const item = {
  id: 4, filename: "ITT_1.XML", kind: "item", document: "ItemMaintenance",
  size_bytes: 2048, received_at: "2026-03-03T18:30:00",
};
const LIST = "GET /api/v2/developer/boinbox-files";
const list = (rows: unknown[] = [item], files = 12) => ({
  rows, total: rows.length, page: 1, total_pages: 1,
  summary: {
    files, item: files ? 7 : 0, fuel_price: files ? 2 : 0,
    report_request: files ? 3 : 0,
    last_received_at: files ? "2026-03-03T18:30:00" : null,
  },
  store_id: 1, store_name: "Luck Stop",
});
const at = "/developer/files/boinbox";

describe("Developer tab — BOInBox", () => {
  afterEach(() => {
    setLanguage("en");
    vi.unstubAllGlobals();
    window.localStorage.removeItem("db.page_size.developer-boinbox");
  });

  it("lists the files with what each one is, and filters by type", async () => {
    const calls = mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      [LIST]: { body: list() },
    });
    renderRoute(<DeveloperBoInBox />, { path: at });
    const row = (await screen.findByText("ITT_1.XML")).closest("tr")!;
    expect(row).toHaveTextContent("Item changes");
    expect(row).toHaveTextContent("ItemMaintenance");
    expect(row).toHaveTextContent("2,048 bytes (2.0 KB)");
    expect(screen.queryByText("Not imported")).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete files" })).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Type"), "fuel_price");
    await waitFor(() => {
      const last = calls.filter((c) => c.url.pathname.endsWith("/boinbox-files")).at(-1)!;
      expect(last.url.searchParams.get("kind")).toBe("fuel_price");
    });
  });

  it("each tab links the other", async () => {
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      [LIST]: { body: list() },
      "GET /api/v2/developer/files": { status: 500, body: {} },
    });
    const first = renderRoute(<DeveloperBoInBox />, { path: at });
    expect(await screen.findByRole("tab", { name: "BOOutBox" }))
      .toHaveAttribute("href", expect.stringMatching(/\/developer\/files$/));
    expect(screen.getByRole("tab", { name: "BOInBox" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("tab", { name: "BOOutBox" })).not.toHaveAttribute("aria-current");
    first.unmount();
    renderRoute(<DeveloperFiles />, { path: "/developer/files" });
    expect(await screen.findByRole("tab", { name: "BOInBox" }))
      .toHaveAttribute("href", expect.stringContaining(at));
  });

  it("a store that sends none is told where to turn it on", async () => {
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      [LIST]: { body: list([], 0) },
    });
    renderRoute(<DeveloperBoInBox />, { path: at });
    expect(await screen.findByText("No BOInBox files yet")).toBeInTheDocument();
    expect(screen.getByText(/turned on in DineroBook Manager/)).toBeInTheDocument();
  });

  it("the store's own people are sent home without a request", async () => {
    const calls = mockFetch({
      "GET /api/v2/auth/session-status": { body: ownLogin },
      [LIST]: { body: list() },
    });
    renderRoute(<DeveloperBoInBox />, { path: at });
    await waitFor(() => expect(screen.queryByText("BOInBox")).toBeNull());
    expect(calls.some((c) => c.url.pathname.includes("boinbox"))).toBe(false);
  });

  it("opens one file as text", async () => {
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      "GET /api/v2/developer/boinbox-files/4": {
        body: {
          file: item, store_id: 1, store_name: "Luck Stop", size_bytes: 2048,
          xml: "<ItemMaintenance>\r\n</ItemMaintenance>", encoding: "utf-8",
          truncated: false, line_count: 2,
        },
      },
    });
    renderRoute(<DeveloperBoInBoxFile />, { path: `${at}/:id`, at: `${at}/4` });
    expect(await screen.findByRole("heading", { name: "ITT_1.XML" })).toBeInTheDocument();
    expect(screen.getByTestId("developer-xml").children).toHaveLength(2);
    expect(screen.getByRole("link", { name: "Open as text" }))
      .toHaveAttribute("href", "/api/v2/developer/boinbox-files/4/raw");
    expect(screen.getByRole("link", { name: "BOInBox" })).toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch({
      "GET /api/v2/auth/session-status": { body: impersonating },
      [LIST]: { body: list() },
    });
    renderRoute(<DeveloperBoInBox />, { path: at });
    await screen.findByText("ITT_1.XML");
    expect(englishLeftovers(document.body, ["dev.in."])).toEqual([]);
  });
});
