import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import StoreBookMonth from "./StoreBookMonth";
import type { StoreBookMonth as StoreBookMonthData } from "../api/storebook";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { tipText } from "../test/tips";

// The store daily-book month calendar. Pinned: cents render as
// dollars (KPIs + day cells), month navigation wraps the year and
// lives in the URL, each day links to its sheet, and a failed load
// shows ErrorState with Retry.

const useStoreBookMonth = vi.fn();
const refetch = vi.fn();
let state: { data?: StoreBookMonthData; isLoading: boolean; isError: boolean };

vi.mock("../api/storebook", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/storebook")>();
  return {
    ...real,
    useStoreBookMonth: (y: number, m: number) => {
      useStoreBookMonth(y, m);
      return { ...state, refetch };
    },
  };
});

function LocationProbe() {
  return <p data-testid="loc">{useLocation().search}</p>;
}

function renderPage(url = "/store-book?year=2026&month=12") {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <StoreBookMonth />
      <LocationProbe />
    </MemoryRouter>,
  );
}

describe("StoreBookMonth", () => {
  beforeEach(() => {
    useStoreBookMonth.mockReset();
    refetch.mockReset();
    state = {
      data: {
        year: 2026, month: 12,
        total_sales_cents: 1234567, total_fuel_gallons: 4321, total_fuel_cents: 987650,
        rows: [{
          entry_date: "2026-12-03", sales_cents: 196300, in_cents: 210000, over_short_cents: -2463,
          is_locked: true, deposit_cents: 0, tenders_cents: 0,
        }],
        sales_checks: [
          { entry_date: "2026-12-03", transactions_cents: 1_699_000, register_cents: 1_700_000 },
          // A day with no sheet yet still gets its mark.
          { entry_date: "2026-12-04", transactions_cents: 50_000, register_cents: 50_000 },
        ],
      },
      isLoading: false, isError: false,
    };
  });

  it("jumps to another year with one pick, keeping the month", async () => {
    renderPage();
    await userEvent.selectOptions(screen.getByLabelText("Year"), "2025");
    expect(screen.getByTestId("loc")).toHaveTextContent("year=2025&month=12");
  });

  it("opens this month for an address with no month in it", () => {
    renderPage("/store-book?month=2026-12");
    expect(screen.getByLabelText("Month")).toBeInTheDocument();
    expect(screen.queryByText(/broke on this page/)).not.toBeInTheDocument();
  });

  it("shows the month's totals in dollars", () => {
    renderPage();
    expect(useStoreBookMonth).toHaveBeenLastCalledWith(2026, 12);
    expect(screen.getByText("Total sales").parentElement).toHaveTextContent("$12,345.67");
    expect(screen.getByText("Total fuel").parentElement).toHaveTextContent("$9,876.50");
    expect(screen.getByText("Total gallons").parentElement).toHaveTextContent("4,321");
  });

  it("links each day to its sheet and shows that day's sales", () => {
    renderPage();
    const day = screen.getByRole("link", { name: /2026-12-03/ });
    expect(day).toHaveAttribute("href", "/store-book/day?date=2026-12-03");
    expect(day).toHaveTextContent("$1,963.00");
  });

  // S4 (owner, 2026-12-16): a separate mark, symbol + word, both totals
  // on hover and read out; the over / short pill stays as it is.
  it("marks each day whose transactions match the register's sales", () => {
    renderPage();
    const bad = screen.getByRole("img", {
      name: "Differs: Transactions $16,990.00 · Daily book $17,000.00 · difference $10.00",
    });
    expect(bad).toHaveAttribute("title",
      "Transactions $16,990.00 · Daily book $17,000.00 · difference $10.00");
    expect(screen.getByRole("img", { name: /^Matches: Transactions \$500\.00/ })).toBeInTheDocument();
    expect(screen.getByText("−$24.63")).toBeInTheDocument();
    expect(tipText(screen.getByText(/✓ Matches the register/))).toMatch(/the day's transactions add up/);
  });

  it("has no marks or key when no day can be checked", () => {
    state = { ...state, data: { ...state.data!, sales_checks: [] } };
    renderPage();
    expect(screen.queryByRole("img", { name: /^(Matches|Differs):/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/✓ Matches/)).not.toBeInTheDocument();
  });

  // The day page adds the Lottery day sheet's over / short to its own;
  // the calendar's pill says the same (2026-12-17).
  it("adds the lottery over / short to the day's pill", () => {
    state = {
      ...state,
      data: {
        ...state.data!,
        rows: [{ ...state.data!.rows[0], lottery_over_short_cents: 200 }],
      },
    };
    renderPage();
    expect(screen.getByText("−$22.63")).toBeInTheDocument();
    expect(screen.queryByText("−$24.63")).not.toBeInTheDocument();
  });

  // Owner, 2026-12-24: every day with a sheet shows it, green or red.
  it("shows over, even and short in every day with a sheet", () => {
    const day = state.data!.rows[0];
    state.data!.rows = [
      day,
      { ...day, entry_date: "2026-12-05", over_short_cents: 0 },
      { ...day, entry_date: "2026-12-06", over_short_cents: 500 },
    ];
    renderPage();
    expect(screen.getByText("−$24.63").className).toMatch(/pillShort/);
    expect(screen.getByText("$0.00").className).toMatch(/pillOver/);
    expect(screen.getByText("+$5.00").className).toMatch(/pillOver/);
    expect(screen.getByRole("link", { name: /2026-12-03\. Over\/short for the day: -\$24\.63\./ }))
      .toBeInTheDocument();
  });

  it("keeps the gallons' thousandths", () => {
    state = { ...state, data: { ...state.data!, total_fuel_gallons: 1234.567 } };
    renderPage();
    expect(screen.getByText("Total gallons").parentElement).toHaveTextContent("1,234.567");
  });

  it("shows the page's grey outline while the month loads", () => {
    state = { isLoading: true, isError: false };
    renderPage();
    expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
  });

  it("wraps forward into January of the next year", async () => {
    renderPage();
    await userEvent.click(screen.getByRole("button", { name: "Next month" }));
    expect(screen.getByTestId("loc")).toHaveTextContent("year=2027&month=1");
    expect(useStoreBookMonth).toHaveBeenLastCalledWith(2027, 1);
  });

  it("wraps back into December of the previous year", async () => {
    renderPage("/store-book?year=2026&month=1");
    await userEvent.click(screen.getByRole("button", { name: "Previous month" }));
    expect(useStoreBookMonth).toHaveBeenLastCalledWith(2025, 12);
  });

  it("jumps to a month picked from the select", async () => {
    renderPage();
    await userEvent.selectOptions(screen.getByLabelText("Month"), "March");
    expect(useStoreBookMonth).toHaveBeenLastCalledWith(2026, 3);
  });

  // The register import page and its link here went (owner, 2026-12-16).
  it("has no register import link", () => {
    renderPage();
    expect(screen.queryByRole("link", { name: "Import from register" }))
      .not.toBeInTheDocument();
  });

  it("shows ErrorState with a working Retry", async () => {
    state = { isLoading: false, isError: true };
    renderPage();
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load this month.");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("reads in Spanish", () => {
    setLanguage("es");
    renderPage();
    expect(screen.getByRole("heading", { name: "Libro diario" })).toBeInTheDocument();
    expect(screen.getByText("diciembre de 2026")).toBeInTheDocument();
    expect(screen.getByText("Ventas totales")).toBeInTheDocument();
    expect(screen.getByLabelText("Mes")).toHaveDisplayValue("diciembre");
    expect(screen.getByRole("link", { name: /Abrir el libro diario del 2026-12-03/ })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["sbMonth."])).toEqual([]);
  });
});
