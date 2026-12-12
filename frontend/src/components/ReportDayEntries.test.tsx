import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { mockFetch } from "../test/fetchMock";
import { renderRoute } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import CheckDeposits from "../routes/reports/CheckDeposits";
import DailyDrops from "../routes/reports/DailyDrops";

// Check deposits (and Daily drops) show one collapsed row per day;
// a day opens to its own entries so it reads line by line against
// the bank statement (owner, 2026-12-12).

function entry(id: number, over: Record<string, unknown> = {}) {
  return {
    id, time: "09:30", store_id: 1, store_name: "Main St",
    note: "", from_hold: false, amount: 100, ...over,
  };
}

const DAYS = [
  {
    date: "2026-12-11", count: 3, amount: 39603.69,
    entries: [
      entry(1, { time: "09:15", note: "Morning run", amount: 12500 }),
      entry(2, { time: "13:40", amount: 27003.69 }),
      entry(3, { time: null, note: "Check #1042", amount: 100, from_hold: true }),
    ],
  },
  {
    date: "2026-12-10", count: 1, amount: 13908.27,
    entries: [entry(4, { time: "10:00", amount: 13908.27 })],
  },
];
const TOTALS = { count: 4, amount: 53511.96, avg_per_day: 26755.98 };

afterEach(() => { setLanguage("en"); });

function serve(rows: unknown[] = DAYS, totals: unknown = TOTALS) {
  return mockFetch({ "GET /api/v2/reports/*": { body: { rows, totals } } });
}

function dayRow(date: string) {
  return screen.getByRole("button", { name: `Show the entries of ${date}` });
}

describe("Check deposits: a day opens to its entries", () => {
  it("starts with every day closed", async () => {
    serve();
    renderRoute(<CheckDeposits />, { path: "/reports/x" });
    await screen.findByRole("table");
    expect(dayRow("12/11/26")).toHaveAttribute("aria-expanded", "false");
    expect(dayRow("12/10/26")).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Morning run")).not.toBeInTheDocument();
  });

  it("opens a day on click, lists each entry with its amount, and closes again", async () => {
    serve();
    renderRoute(<CheckDeposits />, { path: "/reports/x" });
    await screen.findByRole("table");
    await userEvent.click(dayRow("12/11/26"));
    expect(dayRow("12/11/26")).toHaveAttribute("aria-expanded", "true");
    const list = screen.getByText("Morning run").closest("dl") as HTMLElement;
    const amounts = within(list).getAllByRole("definition").map((n) => n.textContent);
    expect(amounts).toEqual(["$12,500.00", "$27,003.69", "$100.00"]);
    expect(within(list).getByText("09:15")).toBeInTheDocument();
    expect(within(list).getByText("No time")).toBeInTheDocument();
    expect(within(list).getByText("From checks on hold")).toBeInTheDocument();
    // One store: its name would only repeat on every line.
    expect(within(list).queryByText("Main St")).not.toBeInTheDocument();

    await userEvent.click(dayRow("12/11/26"));
    expect(dayRow("12/11/26")).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Morning run")).not.toBeInTheDocument();
  });

  it("opens by keyboard and keeps several days open side by side", async () => {
    serve();
    renderRoute(<CheckDeposits />, { path: "/reports/x" });
    await screen.findByRole("table");
    dayRow("12/11/26").focus();
    await userEvent.keyboard("{Enter}");
    await userEvent.click(dayRow("12/10/26"));
    expect(dayRow("12/11/26")).toHaveAttribute("aria-expanded", "true");
    expect(dayRow("12/10/26")).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByText("$13,908.27").length).toBeGreaterThan(1);
  });

  it("names the store on each line when the report covers several stores", async () => {
    serve([{
      date: "2026-12-11", count: 2, amount: 300,
      entries: [entry(1, { store_id: 1, store_name: "Main St", amount: 100 }),
        entry(2, { store_id: 2, store_name: "Oak Ave", amount: 200 })],
    }], { count: 2, amount: 300, avg_per_day: 300 });
    renderRoute(<CheckDeposits />, { path: "/reports/x" });
    await screen.findByRole("table");
    await userEvent.click(dayRow("12/11/26"));
    expect(screen.getByText("Main St")).toBeInTheDocument();
    expect(screen.getByText("Oak Ave")).toBeInTheDocument();
  });

  it("has no day to open in an empty period", async () => {
    serve([], { count: 0, amount: 0, avg_per_day: 0 });
    renderRoute(<CheckDeposits />, { path: "/reports/x" });
    expect(await screen.findByText("No data in this period.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Show the entries/ })).not.toBeInTheDocument();
  });

  it("shows no entries when the report is refused", async () => {
    mockFetch({ "GET /api/v2/reports/*": { status: 403, body: { detail: "Missing report access." } } });
    renderRoute(<CheckDeposits />, { path: "/reports/x" });
    expect(await screen.findByText("Couldn't load report — Missing report access."))
      .toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Show the entries/ })).not.toBeInTheDocument();
  });

  it("reads in Spanish, opened", async () => {
    serve();
    setLanguage("es");
    renderRoute(<CheckDeposits />, { path: "/reports/x" });
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: /^Mostrar las entradas del 1[12]\/1[12]\/26$/ }));
    expect(screen.getByText("De cheques retenidos")).toBeInTheDocument();
    expect(screen.getByText("Sin hora")).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["rep.", "reportName."])).toEqual([]);
  });
});

describe("Daily drops: same day rows", () => {
  it("opens a day to its drops", async () => {
    serve([{ date: "2026-12-11", count: 1, amount: 500,
      entries: [entry(9, { note: "Safe drop", amount: 500 })] }],
    { count: 1, amount: 500, avg_per_day: 500 });
    renderRoute(<DailyDrops />, { path: "/reports/x" });
    await screen.findByRole("table");
    await userEvent.click(dayRow("12/11/26"));
    expect(screen.getByText("Safe drop")).toBeInTheDocument();
  });
});
