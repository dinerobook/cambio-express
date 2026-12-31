import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ItemPage from "./ItemPage";
import type { ItemStock } from "../api/catalog";
import { setCurrentIdentity } from "../lib/auth";
import { setDisplayTimezone } from "../lib/datetime";
import { callsTo, mockFetch } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import {
  API, body, box, found, lookup, NOT_COUNTED, PRODUCT, routes, scan, scanBox, SINGLE,
} from "../test/itemForm";
import { startKeyClock } from "../test/keyClock";
import { ITEM, scanOf } from "../test/priceBookItem";
import { renderRouteWithGuard, signInAs } from "../test/renderRoute";
import { TEST_ADMIN } from "../test/setup";
import { setLanguage } from "../i18n";

// One item's own page (owner, 2026-12-25); a new one is added in a popup
// (AddItemModal.test.tsx). Pinned here:
//   - The box on top only finds (owner, 2026-12-28): part of a UPC or
//     name lists the store's items, a click opens one. A UPC the store
//     does not have is offered as a new item, over this one.
//   - The item's UPC is a box of its own: it is there on an open item,
//     can be copied, typed and changed, and never another item's.
//   - What the department says stands on the register boxes, and is
//     sent as "follow it" (null).
//   - A price that other items of the group share is asked about first.
//   - A cost is sent when a person typed it, never what the page filled
//     in, and boxes that say one thing together are sent together.

function open(at: string) {
  return renderRouteWithGuard(
    <Routes>
      <Route index element={<p>the price book</p>} />
      <Route path=":id" element={<ItemPage />} />
    </Routes>,
    { path: "/price-book/*", at },
  );
}

beforeEach(() => signInAs());
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); setLanguage("en"); });

const popup = async () => within(await screen.findByRole("dialog", { name: "Add item" }));

describe("ItemPage: its cost", () => {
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

});

describe("ItemPage: how many there are", () => {
  it("an item that is there already has its count on its own card", async () => {
    setDisplayTimezone("America/Chicago");
    mockFetch(routes());
    open("/price-book/9");
    expect(await screen.findByRole("button", { name: "Count now" })).toBeInTheDocument();
    expect(screen.queryByLabelText(/^In stock now/)).toBeNull();
  });
});

