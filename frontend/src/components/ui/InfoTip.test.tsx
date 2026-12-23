import { describe, it, expect, vi } from "vitest";
import { render, screen, waitFor, act, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Field } from "./Field";
import { InfoTip } from "./InfoTip";
import { Input } from "./Input";
import { PageHeader } from "./PageHeader";
import { Section } from "./Section";
import { TabsBar, TabsButton } from "./Tabs";

describe("<InfoTip>", () => {
  it("renders a labelled icon button with no visible tip when idle", () => {
    render(<InfoTip text="Explains the thing." />);
    expect(screen.getByRole("button", { name: "More info" })).toBeTruthy();
    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("reveals the explanatory text on keyboard focus", async () => {
    const user = userEvent.setup();
    render(<InfoTip text="Auto-carried from yesterday." />);
    await act(async () => {
      await user.tab();
    });
    await waitFor(() => {
      expect(screen.getByRole("tooltip")).toHaveTextContent(
        "Auto-carried from yesterday.",
      );
    });
  });

  it("opens on a tap: a phone has no hover", async () => {
    render(<InfoTip text="Tapped open." />);
    const tip = screen.getByRole("button", { name: "More info" });
    await act(async () => { await userEvent.click(tip); });
    expect(screen.getByRole("tooltip")).toHaveTextContent("Tapped open.");
    await act(async () => { await userEvent.keyboard("{Escape}"); });
    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("a tap on a field's tip never lands on the field", async () => {
    const onClick = vi.fn();
    render(
      <Field label="Money orders" tip="How many were sold.">
        <input type="checkbox" onClick={onClick} />
      </Field>,
    );
    await act(async () => {
      await userEvent.click(screen.getByRole("button", { name: "More info" }));
    });
    expect(screen.getByRole("tooltip")).toHaveTextContent("How many were sold.");
    expect(onClick).not.toHaveBeenCalled();
  });

  it("sits behind the title of a page, a section and a tab strip", () => {
    render(
      <>
        <PageHeader title="Page" tip="About the page." />
        <Section title="Part" tip="About the part."><p>x</p></Section>
        <TabsBar tip="About the tab." tipLabel="About Cash">
          <TabsButton active onClick={() => {}}>Cash</TabsButton>
        </TabsBar>
      </>,
    );
    for (const text of ["About the page.", "About the part.", "About the tab."]) {
      expect(screen.queryByText(text)).toBeNull();
    }
    expect(within(screen.getByRole("heading", { level: 1 })).getByRole("button")).toBeTruthy();
    expect(within(screen.getByRole("heading", { level: 2 })).getByRole("button")).toBeTruthy();
    // Beside the strip, not in it: only tabs belong in a tablist.
    expect(within(screen.getByRole("tablist")).queryByRole("button", { name: "About Cash" })).toBeNull();
    expect(screen.getByRole("button", { name: "About Cash" })).toBeTruthy();
  });

  it("uses a custom accessible label when given", () => {
    render(<InfoTip text="x" label="About forward balance" />);
    expect(
      screen.getByRole("button", { name: "About forward balance" }),
    ).toBeTruthy();
  });

  it("never submits a surrounding form", () => {
    // Not a <button> at all, so it can never be a form's implicit
    // submit button.
    render(
      <form>
        <InfoTip text="x" />
      </form>,
    );
    const tip = screen.getByRole("button", { name: "More info" });
    expect(tip.tagName).not.toBe("BUTTON");
    expect(tip).toHaveAttribute("tabindex", "0");
  });

  it("leaves a Field's label on the input it describes", () => {
    // A <label> labels its first labelable descendant. When the tip
    // was a <button>, a Field like "State game # (i)" labelled the
    // icon, and the input had no accessible name.
    render(
      <Field label={<>State game # <InfoTip text="Printed on the pack." /></>}>
        <Input type="text" />
      </Field>,
    );
    expect(screen.getByLabelText(/State game #/)).toBe(screen.getByRole("textbox"));
  });
});
