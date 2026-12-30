import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { afterScan, useScanner } from "./useScanner";
import { MoneyInput } from "../components/ui";

// A scanner types into whatever has the cursor. Pinned here:
//   - Its code is heard anywhere, its Enter presses nothing, and the box
//     it typed into is as it was.
//   - A person's typing, however it ends, is no scan.

const onScan = vi.fn();
const onStart = vi.fn();
const pressed = vi.fn();

function Page() {
  const [cost, setCost] = useState(20.5);
  const [vendor, setVendor] = useState("a");
  const [notes, setNotes] = useState("");
  useScanner<number>(onScan, () => { onStart(); return cost; });
  return (
    <form onSubmit={(e) => { e.preventDefault(); pressed("form"); }}>
      <MoneyInput label="Cost" value={cost} onChange={setCost} />
      <p>cost {cost}</p>
      <select aria-label="Vendor" value={vendor} onChange={(e) => setVendor(e.target.value)}>
        <option value="a">Coca-Cola</option>
        <option value="b">7UP</option>
      </select>
      <input aria-label="Number" data-own-scan defaultValue="" />
      <input aria-label="Scan" data-scan-box defaultValue="" />
      <input aria-label="UPC" data-own-scan="always" defaultValue="111111" />
      <input aria-label="Search" type="search" defaultValue="cola" />
      <textarea aria-label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
      <button type="button" onClick={() => pressed("anyway")}>Verify anyway</button>
      <button type="submit">Send</button>
    </form>
  );
}

/** Keys `pause` ms apart, typed into what has the cursor. `stops`: how
 *  long it stopped after that many of them. A figure that is marked is
 *  typed over. */
let clock = 1000;
function keys(
  text: string, end = "Enter", pause = 5, stops: Record<number, number> = {},
) {
  for (const [i, key] of [...text, end].entries()) {
    clock += stops[i] ?? pause;
    const el = document.activeElement ?? document.body;
    const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
    Object.defineProperty(event, "timeStamp", { value: clock });
    const goesOn = fireEvent(el, event);
    if (!goesOn) continue;
    if (key === "Enter" && el instanceof HTMLButtonElement) fireEvent.click(el);
    if (key.length === 1 && (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)) {
      const marked = i === 0 && el.value !== "" && el.selectionStart === 0
        && el.selectionEnd === el.value.length;
      fireEvent.input(el, { target: { value: marked ? key : el.value + key } });
    }
  }
  clock += 5000;
}

function open() {
  onScan.mockReset();
  onStart.mockReset();
  pressed.mockReset();
  render(<Page />);
}

describe("afterScan: an answer waits for the scan that is being typed", () => {
  /** What the wait took once the server answered, after `typing` (each
   *  key and the pause before it). */
  async function held(typing: [string, number][], before: [string, number][] = []) {
    open();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance"] });
    try {
      const type = async (list: [string, number][]) => {
        for (const [key, wait] of list) {
          await vi.advanceTimersByTimeAsync(wait);
          keys("", key, wait);
          clock -= 5000;
        }
      };
      await type(before);
      await vi.advanceTimersByTimeAsync(1);
      let answer = () => {};
      let done: number | null = null;
      void afterScan(new Promise<void>((go) => { answer = go; }))
        .then(() => { done = performance.now(); });
      await type(typing);
      const from = performance.now();
      answer();
      await vi.advanceTimersByTimeAsync(5000);
      return done == null ? null : done - from;
    } finally {
      vi.useRealTimers();
    }
  }

  it("no key: not at all, also when one had just been pressed", async () => {
    expect(await held([])).toBe(0);
    expect(await held([], [["1", 0], ["2", 5]])).toBe(0);
  });

  it("a scan that is over: not at all", async () => {
    expect(await held([["0", 0], ["4", 5], ["9", 5], ["Enter", 5]])).toBe(0);
  });

  it("one key, a person's: a blink", async () => {
    expect(await held([["1", 0]])).toBeLessThan(120);
  });

  it("half a scan: until its scanner cannot go on any more, never for ever", async () => {
    const took = await held([["0", 0], ["4", 5], ["9", 5]]);
    expect(took).toBeGreaterThan(900);
    expect(took).toBeLessThan(1200);
  });
});

