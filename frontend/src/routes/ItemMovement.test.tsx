import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { render } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

import ItemMovement from "./ItemMovement";
import { ToastProvider } from "../components/ui/Toast";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";

function ItemsHere() {
  const { search } = useLocation();
  return <p>Items {search.slice(1)}</p>;
}

/** Item movement with the Items view beside it, so a row's link can
 *  be read back (the query string included). */
function renderMovement(at: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[at]}>
          <Routes>
            <Route path="/store-reports/item-movement" element={<ItemMovement />} />
            <Route path="/transactions/items" element={<ItemsHere />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

// Item movement: shared table, flags items missing from the price
// book, live search and rows per page reach the API.

const body = (over: Record<string, unknown> = {}) => ({
  start: "2026-10-01", end: "2026-10-07",
  rows: [
    { pos_code: "0001", merchandise_code: "1", description: "Coke 20oz", quantity: 12, amount: 30, avg_price: 2.5, in_price_book: true },
    { pos_code: "0002", merchandise_code: "1", description: "", quantity: 1, amount: 4, avg_price: 4, in_price_book: false },
  ],
  total: 60, page: 1, total_pages: 2, total_quantity: 13, total_amount: 34,
  ...over,
});

describe("Item movement", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.removeItem("db.page_size.item-movement");
  });

  it("lists items and flags the ones not in the price book", async () => {
    mockFetch({ "GET /api/v2/posimport/item-movement": { body: body() } });
    renderRoute(<ItemMovement />);
    expect(await screen.findByText("Coke 20oz")).toBeInTheDocument();
    expect(screen.getByText("0002").closest("tr")).toHaveTextContent("not in price book");
    expect(screen.getByText("0001").closest("tr")).not.toHaveTextContent("not in price book");
    expect(screen.getByText("Showing 1–2 of 60")).toBeInTheDocument();
  });

  it("searches as you type and changes rows per page", async () => {
    const calls = mockFetch({ "GET /api/v2/posimport/item-movement": { body: body() } });
    const user = userEvent.setup();
    renderRoute(<ItemMovement />);
    await screen.findByText("Coke 20oz");
    await user.type(screen.getByLabelText("Search"), "co");
    await waitFor(() => expect(calls.at(-1)!.url.searchParams.get("q")).toBe("co"));
    await user.selectOptions(screen.getByLabelText("Rows per page"), "100");
    await waitFor(() => expect(calls.at(-1)!.url.searchParams.get("per_page")).toBe("100"));
  });

  it("says so when the range is empty", async () => {
    mockFetch({ "GET /api/v2/posimport/item-movement": { body: body({ rows: [], total: 0, total_pages: 1 }) } });
    renderRoute(<ItemMovement />);
    expect(await screen.findByText("No movement in this range")).toBeInTheDocument();
  });

  it("opens the Items view on the row's scan code, same dates", async () => {
    mockFetch({ "GET /api/v2/posimport/item-movement": { body: body() } });
    renderMovement("/store-reports/item-movement?start=2026-10-01&end=2026-10-07");
    await screen.findByText("Coke 20oz");
    await userEvent.click(screen.getByRole("button", { name: "See every sale of Coke 20oz" }));
    expect(await screen.findByText("Items q=0001&start=2026-10-01&end=2026-10-07"))
      .toBeInTheDocument();
  });

  it("opens the last 92 days of a longer range (the Items view's cap)", async () => {
    mockFetch({ "GET /api/v2/posimport/item-movement": { body: body() } });
    renderMovement("/store-reports/item-movement?start=2026-01-01&end=2026-12-31");
    await screen.findByText("Coke 20oz");
    await userEvent.click(screen.getByRole("button", { name: "See every sale of Coke 20oz" }));
    expect(await screen.findByText("Items q=0001&start=2026-10-01&end=2026-12-31"))
      .toBeInTheDocument();
  });

  it("does not open rows for someone who cannot read the tickets", async () => {
    signInAs({ without: ["day_close.read"] });
    mockFetch({ "GET /api/v2/posimport/item-movement": { body: body() } });
    renderRoute(<ItemMovement />);
    await screen.findByText("Coke 20oz");
    expect(screen.queryByRole("button", { name: /See every sale/ })).not.toBeInTheDocument();
    signInAs();
  });

  it("checks the range on the page: at most a year", async () => {
    const calls = mockFetch({ "GET /api/v2/posimport/item-movement": { body: body() } });
    renderRoute(<ItemMovement />, { at: "/?start=2024-01-01&end=2026-01-01" });
    expect((await screen.findAllByText("Pick at most 366 days")).length).toBeGreaterThan(0);
    expect(callsTo(calls, "GET /api/v2/posimport/item-movement")).toHaveLength(0);
  });

  it("points an empty range at the store computer and the departments", async () => {
    mockFetch({ "GET /api/v2/posimport/item-movement": { body: body({ rows: [], total: 0, total_pages: 1 }) } });
    renderRoute(<ItemMovement />);
    expect(await screen.findByText(/Account → Devices.*Setup → Departments/)).toBeInTheDocument();
    expect(screen.queryByText(/POS import/)).not.toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    mockFetch({ "GET /api/v2/posimport/item-movement": { body: body() } });
    renderRoute(<ItemMovement />);
    expect(await screen.findByText("no está en la lista de precios")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Movimiento de artículos/ })).toBeInTheDocument();
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent))
      .toEqual(expect.arrayContaining(["Código de barras", "Dólares", "Precio promedio"]));
    expect(englishLeftovers(document.body, ["move.", "posTx."])).toEqual([]);
  });
});
