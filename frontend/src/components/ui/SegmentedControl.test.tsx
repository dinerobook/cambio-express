import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { SegmentedControl } from "./SegmentedControl";

const OPTIONS = [
  { value: 1, label: "Add" },
  { value: -1, label: "Subtract" },
];

describe("SegmentedControl", () => {
  it("is a named group of buttons, the chosen one pressed", () => {
    render(
      <SegmentedControl
        aria-label="Effect" value={-1} onChange={() => {}} options={OPTIONS}
      />,
    );
    expect(screen.getByRole("group", { name: "Effect" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add" }))
      .toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Subtract" }))
      .toHaveAttribute("aria-pressed", "true");
  });

  it("hands over the other value on a click, and nothing for the pressed one", async () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        aria-label="Effect" value={1} onChange={onChange} options={OPTIONS}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(onChange).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Subtract" }));
    expect(onChange).toHaveBeenCalledWith(-1);
  });

  it("works from the keyboard", async () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        aria-label="Effect" value={1} onChange={onChange} options={OPTIONS}
      />,
    );
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Add" })).toHaveFocus();
    await userEvent.tab();
    await userEvent.keyboard("{Enter}");
    expect(onChange).toHaveBeenCalledWith(-1);
  });

  it("does nothing while disabled", async () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        aria-label="Effect" value={1} onChange={onChange} options={OPTIONS}
        disabled
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Subtract" }));
    expect(onChange).not.toHaveBeenCalled();
  });
});
