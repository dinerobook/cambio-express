import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AdminAuditLog from "./AdminAuditLog";
import { renderRoute } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { openFilters, pickFilter } from "../test/filters";

// Store audit log: filters, page and rows-per-page drive the query,
// the shared pager says which rows are showing, and a failed load
// offers a retry.

const useAdminAuditLog = vi.fn();
vi.mock("../api/admin", async (orig) => ({
  ...(await orig<typeof import("../api/admin")>()),
  useAdminAuditLog: (...a: unknown[]) => useAdminAuditLog(...a),
}));

const row = {
  ts: "2026-10-08T14:00:00", user_name: "Rosa", user_role: "employee",
  action: "update", target_type: "transfer", target_id: "41",
  target_label: "Transfer #41", summary: "fee 5 → 6", source: "operator",
};

function ok(over: Record<string, unknown> = {}) {
  return {
    data: {
      rows: [row], total: 120, page: 1, per_page: 50, total_pages: 3,
      store_users: [{ id: 9, label: "Rosa", role: "employee" }],
      target_filter: "", action_filter: "", user_filter: "",
      ...over,
    },
    isLoading: false, isError: false, error: null, refetch: vi.fn(),
  };
}

const args = () => useAdminAuditLog.mock.lastCall!;
/** The filters, the page and the rows per page one request is made of. */
const asked = (filters: object, page: number, perPage: number) =>
  [{ q: "", actions: [], ...filters }, page, perPage];

describe("Admin audit log", () => {
  beforeEach(() => {
    useAdminAuditLog.mockReset();
    useAdminAuditLog.mockReturnValue(ok());
    window.localStorage.removeItem("db.page_size.admin-audit-log");
  });

  it("shows the rows and which of them are on screen", () => {
    renderRoute(<AdminAuditLog />);
    expect(screen.getByText("Rosa")).toBeInTheDocument();
    expect(screen.getByText("Transfer #41")).toBeInTheDocument();
    expect(screen.getByText("Showing 1–1 of 120")).toBeInTheDocument();
    expect(args()).toEqual(asked({ target: "", action: "", user: "" }, 1, 50));
  });

  it("reads filters and page from the URL", () => {
    renderRoute(<AdminAuditLog />, { at: "/?target=batch&user=9&page=2" });
    expect(args()).toEqual(asked({ target: "batch", action: "", user: "9" }, 2, 50));
  });

  it("a filter change returns to page 1", async () => {
    renderRoute(<AdminAuditLog />, { at: "/?page=3" });
    await pickFilter("Action", "lock");
    await waitFor(() => expect(args()).toEqual(asked({ target: "", action: "lock", user: "" }, 1, 50)));
  });

  it("pages forward and changes rows per page", async () => {
    const user = userEvent.setup();
    renderRoute(<AdminAuditLog />);
    await user.click(screen.getByRole("button", { name: /Next/ }));
    await waitFor(() => expect(args()[1]).toBe(2));
    await user.selectOptions(screen.getByLabelText("Rows per page"), "100");
    await waitFor(() => expect(args()).toEqual(asked({ target: "", action: "", user: "" }, 1, 100)));
  });

  it("searches the whole log, in the reader's own words for an action too", async () => {
    setLanguage("es");
    renderRoute(<AdminAuditLog />, { at: "/?page=3" });
    await userEvent.setup().type(screen.getByRole("searchbox"), "creado");
    await waitFor(() => expect(args()[0].q).toBe("creado"));
    expect(args()[0].actions).toContain("created");
    expect(args()[1]).toBe(1);
  });

  it("clears every filter", async () => {
    renderRoute(<AdminAuditLog />, { at: "/?action=lock&target=batch&page=2" });
    await userEvent.setup().click(screen.getByRole("button", { name: "Clear all" }));
    await waitFor(() => expect(args()).toEqual(asked({ target: "", action: "", user: "" }, 1, 50)));
  });

  it("says so when nothing matches", () => {
    useAdminAuditLog.mockReturnValue(ok({ rows: [], total: 0, total_pages: 1 }));
    renderRoute(<AdminAuditLog />);
    expect(screen.getByText("No activity yet")).toBeInTheDocument();
  });

  it("offers a retry when the load fails", async () => {
    const refetch = vi.fn();
    useAdminAuditLog.mockReturnValue({
      data: undefined, isLoading: false, isError: true,
      error: new Error("down"), refetch,
    });
    renderRoute(<AdminAuditLog />);
    await userEvent.setup().click(screen.getByRole("button", { name: /retry/i }));
    expect(refetch).toHaveBeenCalled();
  });
});

describe("Admin audit log in Spanish", () => {
  beforeEach(() => {
    useAdminAuditLog.mockReset();
    // The target label and summary are written by the server.
    useAdminAuditLog.mockReturnValue(ok({ rows: [{ ...row, target_label: "Envío #41" }] }));
  });

  it("shows the title, filters, people and rows in Spanish", async () => {
    setLanguage("es");
    renderRoute(<AdminAuditLog />);
    expect(screen.getByRole("heading", { name: /Registro de auditoría/ })).toBeInTheDocument();
    expect(screen.getByText("120 eventos")).toBeInTheDocument();
    await openFilters();
    expect(screen.getByLabelText("Usuario")).toHaveDisplayValue("Cualquiera");
    expect(screen.getByRole("option", { name: "Rosa (Empleado)" })).toBeInTheDocument();
    expect(within(screen.getByRole("table", { hidden: true })).getByText("Actualizar")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["audit.", "role."])).toEqual([]);
  });

  it("says in Spanish which filter is on, and takes it off", async () => {
    setLanguage("es");
    renderRoute(<AdminAuditLog />, { at: "/?action=lock" });
    await userEvent.click(screen.getByRole("button", { name: "Quitar el filtro: Acción: Cerrar" }));
    await waitFor(() => expect(args()).toEqual(asked({ target: "", action: "", user: "" }, 1, 50)));
  });

  it("an empty filter result says so in Spanish", () => {
    setLanguage("es");
    useAdminAuditLog.mockReturnValue(ok({ rows: [], total: 0, total_pages: 1 }));
    renderRoute(<AdminAuditLog />);
    expect(screen.getByText("Aún no hay actividad")).toBeInTheDocument();
  });
});
