import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AccountActivity from "./AccountActivity";
import { renderRoute } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { openFilters, pickFilter } from "../test/filters";

// "My activity": one person's feed across stores. Store column in
// place of the actor; filters, page and rows-per-page in the query.

const useMyActivity = vi.fn();
vi.mock("../api/account", async (orig) => ({
  ...(await orig<typeof import("../api/account")>()),
  useMyActivity: (...a: unknown[]) => useMyActivity(...a),
}));

function ok(over: Record<string, unknown> = {}) {
  return {
    data: {
      rows: [{
        ts: "2026-10-08T14:00:00", action: "create", target_type: "transfer",
        target_id: "7", target_label: "Transfer #7", summary: "sent $100",
        source: "transfer", store_id: 1, store_name: "Plaza Fiesta",
      }],
      total: 60, page: 1, per_page: 50, total_pages: 2,
      target_filter: "", action_filter: "",
      ...over,
    },
    isLoading: false, isError: false, error: null, refetch: vi.fn(),
  };
}

const args = () => useMyActivity.mock.lastCall![0];

describe("My activity", () => {
  beforeEach(() => {
    useMyActivity.mockReset();
    useMyActivity.mockReturnValue(ok());
    window.localStorage.removeItem("db.page_size.my-activity");
  });

  it("shows where each action happened", () => {
    renderRoute(<AccountActivity />);
    expect(screen.getByRole("columnheader", { name: "Store" })).toBeInTheDocument();
    expect(screen.getByText("Plaza Fiesta")).toBeInTheDocument();
    expect(screen.getByText("Showing 1–1 of 60")).toBeInTheDocument();
  });

  it("drives filters, page and rows per page into the query", async () => {
    const user = userEvent.setup();
    renderRoute(<AccountActivity />, { at: "/?page=2" });
    expect(args()).toEqual({
      q: "", actions: [], target: "", action: "", page: 2, perPage: 50,
    });
    await pickFilter("Target", "batch");
    await waitFor(() => expect(args()).toEqual({
      q: "", actions: [], target: "batch", action: "", page: 1, perPage: 50,
    }));
    await user.selectOptions(screen.getByLabelText("Rows per page"), "25");
    await waitFor(() => expect(args().perPage).toBe(25));
  });

  it("shows the empty state for a new person", () => {
    useMyActivity.mockReturnValue(ok({ rows: [], total: 0, total_pages: 1 }));
    renderRoute(<AccountActivity />);
    expect(screen.getByText("No activity yet")).toBeInTheDocument();
  });
});

describe("My activity in Spanish", () => {
  beforeEach(() => {
    useMyActivity.mockReset();
    // The target label and summary are written by the server.
    useMyActivity.mockReturnValue(ok({ rows: [{ ...ok().data.rows[0], target_label: "Envío #7" }] }));
  });

  it("shows the filters, count and table in Spanish", async () => {
    setLanguage("es");
    renderRoute(<AccountActivity />);
    expect(screen.getByRole("heading", { name: /Mi actividad/ })).toBeInTheDocument();
    expect(screen.getByText("60 eventos")).toBeInTheDocument();
    await openFilters();
    expect(screen.getByLabelText("Objeto")).toHaveDisplayValue("Todos");
    expect(screen.getByRole("option", { name: "Libro diario" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Cambio de estado" })).toBeInTheDocument();
    expect(within(screen.getByRole("table", { hidden: true })).getByText("Crear")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { hidden: true })).getByText("Envío")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["audit."])).toEqual([]);
  });

  it("says one event, not one events", () => {
    setLanguage("es");
    useMyActivity.mockReturnValue(ok({ rows: [], total: 1, total_pages: 1 }));
    renderRoute(<AccountActivity />);
    expect(screen.getByText("1 evento")).toBeInTheDocument();
  });
});
