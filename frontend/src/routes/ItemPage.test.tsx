import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ItemPage from "./ItemPage";
import type { ItemStock, ScanLookup } from "../api/catalog";
import { setCurrentIdentity } from "../lib/auth";
import { setDisplayTimezone } from "../lib/datetime";
import { SEED_GROUPS, SEED_TYPES, seedSuggestion } from "../test/departmentTypes";
import type { MockHandler, MockRequest } from "../test/fetchMock";
import { callsTo, mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { ITEM, scanOf } from "../test/priceBookItem";
import { renderRouteWithGuard, signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";

// One item's own page (owner, 2026-12-25). Pinned here:
//   - The box on top only finds (owner, 2026-12-28): part of a UPC or
//     name lists the store's items, a click opens one. A UPC the store
//     does not have goes into the item's own UPC box, with the name when
//     the shared products know it.
//   - The item's UPC is a box of its own: it is there on an open item,
//     can be copied, typed and changed, and never another item's.
//   - Price and margin work both ways; the case fills the cost of one
//     until a person typed another.
//   - What the department says stands on the register boxes, and is
//     sent as "follow it" (null).
//   - A price that other items of the group share is asked about first.
//   - An empty store (no departments, no lists) can add an item.
//   - A cost is sent when a person typed it, never what the page filled
//     in, and boxes that say one thing together are sent together.

const API = "/api/v2/catalog";
const DEPARTMENT = {
  id: 2, name: "Drinks", pos_code: "2", is_taxable: true, tax_rate: 0.0825,
  min_age: null, is_ebt: true, is_discountable: true, nacs_code: "7",
};
const PRODUCT = {
  id: 3, code: "049000006346", name: "Coke 20oz", size: "20oz",
  is_verified: false,
};
const NOT_COUNTED: ItemStock = {
  item: {
    item_id: 9, pos_code: ITEM.pos_code, name: ITEM.name, case_size: 24,
    packs: [],
  },
  stock: null, sales_through: null, needs_timezone: false,
};
const SINGLE = { ...ITEM, id: 12, pos_code: "88", name: "Single pack", cost: 6.1 };
const GROUP = { id: 5, name: "Soda 20 oz", item_count: 6, price: 2.29 };

function routes(over: Record<string, MockHandler> = {}): Record<string, MockHandler> {
  return {
    ...over,
    "GET /api/v2/dayclose/departments": over["GET /api/v2/dayclose/departments"]
      ?? { body: { departments: [DEPARTMENT] } },
    [`GET ${API}/categories`]: { body: { categories: [{ id: 6, name: "Soda", item_count: 0 }] } },
    [`GET ${API}/price-groups`]: { body: { price_groups: [GROUP] } },
    [`GET ${API}/vendors`]: { body: { vendors: [] } },
    [`GET ${API}/items/9/stock`]: over[`GET ${API}/items/9/stock`] ?? { body: NOT_COUNTED },
    [`GET ${API}/items/9`]: over[`GET ${API}/items/9`] ?? { body: { item: ITEM } },
    [`GET ${API}/products/lookup`]: over[`GET ${API}/products/lookup`] ?? { body: scanOf() },
    [`POST ${API}/items`]: over[`POST ${API}/items`] ?? { status: 201, body: { item: ITEM } },
    [`PUT ${API}/items/9`]: over[`PUT ${API}/items/9`] ?? { body: { item: ITEM } },
  };
}

function open(at: string) {
  return renderRouteWithGuard(
    <Routes>
      <Route index element={<p>the price book</p>} />
      <Route path="new" element={<ItemPage />} />
      <Route path=":id" element={<ItemPage />} />
    </Routes>,
    { path: "/price-book/*", at },
  );
}

/** A box by how its label starts. */
const box = (label: string) => screen.getByLabelText(new RegExp(`^${label}`));
/** The box on top, which finds. */
const scanBox = () => screen.getByLabelText(/^Scan an item/);
/** A scanner puts the whole code in at once and presses Enter. */
async function scan(code: string) {
  await userEvent.click(scanBox());
  await userEvent.paste(code);
  await userEvent.keyboard("{Enter}");
}
async function fillItem(code: string, name: string, price: string) {
  await userEvent.click(box("UPC"));
  await userEvent.paste(code);
  await userEvent.click(box("Item name"));
  await userEvent.paste(name);
  await userEvent.selectOptions(box("Department"), "2");
  await userEvent.clear(box("Retail price"));
  await userEvent.type(box("Retail price"), price);
}
/** A new carton of the item the lookup finds. */
async function fillCarton(code: string, name: string, units = "10") {
  await fillItem(code, name, "70");
  await userEvent.type(box("A pack of"), "88{Enter}");
  await userEvent.type(await screen.findByLabelText(/^How many it holds/), units);
}
/** The server's answer for each UPC; any other is a new one. */
const lookup = (byCode: Record<string, Partial<ScanLookup>>) => ({ url }: MockRequest) => {
  const code = url.searchParams.get("code") ?? "";
  return { body: scanOf({ code, ...byCode[code] }) };
};
const body = (calls: ReturnType<typeof mockFetch>, key: string) =>
  callsTo(calls, key)[0].body as Record<string, unknown>;

beforeEach(() => signInAs());
afterEach(() => { vi.unstubAllGlobals(); setLanguage("en"); });

describe("ItemPage: a new item", () => {
  it("fills the name from the shared products and moves on to the department", async () => {
    const calls = mockFetch(routes({ [`GET ${API}/products/lookup`]: { body: scanOf({ product: PRODUCT }) } }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    expect(scanBox()).toHaveFocus();
    await scan("049000006346");
    expect(await screen.findByText(/New to your store\. We filled in the UPC and the name/)).toBeInTheDocument();
    expect(scanBox()).toHaveValue("");
    expect(box("UPC")).toHaveValue("049000006346");
    expect(box("Item name")).toHaveValue("Coke 20oz");
    expect(box("Size")).toHaveValue("20oz");
    expect(box("Department")).toHaveFocus();
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(0);

    await userEvent.selectOptions(box("Department"), "2");
    await userEvent.type(box("Retail price"), "2.29");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    expect(await screen.findByText("the price book")).toBeInTheDocument();
    expect(body(calls, `POST ${API}/items`)).toMatchObject({
      pos_code: "049000006346", name: "Coke 20oz", size: "20oz",
      department_id: 2, price: 2.29, cost: 0, category_id: null,
      unit_of_measure: "each", price_whole_group: false,
      // Untouched register boxes follow the department.
      is_taxable: null, is_ebt: null, is_discountable: null, min_age: null,
      nacs_code: null, quantity_allowed: true, is_for_sale: true,
    });
  });

  it("another code takes back what the lookup filled in, never a typed name", async () => {
    mockFetch(routes({ [`GET ${API}/products/lookup`]: { body: scanOf({ product: PRODUCT }) } }));
    open("/price-book/new");
    await scan("049000006346");
    await waitFor(() => expect(box("Item name")).toHaveValue("Coke 20oz"));
    await userEvent.type(box("UPC"), "9");
    expect(box("Item name")).toHaveValue("");
    await userEvent.type(box("Item name"), "My cola");
    await screen.findByText(/New to your store/);
    expect(box("Item name")).toHaveValue("My cola");
  });

  it("asks for everything when nobody has added the code", async () => {
    mockFetch(routes());
    open("/price-book/new");
    await userEvent.type(scanBox(), "049000006346");
    await userEvent.click(screen.getAllByRole("button", { name: "Find" })[0]);
    expect(await screen.findByText(/We filled in the UPC\. Type the name/)).toBeInTheDocument();
    expect(box("UPC")).toHaveValue("049000006346");
    expect(box("Item name")).toHaveFocus();
  });

  it("opens the store's own item when the code is one of its", async () => {
    mockFetch(routes({ [`GET ${API}/products/lookup`]: { body: scanOf({ item: ITEM }) } }));
    const { router } = open("/price-book/new");
    await scan("012345678905");
    // A code alone is no work to lose: nothing is asked.
    expect(await screen.findByText(/This item is in your store/)).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/price-book/9");
    expect(box("Item name")).toHaveValue("Cola 12oz");
  });

  it("does not save without a UPC", async () => {
    const calls = mockFetch(routes());
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("Item name"), "Ice");
    await userEvent.selectOptions(box("Department"), "2");
    await userEvent.type(box("Retail price"), "2");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    expect(box("UPC")).toBeInvalid();
    expect(box("UPC")).toBeRequired(); // the browser says so and goes there
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(0);
  });

  it("saves and starts the next one, blank or with the last values", async () => {
    const calls = mockFetch(routes());
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    const fill = async (code: string, name: string) => {
      await userEvent.click(box("UPC"));
      await userEvent.paste(code);
      await userEvent.click(box("Item name"));
      await userEvent.paste(name);
    };
    await fill("11111", "Cola");
    await userEvent.selectOptions(box("Department"), "2");
    await userEvent.type(box("Retail price"), "2.29");
    await userEvent.click(screen.getByRole("button", { name: "Save and add another" }));
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    expect(box("Department")).toHaveValue("");
    expect(scanBox()).toHaveFocus();

    // Ticked now: the item just saved comes back, without its own name.
    await userEvent.click(screen.getByRole("checkbox", { name: /Repeat last values/ }));
    expect(box("Department")).toHaveValue("2");
    expect(box("Retail price")).toHaveValue("2.29");
    expect(box("Item name")).toHaveValue("");
    await fill("22222", "Diet cola");
    await userEvent.click(screen.getByRole("button", { name: "Save and add another" }));
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    expect(box("Department")).toHaveValue("2");
    expect(callsTo(calls, `POST ${API}/items`).map((c) => (c.body as { name: string }).name))
      .toEqual(["Cola", "Diet cola"]);
  });

  it.each([
    ["the page filled in is not sent", "", 0],
    ["a person typed is sent, be it the same", "61", 61],
    ["a person typed is sent", "64.5", 64.5],
  ])("a new carton: the cost %s", async (_, typed, sent) => {
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await fillCarton("77", "Carton");
    expect(box("Unit cost")).toHaveValue("61.00");
    if (typed) {
      await userEvent.clear(box("Unit cost"));
      await userEvent.type(box("Unit cost"), typed);
    } else {
      // Only looked at.
      await userEvent.click(box("Unit cost"));
      await userEvent.tab();
    }
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(body(calls, `POST ${API}/items`)).toMatchObject({
      pack_of_item_id: 12, pack_units: 10, cost: sent,
    });
  });

  it.each(["", "6"])("no carton after all: what the page filled in goes again (case %s)", async (units) => {
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await fillCarton("77", "Carton");
    if (units) await userEvent.type(box("Units in a case"), units);
    expect(box("Unit cost")).toHaveValue("61.00");
    await userEvent.type(box("How many it holds"), "{Backspace}{Backspace}12");
    expect(box("Unit cost")).toHaveValue("73.20");
    await userEvent.click(screen.getByText("Remove"));
    expect(box("Unit cost")).toHaveValue("");
  });

  it("repeats nothing that the last carton cost", async () => {
    let single = SINGLE;
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: (call) => lookup({ 88: { item: single } })(call),
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.click(screen.getByRole("checkbox", { name: /Repeat last values/ }));
    await fillCarton("77", "Carton");
    await userEvent.click(screen.getByRole("button", { name: "Save and add another" }));
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    expect(box("Retail price")).toHaveValue("70.00");
    expect(box("Unit cost")).toHaveValue("");
    single = { ...SINGLE, id: 13, pos_code: "89", name: "Other pack", cost: 4 };
    await fillCarton("78", "Other carton");
    expect(box("Unit cost")).toHaveValue("40.00");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(callsTo(calls, `POST ${API}/items`)[1].body).toMatchObject({
      pack_of_item_id: 13, pack_units: 10, cost: 0, price: 70,
    });
  }, 15_000);

  it.each(["6", "12"])("the last item's cost is not that of a carton of it (%s)", async (units) => {
    let added = false;
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: (call) => (added
        ? lookup({ 88: { item: { ...SINGLE, cost: 1.7 } } })(call) : { body: scanOf() }),
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.click(screen.getByRole("checkbox", { name: /Repeat last values/ }));
    await fillItem("88", "Single pack", "2.29");
    await userEvent.type(box("Units in a case"), "24");
    await userEvent.type(box("Case cost"), "40.80");
    expect(box("Unit cost")).toHaveValue("1.70");
    await userEvent.click(screen.getByRole("button", { name: "Save and add another" }));
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    added = true;
    expect(box("Unit cost")).toHaveValue("1.70");
    await fillCarton("77", "Carton", units);
    expect(box("Unit cost")).toHaveValue(units === "6" ? "10.20" : "20.40");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(callsTo(calls, `POST ${API}/items`).map((c) => c.body)).toEqual([
      expect.objectContaining({ cost: 1.7, case_size: 24, case_cost: 40.8, pack_of_item_id: null }),
      expect.objectContaining({
        cost: 0, case_size: null, case_cost: null, pack_of_item_id: 12, pack_units: Number(units),
      }),
    ]);
  }, 15_000);

  it("a repeated cost is saved on the next item, unless its case says another", async () => {
    const calls = mockFetch(routes());
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.click(screen.getByRole("checkbox", { name: /Repeat last values/ }));
    await fillItem("71", "Cherry", "2.29");
    await userEvent.type(box("Unit cost"), "1.70");
    await userEvent.click(screen.getByRole("button", { name: "Save and add another" }));
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    await fillItem("72", "Vanilla", "2.29");
    await userEvent.click(screen.getByRole("button", { name: "Save and add another" }));
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    await fillItem("73", "Lime", "2.29");
    await userEvent.type(box("Units in a case"), "24");
    await userEvent.type(box("Case cost"), "48");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(callsTo(calls, `POST ${API}/items`).map((c) => (c.body as { cost: number }).cost))
      .toEqual([1.7, 1.7, 2]);
  }, 15_000);

  it.each([
    ["corrected", "24", "{Backspace}{Backspace}12", "3.40", { case_size: 12, cost: 3.4 }],
    ["corrected and corrected back", "24", "{Backspace}{Backspace}12{Backspace}{Backspace}24", "1.70", null],
    ["taken off", "24", "{Backspace}{Backspace}", "1.70", { case_size: null }],
  ])("a case %s key by key leaves no half-typed cost", async (_, was, keys, cost, sent) => {
    const calls = mockFetch(routes({
      [`GET ${API}/items/9`]: { body: { item: { ...ITEM, case_size: 24, case_cost: 40.8, cost: 1.7 } } },
    }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    expect(box("Units in a case")).toHaveValue(was);
    await userEvent.type(box("Units in a case"), keys);
    expect(box("Unit cost")).toHaveValue(cost);
    if (sent == null) {
      expect(screen.queryByText("Unsaved changes")).toBeNull();
      return;
    }
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({
      case_cost: 40.8, case_discount: null, ...sent,
    });
  });

  it("a cost typed over the case's stays, whatever the case says next", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/items/9`]: { body: { item: { ...ITEM, case_size: 24, case_cost: 40.8, cost: 1.7 } } },
    }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    await userEvent.type(box("Units in a case"), "{Backspace}{Backspace}12");
    await userEvent.clear(box("Unit cost"));
    await userEvent.type(box("Unit cost"), "1.65");
    await userEvent.type(box("Units in a case"), "{Backspace}{Backspace}20");
    expect(box("Unit cost")).toHaveValue("1.65");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({
      case_size: 20, case_cost: 40.8, case_discount: null, cost: 1.65,
    });
  });

  it("a carton whose case is erased costs what its singles do again", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await fillCarton("77", "Carton");
    await userEvent.type(box("Units in a case"), "6");
    await userEvent.type(box("Case cost"), "387");
    expect(box("Unit cost")).toHaveValue("64.50");
    await userEvent.type(box("Case cost"), "{Backspace}{Backspace}{Backspace}290");
    expect(box("Unit cost")).toHaveValue("48.33");
    // Twelve in it, not ten: said while the case still says its cost.
    await userEvent.type(screen.getByLabelText(/^How many it holds/), "{Backspace}2");
    expect(box("Unit cost")).toHaveValue("48.33");
    await userEvent.type(box("Case cost"), "{Backspace}".repeat(6));
    expect(box("Case cost")).toHaveValue("");
    expect(box("Unit cost")).toHaveValue("73.20");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(body(calls, `POST ${API}/items`)).toMatchObject({
      cost: 0, case_size: 6, case_cost: null, pack_units: 12,
    });
  }, 15_000);

  it("a carton's own case says its cost, over what the page filled in", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await fillCarton("77", "Carton");
    expect(box("Unit cost")).toHaveValue("61.00");
    await userEvent.type(box("Units in a case"), "6");
    expect(box("Unit cost")).toHaveValue("61.00");
    await userEvent.type(box("Case cost"), "387");
    expect(box("Unit cost")).toHaveValue("64.50");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(body(calls, `POST ${API}/items`)).toMatchObject({
      cost: 64.5, case_size: 6, case_cost: 387, pack_units: 10,
    });
  });

  it("lets a brand new store add an item before it has a department", async () => {
    const calls = mockFetch(routes({
      "GET /api/v2/dayclose/departments": { body: { departments: [] } },
      [`GET ${API}/products/lookup`]: lookup({}),
    }));
    open("/price-book/new");
    await screen.findByText("You have no departments yet.");
    expect(box("Department")).not.toBeRequired();
    await userEvent.type(box("UPC"), "77");
    await userEvent.type(box("Item name"), "Coffee");
    await userEvent.type(box("Retail price"), "1.5");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ pos_code: "77", department_id: null });
  });

  it("adds the department it belongs to, and picks it", async () => {
    const list = [DEPARTMENT];
    const calls = mockFetch(routes({
      "GET /api/v2/dayclose/department-types": { body: { types: SEED_TYPES, groups: SEED_GROUPS } },
      "GET /api/v2/dayclose/departments/suggest": { body: seedSuggestion("Cigarettes") },
      "GET /api/v2/dayclose/departments": () => ({ body: { departments: list } }),
      "POST /api/v2/dayclose/departments": () => {
        const saved = { ...DEPARTMENT, id: 7, name: "Cigarettes" };
        list.push(saved);
        return { status: 201, body: { department: saved } };
      },
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Marlboro Gold", "9.5");
    await userEvent.click(screen.getByRole("button", { name: "+ Add department" }));
    const add = within(await screen.findByRole("dialog", { name: "Add department" }));
    await userEvent.type(add.getByRole("textbox", { name: /^Name/ }), "Cigarettes");
    await userEvent.selectOptions(add.getByRole("combobox", { name: /^Department type/ }), "merchandise");
    const save = add.getByRole("button", { name: "Add department" });
    await waitFor(() => expect(save).toBeEnabled());
    await userEvent.click(save);
    await waitFor(() => expect(box("Department")).toHaveDisplayValue("Cigarettes"));
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ name: "Marlboro Gold", department_id: 7 });
  });

  it("who may not add a department has no button for it", async () => {
    signInAs({ without: ["departments.create"] });
    mockFetch(routes());
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    expect(screen.queryByRole("button", { name: "+ Add department" })).toBeNull();
    expect(screen.getByRole("button", { name: "+ Add category" })).toBeInTheDocument();
  });

  it.each([
    [[], "You have no departments yet."],
    [["departments.create"], "You have no departments yet. Whoever looks after them adds the first one."],
  ])("a store without a department says what to do (without %j)", async (without, says) => {
    signInAs({ without });
    mockFetch(routes({ "GET /api/v2/dayclose/departments": { body: { departments: [] } } }));
    open("/price-book/new");
    expect(await screen.findByText(says)).toBeInTheDocument();
  });

  it("shows the server's reason when a save is refused", async () => {
    mockFetch(routes({
      [`POST ${API}/items`]: {
        status: 409, body: { detail: 'An item with UPC "77" already exists.' },
      },
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("UPC"), "77");
    await userEvent.type(box("Item name"), "Coffee");
    await userEvent.selectOptions(box("Department"), "2");
    await userEvent.type(box("Retail price"), "1.5");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    const reason = await screen.findByText(/already exists/);
    // The form is longer than the window: the reason comes into sight.
    await waitFor(() => expect(reason.closest("[data-save-error]")).toHaveFocus());
    expect(box("Item name")).toHaveValue("Coffee");
  });

  it("adds a category without leaving the page", async () => {
    const calls = mockFetch(routes({
      [`POST ${API}/categories`]: {
        status: 201, body: { category: { id: 6, name: "Soda", item_count: 0 } },
      },
    }));
    open("/price-book/new");
    await userEvent.type(box("Item name"), "Cola");
    await userEvent.click(screen.getByRole("button", { name: "+ Add category" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Add category" }));
    await userEvent.type(dialog.getByLabelText(/^Category name/), "Soda");
    await userEvent.click(dialog.getByRole("button", { name: "Add category" }));
    await waitFor(() => expect(box("Category")).toHaveValue("6"));
    expect(box("Item name")).toHaveValue("Cola");
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(0);
  });
});

describe("ItemPage: how many there are of a new item", () => {
  it("a new item is counted with the same Save", async () => {
    setDisplayTimezone("America/Chicago");
    const calls = mockFetch(routes({ [`GET ${API}/products/lookup`]: lookup({}) }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("88", "Chips", "2");
    await userEvent.type(box("In stock now"), "24x"); // figures only
    expect(box("In stock now")).toHaveValue("24");
    await userEvent.click(screen.getByRole("button", { name: "Save and add another" }));
    await waitFor(() => expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(1));
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ pos_code: "88", in_stock: 24 });
    // The next one is another shelf: nobody counted it.
    await waitFor(() => expect(box("Item name")).toHaveValue(""));
    expect(box("In stock now")).toHaveValue("");
    await fillItem("89", "Dip", "3");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect((callsTo(calls, `POST ${API}/items`)[1].body as { in_stock: unknown }).in_stock).toBeNull();
  });

  it("none on the shelf is a count too", async () => {
    setDisplayTimezone("America/Chicago");
    const calls = mockFetch(routes());
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("88", "Chips", "2");
    await userEvent.type(box("In stock now"), "0");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ in_stock: 0 });
  });

  it("without a timezone Add item asks for it where the count goes", async () => {
    setDisplayTimezone("");
    const calls = mockFetch(routes());
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    expect(box("In stock now")).toBeDisabled();
    expect(screen.getByRole("link", { name: "Pick the timezone" }))
      .toHaveAttribute("href", "/settings/general");
    // The item is added all the same.
    await fillItem("88", "Chips", "2");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ in_stock: null });
  });

  it("a carton has no count of its own", async () => {
    setDisplayTimezone("America/Chicago");
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("In stock now"), "24");
    await fillCarton("5501", "Carton");
    expect(await screen.findByText("Single pack")).toBeInTheDocument();
    expect(screen.queryByLabelText(/^In stock now/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    // What was typed before it was a carton is not sent.
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ pack_of_item_id: 12, in_stock: null });
  });

  it("an item that is there already has its count on its own card", async () => {
    setDisplayTimezone("America/Chicago");
    mockFetch(routes());
    open("/price-book/9");
    expect(await screen.findByRole("button", { name: "Count now" })).toBeInTheDocument();
    expect(screen.queryByLabelText(/^In stock now/)).toBeNull();
  });
});

describe("ItemPage: the box on top finds, the UPC box is the item's own", () => {
  const found = (...rows: typeof ITEM[]) => ({
    body: { rows, page: 1, per_page: 8, total: rows.length, total_pages: 1 },
  });
  const COLA_UPC = ITEM.pos_code;

  it("part of a UPC lists the items, a click opens one with everything filled in", async () => {
    const calls = mockFetch({
      ...routes(), [`GET ${API}/items`]: found(ITEM, { ...SINGLE, pos_code: "012300000088" }),
    });
    const { router } = open("/price-book/new");
    await userEvent.type(scanBox(), "0123");
    const list = await screen.findByRole("listbox", { name: "Matching items" });
    const rows = await within(list).findAllByRole("option");
    expect(rows.map((r) => r.textContent)).toEqual([
      `Cola 12oz${COLA_UPC} · $1.99`, "Single pack012300000088 · $1.99",
    ]);
    // Nothing is chosen, and nothing looked up, while one only types.
    expect(callsTo(calls, `GET ${API}/products/lookup`)).toHaveLength(0);
    await userEvent.click(rows[0]);
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    expect(router.state.location.pathname).toBe("/price-book/9");
    expect(scanBox()).toHaveValue("");
    expect(box("UPC")).toHaveValue(COLA_UPC);
    expect(box("Item name")).toHaveValue("Cola 12oz");
    expect(box("Department")).toHaveValue("2");
    expect(box("Retail price")).toHaveValue("1.99");
  });

  it("an open item shows its UPC first, and copies it", async () => {
    const user = userEvent.setup();
    mockFetch(routes());
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    const boxes = [...document.querySelectorAll("form input")];
    expect(boxes[0]).toBe(box("UPC"));
    expect(boxes[1]).toBe(box("Item name"));
    expect(box("UPC")).toHaveValue(COLA_UPC);
    await user.click(screen.getByRole("button", { name: "Copy the UPC" }));
    expect(await navigator.clipboard.readText()).toBe(COLA_UPC);
    await user.clear(box("UPC"));
    expect(screen.getByRole("button", { name: "Copy the UPC" })).toBeDisabled();
  });

  it("sends a changed UPC, alone", async () => {
    const calls = mockFetch(routes({ [`GET ${API}/products/lookup`]: lookup({}) }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    await userEvent.clear(box("UPC"));
    await userEvent.type(box("UPC"), "049000006346");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({ pos_code: "049000006346" });
  });

  it.each(["/price-book/9", "/price-book/new"])("another item's UPC is refused at once, and opens that item (%s)", async (at) => {
    const calls = mockFetch({
      ...routes({ [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }) }),
      [`GET ${API}/items/12`]: { body: { item: SINGLE } },
      [`GET ${API}/items/12/stock`]: { body: NOT_COUNTED },
    });
    const { router } = open(at);
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.clear(box("UPC"));
    await userEvent.type(box("UPC"), "88{Enter}");
    expect(await screen.findByText(/This UPC is already Single pack\./)).toBeInTheDocument();
    expect(box("UPC")).toBeInvalid();
    if (at.endsWith("new")) {
      await userEvent.type(box("Item name"), "Again");
      await userEvent.selectOptions(box("Department"), "2");
      await userEvent.type(box("Retail price"), "1");
    }
    await userEvent.click(screen.getByRole("button", { name: /^(Add item|Save changes)$/ }));
    expect(box("UPC")).toHaveFocus();
    expect(calls.filter((c) => c.method !== "GET")).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Open Single pack" }));
    // What was typed is not thrown away without a word.
    await userEvent.click(await screen.findByRole("button", { name: "Leave" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/price-book/12"));
  });

  it("a typed UPC fills the name the shared products have, and Enter never saves", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ "049000006346": { product: PRODUCT } }),
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("UPC"), "049000006346{Enter}");
    await waitFor(() => expect(box("Item name")).toHaveValue("Coke 20oz"));
    expect(box("Department")).toHaveFocus();
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(0);
  });

  it("says so when what is typed is no UPC", async () => {
    mockFetch(routes({ [`GET ${API}/products/lookup`]: { body: scanOf({ code: "", kind: "invalid" }) } }));
    open("/price-book/new");
    await userEvent.type(box("UPC"), "x!{Enter}");
    expect(await screen.findByText(/This is not a UPC/)).toBeInTheDocument();
    expect(box("UPC")).toBeInvalid();
    await userEvent.clear(box("UPC"));
    expect(screen.queryByText(/This is not a UPC/)).toBeNull();
    await scan("0000");
    expect(await screen.findByText(/This is not a UPC/)).toBeInTheDocument();
    // It stays, to be put right.
    expect(scanBox()).toHaveValue("0000");
    expect(box("UPC")).toHaveValue("");
  });

  it("another name from the box on top never keeps the UPC of the product filled in before", async () => {
    const calls = mockFetch({
      ...routes({ [`GET ${API}/products/lookup`]: lookup({ "049000006346": { product: PRODUCT } }) }),
      [`GET ${API}/items`]: { body: { rows: [], total: 0, page: 1, per_page: 8, total_pages: 1 } },
    });
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await scan("049000006346");
    await waitFor(() => expect(box("Item name")).toHaveValue("Coke 20oz"));
    await userEvent.type(scanBox(), "Blue cup");
    await userEvent.click(await screen.findByRole("button", { name: '+ Add "Blue cup" as a new item' }));
    expect(box("Item name")).toHaveValue("Blue cup");
    expect(box("UPC")).toHaveValue("");
    expect(box("Size")).toHaveValue("");
    expect(box("UPC")).toHaveFocus();
    // The same UPC typed again is looked up again.
    await userEvent.type(box("UPC"), "049000006346{Enter}");
    await waitFor(() => expect(callsTo(calls, `GET ${API}/products/lookup`)).toHaveLength(2));
    expect(box("Item name")).toHaveValue("Blue cup");
  });

  it("says under the UPC box that it could not be looked up, and still saves", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: { status: 422, body: { detail: "No answer." } },
    }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("UPC"), "049000006346{Enter}");
    expect(await screen.findByText(/No answer\./)).toBeInTheDocument();
    expect(box("UPC")).toBeInvalid();
    await fillItem("", "Cola", "1");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await screen.findByText("the price book");
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ pos_code: "049000006346", name: "Cola" });
  });

  it("on an open item a UPC nobody has is offered as a new item, and the item stays", async () => {
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ "049000006346": { product: PRODUCT } }),
    }));
    const { router } = open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await scan("049000006346");
    expect(await screen.findByText(/049000006346 is not in your store yet/)).toBeInTheDocument();
    expect(box("UPC")).toHaveValue(COLA_UPC);
    await userEvent.click(screen.getByRole("button", { name: "Add it as a new item" }));
    await screen.findByRole("heading", { level: 1, name: "Add item" });
    expect(router.state.location.pathname).toBe("/price-book/new");
    expect(box("UPC")).toHaveValue("049000006346");
    expect(box("Item name")).toHaveValue("Coke 20oz");
  });

  it("a name nobody has starts the new item with it, and asks its UPC", async () => {
    mockFetch({ ...routes(), [`GET ${API}/items`]: found() });
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await userEvent.type(scanBox(), "Blue cup");
    await userEvent.click(await screen.findByRole("button", { name: '+ Add "Blue cup" as a new item' }));
    await screen.findByRole("heading", { level: 1, name: "Add item" });
    expect(box("Item name")).toHaveValue("Blue cup");
    expect(box("UPC")).toHaveFocus();
  });

  it("another UPC never replaces the one of a new item somebody has typed", async () => {
    mockFetch(routes({ [`GET ${API}/products/lookup`]: lookup({}) }));
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("UPC"), "11111{Enter}");
    await userEvent.type(box("Item name"), "Ice");
    await scan("22222");
    expect(await screen.findByText(/22222 is not in your store yet/)).toBeInTheDocument();
    expect(box("UPC")).toHaveValue("11111");
    expect(box("Item name")).toHaveValue("Ice");
    await userEvent.click(screen.getByRole("button", { name: "Add it as a new item" }));
    await userEvent.click(await screen.findByRole("button", { name: "Leave" }));
    await waitFor(() => expect(box("UPC")).toHaveValue("22222"));
    expect(box("Item name")).toHaveValue("");
  });
});

describe("ItemPage: prices", () => {
  async function openNew() {
    const calls = mockFetch(routes());
    open("/price-book/new");
    await screen.findByRole("option", { name: "Drinks" });
    return calls;
  }

  it("the case fills the cost of one until a person typed another", async () => {
    await openNew();
    await userEvent.type(box("Units in a case"), "24");
    await userEvent.type(box("Case cost"), "36");
    expect(box("Unit cost")).toHaveValue("1.50");
    expect(screen.getByText("Worked out from the case.")).toBeInTheDocument();
    await userEvent.type(box("Case discount"), "2.40");
    expect(box("Unit cost")).toHaveValue("1.40");
    // Its box may be folded away: the cost says what was taken off.
    expect(screen.getByText("Worked out from the case, after its $2.40 discount."))
      .toBeInTheDocument();
    // Typed by hand: the case no longer moves it, and offers its own.
    await userEvent.clear(box("Unit cost"));
    await userEvent.type(box("Unit cost"), "1.45");
    await userEvent.clear(box("Case discount"));
    expect(box("Unit cost")).toHaveValue("1.45");
    const hint = screen.getByText(/From the case: \$1\.50/);
    await userEvent.click(within(hint).getByRole("button", { name: "Use" }));
    expect(box("Unit cost")).toHaveValue("1.50");
  });

  it("margin and price work both ways", async () => {
    await openNew();
    expect(box("Margin %")).toBeDisabled(); // no cost yet
    await userEvent.type(box("Unit cost"), "1.5");
    await userEvent.type(box("Retail price"), "2.5");
    expect(box("Margin %")).toHaveValue("40.00");
    await userEvent.clear(box("Margin %"));
    await userEvent.type(box("Margin %"), "41");
    // Not yet 40.94, the margin of the whole-cent price.
    expect(box("Margin %")).toHaveValue("41");
    expect(box("Retail price")).toHaveValue("2.54");
    await userEvent.tab();
    expect(box("Margin %")).toHaveValue("40.94");
    const side = within(screen.getByRole("complementary"));
    expect(side.getByText("$1.04")).toBeInTheDocument(); // profit on one
    expect(side.getByText("40.94%")).toBeInTheDocument();
    // Emptied, the price is the one it was, not what the item costs.
    await userEvent.clear(box("Margin %"));
    expect(box("Retail price")).toHaveValue("2.54");
  });

  it("suggests a price ending in 9 for the margin goal", async () => {
    await openNew();
    await userEvent.type(box("Unit cost"), "1.5");
    await userEvent.type(box("Margin goal"), "40");
    const hint = screen.getByText(/Suggested price: \$2\.59/);
    await userEvent.click(within(hint).getByRole("button", { name: "Use" }));
    expect(box("Retail price")).toHaveValue("2.59");
    expect(screen.getByText("Your price meets this goal.")).toBeInTheDocument();
  });

  it("says the margin with the rebate and leaves the cost alone", async () => {
    await openNew();
    await userEvent.type(box("Units in a case"), "10");
    await userEvent.type(box("Case cost"), "15");
    await userEvent.type(box("Retail price"), "2.5");
    await userEvent.type(box("Case rebate"), "2.5");
    expect(screen.getByText("Margin after rebate: 50.00%")).toBeInTheDocument();
    expect(box("Unit cost")).toHaveValue("1.50");
  });

  it("joining a price group takes its price", async () => {
    await openNew();
    await userEvent.selectOptions(box("Price group"), "5");
    expect(box("Retail price")).toHaveValue("2.29");
    expect(screen.getByText("Price of the group: $2.29")).toBeInTheDocument();
    await userEvent.clear(box("Retail price"));
    await userEvent.type(box("Retail price"), "2.49");
    expect(screen.getByText(/also changes 6 more items in the group “Soda 20 oz”/)).toBeInTheDocument();
  });
});

describe("ItemPage: an item the store has", () => {
  it("opens with its figures and sends only what was changed", async () => {
    const calls = mockFetch(routes());
    open("/price-book/9");
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Cola 12oz");
    expect(box("Retail price")).toHaveValue("1.99");
    expect(box("Case cost")).toHaveValue("20.40");
    expect(screen.queryByRole("checkbox", { name: /Repeat last/ })).toBeNull();
    await userEvent.type(box("Item name"), " can");
    await userEvent.clear(box("Case cost"));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    // The cost and the price may have moved since: they are not typed now.
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({
      name: "Cola 12oz can",
      case_size: 24, case_cost: null, case_discount: null,
    });
  });

  it("sends a case as one, with the cost it makes", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/items/9`]: { body: { item: { ...ITEM, case_size: 12, case_cost: 20.4, cost: 1.7 } } },
    }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    await userEvent.clear(box("Units in a case"));
    await userEvent.type(box("Units in a case"), "24");
    await userEvent.clear(box("Case cost"));
    await userEvent.type(box("Case cost"), "40.80");
    expect(box("Unit cost")).toHaveValue("1.70");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({
      case_size: 24, case_cost: 40.8, case_discount: null, cost: 1.7,
    });
  });

  it("a rebate alone says nothing about the case", async () => {
    const calls = mockFetch(routes());
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    await userEvent.type(box("Case rebate"), "2");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({ case_rebate: 2 });
  });

  it("sends the price it showed with the price group it joins", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/items/9`]: { body: { item: { ...ITEM, price: 2.29 } } },
    }));
    open("/price-book/9");
    await screen.findByRole("option", { name: "Soda 20 oz" });
    // The register may have changed the item's price since.
    await userEvent.selectOptions(box("Price group"), "5");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({ price_group_id: 5, price: 2.29 });
  });

  it("says what the department has, and sends only a choice of its own", async () => {
    const calls = mockFetch(routes());
    open("/price-book/9");
    await screen.findByRole("option", { name: "Drinks" });
    expect(box("Sales tax")).toHaveDisplayValue("Taxable · 8.25% (like Drinks)");
    expect(box("Minimum age")).toHaveDisplayValue("No limit (like Drinks)");
    expect(box("EBT can pay")).toHaveDisplayValue("Yes (like Drinks)");
    await userEvent.selectOptions(box("Sales tax"), "Non taxable");
    await userEvent.selectOptions(box("Minimum age"), "21+");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({
      is_taxable: false, min_age: 21,
    });
  });

  it("asks before it changes the price of a whole group", async () => {
    let first = true;
    const calls = mockFetch(routes({
      [`GET ${API}/items/9`]: { body: { item: { ...ITEM, price_group_id: 5, price: 2.29 } } },
      [`PUT ${API}/items/9`]: () => {
        if (!first) return { body: { item: ITEM } };
        first = false;
        return {
          status: 409,
          body: { detail: { code: "price_group", message: "x", group: "Soda 20 oz", count: 5 } },
        };
      },
    }));
    open("/price-book/9");
    await screen.findByRole("option", { name: "Soda 20 oz" });
    await userEvent.clear(box("Retail price"));
    await userEvent.type(box("Retail price"), "2.49");
    // Five others: the item itself is one of the six.
    expect(screen.getByText(/also changes 5 more items/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("5 more items in this price group also become $2.49.")).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: "Change them all" }));
    await screen.findByText("the price book");
    expect(callsTo(calls, `PUT ${API}/items/9`)
      .map((c) => (c.body as { price_whole_group: boolean }).price_whole_group))
      .toEqual([undefined, true]);
  });

  it("links the item sold with it by its code, never itself", async () => {
    let answer = scanOf({ item: ITEM });
    const calls = mockFetch(routes({ [`GET ${API}/products/lookup`]: () => ({ body: answer }) }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    await userEvent.type(box("Linked item"), "012345678905{Enter}");
    expect(await screen.findByText(/That is this item/)).toBeInTheDocument();
    answer = scanOf({ item: { ...ITEM, id: 12, pos_code: "88", name: "Bottle deposit" } });
    await userEvent.clear(box("Linked item"));
    await userEvent.type(box("Linked item"), "88{Enter}");
    expect(await screen.findByText("Bottle deposit")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    expect(body(calls, `PUT ${API}/items/9`)).toMatchObject({ linked_item_id: 12 });
  });

  it("must a quantity be typed only where one may be", async () => {
    mockFetch(routes());
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    expect(screen.getByLabelText(/must type a quantity/)).toBeEnabled();
    await userEvent.click(screen.getByLabelText(/can type a quantity/));
    expect(screen.getByLabelText(/must type a quantity/)).toBeDisabled();
  });

  it("asks before leaving with changes", async () => {
    mockFetch(routes());
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    await userEvent.type(box("Item name"), "!");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText(/changes on this item that are not saved/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Leave" }));
    expect(await screen.findByText("the price book")).toBeInTheDocument();
  });

  it("a carton says which item it holds, and takes its cost", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
      [`GET ${API}/items/9`]: { body: { item: { ...ITEM, cost: 0, case_size: null, case_cost: null } } },
    }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    expect(box("Low stock at")).toBeInTheDocument();
    await userEvent.type(box("A pack of"), "88{Enter}");
    expect(await screen.findByText("Single pack")).toBeInTheDocument();
    // The single is counted, not the carton.
    expect(screen.queryByLabelText(/^Low stock at/)).toBeNull();
    await userEvent.type(box("How many it holds"), "10");
    expect(box("Unit cost")).toHaveValue("61.00");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    // The page filled the cost in: nobody typed one.
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({
      pack_of_item_id: 12, pack_units: 10,
    });
  });

  it("sends a cost typed beside another number in the carton", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/items/9`]: { body: { item: {
        ...ITEM, cost: 36, case_size: null, case_cost: null,
        pack_of_item_id: 12, pack_of_code: "88", pack_of_name: "Single pack", pack_units: 10,
      } } },
    }));
    open("/price-book/9");
    const holds = await screen.findByLabelText(/^How many it holds/);
    await userEvent.clear(holds);
    await userEvent.type(holds, "12");
    expect(box("Unit cost")).toHaveValue("36.00");
    await userEvent.clear(box("Unit cost"));
    await userEvent.type(box("Unit cost"), "43.20");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({ pack_units: 12, cost: 43.2 });
  });

  it("a carton of one is refused before it is sent", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/items/9`]: {
        body: { item: { ...ITEM, pack_of_item_id: 12, pack_of_code: "12", pack_of_name: "Pack", pack_units: 10 } },
      },
    }));
    open("/price-book/9");
    const holds = await screen.findByLabelText(/^How many it holds/);
    await userEvent.clear(holds);
    await userEvent.type(holds, "1");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/2 or more/)).toBeInTheDocument();
    expect(holds).toHaveFocus();
    expect(callsTo(calls, `PUT ${API}/items/9`)).toHaveLength(0);
  });

  it("shows how many are left, and counts it there", async () => {
    let shelf: ItemStock = NOT_COUNTED;
    const calls = mockFetch({
      ...routes({ [`GET ${API}/items/9/stock`]: () => ({ body: shelf }) }),
      [`POST ${API}/items/9/count`]: () => {
        shelf = {
          ...NOT_COUNTED, sales_through: "2026-12-24",
          stock: {
            item_id: 9, pos_code: ITEM.pos_code, name: ITEM.name,
            department_name: "Drinks", stock_min: null, is_low: false,
            on_hand: 53, counted: 53, counted_at: "2026-12-25T18:00:00",
            counted_by: "Sara", received: 0, sold: 0, value: 45.05,
          },
        };
        return { body: shelf };
      },
    });
    open("/price-book/9");
    expect(await screen.findByText(/Not counted yet/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Count now" }));
    const popup = await screen.findByRole("dialog", { name: "Count stock" });
    await userEvent.type(within(popup).getByLabelText(/^Cases/), "2");
    await userEvent.type(within(popup).getByLabelText(/^Single items/), "5");
    expect(within(popup).getByText("53 in all")).toBeInTheDocument();
    await userEvent.click(within(popup).getByRole("button", { name: "Save count" }));
    expect(await screen.findByText("On hand")).toBeInTheDocument();
    expect(body(calls, `POST ${API}/items/9/count`)).toEqual({ quantity: 53 });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Stop counting" })).toBeInTheDocument();
  });

  it("asks for the store's timezone before the first count", async () => {
    mockFetch(routes({
      [`GET ${API}/items/9/stock`]: { body: { ...NOT_COUNTED, needs_timezone: true } },
    }));
    open("/price-book/9");
    expect(await screen.findByRole("link", { name: "Pick the timezone" }))
      .toHaveAttribute("href", "/settings/general");
    expect(screen.queryByRole("button", { name: "Count now" })).toBeNull();
  });

  it("keeps the purchases from a person without that box", async () => {
    setCurrentIdentity({ ...TEST_ADMIN, permissions: ["catalog.read", "catalog.update"] });
    mockFetch(routes());
    open("/price-book/9?tab=purchases");
    expect(await screen.findByRole("tab", { name: "Price history" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Purchases" })).toBeNull();
  });

  it("lists every time it was bought", async () => {
    mockFetch({
      ...routes(),
      [`GET ${API}/items/9/purchases`]: {
        body: {
          rows: [
            { id: 2, invoice_id: 7, invoice_number: "INV-7", invoice_date: "2026-12-20", vendor_name: "Coca-Cola", quantity: 2, buy_unit: "case", units_per_case: 24, is_return: false, unit_cost: 22.8, line_total: 45.6, cost_of_one: 0.95 },
            { id: 1, invoice_id: 6, invoice_number: "INV-6", invoice_date: "2026-12-01", vendor_name: "Coca-Cola", quantity: 3, buy_unit: "each", units_per_case: null, is_return: true, unit_cost: 0.85, line_total: 2.55, cost_of_one: 0.85 },
          ],
          total: 2, page: 1, total_pages: 1,
        },
      },
    });
    open("/price-book/9");
    await userEvent.click(await screen.findByRole("tab", { name: "Purchases" }));
    const newest = (await screen.findByText("INV-7")).closest("tr")!;
    expect(newest).toHaveTextContent("2 cases of 24");
    expect(newest).toHaveTextContent("$0.95");
    const back = screen.getByText("INV-6").closest("tr")!;
    expect(back).toHaveTextContent("Sent back");
    expect(back).toHaveTextContent("-$2.55");
  });

  it("lists its price history", async () => {
    mockFetch({
      ...routes(),
      [`GET ${API}/items/9/changes`]: {
        body: {
          rows: [
            { id: 2, changed_at: "2026-12-20T18:00:00", sold_at: null, price: 2.49, cost: 1.5, source: "item", user_name: "Sara" },
            { id: 1, changed_at: "2026-10-02T18:00:00", sold_at: "2026-10-02T13:00:00", price: 1.99, cost: 0, source: "register", user_name: "" },
          ],
          total: 2, page: 1, total_pages: 1,
        },
      },
    });
    setDisplayTimezone("Asia/Karachi");
    open("/price-book/9");
    await userEvent.click(await screen.findByRole("tab", { name: "Price history" }));
    const newest = (await screen.findByText("Sara")).closest("tr")!;
    expect(newest).toHaveTextContent("$2.49");
    expect(newest).toHaveTextContent("39.76%");
    expect(newest).toHaveTextContent("Item page");
    // A person's change is a real moment, on the display clock; the
    // register's is the sale's own time, as the register wrote it.
    expect(newest).toHaveTextContent("Dec 20, 2026, 23:00");
    expect(screen.getByText("Register").closest("tr")).toHaveTextContent("—");
    expect(screen.getByText("Oct 2, 2026, 13:00")).toBeInTheDocument();
    // The form behind it is out of sight, with what was typed kept.
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  });

  it("says when it cannot be opened", async () => {
    mockFetch(routes({ [`GET ${API}/items/9`]: { status: 404, body: { detail: "Item not found." } } }));
    open("/price-book/9");
    expect(await screen.findByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("reads in Spanish", async () => {
    mockFetch(routes());
    setLanguage("es");
    open("/price-book/9");
    expect(await screen.findByRole("heading", { name: "Datos del precio" })).toBeInTheDocument();
    expect(englishLeftovers(document.body, ["item.", "itemList.", "pb.", "stock.", "count.", "bought."])).toEqual([]);
  });
});
