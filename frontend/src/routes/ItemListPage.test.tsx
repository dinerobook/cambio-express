import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ItemListPage from "./ItemListPage";
import ItemPage from "./ItemPage";
import PriceBook from "./PriceBook";
import type { MockHandler } from "../test/fetchMock";
import { callsTo, mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { ITEM, scanOf } from "../test/priceBookItem";
import { renderRouteWithGuard, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";

// One category or price group with its items (owner, 2026-12-25).
// Pinned here:
//   - It says how many items it has and lists them, nothing else.
//   - Scan one in, tick many in, untick or take one out, all without
//     leaving; an item is in one list of a kind, so it moves.
//   - A group's price is told before and after it changes an item; an
//     empty group asks for one when the items do not agree.
//   - A code the store does not have is added from here, with the list
//     picked, and saving comes back here.
//   - Someone who can only look has no way to change it.

const API = "/api/v2/catalog";
const SODA = { id: 6, name: "Soda", item_count: 1 };
const GROUP = { id: 5, name: "Soda 20 oz", item_count: 1, price: 2.49 };
const EMPTY_GROUP = { ...GROUP, item_count: 0, price: null };

const COLA = { ...ITEM, category_id: 6, category_name: "Soda", price_group_id: 5, price_group_name: "Soda 20 oz", price: 2.49 };
const TWIX = { ...ITEM, id: 10, pos_code: "040000001", name: "Twix", category_id: 7, category_name: "Candy", price: 1.99 };
const SPRITE = { ...ITEM, id: 11, pos_code: "049000002", name: "Sprite", price: 2.49 };

const paged = (rows: unknown[]) => ({
  rows, total: rows.length, page: 1, per_page: 50, total_pages: 1,
});

function mock(over: Record<string, MockHandler> = {}) {
  return mockFetch({
    [`GET ${API}/items`]: { body: paged([COLA, TWIX, SPRITE]) },
    [`GET ${API}/categories`]: { body: { categories: [SODA] } },
    [`GET ${API}/price-groups`]: { body: { price_groups: [GROUP] } },
    [`GET ${API}/vendors`]: { body: { vendors: [] } },
    "GET /api/v2/dayclose/departments": { body: { departments: [] } },
    [`POST ${API}/categories/6/items`]: { body: { category: { ...SODA, item_count: 2 } } },
    [`POST ${API}/price-groups/5/items`]: { body: { price_group: { ...GROUP, item_count: 2 } } },
    [`POST ${API}/items`]: { status: 201, body: { item: ITEM } },
    ...over,
  });
}

function open(at = "/price-book/categories/6") {
  return renderRouteWithGuard(
    <Routes>
      <Route index element={<PriceBook />} />
      <Route path="categories/:id" element={<ItemListPage kind="category" />} />
      <Route path="groups/:id" element={<ItemListPage kind="group" />} />
      <Route path="new" element={<ItemPage />} />
    </Routes>,
    { path: "/price-book/*", at },
  );
}

const IN_SODA = `POST ${API}/categories/6/items`;
const IN_GROUP = `POST ${API}/price-groups/5/items`;
const press = (name: string | RegExp) =>
  userEvent.click(screen.getByRole("button", { name }));

async function scan(code: string) {
  await userEvent.click(await screen.findByLabelText("Scan an item to add it"));
  await userEvent.paste(code);
  await userEvent.keyboard("{Enter}");
}

async function choose() {
  await userEvent.click(await screen.findByRole("button", { name: "Choose items" }));
  const dialog = within(await screen.findByRole("dialog"));
  await dialog.findByRole("checkbox", { name: /Twix/ });
  return dialog;
}

beforeEach(() => { signInAs(); localStorage.removeItem("db.page_size.price-book"); });
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

describe("ItemListPage: what is in it", () => {
  it("says how many, asks for its own items only, and leads back to the tab", async () => {
    const calls = mock();
    open();
    expect(await screen.findByRole("heading", { name: /Soda/ })).toBeInTheDocument();
    expect(screen.getByText("1 item")).toBeInTheDocument();
    expect(await screen.findByText("Cola 12oz")).toBeInTheDocument();
    expect(callsTo(calls, `GET ${API}/items`)[0].path).toContain("category_id=6");
    expect(screen.getByRole("link", { name: "Categories" }))
      .toHaveAttribute("href", "/price-book?tab=categories");
  });

  it("a price group says the price its items share", async () => {
    const calls = mock();
    open("/price-book/groups/5");
    expect(await screen.findByText("1 item · $2.49 each")).toBeInTheDocument();
    await waitFor(() => expect(callsTo(calls, `GET ${API}/items`)[0].path)
      .toContain("price_group_id=5"));
    expect(screen.getByRole("button", { name: "Change price or name" })).toBeInTheDocument();
  });

  it("an empty one says how to fill it, ready for the first scan", async () => {
    mock({
      [`GET ${API}/items`]: { body: paged([]) },
      [`GET ${API}/categories`]: { body: { categories: [{ ...SODA, item_count: 0 }] } },
    });
    open();
    expect(await screen.findByText("No items in it yet")).toBeInTheDocument();
    expect(screen.getByLabelText("Scan an item to add it")).toHaveFocus();
    expect(screen.queryByLabelText("Search")).toBeNull();
  });

  it("a new one opens on its page as soon as it is made", async () => {
    const made: unknown[] = [];
    mock({
      [`GET ${API}/items`]: { body: paged([]) },
      [`GET ${API}/categories`]: () => ({ body: { categories: [...made] } }),
      [`POST ${API}/categories`]: () => {
        made.push({ ...SODA, item_count: 0 });
        return { status: 201, body: { category: made[0] } };
      },
    });
    open("/price-book?tab=categories");
    await userEvent.click(await screen.findByRole("button", { name: "+ Category" }));
    await userEvent.type(screen.getByLabelText(/^Category name/), "Soda{Enter}");
    const gone = vi.fn();
    await waitFor(() => {
      if (screen.queryByText(/not on your list any more/)) gone();
      expect(screen.getByRole("heading", { name: /Soda/ })).toBeInTheDocument();
    }, { interval: 1 });
    expect(gone).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Scan an item to add it")).toHaveFocus();
  });

  it("one that was deleted says so", async () => {
    mock();
    open("/price-book/categories/99");
    expect(await screen.findByText(/not on your list any more/)).toBeInTheDocument();
  });

  it("someone who can only look has nothing to change it with", async () => {
    signInAs({ without: ["catalog.update", "catalog.create"] });
    mock();
    open();
    expect(await screen.findByText("Cola 12oz")).toBeInTheDocument();
    for (const name of ["Choose items", "+ New item", "Take out", "Change name"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(screen.queryByLabelText("Scan an item to add it")).toBeNull();
  });

  it("takes one out", async () => {
    const calls = mock();
    open();
    const row = within((await screen.findByText("Cola 12oz")).closest("tr")!);
    await userEvent.click(row.getByRole("button", { name: "Take out" }));
    expect(await screen.findByText("Cola 12oz taken out of Soda.")).toBeInTheDocument();
    expect(callsTo(calls, IN_SODA)[0].body).toEqual({ remove: [9] });
  });
});

describe("ItemListPage: its name and price", () => {
  const PUT = `PUT ${API}/price-groups/5`;
  async function change(calls: Record<string, MockHandler> = {}) {
    const sent = mock({ [PUT]: { body: { price_group: GROUP } }, ...calls });
    open("/price-book/groups/5");
    await userEvent.click(await screen.findByRole("button", { name: "Change price or name" }));
    return { sent, dialog: within(await screen.findByRole("dialog")) };
  }

  it("a new price is for every item in the group", async () => {
    const { sent, dialog } = await change();
    expect(dialog.getByText("1 item gets this price when you save.")).toBeInTheDocument();
    const price = dialog.getByLabelText(/^Price of every item/);
    await userEvent.clear(price);
    await userEvent.type(price, "2.59");
    await userEvent.click(dialog.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(callsTo(sent, PUT)[0].body)
      .toEqual({ name: "Soda 20 oz", price: 2.59 }));
  });

  it("a new name alone sends no price", async () => {
    const { sent, dialog } = await change();
    await userEvent.type(dialog.getByLabelText(/^Price group name/), "!");
    await userEvent.click(dialog.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(callsTo(sent, PUT)[0].body).toEqual({ name: "Soda 20 oz!" }));
  });
});

describe("ItemListPage: scanning", () => {
  it("adds the item at once and says where it came from", async () => {
    const calls = mock({ [`GET ${API}/products/lookup`]: { body: scanOf({ item: TWIX }) } });
    open();
    await scan("040000001");
    expect(await screen.findByText("Twix moved here from Candy.")).toBeInTheDocument();
    expect(callsTo(calls, IN_SODA)[0].body).toEqual({ add: [10] });
    expect(screen.getByLabelText("Scan an item to add it")).toHaveValue("");
  });

  it("says when it is already here, and changes nothing", async () => {
    const calls = mock({ [`GET ${API}/products/lookup`]: { body: scanOf({ item: COLA }) } });
    open();
    await scan("012345678905");
    expect(await screen.findByText("Cola 12oz is already here.")).toBeInTheDocument();
    expect(callsTo(calls, IN_SODA)).toHaveLength(0);
  });

  it("a box's own barcode puts nothing in, and offers no new item", async () => {
    const calls = mock({ [`GET ${API}/products/lookup`]: {
      body: scanOf({ box_of: { ...scanOf({ item: TWIX }), box_of: null } }),
    } });
    open();
    await scan("10040000000015");
    expect(await screen.findByText("This is the barcode of a whole box. Scan one of the items in it.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add it as a new item" })).toBeNull();
    expect(callsTo(calls, IN_SODA)).toHaveLength(0);
  });

  it("tells the new price a group gives", async () => {
    mock({ [`GET ${API}/products/lookup`]: { body: scanOf({ item: TWIX }) } });
    open("/price-book/groups/5");
    await scan("040000001");
    expect(await screen.findByText("Twix added. Its price went from $1.99 to $2.49."))
      .toBeInTheDocument();
  });

  it("adds a code the store does not have, with the category picked, and comes back", async () => {
    const calls = mock({ [`GET ${API}/products/lookup`]: { body: scanOf() } });
    open();
    await scan("049000006346");
    expect(await screen.findByText(/is not in your price book yet/)).toBeInTheDocument();
    await press("Add it as a new item");
    expect(await screen.findByLabelText(/^Category/)).toHaveValue("6");
    expect(screen.getAllByLabelText(/^Scan code/)[0]).toHaveValue("049000006346");
    await userEvent.click(screen.getByLabelText(/^Item name/));
    await userEvent.paste("Coke");
    await userEvent.type(screen.getByLabelText(/^Price(?! (group|at))/), "2");
    await press("Save item");
    expect(await screen.findByRole("button", { name: "Choose items" })).toBeInTheDocument();
    expect(callsTo(calls, `POST ${API}/items`)[0].body)
      .toMatchObject({ name: "Coke", category_id: 6 });
  });

  it("the first item of a group with no price opens the list, ticked, to type one", async () => {
    mock({
      [`GET ${API}/price-groups`]: { body: { price_groups: [EMPTY_GROUP] } },
      [`GET ${API}/products/lookup`]: { body: scanOf({ item: { ...TWIX, price: 0 } }) },
      [IN_GROUP]: { status: 409, body: { detail: "Type the price of this group." } },
    });
    open("/price-book/groups/5");
    await scan("040000001");
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByRole("checkbox", { name: /Twix/ })).toBeChecked();
    expect(dialog.getByText("1 to add")).toBeInTheDocument();
  });
});

describe("ItemListPage: choosing many", () => {
  it("ticks what is in it, puts one in and takes one out in one save", async () => {
    const calls = mock();
    open();
    const dialog = await choose();
    expect(dialog.getByRole("checkbox", { name: /Cola/ })).toBeChecked();
    expect(dialog.getByText("In Candy now")).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.click(dialog.getByRole("checkbox", { name: /Twix/ }));
    expect(dialog.getByText("Moves here from Candy")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("checkbox", { name: /Cola/ }));
    expect(dialog.getByText("1 to add · 1 to take out")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(callsTo(calls, IN_SODA)[0].body).toEqual({ add: [10], remove: [9] });
  });

  it("ticks all shown, and ticking back changes nothing", async () => {
    mock();
    open();
    const dialog = await choose();
    const all = dialog.getByRole("checkbox", { name: "Tick all 3 shown" });
    await userEvent.click(all);
    expect(dialog.getByText("2 to add")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("checkbox", { name: /Twix/ }));
    await userEvent.click(dialog.getByRole("checkbox", { name: /Sprite/ }));
    expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("keeps the ticks while the search changes", async () => {
    const calls = mock();
    open();
    const dialog = await choose();
    await userEvent.click(dialog.getByRole("checkbox", { name: /Twix/ }));
    await userEvent.type(dialog.getByLabelText("Search"), "sprite");
    await waitFor(() => expect(callsTo(calls, `GET ${API}/items`).at(-1)!.path)
      .toContain("q=sprite"));
    expect(dialog.getByText("1 to add")).toBeInTheDocument();
  });

  it("an empty group asks for the price when the items do not agree", async () => {
    const calls = mock({
      [`GET ${API}/items`]: { body: paged([TWIX, SPRITE]) },
      [`GET ${API}/price-groups`]: { body: { price_groups: [EMPTY_GROUP] } },
    });
    open("/price-book/groups/5");
    const dialog = await choose();
    const price = dialog.getByLabelText(/^Price of every item/);
    await userEvent.click(dialog.getByRole("checkbox", { name: /Sprite/ }));
    expect(price).toHaveValue("2.49");
    await userEvent.click(dialog.getByRole("checkbox", { name: /Twix/ }));
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(dialog.getByText("Type the price of this group.")).toBeInTheDocument();
    expect(callsTo(calls, IN_GROUP)).toHaveLength(0);
    await userEvent.type(price, "2.29");
    expect(dialog.queryByText("Type the price of this group.")).toBeNull();
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsTo(calls, IN_GROUP)[0].body)
      .toEqual({ add: [11, 10], remove: [], price: 2.29 }));
  });

  it("says a refusal in the popup and keeps the ticks", async () => {
    mock({ [IN_SODA]: { status: 404, body: { detail: "Item not found." } } });
    open();
    const dialog = await choose();
    await userEvent.click(dialog.getByRole("checkbox", { name: /Twix/ }));
    await userEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText("Item not found.")).toBeInTheDocument();
    expect(dialog.getByRole("checkbox", { name: /Twix/ })).toBeChecked();
  });

  it("reads in Spanish, the popup too", async () => {
    setLanguage("es");
    mock();
    open("/price-book/groups/5");
    await userEvent.click(await screen.findByRole("button", { name: "Elegir artículos" }));
    await screen.findByRole("checkbox", { name: /Twix/ });
    expect(englishLeftovers(document.body, ["pb.", "itemList.", "item."])).toEqual([]);
  });
});
