import { useEffect, useState, type FormEvent } from "react";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FindItem } from "./FindItem";
import type { ScanLookup } from "../api/catalog";
import { callsTo, mockFetch, type MockResponse } from "../test/fetchMock";
import { englishLeftovers } from "../test/i18n";
import { ITEM, scanOf } from "../test/priceBookItem";
import { renderRoute, signInAs } from "../test/renderRoute";
import { setLanguage } from "../i18n";

// The one box that finds an item of the store (owner, 2026-12-28).
// Pinned here:
//   - Part of a UPC or of a name lists the items; a click takes one.
//   - Enter on a name takes the first of them; Enter on digits is that
//     UPC and never "the first that begins like it".
//   - What the store does not have can be added from the list, as what
//     it is: a name, or a UPC that was looked up.
//   - Without the price book it still takes a whole UPC.

const API = "/api/v2/catalog";
const DIET = { ...ITEM, id: 10, pos_code: "012345000001", name: "Diet cola" };
const onPick = vi.fn();
const onCode = vi.fn();
const onNew = vi.fn();
/** The form the box stands in: its Enter never saves it. */
const onSave = vi.fn((e: FormEvent) => e.preventDefault());

const page = (rows: (typeof ITEM)[]): MockResponse => ({
  body: { rows, page: 1, per_page: 8, total: rows.length, total_pages: 1 },
});

/** Puts text in the box the way the page does, not a person. */
let putIn: (text: string) => void = () => {};

/** Saves the form the box stands in, or leaves its page. */
let turn: (to: "shown" | "saving" | "left") => void = () => {};

function Page({ withNew }: { withNew: boolean }) {
  const [value, setValue] = useState("");
  const [state, setState] = useState<"shown" | "saving" | "left">("shown");
  useEffect(() => { putIn = setValue; turn = setState; }, []);
  if (state === "left") return null;
  return (
    <form onSubmit={onSave} inert={state === "saving"}>
      <FindItem
        value={value} onChange={setValue} onPick={onPick} onCode={onCode}
        onNew={withNew ? onNew : undefined} button="Find"
      />
    </form>
  );
}

/** `rows` = what the search answers, `scan` = what a UPC is. */
function open(rows: (typeof ITEM)[] = [ITEM, DIET], scan: Partial<ScanLookup> = {}, withNew = true) {
  const calls = mockFetch({
    [`GET ${API}/items`]: page(rows),
    [`GET ${API}/products/lookup`]: { body: scanOf(scan) },
  });
  renderRoute(<Page withNew={withNew} />);
  return calls;
}
const box = () => screen.getByRole("combobox");
const options = async () => within(
  await screen.findByRole("listbox", { name: "Matching items" }),
).findAllByRole("option");

beforeEach(() => {
  signInAs();
  [onPick, onCode, onNew, onSave].forEach((fn) => fn.mockClear());
});
afterEach(() => {
  vi.unstubAllGlobals();
  setLanguage("en");
  expect(onSave).not.toHaveBeenCalled();
});

