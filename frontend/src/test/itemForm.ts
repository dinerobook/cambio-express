import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { ItemStock, ScanLookup } from "../api/catalog";
import { callsTo, type mockFetch, type MockHandler, type MockRequest } from "./fetchMock";
import { ITEM, scanOf } from "./priceBookItem";

// What the tests of an item's boxes share: its page (ItemPage.test.tsx)
// and the Add item popup (AddItemModal.test.tsx) are one form.

export const API = "/api/v2/catalog";
export const DEPARTMENT = {
  id: 2, name: "Drinks", pos_code: "2", is_taxable: true, tax_rate: 0.0825,
  min_age: null, is_ebt: true, is_discountable: true, nacs_code: "7",
};
export const PRODUCT = {
  id: 3, code: "049000006346", name: "Coke 20oz", size: "20oz",
  is_verified: false,
};
export const NOT_COUNTED: ItemStock = {
  item: {
    item_id: 9, pos_code: ITEM.pos_code, name: ITEM.name, case_size: 24,
    packs: [],
  },
  stock: null, sales_through: null, needs_timezone: false,
};
export const SINGLE = { ...ITEM, id: 12, pos_code: "88", name: "Single pack", cost: 6.1 };
export const GROUP = { id: 5, name: "Soda 20 oz", item_count: 6, price: 2.29 };

/** What the server says to an item's form. */
export function routes(over: Record<string, MockHandler> = {}): Record<string, MockHandler> {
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

/** A box by how its label starts. */
export const box = (label: string) => screen.getByLabelText(new RegExp(`^${label}`));
/** The box on top, which finds. */
export const scanBox = () => screen.getByLabelText(/^Scan an item/);
/** A scanner puts the whole code in at once and presses Enter. */
export async function scan(code: string) {
  await userEvent.click(scanBox());
  await userEvent.paste(code);
  await userEvent.keyboard("{Enter}");
}

/** The server's answer for each UPC; any other is a new one. */
export const lookup = (byCode: Record<string, Partial<ScanLookup>>) => ({ url }: MockRequest) => {
  const code = url.searchParams.get("code") ?? "";
  return { body: scanOf({ code, ...byCode[code] }) };
};
/** The items the box on top lists. */
export const found = (...rows: typeof ITEM[]) => ({
  body: { rows, page: 1, per_page: 8, total: rows.length, total_pages: 1 },
});
/** What was sent there first. */
export const body = (calls: ReturnType<typeof mockFetch>, key: string) =>
  callsTo(calls, key)[0].body as Record<string, unknown>;
