import type { ComponentType } from "react";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { mockFetch, type MockHandler } from "../../test/fetchMock";
import { renderRoute, signInAs } from "../../test/renderRoute";
import { setLanguage } from "../../i18n";
import { englishLeftovers } from "../../test/i18n";

// Every drill-down report page under routes/reports/ is a thin
// config over components/ReportDrilldown. One table-driven test
// renders each with data, with no rows, and with a failed load, so a
// column renderer that throws on a real row (or a page that drops
// the shared states) fails here. New report pages are picked up
// automatically through the glob.

const modules = import.meta.glob<{ default: ComponentType }>(
  ["./*.tsx", "!./*.test.tsx"],
  { eager: true },
);
const PAGES = Object.entries(modules).map(([file, mod]) => ({
  name: file.replace("./", "").replace(".tsx", ""),
  Page: mod.default,
}));

// One row carrying every field any page reads, so each column has
// something real to format.
const ROW = {
  label: "Zeta line", company: "Zeta line", country: "Zeta line",
  customer: "Zeta line", employee: "Zeta line", recipient: "Zeta line",
  recipient_name: "Zeta line", sender_name: "Zeta line", service_type: "Zeta line",
  status: "Zeta line", status_notes: "Zeta line", target: "Zeta line",
  match: "Zeta line", bucket: "Zeta line", cashier: "Zeta line",
  account: "1234", phone: "+15125550100", confirm: "ABC123",
  amount: 1234.5, avg: 10, count: 3, customers: 2, fee: 5, fees: 15,
  recovered: 1, sent: 1000, signed: -20, tax: 1.5, txns: 3, pct: 25,
  current: 10, prior: 8, delta: 2, is_money: true, is_active: true,
  date: "2026-10-09", send_date: "2026-10-09", first_logged: "2026-10-01",
  last_logged: "2026-10-09", last: "2026-10-09", note: "note",
};
const TOTALS = {
  amount: 1234.5, avg_per_day: 10, canceled: 1, count: 3, customers: 2,
  employees: 1, expenses: 100, fees: 15, inflow: 2000, outflow: 500,
  net_gl: 1500, net_income: 400, new_count: 1, returning_count: 2,
  ratio: 0.1, recovered: 1, rejected: 0, revenue: 500, rules: 2, sent: 1000,
  tax: 1.5, current_label: "Oct 2026", prior_label: "Sep 2026",
};

const downloadCsv = vi.fn();
vi.mock("../../lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../../lib/api")>();
  return { ...real, downloadCsv: (...a: unknown[]) => downloadCsv(...a) };
});

function reports(handler: MockHandler) {
  return mockFetch({ "GET /api/v2/reports/*": handler });
}