describe("useScanner", () => {
  it("leaves a money box as it was, and hands the code over", () => {
    open();
    screen.getByLabelText(/Cost/).focus();
    keys("816345678905");
    expect(onScan.mock.calls).toEqual([["816345678905", 20.5]]);
    expect(screen.getByText("cost 20.5")).toBeInTheDocument();
    expect(screen.getByLabelText(/Cost/)).toHaveValue("20.50");
  });

  it("a number typed by hand, with a look at the paper in it, is none", () => {
    open();
    screen.getByLabelText(/Cost/).focus();
    keys("049000010008", "", 5, { 6: 1500 });
    clock -= 4600; // 400 ms after the last key
    keys("", "Enter");
    expect(onScan).not.toHaveBeenCalled();
  });

  it("presses no button with its Enter", () => {
    open();
    screen.getByRole("button", { name: "Verify anyway" }).focus();
    keys("012345678905");
    expect(pressed).not.toHaveBeenCalled();
    expect(onScan).toHaveBeenCalledTimes(1);
    keys("", "Enter");
    expect(pressed).toHaveBeenCalledWith("anyway");
  });

  it("puts a picker back that its digits moved", () => {
    open();
    const vendor = screen.getByLabelText("Vendor");
    vendor.focus();
    clock += 5000;
    const first = new KeyboardEvent("keydown", { key: "7", bubbles: true });
    Object.defineProperty(first, "timeStamp", { value: clock });
    fireEvent(vendor, first);
    fireEvent.change(vendor, { target: { value: "b" } }); // the browser's type-ahead
    keys("0000000012");
    expect(onScan).toHaveBeenCalledWith("70000000012", 20.5);
    expect(vendor).toHaveValue("a");
  });

  it("keeps the digit a picker had, when the page sends the cursor on to its scan box", () => {
    open();
    const vendor = screen.getByLabelText("Vendor");
    const scan = screen.getByLabelText<HTMLInputElement>("Scan");
    // None of its choices starts with a 0: the page moves the cursor.
    vendor.addEventListener("keydown", () => scan.focus());
    for (const code of ["070000100012", "0123456"]) {
      vendor.focus();
      keys(code);
      expect(onScan).toHaveBeenLastCalledWith(code, 20.5);
      expect(vendor).toHaveValue("a");
    }
    expect(onScan).toHaveBeenCalledTimes(2);
  });

  it("takes a code with letters, a Tab at its end, one scan after another", () => {
    open();
    keys("AB12345", "Tab");
    keys("012345678905");
    expect(onScan.mock.calls).toEqual([["AB12345", 20.5], ["012345678905", 20.5]]);
    expect(onStart).toHaveBeenCalledTimes(2);
    // The scanner holds Shift down for a capital.
    clock += 5000;
    for (const key of ["Shift", "K", "Shift", "L", "1", "2", "3", "4", "Enter"]) {
      const event = new KeyboardEvent("keydown", { key, bubbles: true });
      Object.defineProperty(event, "timeStamp", { value: clock += 5 });
      fireEvent(document.body, event);
    }
    expect(onScan).toHaveBeenLastCalledWith("KL1234", 20.5);
    onScan.mockClear();
    // Four digits make a code of it; with three it is a word typed fast.
    keys("AB1234");
    expect(onScan).toHaveBeenLastCalledWith("AB1234", 20.5);
    keys("ABC123");
    expect(onScan).toHaveBeenCalledTimes(1);
  });

  it("the paper's own number goes into its empty box, an item's never", () => {
    open();
    const number = screen.getByLabelText<HTMLInputElement>("Number");
    number.focus();
    keys("3010456789");
    expect(onScan).not.toHaveBeenCalled();
    expect(number).toHaveValue("3010456789");
    keys("012345678905");
    expect(onScan).toHaveBeenCalledWith("012345678905", 20.5);
    expect(number).toHaveValue("3010456789");
  });

  it.each(["UPC", "Search"])("a scan into the %s box is that box's, be it filled", (name) => {
    open();
    const box = screen.getByLabelText<HTMLInputElement>(name);
    box.focus();
    box.select();
    keys("012345678905");
    expect(onScan).not.toHaveBeenCalled();
    expect(box).toHaveValue("012345678905");
  });

  it("starts anew in another box, and goes on from a button into one", () => {
    open();
    const type = (el: HTMLElement, key: string) => {
      clock += 5;
      el.focus();
      const event = new KeyboardEvent("keydown", { key, bubbles: true });
      Object.defineProperty(event, "timeStamp", { value: clock });
      fireEvent(el, event);
    };
    for (const key of "1234") type(screen.getByLabelText("Notes"), key);
    screen.getByLabelText(/Cost/).focus();
    keys("5678");
    expect(onScan).not.toHaveBeenCalled();
    type(screen.getByRole("button", { name: "Verify anyway" }), "0");
    screen.getByLabelText("Notes").focus();
    keys("12345678905");
    expect(onScan).toHaveBeenCalledWith("012345678905", 20.505678);
  });

  it.each([1, 2, 5, 6, 7, 11, 12])("a stop after %i digits does not cut a code in half", (n) => {
    open();
    screen.getByLabelText(/Cost/).focus();
    keys("041383090219", "Enter", 5, { [n]: 400 });
    expect(onScan.mock.calls).toEqual([["041383090219", 20.5]]);
    expect(screen.getByLabelText(/Cost/)).toHaveValue("20.50");
    expect(screen.getByText("cost 20.5")).toBeInTheDocument();
  });

  it("nor does a computer so slow that it stops at every few digits: the box has all of it", () => {
    open();
    const notes = screen.getByLabelText("Notes");
    notes.focus();
    keys("049000010008", "Enter", 5, { 1: 90, 3: 2000, 5: 400, 6: 1500 });
    expect(onScan.mock.calls).toEqual([["049000010008", 20.5]]);
    expect(notes).toHaveValue("");
    // The paper's own number is still the paper's.
    const number = screen.getByLabelText("Number");
    number.focus();
    keys("041383090219", "Enter", 5, { 1: 2000, 5: 2000 });
    expect(onScan).toHaveBeenCalledTimes(1);
    expect(number).toHaveValue("041383090219");
  });

  it("and what it was typed over is back, as it was before the first of them", () => {
    open();
    const stops = { 1: 90, 3: 2000, 5: 400, 6: 1500, 9: 1200 };
    const cost = screen.getByLabelText<HTMLInputElement>(/Cost/);
    cost.focus();
    cost.select();
    keys("049000010008", "Enter", 5, stops);
    expect(onScan.mock.calls).toEqual([["049000010008", 20.5]]);
    expect(cost).toHaveValue("20.50");
    expect(screen.getByText("cost 20.5")).toBeInTheDocument();
    // A paper number that is there already is no empty box for a scan.
    const number = screen.getByLabelText<HTMLInputElement>("Number");
    fireEvent.input(number, { target: { value: "INV-7" } });
    number.focus();
    number.select();
    keys("049000010008", "Enter", 5, stops);
    expect(onScan).toHaveBeenCalledTimes(2);
    expect(number).toHaveValue("INV-7");
  });

  it.each([
    ["once, for long", { 2: 1200 }],
    ["at every few digits", { 1: 90, 3: 2000, 5: 400, 6: 1500 }],
    ["shortly, three times", { 1: 90, 3: 90, 5: 90 }],
  ])("the same with the cursor on a button first, which sends it to a box: it stops %s", (_how, stops) => {
    open();
    const scan = screen.getByLabelText<HTMLInputElement>("Scan");
    const toBox = (e: Event) => { if (e.target instanceof HTMLButtonElement) scan.focus(); };
    document.addEventListener("keydown", toBox);
    screen.getByRole("button", { name: "Verify anyway" }).focus();
    keys("049000010008", "Enter", 5, stops);
    document.removeEventListener("keydown", toBox);
    expect(onScan.mock.calls).toEqual([["049000010008", 20.5]]);
    expect(pressed).not.toHaveBeenCalled();
  });

  it("nor behind a figure that was just typed: the figure stays, also one that would fit the code", () => {
    open();
    const cost = screen.getByLabelText<HTMLInputElement>(/Cost/);
    for (const typed of ["30", "24"]) {
      cost.focus();
      cost.select();
      keys(typed, "", 300);
      clock -= 4600; // 400 ms after the last key
      keys("049000010008", "Enter", 5, { 1: 90, 3: 2000, 5: 400, 6: 1500 });
      expect(onScan).toHaveBeenLastCalledWith("049000010008", Number(typed));
      expect(cost).toHaveValue(typed);
    }
  });

  it("a short code has no digit to check it by: in the scan box all of it counts", () => {
    open();
    const scan = screen.getByLabelText<HTMLInputElement>("Scan");
    for (const stop of [1, 2]) {
      scan.value = "";
      scan.focus();
      keys("07310719", "Enter", 5, { [stop]: 400 });
      expect(onScan).toHaveBeenLastCalledWith("07310719", 20.5);
    }
    // Something was in it before: that is no part of the code.
    scan.value = "mil";
    keys("07310719");
    expect(onScan).toHaveBeenLastCalledWith("07310719", 20.5);
    expect(onScan).toHaveBeenCalledTimes(3);
  });

  it("nor do two, and the paper's own number still stays in its box", () => {
    open();
    keys("5449000000996", "Enter", 5, { 3: 90, 8: 700 });
    expect(onScan.mock.calls).toEqual([["5449000000996", 20.5]]);
    const number = screen.getByLabelText<HTMLInputElement>("Number");
    number.focus();
    keys("041383090219", "Enter", 5, { 5: 300 });
    number.value = "";
    keys("3010456789", "Enter", 5, { 3: 300 });
    expect(onScan).toHaveBeenCalledTimes(1);
    expect(number).toHaveValue("3010456789");
  });

  it("what a person typed just before a scan is not a part of it", () => {
    open();
    const cost = screen.getByLabelText<HTMLInputElement>(/Cost/);
    cost.focus();
    cost.setSelectionRange(0, 9);
    fireEvent.input(cost, { target: { value: "" } });
    keys("31", "0", 150);
    clock -= 4700; // 300 ms after the last key
    keys("041383090219");
    expect(onScan.mock.calls).toEqual([["041383090219", 310]]);
    expect(screen.getByText("cost 310")).toBeInTheDocument();
  });

  it("is not fooled by a person: slow, short, words, a key held down", () => {
    open();
    screen.getByLabelText("Notes").focus();
    keys("012345678905", "Enter", 80);
    keys("012345678905", "Enter", 80, { 2: 5, 5: 5, 9: 5 });
    keys("12345");
    keys("delivered late");
    clock += 5000;
    for (let i = 0; i < 9; i += 1) {
      clock += 30;
      const held = new KeyboardEvent("keydown", { key: "0", bubbles: true, repeat: i > 0 });
      Object.defineProperty(held, "timeStamp", { value: clock });
      fireEvent(screen.getByLabelText("Notes"), held);
    }
    keys("", "Enter", 10);
    expect(onScan).not.toHaveBeenCalled();
  });
});
