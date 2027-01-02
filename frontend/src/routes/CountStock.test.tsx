import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import CountStock from "./CountStock";
import type { ItemStock } from "../api/catalog";
import { callsTo, mockFetch, type MockHandler } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { ITEM, scanOf } from "../test/priceBookItem";
import { renderRouteWithGuard, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";

// Count stock (owner, 2026-12-25). Pinned here:
//   - Scan, type, Enter: each count is saved by itself, in singles.
//   - A carton opens the single it holds; what was counted of it in
//     this visit is added to, never written over.
//   - A UPC typed into a count box is no count; one scanned there is the next item.
//   - An item nobody has is added in a popup; the counts stay.

const API = "/api/v2/catalog";
const CARTON = {
  ...ITEM, id: 10, pos_code: "012345678912", name: "Carton",
  pack_of_item_id: 9, pack_of_name: ITEM.name, pack_units: 10,
};
const SHELF: ItemStock = {
  item: {
    item_id: 9, pos_code: ITEM.pos_code, name: ITEM.name, case_size: null,
    packs: [{ item_id: 10, pos_code: CARTON.pos_code, name: "Carton", units: 10 }],
  },
  stock: {
    item_id: 9, pos_code: ITEM.pos_code, name: ITEM.name,
    department_name: "Drinks", stock_min: null, is_low: false, on_hand: 40,
    counted: 40, counted_at: "2026-12-20T18:00:00", counted_by: "Sara",
    received: 0, sold: 0, value: 34,
  },
  sales_through: "2026-12-24",
  needs_timezone: false,
};

function open(over: Record<string, MockHandler> = {}) {
  const calls = mockFetch({
    [`GET ${API}/products/lookup`]: ({ url }) => {
      const code = [...url.searchParams.values()][0];
      return {
        body: scanOf(code === CARTON.pos_code ? { item: CARTON }
          : code === ITEM.pos_code ? { item: ITEM } : { code }),
      };
    },
    [`GET ${API}/items/9/stock`]: { body: SHELF },
    [`GET ${API}/items/10/stock`]: { body: SHELF },
    [`POST ${API}/items/9/count`]: { body: SHELF },
    ...over,
  });
  shown = renderRouteWithGuard(<CountStock />, { path: "/price-book/count" });
  return calls;
}
let shown: ReturnType<typeof renderRouteWithGuard>;
const FORM = {
  "GET /api/v2/dayclose/departments": { body: { departments: [] } },
  [`GET ${API}/categories`]: { body: { categories: [] } },
  [`GET ${API}/price-groups`]: { body: { price_groups: [] } },
  [`GET ${API}/vendors`]: { body: { vendors: [] } },
  [`POST ${API}/items`]: { status: 201, body: { item: { ...ITEM, id: 20, name: "Fanta" } } },
};
const SCAN = "Scan an item, or type its UPC or name";
const scan = async (code: string) => {
  const box = screen.getByLabelText<HTMLInputElement>(/^(Scan an item|Escanee un artículo)/);
  // useScanner empties the box past user-event, which on a slow computer
  // still holds the last code and would type this one behind it.
  if (box.value === "") await userEvent.clear(box);
  await userEvent.type(box, `${code}{Enter}`);
};
const counted = (calls: ReturnType<typeof open>) =>
  callsTo(calls, `POST ${API}/items/9/count`).map((c) => c.body);

beforeEach(() => signInAs());
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

describe("CountStock", () => {
  it("asks a new store for its timezone first", async () => {
    open({
      [`GET ${API}/items/9/stock`]: {
        body: { ...SHELF, stock: null, needs_timezone: true },
      },
    });
    await scan(ITEM.pos_code);
    expect(await screen.findByRole("link", { name: "Pick the timezone" }))
      .toHaveAttribute("href", "/settings/general");
    expect(screen.queryByRole("button", { name: "Save count" })).toBeNull();
  });

  it("scan, type, Enter, and on to the next scan", async () => {
    const calls = open();
    expect(screen.getByLabelText(SCAN)).toHaveFocus();
    await scan(ITEM.pos_code);
    expect(await screen.findByText(/The app has 40/)).toBeInTheDocument();
    const loose = screen.getByLabelText("Single items");
    await waitFor(() => expect(loose).toHaveFocus());
    await userEvent.keyboard("37{Enter}");
    expect(await screen.findByText(/37 saved\. Scan the next one/)).toBeInTheDocument();
    expect(counted(calls)).toEqual([{ quantity: 37 }]);
    expect(screen.getByLabelText(SCAN)).toHaveFocus();
    const row = screen.getByRole("cell", { name: "Cola 12oz" }).closest("tr")!;
    expect(row).toHaveTextContent("−3");
  });

  it("a carton's count joins the singles already counted", async () => {
    const calls = open();
    await scan(ITEM.pos_code);
    await waitFor(() => expect(screen.getByLabelText("Single items")).toHaveFocus());
    await userEvent.keyboard("7{Enter}");
    await screen.findByText(/7 saved/);
    await scan(CARTON.pos_code);
    await waitFor(() => expect(screen.getByLabelText(/^Carton/)).toHaveFocus());
    expect(screen.getByLabelText("Single items")).toHaveValue("7");
    await userEvent.keyboard("3");
    expect(screen.getByText("37 in all")).toBeInTheDocument();
    await userEvent.keyboard("{Enter}");
    await screen.findByText(/37 saved/);
    expect(counted(calls)).toEqual([{ quantity: 7 }, { quantity: 37 }]);
  });

  it("saves what was typed when the next item is scanned", async () => {
    const calls = open();
    await scan(ITEM.pos_code);
    await waitFor(() => expect(screen.getByLabelText("Single items")).toHaveFocus());
    await userEvent.keyboard("12");
    await scan("999999");
    expect(await screen.findByRole("button", { name: "Add it as a new item" })).toBeInTheDocument();
    expect(counted(calls)).toEqual([{ quantity: 12 }]);
  });

  it("adds the item nobody has, and the counts stay", async () => {
    const calls = open(FORM);
    await scan(ITEM.pos_code);
    await waitFor(() => expect(screen.getByLabelText("Single items")).toHaveFocus());
    await userEvent.keyboard("12{Enter}");
    await screen.findByText(/12 saved/);
    await scan("999999");
    await userEvent.click(await screen.findByRole("button", { name: "Add it as a new item" }));
    const add = within(await screen.findByRole("dialog", { name: "Add item" }));
    expect(add.getByLabelText(/^UPC/)).toHaveValue("999999");
    await waitFor(() => expect(add.getByLabelText(/^Item name/)).toHaveFocus());
    await userEvent.keyboard("Fanta");
    await userEvent.type(add.getByLabelText(/^Retail price/), "2");
    await userEvent.click(add.getByRole("button", { name: "Add item" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(callsTo(calls, `POST ${API}/items`)[0].body).toMatchObject({ pos_code: "999999", name: "Fanta" });
    expect(screen.getByRole("button", { name: /Cola 12oz/ }).closest("tr")).toHaveTextContent("12");
    expect(screen.getByLabelText(SCAN)).toHaveFocus();
  });

  it("opening another item from the popup asks about the count first", async () => {
    let known = false;
    open({
      ...FORM,
      [`GET ${API}/items`]: { body: { rows: [], total: 0, page: 1, per_page: 8, total_pages: 1 } },
      [`GET ${API}/products/lookup`]: () => ({ body: scanOf(known ? { item: CARTON } : { item: ITEM }) }),
    });
    await scan(ITEM.pos_code);
    await waitFor(() => expect(screen.getByLabelText("Single items")).toHaveFocus());
    await userEvent.keyboard("12");
    // By its name: nothing was looked up, so nothing was saved.
    known = true;
    await userEvent.clear(screen.getByLabelText(SCAN)); // user-event's own copy of it
    await userEvent.type(screen.getByLabelText(SCAN), "Blue cup");
    await userEvent.click(await screen.findByRole("button", { name: '+ Add "Blue cup" as a new item' }));
    const add = within(await screen.findByRole("dialog", { name: "Add item" }));
    await userEvent.type(add.getByLabelText(/^UPC/), `${CARTON.pos_code}{Enter}`);
    await userEvent.click(await add.findByRole("button", { name: "Open Carton" }));
    const asked = within(await screen.findByRole("dialog", { name: "Discard unsaved changes?" }));
    await userEvent.click(asked.getByRole("button", { name: "Keep editing" }));
    expect(shown.router.state.location.pathname).toBe("/price-book/count");
    expect(screen.getByLabelText("Single items")).toHaveValue("12");
    // Its page leads back to the counting.
    await userEvent.click(add.getByRole("button", { name: "Open Carton" }));
    await userEvent.click(await screen.findByRole("button", { name: "Leave" }));
    await waitFor(() => expect(shown.router.state.location.state)
      .toMatchObject({ back: "/price-book/count" }));
  });

  it("a scan right after Enter never lands in the count", async () => {
    const calls = open();
    await scan(ITEM.pos_code);
    await waitFor(() => expect(screen.getByLabelText("Single items")).toHaveFocus());
    // The scanner types into whatever has the cursor.
    await userEvent.keyboard(`5{Enter}${CARTON.pos_code}{Enter}`);
    await waitFor(() => expect(screen.getByLabelText(/^Carton/)).toHaveFocus());
    expect(counted(calls)).toEqual([{ quantity: 5 }]);
    // What was saved a moment ago is what the app has.
    expect(screen.getByText(/The app has 5/)).toBeInTheDocument();
  });

  it("opening another row saves what was typed", async () => {
    const OTHER = { ...ITEM, id: 11, pos_code: "777777", name: "Chips" };
    const calls = open({
      [`GET ${API}/products/lookup`]: ({ url }) => ({
        body: scanOf({
          item: [...url.searchParams.values()][0] === "777777" ? OTHER : ITEM,
        }),
      }),
      [`GET ${API}/items/11/stock`]: {
        body: { ...SHELF, item: { ...SHELF.item, item_id: 11, name: "Chips", packs: [] } },
      },
      [`POST ${API}/items/11/count`]: { body: SHELF },
    });
    await scan(ITEM.pos_code);
    await waitFor(() => expect(screen.getByLabelText("Single items")).toHaveFocus());
    await userEvent.keyboard("7{Enter}");
    await screen.findByText(/7 saved/);
    await scan("777777");
    await screen.findByRole("heading", { name: "Chips" });
    await waitFor(() => expect(screen.getByLabelText("How many you have")).toHaveFocus());
    await userEvent.keyboard("4");
    await userEvent.click(screen.getByRole("cell", { name: "Cola 12oz" }));
    await screen.findByRole("heading", { name: "Cola 12oz" });
    expect(callsTo(calls, `POST ${API}/items/11/count`).map((c) => c.body))
      .toEqual([{ quantity: 4 }]);
  });

  it("refuses a UPC in a count box", async () => {
    const calls = open();
    await scan(ITEM.pos_code);
    await waitFor(() => expect(screen.getByLabelText("Single items")).toHaveFocus());
    // Typed by hand, digit by digit.
    fireEvent.change(screen.getByLabelText("Single items"), { target: { value: CARTON.pos_code } });
    await userEvent.keyboard("{Enter}");
    expect(screen.getByText(/looks like a UPC/)).toBeInTheDocument();
    expect(counted(calls)).toEqual([]);
  });

  it("a scan while the cursor is in a count box is the next item", async () => {
    const calls = open();
    await scan(ITEM.pos_code);
    await waitFor(() => expect(screen.getByLabelText("Single items")).toHaveFocus());
    await userEvent.keyboard("4");
    await new Promise((resolve) => { setTimeout(resolve, 100); });
    await userEvent.keyboard(`${CARTON.pos_code}{Enter}`);
    await waitFor(() => expect(screen.getByLabelText(/^Carton/)).toHaveFocus());
    expect(counted(calls)).toEqual([{ quantity: 4 }]);
  });

  it("keeps the number when the save is refused", async () => {
    open({ [`POST ${API}/items/9/count`]: { status: 422, body: { detail: "No." } } });
    await scan(ITEM.pos_code);
    await waitFor(() => expect(screen.getByLabelText("Single items")).toHaveFocus());
    await userEvent.keyboard("5{Enter}");
    expect(await screen.findByText("Cola 12oz: No.")).toBeInTheDocument();
    expect(screen.getByLabelText("Single items")).toHaveValue("5");
    // Nor is the next scan lost: it waits in the box.
    await scan("777777");
    await waitFor(() => expect(screen.getByLabelText(SCAN)).toHaveValue("777777"));
    // And no list opens over what is wrong.
    await new Promise((resolve) => { setTimeout(resolve, 400); });
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    open();
    await scan(ITEM.pos_code);
    await screen.findByText(/La app tiene 40/);
    expect(englishLeftovers(document.body, ["count.", "item."])).toEqual([]);
  });
});
