import { useState } from "react";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AddItemModal } from "./AddItemModal";
import { setDisplayTimezone } from "../lib/datetime";
import type { NewItemStart } from "../lib/findItem";
import { SEED_GROUPS, SEED_TYPES, seedSuggestion } from "../test/departmentTypes";
import { callsTo, mockFetch, type MockRequest } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import {
  API, body, box, DEPARTMENT, found, lookup, PRODUCT, routes, scan, scanBox, SINGLE,
} from "../test/itemForm";
import { pause, startKeyClock } from "../test/keyClock";
import { ITEM, scanOf } from "../test/priceBookItem";
import { renderRouteWithGuard, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";

// Add item, a popup over the page it was asked on (owner, 2026-12-30).
// Pinned here:
//   - Nothing in it leaves the page: Save closes it, "Save and add
//     another" empties it, a UPC that is an item already says whose it is.
//   - What was typed is never lost without a question.
//   - The box on top only finds (owner, 2026-12-28): a UPC the store
//     does not have goes into the item's own UPC box, with the name when
//     the shared products know it.
//   - Price and margin work both ways; the case fills the cost of one
//     until a person typed another.
//   - An empty store (no departments, no lists) can add an item.
//   - A cost is sent when a person typed it, never what the form filled
//     in.

function Behind({ start }: { start?: NewItemStart }) {
  const [adding, setAdding] = useState(true);
  return (
    <>
      <p>the price book</p>
      {adding && <AddItemModal start={start} onClose={() => setAdding(false)} />}
    </>
  );
}
const open = (at = "/price-book", start?: NewItemStart) => renderRouteWithGuard(
  <Behind start={start} />, { path: "/price-book", at, from: "/dashboard" },
);
/** It went, and the page behind it did not. */
async function closed() {
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.getByText("the price book")).toBeInTheDocument();
}
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));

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

beforeEach(() => signInAs());
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); setLanguage("en"); });

