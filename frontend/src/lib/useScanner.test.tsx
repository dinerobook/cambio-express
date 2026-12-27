import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useScanner } from "./useScanner";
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
  useScanner(onScan, onStart);
  return (
    <form onSubmit={(e) => { e.preventDefault(); pressed("form"); }}>
      <MoneyInput label="Cost" value={cost} onChange={setCost} />
      <p>cost {cost}</p>
      <select aria-label="Vendor" value={vendor} onChange={(e) => setVendor(e.target.value)}>
        <option value="a">Coca-Cola</option>
        <option value="b">7UP</option>
      </select>
      <input aria-label="Number" data-own-scan defaultValue="" />
      <textarea aria-label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
      <button type="button" onClick={() => pressed("anyway")}>Verify anyway</button>
      <button type="submit">Send</button>
    </form>
  );
}

/** Keys `pause` ms apart, typed into what has the cursor. */
let clock = 1000;
function keys(text: string, end = "Enter", pause = 5) {
  for (const key of [...text, end]) {
    clock += pause;
    const el = document.activeElement ?? document.body;
    const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
    Object.defineProperty(event, "timeStamp", { value: clock });
    const goesOn = fireEvent(el, event);
    if (!goesOn) continue;
    if (key === "Enter" && el instanceof HTMLButtonElement) fireEvent.click(el);
    if (key.length === 1 && (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)) {
      fireEvent.input(el, { target: { value: el.value + key } });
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

describe("useScanner", () => {
  it("leaves a money box as it was, and hands the code over", () => {
    open();
    screen.getByLabelText(/Cost/).focus();
    keys("816345678905");
    expect(onScan.mock.calls).toEqual([["816345678905"]]);
    expect(screen.getByText("cost 20.5")).toBeInTheDocument();
    expect(screen.getByLabelText(/Cost/)).toHaveValue("20.50");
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
    expect(onScan).toHaveBeenCalledWith("70000000012");
    expect(vendor).toHaveValue("a");
  });

  it("takes a code with letters, a Tab at its end, one scan after another", () => {
    open();
    keys("AB12345", "Tab");
    keys("012345678905");
    expect(onScan.mock.calls).toEqual([["AB12345"], ["012345678905"]]);
    expect(onStart).toHaveBeenCalledTimes(2);
  });

  it("the paper's own number goes into its empty box, an item's never", () => {
    open();
    const number = screen.getByLabelText<HTMLInputElement>("Number");
    number.focus();
    keys("3010456789");
    expect(onScan).not.toHaveBeenCalled();
    expect(number).toHaveValue("3010456789");
    keys("012345678905");
    expect(onScan).toHaveBeenCalledWith("012345678905");
    expect(number).toHaveValue("3010456789");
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
    expect(onScan).toHaveBeenCalledWith("012345678905");
  });

  it("is not fooled by a person: slow, short, words, a key held down", () => {
    open();
    screen.getByLabelText("Notes").focus();
    keys("012345678905", "Enter", 80);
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
