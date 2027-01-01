import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import PriceBook from "../routes/PriceBook";
import { PriceChecksTab } from "./PriceChecksTab";
import type { StockList } from "../api/catalog";
import { callsTo, mockFetch } from "../test/fetchMock";
import { renderRoute, signInAs } from "../test/renderRoute";
import { openFilters } from "../test/filters";

// Price book → Stock and Prices to check (owner, 2026-12-25).

const API = "/api/v2/catalog";
const ROW: StockList["rows"][number] = {
  item_id: 9, pos_code: "012345678905", name: "Cola 12oz",
  department_name: "Drinks", stock_min: 12, is_low: true, on_hand: 8,
  counted: 40, counted_at: "2026-12-20T18:00:00", counted_by: "Sara",
  received: 24, sold: 56, value: 6.8,
};
const LIST: StockList = {
  rows: [ROW, { ...ROW, item_id: 10, name: "Chips", is_low: true, on_hand: -2, value: 0 }],
  total: 2, page: 1, total_pages: 1, low_count: 2, total_value: 6.8,
  sales_through: "2026-12-24",
};
const EMPTY: StockList = {
  ...LIST, rows: [], total: 0, low_count: 0, total_value: 0, sales_through: null,
};
const DEPARTMENTS = { "GET /api/v2/dayclose/departments": { body: { departments: [] } } };

beforeEach(() => signInAs());
afterEach(() => vi.unstubAllGlobals());

/** The tab on its page: its button stands in the page header. */
const renderStock = () => renderRoute(<PriceBook />, {
  path: "/price-book", at: "/price-book?tab=stock",
});

describe("Stock", () => {
  it("tells a brand new store how to begin", async () => {
    mockFetch({ ...DEPARTMENTS, [`GET ${API}/stock`]: { body: EMPTY } });
    renderStock();
    expect(await screen.findByText("No item has been counted yet")).toBeInTheDocument();
    // In the page header and in the empty list.
    const count = screen.getAllByRole("link", { name: "Count stock" });
    expect(count).toHaveLength(2);
    await userEvent.click(count[1]);
    expect(screen.getByText("Navigated to /price-book/count")).toBeInTheDocument();
  });

  it("shows what is left, what runs low and what cannot be", async () => {
    const calls = mockFetch({ ...DEPARTMENTS, [`GET ${API}/stock`]: { body: LIST } });
    renderStock();
    const cola = (await screen.findByText("Cola 12oz")).closest("tr")!;
    expect(cola).toHaveTextContent("Running low");
    expect(screen.getByText("Chips").closest("tr")).toHaveTextContent("Count again");
    expect(screen.getByText("All counted items").parentElement).toHaveTextContent("$6.80");
    await userEvent.click(within(await openFilters()).getByLabelText("Running low only"));
    await waitFor(() => expect(callsTo(calls, `GET ${API}/stock`).at(-1)?.path)
      .toContain("low=1"));
  });

  it("someone who only looks gets no count button", async () => {
    signInAs({ without: ["catalog.update"] });
    mockFetch({ ...DEPARTMENTS, [`GET ${API}/stock`]: { body: LIST } });
    renderStock();
    await screen.findByText("Cola 12oz");
    expect(screen.queryByRole("link", { name: "Count stock" })).toBeNull();
  });
});

describe("Prices to check", () => {
  const COLA = {
    item_id: 9, pos_code: "012345678905", name: "Cola 12oz",
    price_group_id: null, price_group_name: "", items: 1, price: 1.99,
    cost: 1.5, cost_was: 1.2, margin_was: 39.7, margin_goal: null,
  };
  const CHECKS = {
    costs_up: [COLA, {
      ...COLA, item_id: 11, name: "Sprite", price_group_id: 5,
      price_group_name: "Soda 20 oz", items: 6,
    }],
    at_register: [{
      item_id: 12, pos_code: "88", name: "Gum", items: 1, price: 1.29,
      register_price: 1.19,
    }],
  };
  const open = (body: unknown = CHECKS) => {
    const calls = mockFetch({
      [`GET ${API}/price-checks`]: { body },
      [`POST ${API}/items/9/price`]: { body: { ok: true } },
      [`POST ${API}/items/11/price`]: { body: { ok: true } },
      [`POST ${API}/items/12/price`]: { body: { ok: true } },
    });
    renderRoute(<PriceChecksTab />);
    return calls;
  };

  it("offers a new price, takes a typed one, or keeps the old", async () => {
    const calls = open();
    const cola = (await screen.findByText("Cola 12oz")).closest("tr")!;
    expect(cola).toHaveTextContent("was $1.20");
    expect(within(cola).getByLabelText("New retail price of Cola 12oz")).toHaveValue("2.49");
    await userEvent.click(within(cola).getByRole("button", { name: "Use $2.49" }));
    expect(await screen.findByText("Cola 12oz is now $2.49.")).toBeInTheDocument();
    // One decision for the whole price group.
    const group = screen.getByText("Soda 20 oz").closest("tr")!;
    expect(group).toHaveTextContent("6 items, one price");
    await userEvent.click(within(group).getByRole("button", { name: "Keep $1.99" }));
    expect(await screen.findByText("Soda 20 oz stays at $1.99.")).toBeInTheDocument();
    expect(callsTo(calls, `POST ${API}/items/9/price`)[0].body).toEqual({ price: 2.49 });
    expect(callsTo(calls, `POST ${API}/items/11/price`)[0].body).toEqual({ price: null });
  });

  it("lists what still sells at another price at the register", async () => {
    const calls = open();
    const gum = (await screen.findByText("Gum")).closest("tr")!;
    expect(gum).toHaveTextContent("$1.29");
    await userEvent.click(within(gum).getByRole("button", { name: "Use $1.19" }));
    await waitFor(() => expect(callsTo(calls, `POST ${API}/items/12/price`)[0].body)
      .toEqual({ price: 1.19 }));
  });

  it("says so when there is nothing to check", async () => {
    open({ costs_up: [], at_register: [] });
    expect(await screen.findByText("No price to check")).toBeInTheDocument();
    expect(screen.queryByText("Change these at the register")).toBeNull();
  });
});