describe("AddItemModal: from the first scan to Save", () => {
  it("fills the name from the shared products and moves on to the department", async () => {
    const calls = mockFetch(routes({ [`GET ${API}/products/lookup`]: { body: scanOf({ product: PRODUCT }) } }));
    open();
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
    await closed();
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
    open();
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
    open();
    await userEvent.type(scanBox(), "049000006346");
    await userEvent.click(screen.getAllByRole("button", { name: "Find" })[0]);
    expect(await screen.findByText(/We filled in the UPC\. Type the name/)).toBeInTheDocument();
    expect(box("UPC")).toHaveValue("049000006346");
    expect(box("Item name")).toHaveFocus();
  });

  it("does not save without a UPC", async () => {
    const calls = mockFetch(routes());
    open();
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
    open();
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
    open();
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
    await closed();
    expect(body(calls, `POST ${API}/items`)).toMatchObject({
      pack_of_item_id: 12, pack_units: 10, cost: sent,
    });
  });

  it.each(["", "6"])("no carton after all: what the page filled in goes again (case %s)", async (units) => {
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
    }));
    open();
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
    open();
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
    await closed();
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
    open();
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
    await closed();
    expect(callsTo(calls, `POST ${API}/items`).map((c) => c.body)).toEqual([
      expect.objectContaining({ cost: 1.7, case_size: 24, case_cost: 40.8, pack_of_item_id: null }),
      expect.objectContaining({
        cost: 0, case_size: null, case_cost: null, pack_of_item_id: 12, pack_units: Number(units),
      }),
    ]);
  }, 15_000);

  it("a repeated cost is saved on the next item, unless its case says another", async () => {
    const calls = mockFetch(routes());
    open();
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
    await closed();
    expect(callsTo(calls, `POST ${API}/items`).map((c) => (c.body as { cost: number }).cost))
      .toEqual([1.7, 1.7, 2]);
  }, 15_000);

  it("a carton whose case is erased costs what its singles do again", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
    }));
    open();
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
    await closed();
    expect(body(calls, `POST ${API}/items`)).toMatchObject({
      cost: 0, case_size: 6, case_cost: null, pack_units: 12,
    });
  }, 15_000);

  it("a carton's own case says its cost, over what the page filled in", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillCarton("77", "Carton");
    expect(box("Unit cost")).toHaveValue("61.00");
    await userEvent.type(box("Units in a case"), "6");
    expect(box("Unit cost")).toHaveValue("61.00");
    await userEvent.type(box("Case cost"), "387");
    expect(box("Unit cost")).toHaveValue("64.50");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await closed();
    expect(body(calls, `POST ${API}/items`)).toMatchObject({
      cost: 64.5, case_size: 6, case_cost: 387, pack_units: 10,
    });
  });

  it("lets a brand new store add an item before it has a department", async () => {
    const calls = mockFetch(routes({
      "GET /api/v2/dayclose/departments": { body: { departments: [] } },
      [`GET ${API}/products/lookup`]: lookup({}),
    }));
    open();
    await screen.findByText("You have no departments yet.");
    expect(box("Department")).not.toBeRequired();
    await userEvent.type(box("UPC"), "77");
    await userEvent.type(box("Item name"), "Coffee");
    await userEvent.type(box("Retail price"), "1.5");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await closed();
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
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Marlboro Gold", "9.5");
    await userEvent.click(screen.getByRole("button", { name: "+ Add department" }));
    const add = within(await screen.findByRole("dialog", { name: "Add department" }));
    await userEvent.type(add.getByRole("textbox", { name: /^Name/ }), "Cigarettes");
    await userEvent.selectOptions(add.getByRole("combobox", { name: /^Department Type/ }), "merchandise");
    const save = add.getByRole("button", { name: "Add department" });
    await waitFor(() => expect(save).toBeEnabled());
    await userEvent.click(save);
    await waitFor(() => expect(box("Department")).toHaveDisplayValue("Cigarettes"));
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await closed();
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ name: "Marlboro Gold", department_id: 7 });
  });

  it("who may not add a department has no button for it", async () => {
    signInAs({ without: ["departments.create"] });
    mockFetch(routes());
    open();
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
    open();
    expect(await screen.findByText(says)).toBeInTheDocument();
  });

  it("shows the server's reason when a save is refused", async () => {
    mockFetch(routes({
      [`POST ${API}/items`]: {
        status: 409, body: { detail: 'An item with UPC "77" already exists.' },
      },
    }));
    open();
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
    open();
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

describe("AddItemModal: it is a popup", () => {
  it("closes at once when nothing was typed", async () => {
    mockFetch(routes({ [`GET ${API}/products/lookup`]: { body: scanOf({ product: PRODUCT }) } }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    // A UPC, and the name that came with it, is no work to lose.
    await scan("049000006346");
    await waitFor(() => expect(box("Item name")).toHaveValue("Coke 20oz"));
    await press("Cancel");
    await closed();
  });

  it.each([
    ["the cross", () => press("Close window")],
    ["Escape", () => userEvent.keyboard("{Escape}")],
    ["Cancel", () => press("Cancel")],
    ["a click beside it", async () => {
      // Not the second press of a double click on what opened it.
      await new Promise((go) => { setTimeout(go, 510); });
      await userEvent.click(screen.getByRole("dialog").parentElement!);
    }],
  ])("asks before it closes on something typed (%s)", async (_, leave) => {
    mockFetch(routes());
    open();
    await userEvent.type(box("Item name"), "Ice");
    await leave();
    const asked = () => screen.findByRole("dialog", { name: "Discard unsaved changes?" });
    await userEvent.click(within(await asked()).getByRole("button", { name: "Keep editing" }));
    expect(box("Item name")).toHaveValue("Ice");
    await press("Cancel");
    await userEvent.click(within(await asked()).getByRole("button", { name: "Close without saving" }));
    await closed();
  });

  it("Enter saves the item and closes, like the button", async () => {
    const calls = mockFetch(routes());
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await userEvent.type(box("Item name"), "{Enter}");
    await closed();
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(1);
    expect(screen.getByText("Cola 12oz added to the price book.")).toBeInTheDocument();
  });

  it("a double click on Save adds one item", async () => {
    let answer = () => {};
    const calls = mockFetch(routes({
      [`POST ${API}/items`]: () => new Promise((go) => {
        answer = () => go({ status: 201, body: { item: ITEM } });
      }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await userEvent.dblClick(screen.getByRole("button", { name: "Add item" }));
    await userEvent.type(box("Item name"), "{Enter}");
    fireEvent.submit(screen.getByRole("form", { name: "Add item" }));
    // While it is on its way it cannot be closed either.
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    answer();
    await closed();
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(1);
  });

  it("says whose the UPC is, and opens that item only when asked", async () => {
    mockFetch(routes({ [`GET ${API}/products/lookup`]: { body: scanOf({ item: ITEM }) } }));
    const { router } = open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("Item name"), "Ice");
    await scan("012345678905");
    expect(await screen.findByText("Cola 12oz is already in your store.")).toBeInTheDocument();
    expect(box("Item name")).toHaveValue("Ice");
    expect(box("UPC")).toHaveValue("");
    expect(router.state.location.pathname).toBe("/price-book");
    await press("Open Cola 12oz");
    const asked = await screen.findByRole("dialog", { name: "Discard unsaved changes?" });
    await userEvent.click(within(asked).getByRole("button", { name: "Leave" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/price-book/9"));
  });

  it("part of a name lists the store's items, and a click says it is there", async () => {
    mockFetch({ ...routes(), [`GET ${API}/items`]: found(ITEM) });
    const { router } = open();
    await userEvent.type(scanBox(), "Cola");
    await userEvent.click(await screen.findByRole("option", { name: /Cola 12oz/ }));
    expect(await screen.findByText("Cola 12oz is already in your store.")).toBeInTheDocument();
    expect(scanBox()).toHaveValue("");
    await press("Open Cola 12oz"); // nothing typed: nothing asked
    await waitFor(() => expect(router.state.location.pathname).toBe("/price-book/9"));
  });

  it("another item's UPC is refused at once, and opens that item", async () => {
    const calls = mockFetch(routes({ [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }) }));
    const { router } = open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("UPC"), "88{Enter}");
    expect(await screen.findByText(/This UPC is already Single pack\./)).toBeInTheDocument();
    expect(box("UPC")).toBeInvalid();
    await userEvent.type(box("Item name"), "Again");
    await userEvent.selectOptions(box("Department"), "2");
    await userEvent.type(box("Retail price"), "1");
    await press("Add item");
    expect(box("UPC")).toHaveFocus();
    expect(calls.filter((c) => c.method !== "GET")).toEqual([]);
    await press("Open Single pack");
    await userEvent.click(await screen.findByRole("button", { name: "Leave" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/price-book/12"));
  });

  it.each(["Add item", "Save and add another"])("one scanned while another is being typed waits, and is the next item after %j", async (button) => {
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ "049000006346": { product: PRODUCT } }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await scan("049000006346");
    expect(await screen.findByText(/049000006346 is not in your store yet/)).toBeInTheDocument();
    expect(box("UPC")).toHaveValue("77");
    // Another UPC for this one: the scanned one still waits.
    await userEvent.type(box("UPC"), "78{Enter}");
    await waitFor(() => expect(box("Department")).toHaveFocus());
    expect(screen.getByText(/049000006346 is not in your store yet/)).toBeInTheDocument();
    await press(button);
    await waitFor(() => expect(box("UPC")).toHaveValue("049000006346"));
    expect(box("Item name")).toHaveValue("Coke 20oz");
    expect(box("Retail price")).toHaveValue("");
    expect(callsTo(calls, `POST ${API}/items`).map((c) => (c.body as { pos_code: string }).pos_code))
      .toEqual(["78"]);
    // It is in the boxes now, and waits no more.
    await userEvent.selectOptions(box("Department"), "2");
    await userEvent.type(box("Retail price"), "2");
    await press("Add item");
    await closed();
  });

  it("one that waits and is typed by hand is not the next item too", async () => {
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ "049000006346": { product: PRODUCT } }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await scan("049000006346");
    await screen.findByText(/049000006346 is not in your store yet/);
    await userEvent.clear(box("UPC"));
    await userEvent.type(box("UPC"), "049000006346{Enter}");
    await waitFor(() => expect(screen.queryByText(/is not in your store yet/)).toBeNull());
    await press("Add item");
    await closed();
  });

  it.each([
    ["with a zero in front", "0049000006346", "Add item"],
    ["and not looked up yet", "049000006346", "Add item"],
    ["and not looked up yet", "049000006346", "Save and add another"],
  ])("one that waits and is typed by hand %s is the item just saved (%s, %s)", async (how, waits, button) => {
    const CODE = "049000006346";
    let saved = false;
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: (request) => {
        const code = request.url.searchParams.get("code") ?? "";
        const its = [CODE, waits].includes(code);
        // The box's own lookup of what was typed: slower than the save.
        if (its && how.startsWith("and") && !saved && screen.queryByText(/is not in your store yet/)) {
          return new Promise(() => {});
        }
        return { body: scanOf({ code: its ? CODE : code, item: its && saved ? { ...ITEM, id: 50 } : null }) };
      },
      [`POST ${API}/items`]: () => {
        saved = true;
        return { status: 201, body: { item: { ...ITEM, id: 50 } } };
      },
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await scan(waits);
    await screen.findByText(`${waits} is not in your store yet.`);
    await userEvent.clear(box("UPC"));
    await userEvent.type(box("UPC"), CODE);
    await press(button);
    if (button === "Add item") await closed();
    else {
      await waitFor(() => expect(callsTo(calls, `GET ${API}/products/lookup`).length).toBeGreaterThan(3));
      await act(async () => { await new Promise((go) => { setTimeout(go, 0); }); });
      expect(box("UPC")).toHaveValue("");
      expect(screen.queryByText(/already in your store/)).toBeNull();
    }
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(1);
  });

  it.each([
    ["is no UPC", { body: scanOf({ code: "", kind: "invalid" }) }, /This is not a UPC/],
    ["could not be looked up", { status: 500, body: { detail: "Try again." } }, "Try again."],
  ])("one that %s is told and holds nothing", async (_, answer, says) => {
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: (request) => (
        request.url.searchParams.get("code") === "???1" ? answer : lookup({})(request)),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await scan("???1");
    await screen.findByText(says);
    expect(scanBox()).toHaveValue("???1");
    await press("Add item");
    await closed();
  });

  it("what was typed meanwhile keeps the popup open when the one that waited is the item just saved", async () => {
    const CODE = "0049000006346";
    let saved = false;
    let tell = () => {};
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: ({ url }) => {
        const code = url.searchParams.get("code") ?? "";
        const its = { body: scanOf({ code, item: saved ? { ...ITEM, id: 50 } : null }) };
        return saved ? new Promise((go) => { tell = () => go(its); }) : its;
      },
      [`POST ${API}/items`]: () => {
        saved = true;
        return { status: 201, body: { item: { ...ITEM, id: 50 } } };
      },
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await scan(CODE);
    await screen.findByText(`${CODE} is not in your store yet.`);
    await userEvent.clear(box("UPC"));
    await userEvent.type(box("UPC"), CODE.slice(1));
    await press("Add item");
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    await userEvent.type(box("Item name"), "Snow");
    await act(async () => { tell(); await new Promise((go) => { setTimeout(go, 0); }); });
    expect(box("Item name")).toHaveValue("Snow");
  });

  it("another item that takes the place of a typed one starts like the last saved one too", async () => {
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ "049000006346": { product: PRODUCT } }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.click(screen.getByRole("checkbox", { name: /^Repeat last values/ }));
    await fillItem("77", "Ice", "2");
    await press("Save and add another");
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    await userEvent.type(box("UPC"), "78");
    await userEvent.type(box("Item name"), "Snow");
    await scan("049000006346");
    await userEvent.click(await screen.findByRole("button", { name: "Add it as a new item" }));
    await userEvent.click(await screen.findByRole("button", { name: "Add the other item" }));
    await waitFor(() => expect(box("UPC")).toHaveValue("049000006346"));
    expect(box("Item name")).toHaveValue("Coke 20oz");
    expect(box("Department")).toHaveValue("2");
    expect(box("Retail price")).toHaveValue("2.00");
    // It came by itself: nothing to lose yet.
    await press("Cancel");
    await closed();
  });

  it("what was typed to find another item is gone with the item it was for", async () => {
    mockFetch(routes());
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await userEvent.type(box("A pack of"), "5555{Enter}");
    await userEvent.type(box("Linked item"), "6666{Enter}");
    expect(await screen.findAllByText(/^No item in your store has this UPC/)).toHaveLength(2);
    await press("Save and add another");
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    expect(box("A pack of")).toHaveValue("");
    expect(box("Linked item")).toHaveValue("");
    expect(screen.queryByText(/^No item in your store has this UPC/)).toBeNull();
  });

  it.each(["A pack of", "Linked item"])("%s found after the item was saved is not the next item's", async (label) => {
    let answer = () => {};
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: (request) => (request.url.searchParams.get("code") === "5555"
        ? new Promise((go) => { answer = () => go(lookup({ 5555: { item: SINGLE } })(request)); })
        : lookup({})(request)),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await userEvent.type(box(label), "5555{Enter}");
    await press("Save and add another");
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    await act(async () => { answer(); await new Promise((go) => { setTimeout(go, 0); }); });
    expect(box(label)).toHaveValue("");
    await fillItem("78", "Snow", "3");
    await press("Add item");
    await closed();
    expect(callsTo(calls, `POST ${API}/items`)[1].body)
      .toMatchObject({ pos_code: "78", linked_item_id: null, pack_of_item_id: null });
  });

  it("the browser's Back after Open does not open the popup again", async () => {
    mockFetch(routes({ [`GET ${API}/products/lookup`]: { body: scanOf({ item: ITEM }) } }));
    const { router } = open("/price-book?add=1"); // an old link
    await scan("012345678905");
    await userEvent.click(await screen.findByRole("button", { name: "Open Cola 12oz" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/price-book/9"));
    await act(() => router.navigate(-1));
    expect(router.state.location.pathname).toBe("/dashboard");
  });

  it("reads in Spanish", async () => {
    mockFetch(routes());
    setLanguage("es");
    open();
    const dialog = await screen.findByRole("dialog", { name: "Agregar artículo" });
    expect(await within(dialog).findByRole("heading", { name: "Datos del precio" })).toBeInTheDocument();
    expect(englishLeftovers(dialog, ["item.", "itemList.", "pb.", "count."])).toEqual([]);
  });
});

describe("AddItemModal: a scan at the wrong moment", () => {
  const CODE = "049000006346";
  const SAVE = `POST ${API}/items`;
  /** Saves "Ice"; the server answers when it is told to. */
  async function saving(button: string, over: Parameters<typeof routes>[0] = {}) {
    let answer: (says: { status?: number; body: unknown }) => void = () => {};
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ [CODE]: { product: PRODUCT } }),
      [SAVE]: () => new Promise((go) => { answer = go; }), ...over,
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await press(button);
    startKeyClock();
    return {
      calls,
      answer: async (says = { status: 201, body: { item: ITEM } as unknown }) => {
        await act(async () => { answer(says); await new Promise((go) => { setTimeout(go, 60); }); });
      },
    };
  }

  it.each([
    ["Save and add another", "half"], ["Save and add another", "all"],
    ["Add item", "half"], ["Add item", "all"],
  ])("scanned before %j is answered (%s of it), it is the next item", async (button, part) => {
    const { calls, answer } = await saving(button);
    // The clock stands, so a busy computer makes no pause in the scan.
    const clock = vi.spyOn(performance, "now").mockReturnValue(performance.now());
    if (part === "half") {
      await userEvent.keyboard(CODE.slice(0, 5));
      await answer();
      await userEvent.keyboard(`${CODE.slice(5)}{Enter}`);
    } else {
      await userEvent.keyboard(`${CODE}{Enter}`);
      await answer();
    }
    clock.mockRestore();
    await waitFor(() => expect(box("UPC")).toHaveValue(CODE));
    // Its own boxes, nothing of the one that was saved.
    expect(box("Item name")).toHaveValue("Coke 20oz");
    expect(box("Retail price")).toHaveValue("");
    expect(box("Department")).toHaveValue("");
    expect(screen.queryByText(/is not in your store yet/)).toBeNull();
    expect(screen.getByText("Cola 12oz added to the price book.")).toBeInTheDocument();
    expect(callsTo(calls, SAVE)).toHaveLength(1);
    expect(callsTo(calls, `GET ${API}/products/lookup`).map((c) => c.path).filter(
      (path) => !path.includes(CODE) && !path.includes("code=77"),
    )).toEqual([]);
  });

  it("scanned before Add item was pressed, and looked up while it saves, it is the next item", async () => {
    startKeyClock();
    let lookedUp = () => {};
    let saved = () => {};
    let first = true;
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: (request) => {
        const found = lookup({ [CODE]: { product: PRODUCT } })(request);
        if (!first) return found;
        first = false;
        return new Promise((go) => { lookedUp = () => go(found); });
      },
      [SAVE]: () => new Promise((go) => { saved = () => go({ status: 201, body: { item: ITEM } }); }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("Item name"), "Ice");
    await userEvent.selectOptions(box("Department"), "2");
    await userEvent.type(box("Retail price"), "2");
    pause();
    await userEvent.keyboard(`${CODE}{Enter}`);
    // Its UPC typed by hand meanwhile: no lookup of its own yet.
    fireEvent.change(box("UPC"), { target: { value: "77" } });
    await press("Add item");
    await act(async () => { lookedUp(); await new Promise((go) => { setTimeout(go, 0); }); });
    await act(async () => { saved(); await new Promise((go) => { setTimeout(go, 60); }); });
    await waitFor(() => expect(box("UPC")).toHaveValue(CODE));
    expect(box("Item name")).toHaveValue("Coke 20oz");
    expect(box("Retail price")).toHaveValue("");
  });

  it("nothing but a scan is taken while the item is being saved", async () => {
    const { answer } = await saving("Save and add another");
    // What changes now would not be on what is saved.
    const shut = () => [box("Item name"), scanBox(), screen.getByRole("checkbox", { name: /^Repeat last values/ })]
      .map((el) => el.closest("[inert]") != null);
    expect(shut()).toEqual([true, true, true]);
    await userEvent.keyboard(`${CODE}{Enter}`);
    await answer();
    await waitFor(() => expect(box("UPC")).toHaveValue(CODE));
    expect(shut()).toEqual([false, false, false]);
  });

  /** The price is the group's: asked first, and then the answer. */
  const asksGroup = (then: () => unknown) => ({ body }: MockRequest) => (
    (body as { price_whole_group: boolean }).price_whole_group ? then() : {
      status: 409, body: { detail: { code: "price_group", message: "x", group: "Soda", count: 6 } },
    }) as never;

  it.each(["answered", "still looked up"])("a scan that is %s when the group's price is asked is the next item", async (how) => {
    startKeyClock();
    let lookedUp = () => {};
    let first = how !== "answered";
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: (request) => {
        const found = lookup({ [CODE]: { product: PRODUCT } })(request);
        if (!first || request.url.searchParams.get("code") !== CODE) return found;
        first = false;
        return new Promise((go) => { lookedUp = () => go(found); });
      },
      [SAVE]: asksGroup(() => ({ status: 201, body: { item: ITEM } })),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    pause();
    await userEvent.keyboard(`${CODE}{Enter}`);
    await press("Add item");
    const question = within(await screen.findByRole("dialog", { name: /^Change the price of/ }));
    await act(async () => { lookedUp(); await new Promise((go) => { setTimeout(go, 0); }); });
    await userEvent.click(question.getByRole("button", { name: "Change them all" }));
    await waitFor(() => expect(box("UPC")).toHaveValue(CODE));
    expect(box("Item name")).toHaveValue("Coke 20oz");
    expect(box("Retail price")).toHaveValue("");
  });

  it("an item of the store, looked up while the group's price is asked, is told after it", async () => {
    startKeyClock();
    let lookedUp = () => {};
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: (request) => (request.url.searchParams.get("code") === "88"
        ? new Promise((go) => { lookedUp = () => go(lookup({ 88: { item: SINGLE } })(request)); })
        : lookup({})(request)),
      [SAVE]: asksGroup(() => ({ status: 201, body: { item: ITEM } })),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await scan("88");
    await press("Add item");
    const question = within(await screen.findByRole("dialog", { name: /^Change the price of/ }));
    const settle = async () => {
      await act(async () => { lookedUp(); await new Promise((go) => { setTimeout(go, 0); }); });
    };
    await settle();
    await userEvent.click(question.getByRole("button", { name: "Change them all" }));
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    await settle();
    expect(await screen.findByText("Single pack is already in your store.")).toBeInTheDocument();
    // Nothing waits any more: the next item closes the popup.
    await fillItem("78", "Snow", "3");
    await press("Add item");
    await userEvent.click(await screen.findByRole("button", { name: "Change them all" }));
    await closed();
  });

  it("a scan during a save that asks about the group's price waits when it is not saved", async () => {
    let asks = () => {};
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ [CODE]: { product: PRODUCT } }),
      [SAVE]: (request) => new Promise((go) => {
        asks = () => go(asksGroup(() => null)(request));
      }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await press("Add item");
    startKeyClock();
    await userEvent.keyboard(`${CODE}{Enter}`);
    await act(async () => { asks(); await new Promise((go) => { setTimeout(go, 60); }); });
    const question = within(await screen.findByRole("dialog", { name: /^Change the price of/ }));
    await userEvent.click(question.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText(`${CODE} is not in your store yet.`)).toBeInTheDocument();
    expect(box("UPC")).toHaveValue("77");
    // The line's button works again: nothing is being saved.
    await press("Add it as a new item");
    expect(await screen.findByRole("dialog", { name: "Discard unsaved changes?" })).toBeInTheDocument();
  });

  it("a save that is refused keeps the item, and says what was scanned meanwhile", async () => {
    const { answer } = await saving("Add item");
    await userEvent.keyboard(`${CODE}{Enter}`);
    await answer({ status: 422, body: { detail: "No room." } });
    expect(await screen.findByText("No room.")).toBeInTheDocument();
    expect(await screen.findByText(`${CODE} is not in your store yet.`)).toBeInTheDocument();
    expect(box("UPC")).toHaveValue("77");
    expect(box("Item name")).toHaveValue("Ice");
    // Another item in its place is asked about: this one is not saved.
    await press("Add it as a new item");
    expect(await screen.findByRole("dialog", { name: "Discard unsaved changes?" })).toBeInTheDocument();
  });

  it.each(["nothing saved yet", "its save is refused"])("a scan never takes the place of an item whose name came with its UPC (%s)", async (when) => {
    const OTHER = "012345678905";
    startKeyClock();
    let answer = () => {};
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({
        [CODE]: { product: PRODUCT },
        [OTHER]: { product: { ...PRODUCT, id: 4, code: OTHER, name: "Fanta 20oz" } },
      }),
      [SAVE]: () => new Promise((go) => { answer = () => go({ status: 422, body: { detail: "No room." } }); }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.keyboard(`${CODE}{Enter}`);
    await waitFor(() => expect(box("Item name")).toHaveValue("Coke 20oz"));
    await userEvent.selectOptions(box("Department"), "2");
    await userEvent.type(box("Retail price"), "2.49");
    if (when !== "nothing saved yet") await press("Add item");
    pause();
    await userEvent.keyboard(`${OTHER}{Enter}`);
    if (when !== "nothing saved yet") await act(async () => { answer(); });
    expect(await screen.findByText(`${OTHER} is not in your store yet.`)).toBeInTheDocument();
    expect(box("UPC")).toHaveValue(CODE);
    expect(box("Item name")).toHaveValue("Coke 20oz");
    expect(box("Retail price")).toHaveValue("2.49");
  });

  it("a scan never takes the place of an item that was refused, all of it repeated from the last one", async () => {
    const OTHER = "012345678905";
    let answer = () => {};
    let saves = 0;
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ [CODE]: { product: PRODUCT } }),
      [SAVE]: () => {
        saves += 1;
        return saves === 1 ? { status: 201, body: { item: ITEM } }
          : new Promise((go) => { answer = () => go({ status: 422, body: { detail: "No room." } }); });
      },
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.click(screen.getByRole("checkbox", { name: /^Repeat last values/ }));
    await fillItem("77", "Ice", "2");
    await press("Save and add another");
    await waitFor(() => expect(box("UPC")).toHaveValue(""));
    startKeyClock();
    await userEvent.keyboard(`${CODE}{Enter}`);
    await waitFor(() => expect(box("Item name")).toHaveValue("Coke 20oz"));
    await press("Add item");
    pause();
    await userEvent.keyboard(`${OTHER}{Enter}`);
    await act(async () => { answer(); });
    expect(await screen.findByText(`${OTHER} is not in your store yet.`)).toBeInTheDocument();
    expect(box("UPC")).toHaveValue(CODE);
    expect(box("Item name")).toHaveValue("Coke 20oz");
  });

  it.each(["the first", "after one that was saved"])("an item nobody typed anything of gives way to the next scan, name and size too (%s)", async (which) => {
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({
        [CODE]: { product: PRODUCT }, "012345678905": { product: { ...PRODUCT, id: 4, name: "Fanta 20oz" } },
      }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    if (which !== "the first") {
      await fillItem("77", "Ice", "2");
      await press("Save and add another");
      await waitFor(() => expect(box("UPC")).toHaveValue(""));
    }
    startKeyClock();
    await userEvent.keyboard(`${CODE}{Enter}`);
    await waitFor(() => expect(box("Item name")).toHaveValue("Coke 20oz"));
    pause();
    await userEvent.keyboard("012345678905{Enter}");
    await waitFor(() => expect(box("Item name")).toHaveValue("Fanta 20oz"));
    expect(box("UPC")).toHaveValue("012345678905");
    expect(screen.queryByText(/is not in your store yet/)).toBeNull();
  });

  it("a name somebody gave keeps its own UPC when another one is scanned", async () => {
    startKeyClock();
    mockFetch(routes({ [`GET ${API}/products/lookup`]: lookup({}) }));
    open("/price-book", { name: "Blue cup" });
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.keyboard(`${CODE}{Enter}`);
    await waitFor(() => expect(box("UPC")).toHaveValue(CODE));
    pause();
    await userEvent.keyboard("012345678905{Enter}");
    expect(await screen.findByText("012345678905 is not in your store yet.")).toBeInTheDocument();
    expect(box("UPC")).toHaveValue(CODE);
    expect(box("Item name")).toHaveValue("Blue cup");
  });

  it("the box on top goes on finding after an item was picked while a scan was looked up", async () => {
    startKeyClock();
    const calls = mockFetch(routes({
      [`GET ${API}/items`]: found(SINGLE),
      [`GET ${API}/products/lookup`]: (request) => (
        request.url.searchParams.get("code") === CODE ? new Promise(() => {}) : lookup({})(request)),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.keyboard(`${CODE}{Enter}`);
    pause();
    vi.restoreAllMocks(); // a person's own keys from here on
    await userEvent.type(scanBox(), "Single");
    await userEvent.click(await screen.findByRole("option", { name: /Single pack/ }));
    expect(screen.getByText("Single pack is already in your store.")).toBeInTheDocument();
    const asked = callsTo(calls, `GET ${API}/products/lookup`).length;
    await userEvent.click(scanBox());
    await userEvent.paste("777777");
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(callsTo(calls, `GET ${API}/products/lookup`).length).toBe(asked + 1));
  });

  it("of two scans the last one counts, whichever is answered first", async () => {
    startKeyClock();
    const answers: Record<string, () => void> = {};
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: (request) => new Promise((go) => {
        const code = request.url.searchParams.get("code") ?? "";
        answers[code] = () => go(lookup({})(request));
      }),
    }));
    open();
    await userEvent.keyboard(`${CODE}{Enter}`);
    pause();
    await userEvent.keyboard("012345678905{Enter}");
    await act(async () => { answers["012345678905"](); });
    await waitFor(() => expect(box("UPC")).toHaveValue("012345678905"));
    await act(async () => { answers[CODE](); });
    expect(box("UPC")).toHaveValue("012345678905");
  });

  it("with the cursor in the unit cost leaves a cost the case worked out", async () => {
    startKeyClock();
    const calls = mockFetch(routes({ [`GET ${API}/products/lookup`]: lookup({}) }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("77", "Ice", "2");
    await userEvent.type(box("Units in a case"), "48");
    await userEvent.type(box("Case cost"), "68.67");
    expect(screen.getByText("Worked out from the case.")).toBeInTheDocument();
    await userEvent.click(box("Unit cost"));
    pause();
    await userEvent.keyboard(`${CODE}{Enter}`);
    expect(await screen.findByText(`${CODE} is not in your store yet.`)).toBeInTheDocument();
    expect(box("Unit cost")).toHaveValue("1.43");
    expect(callsTo(calls, SAVE)).toHaveLength(0);
    // Still the case's own, typed by nobody: it goes with the case.
    await userEvent.clear(box("Case cost"));
    expect(box("Unit cost")).toHaveValue("");
  });
});

describe("AddItemModal: how many there are", () => {
  it("a new item is counted with the same Save", async () => {
    setDisplayTimezone("America/Chicago");
    const calls = mockFetch(routes({ [`GET ${API}/products/lookup`]: lookup({}) }));
    open();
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
    await closed();
    expect((callsTo(calls, `POST ${API}/items`)[1].body as { in_stock: unknown }).in_stock).toBeNull();
  });

  it("none on the shelf is a count too", async () => {
    setDisplayTimezone("America/Chicago");
    const calls = mockFetch(routes());
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await fillItem("88", "Chips", "2");
    await userEvent.type(box("In stock now"), "0");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await closed();
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ in_stock: 0 });
  });

  it("without a timezone Add item asks for it where the count goes", async () => {
    setDisplayTimezone("");
    const calls = mockFetch(routes());
    open();
    await screen.findByRole("option", { name: "Drinks" });
    expect(box("In stock now")).toBeDisabled();
    expect(screen.getByRole("link", { name: "Pick the timezone" }))
      .toHaveAttribute("href", "/settings/general");
    // The item is added all the same.
    await fillItem("88", "Chips", "2");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await closed();
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ in_stock: null });
  });

  it("a carton has no count of its own", async () => {
    setDisplayTimezone("America/Chicago");
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("In stock now"), "24");
    await fillCarton("5501", "Carton");
    expect(await screen.findByText("Single pack")).toBeInTheDocument();
    expect(screen.queryByLabelText(/^In stock now/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await closed();
    // What was typed before it was a carton is not sent.
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ pack_of_item_id: 12, in_stock: null });
  });
});

describe("AddItemModal: the box on top finds, the UPC box is the item's own", () => {
  it("a typed UPC fills the name the shared products have, and Enter never saves", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ "049000006346": { product: PRODUCT } }),
    }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("UPC"), "049000006346{Enter}");
    await waitFor(() => expect(box("Item name")).toHaveValue("Coke 20oz"));
    expect(box("Department")).toHaveFocus();
    expect(callsTo(calls, `POST ${API}/items`)).toHaveLength(0);
  });

  it("says so when what is typed is no UPC", async () => {
    mockFetch(routes({ [`GET ${API}/products/lookup`]: { body: scanOf({ code: "", kind: "invalid" }) } }));
    open();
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
    open();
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
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("UPC"), "049000006346{Enter}");
    expect(await screen.findByText(/No answer\./)).toBeInTheDocument();
    expect(box("UPC")).toBeInvalid();
    await fillItem("", "Cola", "1");
    await userEvent.click(screen.getByRole("button", { name: "Add item" }));
    await closed();
    expect(body(calls, `POST ${API}/items`)).toMatchObject({ pos_code: "049000006346", name: "Cola" });
  });

  it("another UPC never replaces the one of a new item somebody has typed", async () => {
    mockFetch(routes({ [`GET ${API}/products/lookup`]: lookup({}) }));
    open();
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.type(box("UPC"), "11111{Enter}");
    await userEvent.type(box("Item name"), "Ice");
    await scan("22222");
    expect(await screen.findByText(/22222 is not in your store yet/)).toBeInTheDocument();
    expect(box("UPC")).toHaveValue("11111");
    expect(box("Item name")).toHaveValue("Ice");
    await userEvent.click(screen.getByRole("button", { name: "Add it as a new item" }));
    // The popup stays open, so the button does not say "Close".
    await userEvent.click(await screen.findByRole("button", { name: "Add the other item" }));
    await waitFor(() => expect(box("UPC")).toHaveValue("22222"));
    expect(box("Item name")).toHaveValue("");
    await waitFor(() => expect(box("Item name")).toHaveFocus());
  });
});

describe("AddItemModal: prices", () => {
  async function openNew() {
    const calls = mockFetch(routes());
    open();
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
