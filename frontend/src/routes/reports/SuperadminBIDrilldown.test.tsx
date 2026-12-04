import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SuperadminBIDrilldown from "./SuperadminBIDrilldown";
import pageSource from "./SuperadminBIDrilldown.tsx?raw";
import { setLanguage } from "../../i18n";
import { mockFetch, type MockHandler } from "../../test/fetchMock";
import { renderRoute, signInAs } from "../../test/renderRoute";
import { englishLeftovers } from "../../test/i18n";

// One page draws every platform BI report from the server's
// {rows, totals} answer, through the shared report drilldown every
// store and owner report uses. Pinned: the title is the report
// center's name for the slug (a slug it doesn't know is humanized),
// totals become tiles, rows the kit DataTable with From / To and the
// server's CSV in its tool row, the view switch is the kit
// SegmentedControl, a failed load offers a retry, and the page's own
// words read in Spanish. Field names stay as sent.

vi.mock("react-chartjs-2", () => ({
  Line: () => <div data-testid="chart" />,
  Bar: () => <div data-testid="chart" />,
}));

const downloadCsv = vi.fn();
vi.mock("../../lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../../lib/api")>();
  return { ...real, downloadCsv: (...a: unknown[]) => downloadCsv(...a) };
});

const PLANS = {
  rows: [{ plan: "basic", count: 2 }, { plan: "pro", count: 1 }],
  totals: { count: 3 },
};

function renderAt(slug: string, routes: Record<string, MockHandler>, query = "") {
  const calls = mockFetch(routes);
  renderRoute(<SuperadminBIDrilldown />, {
    path: "/superadmin/reports/:slug", at: `/superadmin/reports/${slug}${query}`,
  });
  return calls;
}

beforeEach(() => {
  signInAs({ role: "superadmin", store_id: null, permissions: [] });
  localStorage.removeItem("dinerobook.bi.view-mode.active-stores-by-plan");
  downloadCsv.mockReset().mockResolvedValue(undefined);
});
afterEach(() => { vi.unstubAllGlobals(); });

describe("SuperadminBIDrilldown", () => {
  it("titles the report by its report center name and draws totals and rows", async () => {
    renderAt("active-stores-by-plan", { "GET /api/v2/superadmin/reports/active-stores-by-plan": { body: PLANS } });
    expect(await screen.findByText("basic")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Active stores by plan" })).toBeInTheDocument();
    expect(screen.getByText("2 rows")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Count" })).toBeInTheDocument();
    expect(screen.getByTestId("chart")).toBeInTheDocument();
  });

  it("renders through the shared report drilldown", async () => {
    const calls = renderAt(
      "active-stores-by-plan", { "GET /api/v2/superadmin/reports/active-stores-by-plan": { body: PLANS } },
      "?from=2026-10-01&to=2026-10-13",
    );
    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(calls[0].url.searchParams.get("from")).toBe("2026-10-01");
    expect(calls[0].url.searchParams.get("to")).toBe("2026-10-13");
    // From / To, the count and Export CSV share the table's tool row.
    const exportBtn = screen.getByRole("button", { name: "Export CSV" });
    const bar = exportBtn.closest(".ds-filter-bar");
    expect(bar).not.toBeNull();
    expect(exportBtn.closest(".ds-filter-bar__end")).not.toBeNull();
    expect(within(bar as HTMLElement).getByText("From")).toBeInTheDocument();
    expect(within(bar as HTMLElement).getByText("2 rows")).toBeInTheDocument();
    // The CSV is the server's file for the same period.
    await userEvent.click(exportBtn);
    await waitFor(() => expect(downloadCsv).toHaveBeenCalledTimes(1));
    expect(downloadCsv).toHaveBeenCalledWith(
      "/api/v2/superadmin/reports/active-stores-by-plan.csv?from=2026-10-01&to=2026-10-13",
      "active-stores-by-plan_2026-10-01_2026-10-13.csv",
    );
    // No second copy of the screen: the page fills the shared frame.
    expect(pageSource).toContain("<ReportDrilldownFrame");
    expect(pageSource).not.toMatch(/<table\b|<th\b|<td\b|aria-pressed/);
  });

  it("switches chart, table and both with the kit segmented control, keeping the tool row", async () => {
    renderAt("active-stores-by-plan", { "GET /api/v2/superadmin/reports/active-stores-by-plan": { body: PLANS } });
    await screen.findByText("basic");
    const view = screen.getByRole("group", { name: "View mode" });
    expect(within(view).getByRole("button", { name: "Both" })).toHaveAttribute("aria-pressed", "true");

    await userEvent.click(within(view).getByRole("button", { name: "Chart" }));
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByTestId("chart")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export CSV" }).closest(".ds-filter-bar")).not.toBeNull();
    expect(screen.getByText("From")).toBeInTheDocument();
    expect(localStorage.getItem("dinerobook.bi.view-mode.active-stores-by-plan")).toBe("chart");

    await userEvent.click(within(view).getByRole("button", { name: "Table" }));
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
  });

  it("humanizes a slug it has no name for", async () => {
    renderAt("new-thing", { "GET /api/v2/superadmin/reports/new-thing": { body: { rows: [], totals: {} } } });
    expect(await screen.findByText("No data in this period.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "New Thing" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "View mode" })).not.toBeInTheDocument();
  });

  it("offers a retry on a failed load", async () => {
    let fail = true;
    renderAt("active-stores-by-plan", {
      "GET /api/v2/superadmin/reports/active-stores-by-plan": () => (fail
        ? { status: 500, body: { detail: "Database unavailable." } }
        : { body: PLANS }),
    });
    expect(await screen.findByText("Couldn't load report — Database unavailable.")).toBeInTheDocument();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("basic")).toBeInTheDocument();
  });

  it("reads in Spanish, field names kept as sent", async () => {
    setLanguage("es");
    renderAt("active-stores-by-plan", { "GET /api/v2/superadmin/reports/active-stores-by-plan": { body: PLANS } });
    expect(await screen.findByText("2 filas")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Exportar CSV" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Vista" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Gráfica" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Count" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["saBI.", "rep."])).toEqual([]);
  });
});
