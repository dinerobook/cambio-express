import { useEffect, useState } from "react";
import { act, fireEvent, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ScanBox } from "./ScanBox";
import { Modal } from "./ui";
import { renderRoute, signInAs } from "../test/renderRoute";

// Who hears a scan when a popup with a scan box of its own stands over a
// page that has one too (Add item over Count stock, a category, an item).

const heard = vi.fn();

function Box({ name }: { name: string }) {
  const [text, setText] = useState("");
  return (
    <ScanBox
      value={text} onChange={setText} onPick={() => {}} button={`Find in ${name}`}
      onCode={(code, byHand) => heard(name, code, byHand)}
    />
  );
}
let show: (what: "popup" | "question" | null) => void;
function Page() {
  const [open, setOpen] = useState<"popup" | "question" | null>(null);
  useEffect(() => { show = setOpen; }, []);
  return (
    <>
      <Box name="page" />
      <Modal open={open != null} title="Add item" onClose={() => {}}>
        <Box name="popup" />
        <input aria-label="Price" />
        <Modal open={open === "question"} title="Add department" onClose={() => {}}>
          <input aria-label="Name" />
        </Modal>
      </Modal>
    </>
  );
}

let clock = 1000;
function scan(code: string) {
  for (const key of [...code, "Enter"]) {
    clock += 5;
    const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
    Object.defineProperty(event, "timeStamp", { value: clock });
    fireEvent(document.activeElement ?? document.body, event);
  }
  clock += 5000;
}

describe("ScanBox", () => {
  beforeEach(() => { heard.mockReset(); signInAs(); renderRoute(<Page />); });

  it("a scan is heard by the popup opened last, not by the page behind", () => {
    scan("049000006346");
    act(() => show("popup"));
    screen.getByLabelText("Price").focus();
    scan("012345678905");
    act(() => show(null));
    scan("036000291452");
    expect(heard.mock.calls).toEqual([
      ["page", "049000006346", false],
      ["popup", "012345678905", false],
      ["page", "036000291452", false],
    ]);
  });

  it("a scan brings the box, with its answer under it, into sight", () => {
    const shown: Element[] = [];
    Element.prototype.scrollIntoView = function into() { shown.push(this); };
    try {
      act(() => show("popup"));
      screen.getByLabelText("Price").focus();
      scan("012345678905");
      expect(shown).toHaveLength(1);
      expect(shown[0]).toContainElement(screen.getByRole("button", { name: "Find in popup" }));
    } finally {
      Reflect.deleteProperty(Element.prototype, "scrollIntoView");
    }
  });

  it("a scan while another popup stands over it is nobody's", () => {
    act(() => show("question"));
    screen.getByLabelText("Name").focus();
    scan("012345678905");
    expect(heard).not.toHaveBeenCalled();
    act(() => show("popup"));
    scan("012345678905");
    expect(heard.mock.calls).toEqual([["popup", "012345678905", false]]);
  });
});