beforeEach(() => { downloadCsv.mockReset().mockResolvedValue(undefined); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("report drill-down pages", () => {
  it("finds all 21 pages", () => {
    expect(PAGES).toHaveLength(21);
  });

  it("shows the change as the percent the server worked out", async () => {
    // 8 to 10 is 25%; it read "2500.0%".
    reports({ body: { rows: [ROW], totals: TOTALS } });
    const { Page } = PAGES.find((p) => p.name === "PeriodComparison")!;
    renderRoute(<Page />, { path: "/reports/x" });
    expect(await screen.findByText("25.0%")).toBeInTheDocument();
  });

  it("counts the countries instead of an empty figure", async () => {
    reports({ body: { rows: [ROW, { ...ROW, country: "Peru" }], totals: TOTALS } });
    const { Page } = PAGES.find((p) => p.name === "ByDestinationCountry")!;
    renderRoute(<Page />, { path: "/reports/x" });
    await screen.findByRole("table");
    expect(screen.getByText("Country count").parentElement).toHaveTextContent(/Country count\s*2$/);
  });

  describe.each(PAGES)("$name", ({ Page }) => {
    it("renders the server's rows and KPIs for the signed-in store", async () => {
      const calls = reports({ body: { rows: [ROW], totals: TOTALS } });
      renderRoute(<Page />, { path: "/reports/x", at: "/reports/x?from=2026-10-01&to=2026-10-13" });
      const table = await screen.findByRole("table");
      // Header + the one row (a day row that opens is a button).
      expect(table.querySelectorAll("tr")).toHaveLength(2);
      expect(screen.getByText(/^1 /)).toBeInTheDocument();
      const url = calls[0].url;
      expect(url.searchParams.get("from")).toBe("2026-10-01");
      expect(url.searchParams.get("to")).toBe("2026-10-13");
      expect(url.searchParams.get("store_ids")).toBe("1");
    });

    it("puts the dates, the count and the server's CSV in the table's tool row", async () => {
      reports({ body: { rows: [ROW], totals: TOTALS } });
      renderRoute(<Page />, { path: "/reports/x", at: "/reports/x?from=2026-10-01&to=2026-10-13" });
      await screen.findByRole("table");
      const exportBtn = screen.getByRole("button", { name: "Export CSV" });
      const bar = exportBtn.closest("[data-filter-bar]") as HTMLElement;
      expect(bar).not.toBeNull();
      expect(within(bar).getByRole("button", { name: "Dates: Oct 1, 2026 – Oct 13, 2026" }))
        .toBeInTheDocument();
      expect(within(bar).getByText(/^1 /)).toBeInTheDocument();
      await userEvent.click(exportBtn);
      await waitFor(() => expect(downloadCsv).toHaveBeenCalledTimes(1));
      const [href, filename] = downloadCsv.mock.calls[0] as [string, string];
      const url = new URL(href, "http://x");
      expect(url.pathname).toMatch(/^\/api\/v2\/reports\/[a-z-]+\.csv$/);
      expect(url.searchParams.get("from")).toBe("2026-10-01");
      expect(url.searchParams.get("to")).toBe("2026-10-13");
      expect(url.searchParams.get("store_ids")).toBe("1");
      expect(filename).toMatch(/_2026-10-01_2026-10-13\.csv$/);
    });

    it("reads in Spanish: title, KPIs, columns, count and buttons", async () => {
      reports({ body: { rows: [ROW], totals: TOTALS } });
      setLanguage("es");
      renderRoute(<Page />, { path: "/reports/x" });
      await screen.findByRole("table");
      expect(screen.getByRole("button", { name: "Exportar CSV" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /^Fechas/ })).toBeInTheDocument();
      expect(englishLeftovers(document.body, ["rep.", "reportName."])).toEqual([]);
    });

    it("says an empty period and a failed load in Spanish", async () => {
      reports({ status: 500, body: { detail: "Servidor caído." } });
      setLanguage("es");
      renderRoute(<Page />, { path: "/reports/x" });
      expect(await screen.findByText("No se pudo cargar el reporte: Servidor caído."))
        .toBeInTheDocument();
    });

    it("shows the empty state for a period with no rows", async () => {
      reports({ body: { rows: [], totals: {} } });
      renderRoute(<Page />, { path: "/reports/x" });
      expect(await screen.findByText("No data in this period")).toBeInTheDocument();
      expect(screen.queryByRole("table")).not.toBeInTheDocument();
    });

    it("shows the server's error with a retry that reloads", async () => {
      let fail = true;
      reports(() => (fail
        ? { status: 403, body: { detail: "Missing report access." } }
        : { body: { rows: [ROW], totals: TOTALS } }));
      renderRoute(<Page />, { path: "/reports/x" });
      expect(await screen.findByText("Couldn't load report — Missing report access."))
        .toBeInTheDocument();
      fail = false;
      await userEvent.click(screen.getByRole("button", { name: "Retry" }));
      expect(await screen.findByRole("table")).toBeInTheDocument();
    });
  });

  it("asks a person with no store to sign in to one, without fetching", async () => {
    signInAs({ role: "superadmin", store_id: null });
    const calls = reports({ body: { rows: [], totals: {} } });
    const Page = PAGES[0].Page;
    renderRoute(<Page />, { path: "/reports/x" });
    expect(screen.getByText("Sign in to a store to see this report")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 20));
    expect(calls).toHaveLength(0);
  });
});
