import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Switch } from "./Switch";
import uiCss from "./ui.css?raw";

describe("<Switch>", () => {
  it("renders with role='switch'", () => {
    render(<Switch checked={false} onChange={() => {}}>Notifications</Switch>);
    expect(screen.getByRole("switch")).toBeInTheDocument();
  });

  it("calls onChange with the new boolean on click", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Switch checked={false} onChange={onChange}>Toggle</Switch>);
    await user.click(screen.getByRole("switch"));
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("clicking the label flips the switch (whole row is hit target)", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Switch checked={true} onChange={onChange}>Enforce</Switch>);
    await user.click(screen.getByText("Enforce"));
    expect(onChange).toHaveBeenCalledWith(false);
  });

  it("is uncontrolled when defaultChecked is set", () => {
    render(<Switch defaultChecked>Uncontrolled</Switch>);
    expect(screen.getByRole("switch")).toBeChecked();
  });

  it("respects disabled", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <Switch checked={false} onChange={onChange} disabled>Locked</Switch>,
    );
    await user.click(screen.getByRole("switch"));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("renders without a label when children is omitted", () => {
    render(<Switch checked={false} onChange={() => {}} />);
    expect(screen.getByRole("switch")).toBeInTheDocument();
  });

  it("moves by itself when it is uncontrolled", async () => {
    // It was painted from `defaultChecked`, so the click counted and
    // the thumb stayed where it was.
    render(<Switch defaultChecked>Uncontrolled</Switch>);
    const input = screen.getByRole("switch");
    await userEvent.click(input);
    expect(input).not.toBeChecked();
    expect(input.nextElementSibling).toHaveClass("ds-switch__thumb");
    expect(uiCss).toMatch(/> input:checked \+ \.ds-switch__thumb/);
  });

  it("draws the off track's edge so it shows on a white card", () => {
    // Light theme: the off track was the card's own white, so only
    // the dark thumb showed, as a black dot.
    render(<Switch checked={false} onChange={() => {}}>Base charge</Switch>);
    expect(screen.getByRole("switch").parentElement).toHaveClass("ds-switch__track");
    const track = uiCss.slice(uiCss.indexOf("\n.ds-switch__track {")).split("}")[0];
    expect(track).toContain("inset 0 0 0 1px var(--db-border-strong)");
  });
});