describe("FindItem", () => {
  it.each(["0123", "cola"])("lists what begins with or is called %s, with UPC and price", async (typed) => {
    const calls = open();
    await userEvent.type(box(), typed);
    const rows = await options();
    expect(rows.map((r) => r.textContent)).toEqual([
      "Cola 12oz012345678905 · $1.99", "Diet cola012345000001 · $1.99",
    ]);
    expect(callsTo(calls, `GET ${API}/items`).at(-1)?.url.searchParams.get("q")).toBe(typed);
    await userEvent.click(rows[1]);
    expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: 10 }));
    expect(onCode).not.toHaveBeenCalled();
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("one letter is not searched for", async () => {
    const calls = open();
    await userEvent.type(box(), "c");
    await new Promise((resolve) => { setTimeout(resolve, 400); });
    expect(calls).toEqual([]);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("Enter on a name takes the first, an arrow another", async () => {
    open();
    await userEvent.type(box(), "cola");
    await options();
    await userEvent.keyboard("{Enter}");
    expect(onPick).toHaveBeenLastCalledWith(expect.objectContaining({ id: 9 }));
    await userEvent.type(box(), " ");
    await options();
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{Enter}");
    await waitFor(() => expect(onPick).toHaveBeenCalledTimes(2));
  });

  it("Enter on part of a UPC guesses nothing: the list stays to choose from", async () => {
    open();
    await userEvent.type(box(), "012345");
    await options();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByText(/No item has exactly this UPC/)).toBeInTheDocument();
    expect(await options()).toHaveLength(2);
    expect(onPick).not.toHaveBeenCalled();
    expect(onCode).not.toHaveBeenCalled();
    await userEvent.keyboard("{ArrowDown}{Enter}");
    await waitFor(() => expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: 9 })));
  });

  it("Enter on a whole UPC whose list is open is that item, wherever it stands in it", async () => {
    open([ITEM, DIET], { item: DIET });
    await userEvent.type(box(), "012345000001");
    await options();
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: 10 })));
  });

  it("the vendor's number is the item, and says so", async () => {
    const lemon = {
      ...DIET, id: 11, name: "Lemon", item_number: "0AB-77", vendor_name: "Frio",
    };
    // With letters: Enter asks whose number it is, and takes no first one.
    const calls = open([ITEM, lemon], { item: lemon });
    await userEvent.type(box(), "ab-77");
    const [cola, found] = await options();
    expect(found).toHaveTextContent("Vendor's item number: 0AB-77 (Frio)");
    expect(cola).not.toHaveTextContent("Vendor's item number");
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(onPick).toHaveBeenLastCalledWith(
      expect.objectContaining({ id: 11 })));
    const [asked] = callsTo(calls, `GET ${API}/products/lookup`);
    expect(asked.url.searchParams.get("by_hand")).toBe("true");
  });

  it("a number two vendors have is for the person to choose", async () => {
    const theirs = { ...DIET, id: 11, item_number: "K100", vendor_name: "Frio" };
    open([{ ...ITEM, item_number: "K100", vendor_name: "Zeta" }, theirs], { item: null });
    await userEvent.type(box(), "K100");
    await options();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByText(/Pick one, or add a new one/)).toBeInTheDocument();
    expect(onPick).not.toHaveBeenCalled();
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{Enter}");
    expect(onPick).toHaveBeenLastCalledWith(expect.objectContaining({ id: 11 }));
  });

  it.each(["K100", "7712"])("%s of two vendors is no new item either, the list shut", async (number) => {
    open([
      { ...ITEM, item_number: number, vendor_name: "Zeta" },
      { ...DIET, id: 11, item_number: number, vendor_name: "Frio" },
    ], { item: null, code: number });
    await userEvent.type(box(), number);
    await options();
    await userEvent.keyboard("{Escape}{Enter}");
    expect(await screen.findByText(/Pick one, or add a new one/)).toBeInTheDocument();
    expect(await options()).toHaveLength(2);
    await userEvent.tab();
    await userEvent.click(screen.getByRole("button", { name: "Find" }));
    expect(await options()).toHaveLength(2);
    expect(onCode).not.toHaveBeenCalled();
  });

  it("a vendor's number of digits is asked for as typed by hand", async () => {
    const numbered = { ...DIET, id: 11, item_number: "7712" };
    const calls = open([ITEM, numbered], { item: numbered });
    await userEvent.type(box(), "7712");
    await options();
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: 11 })));
    const [asked] = callsTo(calls, `GET ${API}/products/lookup`);
    expect(asked.url.searchParams.get("by_hand")).toBe("true");
  });

  it("added as a new item it is a UPC, whoever's number it is", async () => {
    const calls = open([ITEM], { code: "7712" });
    await userEvent.type(box(), "7712");
    await options();
    await userEvent.click(screen.getByRole("button", { name: /7712/ }));
    await waitFor(() => expect(onNew).toHaveBeenCalled());
    const [asked] = callsTo(calls, `GET ${API}/products/lookup`);
    expect(asked.url.searchParams.get("by_hand")).not.toBe("true");
  });

  it("a scanner's UPC and Enter go on at once, with no list in between", async () => {
    const calls = open();
    fireEvent.change(box(), { target: { value: "049000006346" } });
    expect(screen.queryByRole("listbox")).toBeNull();
    fireEvent.keyDown(box(), { key: "Enter" });
    expect(onCode).toHaveBeenCalledWith("049000006346");
    expect(calls).toEqual([]);
  });

  it("the button does what Enter does", async () => {
    open();
    expect(screen.getByRole("button", { name: "Find" })).toBeDisabled();
    fireEvent.change(box(), { target: { value: "049000006346" } });
    await userEvent.click(screen.getByRole("button", { name: "Find" }));
    expect(onCode).toHaveBeenCalledWith("049000006346");
    expect(box()).toHaveFocus();
  });

  it("a name nobody has is added as a name, and is not looked up", async () => {
    const calls = open([]);
    await userEvent.type(box(), "Blue cup");
    expect(await screen.findByText('"Blue cup" is not in your store.')).toBeInTheDocument();
    await userEvent.keyboard("{Enter}");
    expect(onCode).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: '+ Add "Blue cup" as a new item' }));
    expect(onNew).toHaveBeenCalledWith({ name: "Blue cup" });
    expect(callsTo(calls, `GET ${API}/products/lookup`)).toEqual([]);
  });

  it("a UPC nobody has is added with what it is", async () => {
    const product = { id: 3, code: "049000006346", name: "Coke", size: "20oz", is_verified: true };
    open([], { product });
    await userEvent.type(box(), "049000006346");
    await userEvent.click(await screen.findByRole("button", { name: /Add "049000006346"/ }));
    await waitFor(() => expect(onNew).toHaveBeenCalledWith({
      scan: expect.objectContaining({ code: "049000006346", product }),
    }));
  });

  it("never adds a second item with a UPC the store has, nor one that is none", async () => {
    const calls = open([], { item: DIET });
    await userEvent.type(box(), "12345000001");
    await userEvent.click(await screen.findByRole("button", { name: /as a new item/ }));
    await waitFor(() => expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: 10 })));
    expect(onNew).not.toHaveBeenCalled();
    expect(callsTo(calls, `GET ${API}/products/lookup`)).toHaveLength(1);

    vi.unstubAllGlobals();
    mockFetch({
      [`GET ${API}/items`]: page([]),
      [`GET ${API}/products/lookup`]: { body: scanOf({ kind: "invalid" }) },
    });
    fireEvent.change(box(), { target: { value: "00" } });
    await userEvent.click(await screen.findByRole("button", { name: /Add "00"/ }));
    expect(await screen.findByText(/This is not a UPC/)).toBeInTheDocument();
    expect(onNew).not.toHaveBeenCalled();
  });

  it.each([
    ["added as a new item", "saving"], ["added as a new item", "left"],
    ["Enter", "saving"], ["Enter", "left"],
  ] as const)("a UPC still looked up (%s) when its page is %s does nothing there", async (how, state) => {
    let answer = () => {};
    const its = how === "Enter" ? { item: ITEM } : {};
    mockFetch({
      [`GET ${API}/items`]: page(how === "Enter" ? [DIET] : []),
      [`GET ${API}/products/lookup`]: () => new Promise((go) => {
        answer = () => go({ body: scanOf(its) });
      }),
    });
    renderRoute(<Page withNew />);
    await userEvent.type(box(), "0123456");
    if (how === "Enter") {
      await options();
      await userEvent.keyboard("{Enter}");
    } else await userEvent.click(await screen.findByRole("button", { name: /as a new item/ }));
    act(() => turn(state));
    await act(async () => { answer(); await new Promise((go) => { setTimeout(go, 0); }); });
    expect(onNew).not.toHaveBeenCalled();
    expect(onPick).not.toHaveBeenCalled();
    if (state === "left") return;
    // Nothing typed is lost: it is there to press again.
    act(() => turn("shown"));
    expect(box()).toHaveValue("0123456");
  });

  it("a UPC the page puts back into the box opens no list over its message", async () => {
    const calls = open();
    await userEvent.type(box(), "0123");
    await options();
    // A scanner's keys are taken out again, then the refused code waits.
    fireEvent.change(box(), { target: { value: "" } });
    act(() => putIn("012345"));
    await new Promise((resolve) => { setTimeout(resolve, 400); });
    expect(box()).toHaveValue("012345");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(callsTo(calls, `GET ${API}/items`).length).toBeGreaterThan(0);
    // A person who goes on typing has the list again.
    await userEvent.type(box(), "6");
    expect(await options()).toHaveLength(2);
  });

  it("offers no new item where none can be added", async () => {
    open([], {}, false);
    await userEvent.type(box(), "zzz");
    await screen.findByText('"zzz" is not in your store.');
    expect(screen.queryByRole("button", { name: /new item/ })).toBeNull();
  });

  it("says why when the search or the lookup fails", async () => {
    mockFetch({
      [`GET ${API}/items`]: page([ITEM]),
      [`GET ${API}/products/lookup`]: { status: 422, body: { detail: "No answer." } },
    });
    renderRoute(<Page withNew />);
    await userEvent.type(box(), "0123");
    await options();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByText(/No answer\./)).toBeInTheDocument();
  });

  it("without the price book it asks for the UPC, and lists nothing", async () => {
    signInAs({ without: ["catalog.read"] });
    const calls = open();
    expect(screen.getByLabelText("Scan an item, or type its UPC")).toBe(box());
    await userEvent.type(box(), "0123{Enter}");
    expect(onCode).toHaveBeenCalledWith("0123");
    expect(calls).toEqual([]);
  });

  it("reads in Spanish", async () => {
    setLanguage("es");
    open([]);
    await userEvent.type(box(), "zzz");
    await screen.findByText('"zzz" no está en su tienda.');
    expect(englishLeftovers(document.body, ["find.", "item."])).toEqual([]);
  });
});