describe("ItemPage: the box on top finds, the UPC box is the item's own", () => {
  const COLA_UPC = ITEM.pos_code;
  const single = {
    [`GET ${API}/items/12`]: { body: { item: SINGLE } },
    [`GET ${API}/items/12/stock`]: { body: NOT_COUNTED },
  };
  it("part of a UPC lists the items, a click opens one with everything filled in", async () => {
    const calls = mockFetch({
      ...routes(), ...single, [`GET ${API}/items`]: found(ITEM, { ...SINGLE, pos_code: "012300000088" }),
    });
    const { router } = open("/price-book/12");
    await screen.findByRole("heading", { level: 1, name: "Single pack" });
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

  it("another item's UPC is refused at once, and opens that item", async () => {
    const calls = mockFetch({
      ...routes({ [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }) }),
      ...single,
    });
    const { router } = open("/price-book/9");
    await screen.findByRole("option", { name: "Drinks" });
    await userEvent.clear(box("UPC"));
    await userEvent.type(box("UPC"), "88{Enter}");
    expect(await screen.findByText(/This UPC is already Single pack\./)).toBeInTheDocument();
    expect(box("UPC")).toBeInvalid();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(box("UPC")).toHaveFocus();
    expect(calls.filter((c) => c.method !== "GET")).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Open Single pack" }));
    // What was typed is not thrown away without a word.
    await userEvent.click(await screen.findByRole("button", { name: "Leave" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/price-book/12"));
  });

  it("on an open item a UPC nobody has is offered as a new item, and the item stays", async () => {
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: lookup({ "049000006346": { product: PRODUCT } }),
    }));
    const { router } = open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await userEvent.type(box("Item name"), " can"); // typed, not saved
    await scan("049000006346");
    expect(await screen.findByText(/049000006346 is not in your store yet/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add it as a new item" }));
    const add = await popup();
    expect(add.getByLabelText(/^UPC/)).toHaveValue("049000006346");
    expect(add.getByLabelText(/^Item name/)).toHaveValue("Coke 20oz");
    await waitFor(() => expect(add.getByLabelText(/^Department/)).toHaveFocus());
    await userEvent.click(add.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(router.state.location.pathname).toBe("/price-book/9");
    expect(box("UPC")).toHaveValue(COLA_UPC);
    expect(box("Item name")).toHaveValue("Cola 12oz can");
    expect(scanBox()).toHaveFocus();
  });

  it("a name nobody has starts the new item with it, and asks its UPC", async () => {
    mockFetch({ ...routes(), [`GET ${API}/items`]: found() });
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await userEvent.type(scanBox(), "Blue cup");
    await userEvent.click(await screen.findByRole("button", { name: '+ Add "Blue cup" as a new item' }));
    const add = await popup();
    expect(add.getByLabelText(/^Item name/)).toHaveValue("Blue cup");
    await waitFor(() => expect(add.getByLabelText(/^UPC/)).toHaveFocus());
  });

  it("its own UPC in the popup leads back to it", async () => {
    mockFetch({
      ...routes({ [`GET ${API}/products/lookup`]: lookup({ [COLA_UPC]: { item: ITEM } }) }),
      [`GET ${API}/items`]: found(),
    });
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await userEvent.type(box("Item name"), " can");
    await userEvent.type(scanBox(), "Blue cup");
    await userEvent.click(await screen.findByRole("button", { name: '+ Add "Blue cup" as a new item' }));
    const add = await popup();
    await userEvent.type(add.getByLabelText(/^UPC/), `${COLA_UPC}{Enter}`);
    await userEvent.click(await add.findByRole("button", { name: "Open Cola 12oz" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(box("Item name")).toHaveValue("Cola 12oz can");
  });

  it("an answer that comes after the popup was closed touches nothing on the page", async () => {
    let answer = () => {};
    mockFetch(routes({
      [`GET ${API}/items`]: found(),
      [`GET ${API}/products/lookup`]: () => new Promise((go) => {
        answer = () => go({ body: scanOf({ product: PRODUCT }) });
      }),
    }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await userEvent.type(scanBox(), "Blue cup");
    await userEvent.click(await screen.findByRole("button", { name: '+ Add "Blue cup" as a new item' }));
    const add = await popup();
    await userEvent.clear(add.getByLabelText(/^Item name/));
    // Leaving the UPC box asks whose it is.
    await userEvent.type(add.getByLabelText(/^UPC/), "049000006346");
    await userEvent.click(add.getByRole("button", { name: "Cancel" }));
    await userEvent.click(await screen.findByRole("button", { name: "Close without saving" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    const name = box("Item name") as HTMLInputElement;
    await userEvent.click(name);
    await act(async () => { answer(); await new Promise((go) => { setTimeout(go, 0); }); });
    expect(name.selectionStart).toBe(name.selectionEnd);
    await userEvent.keyboard("!");
    expect(name).toHaveValue("Cola 12oz!");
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

  it.each([
    ["No room.", { status: 422, body: { detail: "No room." } }],
    ["This price also changes 6 more.", {
      status: 409,
      body: { detail: { code: "price_group", message: "This price also changes 6 more.", group: "Soda", count: 6 } },
    }],
  ])("an item that was not saved is told where the person went meanwhile (%s)", async (why, refusal) => {
    let answer = () => {};
    mockFetch(routes({
      [`PUT ${API}/items/9`]: () => new Promise((go) => { answer = () => go(refusal); }),
    }));
    const { router } = open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await userEvent.type(box("Item name"), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await act(() => router.navigate("/price-book"));
    expect(screen.getByText("the price book")).toBeInTheDocument();
    answer();
    expect(await screen.findByText(`Cola 12oz! was not saved. ${why}`)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it.each([
    "the scan is answered first", "the save is answered first", "scanned just before Save",
    "the save asks about the group's price",
  ])("a UPC nobody has, scanned while the item is being saved, keeps the page (%s)", async (order) => {
    let saved = () => {};
    let lookedUp = () => {};
    const calls = mockFetch(routes({
      [`GET ${API}/products/lookup`]: (request) => new Promise((go) => {
        lookedUp = () => go(lookup({ "049000006346": { product: PRODUCT } })(request));
      }),
      [`PUT ${API}/items/9`]: () => new Promise((go) => {
        const asks = order.startsWith("the save asks") && callsTo(calls, `PUT ${API}/items/9`).length === 1;
        saved = () => go(asks ? {
          status: 409, body: { detail: { code: "price_group", message: "x", group: "Soda", count: 6 } },
        } : { body: { item: ITEM } });
      }),
    }));
    const { router } = open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await userEvent.type(box("Item name"), "!");
    const save = () => userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    const settle = (answer: () => void) => act(async () => {
      answer();
      await new Promise((go) => { setTimeout(go, 0); });
    });
    if (order.startsWith("scanned")) {
      await scan("049000006346");
      await save();
    } else {
      await save();
      await scan("049000006346");
    }
    if (order.startsWith("the save asks")) {
      await settle(() => saved());
      await settle(() => lookedUp());
      await userEvent.click(await screen.findByRole("button", { name: "Change them all" }));
    } else if (order.startsWith("the scan")) await settle(() => lookedUp());
    await settle(() => saved());
    await settle(() => lookedUp()); // asked again: the answer is about what is there now
    expect(await screen.findByText("Cola 12oz saved.")).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Add it as a new item" }));
    expect((await popup()).getByLabelText(/^Item name/)).toHaveValue("Coke 20oz");
    await userEvent.click((await popup()).getByRole("button", { name: "Cancel" }));
    expect(router.state.location.pathname).toBe("/price-book/9");
    // What was saved is saved: only what is typed after it is sent.
    await waitFor(() => expect(screen.queryByText("Unsaved changes")).toBeNull());
    await userEvent.type(box("Size"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await act(async () => { saved(); });
    await screen.findByText("the price book");
    expect(callsTo(calls, `PUT ${API}/items/9`).at(-1)?.body).toEqual({ size: "12ozx" });
  });

  it.each(["saved", "refused", "asked about the group's price"])(
    "another item, scanned while this one is being saved, opens once that is settled (%s)", async (how) => {
      let answer = () => {};
      let scanned = 0;
      mockFetch(routes({
        [`GET ${API}/items/12`]: { body: { item: SINGLE } },
        [`GET ${API}/items/12/stock`]: { body: NOT_COUNTED },
        [`GET ${API}/products/lookup`]: (request) => {
          scanned += 1;
          return lookup({ 88: { item: SINGLE } })(request);
        },
        [`PUT ${API}/items/9`]: () => new Promise((go) => {
          answer = () => go(how === "saved" ? { body: { item: ITEM } }
            : how === "refused" ? { status: 422, body: { detail: "No room." } } : {
              status: 409, body: { detail: { code: "price_group", message: "x", group: "Soda", count: 6 } },
            });
        }),
      }));
      const { router } = open("/price-book/9");
      await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
      await userEvent.type(box("Item name"), "!");
      await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
      await scan("88");
      await waitFor(() => expect(scanned).toBe(1));
      expect(screen.getByRole("heading", { level: 1, name: "Cola 12oz" })).toBeInTheDocument();
      await act(async () => { answer(); });
      if (how.startsWith("asked")) {
        const question = within(await screen.findByRole("dialog", { name: /^Change the price of/ }));
        expect(router.state.location.pathname).toBe("/price-book/9");
        await userEvent.click(question.getByRole("button", { name: "Cancel" }));
      }
      if (how !== "saved") {
        // Not saved: what was typed is asked about first.
        const question = within(await screen.findByRole("dialog", { name: "Discard unsaved changes?" }));
        await userEvent.click(question.getByRole("button", { name: "Keep editing" }));
        expect(box("Item name")).toHaveValue("Cola 12oz!");
        expect(router.state.location.pathname).toBe("/price-book/9");
        return;
      }
      expect(await screen.findByRole("heading", { level: 1, name: "Single pack" })).toBeInTheDocument();
      expect(screen.getByText("Cola 12oz saved.")).toBeInTheDocument();
      expect(screen.queryByRole("dialog")).toBeNull();
    },
  );

  it("nothing but a scan is taken while the item is being saved", async () => {
    let answer = () => {};
    mockFetch(routes({
      [`PUT ${API}/items/9`]: () => new Promise((go) => {
        answer = () => go({ status: 422, body: { detail: "No room." } });
      }),
    }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await userEvent.type(box("Item name"), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    const shut = () => [box("Item name"), scanBox()].map((el) => el.closest("[inert]") != null);
    expect(shut()).toEqual([true, true]);
    await act(async () => { answer(); });
    await screen.findByText("No room.");
    expect(shut()).toEqual([false, false]);
  });

  it("a linked item found while the item is being saved is not said to be on it", async () => {
    let saved = () => {};
    let lookedUp = () => {};
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: (request) => (request.url.searchParams.get("code") === "5555"
        ? new Promise((go) => { lookedUp = () => go(lookup({ 5555: { item: SINGLE } })(request)); })
        : lookup({})(request)),
      [`PUT ${API}/items/9`]: () => new Promise((go) => { saved = () => go({ body: { item: ITEM } }); }),
    }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await userEvent.type(box("Item name"), "!");
    await userEvent.type(box("Linked item"), "5555{Enter}");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await scan("049000006346"); // so the page stays
    await act(async () => { lookedUp(); await new Promise((go) => { setTimeout(go, 0); }); });
    await act(async () => { saved(); });
    await screen.findByText("Cola 12oz saved.");
    await screen.findByText("049000006346 is not in your store yet.");
    expect(screen.queryByText("Single pack")).toBeNull();
    expect(box("Linked item")).toHaveValue("5555");
  });

  it("a UPC nobody has that was told before Save keeps nobody", async () => {
    mockFetch(routes({ [`GET ${API}/products/lookup`]: lookup({}) }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await scan("049000006346");
    await screen.findByText("049000006346 is not in your store yet.");
    await userEvent.type(box("Item name"), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("the price book")).toBeInTheDocument();
  });

  it("a scan that is answered after the page was left opens nothing", async () => {
    let lookedUp = () => {};
    mockFetch(routes({
      [`GET ${API}/products/lookup`]: (request) => new Promise((go) => {
        lookedUp = () => go(lookup({ 88: { item: SINGLE } })(request));
      }),
    }));
    const { router } = open("/price-book/9");
    await screen.findByRole("heading", { level: 1, name: "Cola 12oz" });
    await scan("88");
    await act(() => router.navigate("/price-book"));
    await act(async () => { lookedUp(); await new Promise((go) => { setTimeout(go, 0); }); });
    expect(router.state.location.pathname).toBe("/price-book");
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

  it("a scan with the cursor in its cost is no cost somebody typed", async () => {
    const calls = mockFetch(routes({
      [`GET ${API}/items/9`]: { body: { item: { ...ITEM, cost: 0, case_size: null, case_cost: null } } },
      [`GET ${API}/products/lookup`]: lookup({ 88: { item: SINGLE } }),
    }));
    open("/price-book/9");
    await screen.findByRole("heading", { level: 1 });
    await userEvent.type(box("A pack of"), "88{Enter}");
    await userEvent.type(await screen.findByLabelText(/^How many it holds/), "10");
    await waitFor(() => expect(box("Unit cost")).toHaveValue("61.00"));
    startKeyClock();
    await userEvent.click(box("Unit cost"));
    await userEvent.keyboard("049000006346{Enter}");
    expect(await screen.findByText(/049000006346 is not in your store yet/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("the price book");
    // What its singles make, as before the scan.
    expect(body(calls, `PUT ${API}/items/9`)).toEqual({ pack_of_item_id: 12, pack_units: 10 });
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
    expect(newest).toHaveTextContent("Price book");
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
