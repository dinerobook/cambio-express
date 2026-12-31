import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ItemListPage from "./ItemListPage";
import PriceBook from "./PriceBook";
import type { MockHandler } from "../test/fetchMock";
import { callsTo, mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { startKeyClock } from "../test/keyClock";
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
//   - A code the store does not have is added from here, in a popup with
//     the list picked; nobody leaves the page.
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
    </Routes>,
    { path: "/price-book/*", at },
  );
}

const IN_SODA = `POST ${API}/categories/6/items`;
const IN_GROUP = `POST ${API}/price-groups/5/items`;
const press = (name: string | RegExp) =>
  userEvent.click(screen.getByRole("button", { name }));

const SCAN = "Scan an item, or type its UPC or name";
async function scan(code: string) {
  await userEvent.click(await screen.findByLabelText(SCAN));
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
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); setLanguage("en"); });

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
    expect(screen.getByLabelText(SCAN)).toHaveFocus();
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
    await userEvent.click(await screen.findByRole("button", { name: "+ Add category" }));
    await userEvent.type(screen.getByLabelText(/^Category name/), "Soda{Enter}");
    const gone = vi.fn();
    await waitFor(() => {
      if (screen.queryByText(/not on your list any more/)) gone();
      expect(screen.getByRole("heading", { name: /Soda/ })).toBeInTheDocument();
    }, { interval: 1 });
    expect(gone).not.toHaveBeenCalled();
    expect(screen.getByLabelText(SCAN)).toHaveFocus();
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
    for (const name of ["Choose items", "+ Add new item", "Take out", "Change name"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(screen.queryByLabelText(SCAN)).toBeNull();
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
    const price = dialog.getByLabelText(/^Retail price of every item/);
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
    expect(screen.getByLabelText(SCAN)).toHaveValue("");
  });

  it("says when it is already here, and changes nothing", async () => {
    const calls = mock({ [`GET ${API}/products/lookup`]: { body: scanOf({ item: COLA }) } });
    open();
    await scan("012345678905");
    expect(await screen.findByText("Cola 12oz is already here.")).toBeInTheDocument();
    expect(callsTo(calls, IN_SODA)).toHaveLength(0);
  });

  it("tells the new price a group gives", async () => {
    mock({ [`GET ${API}/products/lookup`]: { body: scanOf({ item: TWIX }) } });
    open("/price-book/groups/5");
    await scan("040000001");
    expect(await screen.findByText("Twix added. Its price went from $1.99 to $2.49."))
      .toBeInTheDocument();
  });

  it("adds a code the store does not have, with the category picked, and stays", async () => {
    const calls = mock({ [`GET ${API}/products/lookup`]: { body: scanOf() } });
    const { router } = open();
    await scan("049000006346");
    expect(await screen.findByText(/is not in your store yet/)).toBeInTheDocument();
    await press("Add it as a new item");
    expect(await screen.findByLabelText(/^Category/)).toHaveValue("6");
    expect(screen.getByLabelText(/^UPC/)).toHaveValue("049000006346");
    await userEvent.click(screen.getByLabelText(/^Item name/));
    await userEvent.paste("Coke");
    await userEvent.type(screen.getByLabelText(/^Retail price/), "2");
    const read = callsTo(calls, `GET ${API}/items`).length;
    await press("Add item");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(router.state.location.pathname).toBe("/price-book/categories/6");
    // The list behind it is read again, and the next scan can come.
    await waitFor(() => expect(callsTo(calls, `GET ${API}/items`).length).toBeGreaterThan(read));
    expect(screen.queryByText(/is not in your store yet/)).toBeNull();
    expect(screen.getByLabelText(SCAN)).toHaveFocus();
    expect(callsTo(calls, `POST ${API}/items`)[0].body)
      .toMatchObject({ name: "Coke", category_id: 6 });
  });

  it("half a scan when Add item is answered is not read by the page behind", async () => {
    let saved = () => {};
    const calls = mock({
      [`GET ${API}/products/lookup`]: ({ url }) => ({ body: scanOf({ code: url.searchParams.get("code") ?? "" }) }),
      [`POST ${API}/items`]: () => new Promise((go) => { saved = () => go({ status: 201, body: { item: ITEM } }); }),
    });
    open();
    await userEvent.click(await screen.findByRole("button", { name: "+ Add new item" }));
    const add = within(await screen.findByRole("dialog", { name: "Add item" }));
    await userEvent.type(add.getByLabelText(/^UPC/), "77");
    await userEvent.type(add.getByLabelText(/^Item name/), "Fanta");
    await userEvent.type(add.getByLabelText(/^Retail price/), "2");
    await userEvent.click(add.getByRole("button", { name: "Add item" }));
    startKeyClock();
    // The clock stands, so a busy computer makes no pause in the scan.
    vi.spyOn(performance, "now").mockReturnValue(performance.now());
    await userEvent.keyboard("04900");
    await act(async () => { saved(); await new Promise((go) => { setTimeout(go, 60); }); });
    await userEvent.keyboard("0006346{Enter}");
    await waitFor(() => expect(add.getByLabelText(/^UPC/)).toHaveValue("049000006346"));
    // With the category picked again.
    expect(add.getByLabelText(/^Category/)).toHaveValue("6");
    const asked = callsTo(calls, `GET ${API}/products/lookup`).map((c) => c.url.searchParams.get("code"));
    expect([...new Set(asked)]).toEqual(["77", "049000006346"]);
    expect(callsTo(calls, `POST ${API}/categories/6/items`)).toHaveLength(0);
  });

  it("a price group gives the new item its price", async () => {
    const calls = mock();
    open("/price-book/groups/5");
    await userEvent.click(await screen.findByRole("button", { name: "+ Add new item" }));
    const add = within(await screen.findByRole("dialog", { name: "Add item" }));
    expect(add.getByLabelText(/^Price group/)).toHaveValue("5");
    expect(add.getByLabelText(/^Retail price/)).toHaveValue("2.49");
    await userEvent.type(add.getByLabelText(/^UPC/), "77");
    await userEvent.type(add.getByLabelText(/^Item name/), "Fanta");
    await userEvent.click(add.getByRole("button", { name: "Save and add another" }));
    await waitFor(() => expect(add.getByLabelText(/^UPC/)).toHaveValue(""));
    // The next one is of this group too.
    expect(add.getByLabelText(/^Price group/)).toHaveValue("5");
    expect(add.getByLabelText(/^Retail price/)).toHaveValue("2.49");
    expect(callsTo(calls, `POST ${API}/items`)[0].body)
      .toMatchObject({ pos_code: "77", price_group_id: 5, price: 2.49 });
  });

  it("a new price for the whole group is the next item's too", async () => {
    const calls = mock({
      // The page behind has not heard of it yet.
      [`POST ${API}/items`]: ({ body }) => (
        (body as { price_whole_group: boolean }).price_whole_group
          ? { status: 201, body: { item: ITEM } }
          : {
            status: 409,
            body: { detail: { code: "price_group", message: "x", group: "Soda 20 oz", count: 1 } },
          }),
    });
    open("/price-book/groups/5");
    await userEvent.click(await screen.findByRole("button", { name: "+ Add new item" }));
    const add = within(await screen.findByRole("dialog", { name: "Add item" }));
    const price = add.getByLabelText(/^Retail price/);
    await userEvent.type(add.getByLabelText(/^UPC/), "77");
    await userEvent.type(add.getByLabelText(/^Item name/), "Fanta");
    await userEvent.clear(price);
    await userEvent.type(price, "2.79");
    await userEvent.click(add.getByRole("button", { name: "Save and add another" }));
    const asked = within(await screen.findByRole("dialog", { name: "Change the price of “Soda 20 oz”?" }));
    // No: everything typed is still there.
    await userEvent.click(asked.getByRole("button", { name: "Cancel" }));
    expect(add.getByLabelText(/^Item name/)).toHaveValue("Fanta");
    await userEvent.click(add.getByRole("button", { name: "Save and add another" }));
    await press("Change them all");
    await waitFor(() => expect(add.getByLabelText(/^UPC/)).toHaveValue(""));
    expect(price).toHaveValue("2.79");
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(3);
  });

  it("opens the item that has the UPC, and leads back to this list", async () => {
    mock({ [`GET ${API}/products/lookup`]: { body: scanOf({ item: TWIX }) } });
    const { router } = open();
    await userEvent.click(await screen.findByRole("button", { name: "+ Add new item" }));
    const add = within(await screen.findByRole("dialog", { name: "Add item" }));
    await userEvent.type(add.getByLabelText(/^UPC/), "040000001{Enter}");
    await userEvent.click(await add.findByRole("button", { name: "Open Twix" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/price-book/10"));
    expect(router.state.location.state).toMatchObject({ back: "/price-book/categories/6" });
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

  it("a new item from Choose items keeps what was ticked", async () => {
    mock({
      [`GET ${API}/items`]: ({ url }) => ({
        body: paged(url.searchParams.get("q") ? [] : [COLA, TWIX, SPRITE]),
      }),
    });
    open();
    const picker = await choose();
    await userEvent.click(picker.getByRole("checkbox", { name: /Twix/ }));
    await userEvent.type(picker.getByRole("searchbox"), "Fanta");
    await userEvent.click(await picker.findByRole("button", { name: "+ Add new item" }));
    const add = within(await screen.findByRole("dialog", { name: "Add item" }));
    expect(add.getByLabelText(/^Category/)).toHaveValue("6");
    await userEvent.type(add.getByLabelText(/^UPC/), "77");
    await userEvent.type(add.getByLabelText(/^Item name/), "Fanta");
    await userEvent.type(add.getByLabelText(/^Retail price/), "2");
    await userEvent.click(add.getByRole("button", { name: "Add item" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add item" })).toBeNull());
    await userEvent.clear(picker.getByRole("searchbox"));
    expect(await picker.findByRole("checkbox", { name: /Twix/ })).toBeChecked();
    expect(picker.getByRole("checkbox", { name: /Sprite/ })).not.toBeChecked();
  });

  it("an empty group asks for the price when the items do not agree", async () => {
    const calls = mock({
      [`GET ${API}/items`]: { body: paged([TWIX, SPRITE]) },
      [`GET ${API}/price-groups`]: { body: { price_groups: [EMPTY_GROUP] } },
    });
    open("/price-book/groups/5");
    const dialog = await choose();
    const price = dialog.getByLabelText(/^Retail price of every item/);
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
