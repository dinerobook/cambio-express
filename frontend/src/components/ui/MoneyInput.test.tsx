import { useState } from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { MoneyInput } from "./MoneyInput";

// MoneyInput renders its label as a sibling span inside a wrapping
// <label>, plus a `$` prefix span and the <input>.  That means the
// label's text content isn't just the prop string, so
// getByLabelText("Cash") doesn't match — we use getByRole("textbox")
// instead since each test renders exactly one input.
function input() {
  return screen.getByRole("textbox") as HTMLInputElement;
}

/** Stateful wrapper for typing-accumulation tests.  MoneyInput is a
 *  fully-controlled component — without state lifted up, every
 *  keystroke gets clobbered back to the initial `value` prop on
 *  re-render. */
function Controlled({
  initial = 0, onSettled,
}: { initial?: number; onSettled?: (v: number) => void }) {
  const [v, setV] = useState(initial);
  return (
    <MoneyInput
      value={v}
      onChange={(next) => { setV(next); onSettled?.(next); }}
      label="Cash"
    />
  );
}

describe("<MoneyInput>", () => {
  it("renders 0 as empty input (not '0' or '0.00')", () => {
    render(<MoneyInput value={0} onChange={() => {}} label="Cash" />);
    expect(input().value).toBe("");
  });

  it("reads as money when nobody is typing in it (owner, 2026-12-17)", () => {
    render(<MoneyInput value={1250.5} onChange={() => {}} label="Cash" />);
    expect(input().value).toBe("1,250.50");
  });

  it("shows the plain number while typing, money again after", async () => {
    const user = userEvent.setup();
    render(<Controlled initial={800} />);
    expect(input().value).toBe("800.00");
    await user.click(input());
    expect(input().value).toBe("800");
    await user.clear(input());
    await user.type(input(), "1250.5");
    expect(input().value).toBe("1250.5");
    await user.tab();
    expect(input().value).toBe("1,250.50");
  });

  it("accumulates typed digits via the controlled state contract", async () => {
    const user = userEvent.setup();
    const onSettled = vi.fn();
    render(<Controlled onSettled={onSettled} />);
    await user.type(input(), "12");
    // Each keystroke goes through the parent's setState → re-renders
    // MoneyInput with the new value.  Final onChange call should be
    // 12 (one + two = "12" parsed).
    expect(onSettled).toHaveBeenLastCalledWith(12);
    expect(input().value).toBe("12");
  });

  it("fires onChange(0) when input is cleared (empty = zero contract)", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<MoneyInput value={42} onChange={onChange} label="Cash" />);
    await user.clear(input());
    expect(onChange).toHaveBeenLastCalledWith(0);
  });

  it("strips non-numeric characters as the user types", async () => {
    const user = userEvent.setup();
    const onSettled = vi.fn();
    render(<Controlled onSettled={onSettled} />);
    // Typing "abc1.2.3$de" — letters + duplicate dots + currency
    // symbols all stripped.  Final value is 1.23 (one decimal point).
    await user.type(input(), "abc1.2.3$de");
    expect(onSettled).toHaveBeenLastCalledWith(1.23);
  });

  it("uses inputMode='decimal' (mobile keypad) and type='text' (no spinner arrows)", () => {
    render(<MoneyInput value={0} onChange={() => {}} label="Cash" />);
    expect(input()).toHaveAttribute("inputMode", "decimal");
    expect(input()).toHaveAttribute("type", "text");
  });

  it("renders the default '$' prefix", () => {
    render(<MoneyInput value={0} onChange={() => {}} label="Cash" />);
    expect(screen.getByText("$")).toBeInTheDocument();
  });

  it("drops the prefix when prefix=''", () => {
    render(<MoneyInput value={0} onChange={() => {}} label="Pct" prefix="" />);
    expect(screen.queryByText("$")).toBeNull();
  });

  it("respects disabled (no onChange fires + aria-disabled)", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <MoneyInput value={5} onChange={onChange} label="Cash" disabled />,
    );
    await user.type(input(), "9");
    expect(onChange).not.toHaveBeenCalled();
    expect(input()).toBeDisabled();
  });

  it("renders error message + sets aria-invalid", () => {
    render(
      <MoneyInput
        value={0} onChange={() => {}}
        label="Cash" error="Must be positive"
      />,
    );
    expect(screen.getByText("Must be positive")).toBeInTheDocument();
    expect(input()).toHaveAttribute("aria-invalid", "true");
  });

  it("renders hint when provided + no error", () => {
    render(
      <MoneyInput
        value={0} onChange={() => {}}
        label="Cash" hint="Counted at close"
      />,
    );
    expect(screen.getByText("Counted at close")).toBeInTheDocument();
  });

  it("error replaces hint (both shouldn't render together)", () => {
    render(
      <MoneyInput
        value={0} onChange={() => {}}
        label="Cash" hint="Counted at close" error="Bad value"
      />,
    );
    expect(screen.getByText("Bad value")).toBeInTheDocument();
    expect(screen.queryByText("Counted at close")).toBeNull();
  });

  it("ignores commas / negative signs (positive-only contract)", async () => {
    const user = userEvent.setup();
    const onSettled = vi.fn();
    render(<Controlled onSettled={onSettled} />);
    await user.type(input(), "-1,000");
    // Commas + dashes get stripped; final value is 1000.
    expect(onSettled).toHaveBeenLastCalledWith(1000);
  });

  it("required blocks submit while the box is empty (empty means 0)", () => {
    const { rerender } = render(
      <form><MoneyInput value={0} onChange={() => {}} label="Price" required /></form>,
    );
    expect(input()).toBeRequired();
    expect(input().validity.valueMissing).toBe(true);
    rerender(
      <form><MoneyInput value={2.5} onChange={() => {}} label="Price" required /></form>,
    );
    expect(input().validity.valueMissing).toBe(false);
  });

  it("is not required unless asked", () => {
    render(<MoneyInput value={0} onChange={() => {}} label="Cash" />);
    expect(input()).not.toBeRequired();
  });

  it("allowNegative keeps one leading minus and sends a negative number", async () => {
    const seen: number[] = [];
    function Neg() {
      const [v, setV] = useState(0);
      return (
        <MoneyInput
          value={v} allowNegative label="Adjustments"
          onChange={(next) => { setV(next); seen.push(next); }}
        />
      );
    }
    render(<Neg />);
    await userEvent.type(input(), "-12.5");
    expect(input().value).toBe("-12.5");
    expect(seen.at(-1)).toBe(-12.5);
    // A minus typed in the middle is junk, not a sign.
    await userEvent.clear(input());
    await userEvent.type(input(), "3-4");
    expect(input().value).toBe("34");
  });

  it.each([20.4, 100, 1250.5, 20.43])("what is typed after Tab takes the place of %s", async (was) => {
    function Two() {
      const [v, setV] = useState(was);
      return <><button type="button">Before</button><MoneyInput value={v} onChange={setV} label="Cost" /></>;
    }
    render(<Two />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Before" }));
    // As a browser does it: marked, and then the cursor comes in.
    input().setSelectionRange(0, input().value.length);
    input().focus();
    await user.keyboard("30");
    expect(input().value).toBe("30");
    await user.click(screen.getByRole("button", { name: "Before" }));
    expect(input().value).toBe("30.00");
  });

  it("a click marks nothing: the figure is there to be corrected", async () => {
    render(<MoneyInput value={20.43} onChange={() => {}} label="Cost" />);
    await userEvent.click(input());
    expect(input().selectionStart).toBe(input().selectionEnd);
  });

  it("shows a negative value it is given", () => {
    render(<MoneyInput value={-7.25} onChange={() => {}} allowNegative label="Adjustments" />);
    expect(input().value).toBe("-7.25");
  });
});
