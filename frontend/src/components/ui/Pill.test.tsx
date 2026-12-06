import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";

import "./ui.css";
import { Pill } from "./Pill";

describe("<Pill>", () => {
  it("renders children", () => {
    render(<Pill tone="success">Active</Pill>);
    expect(screen.getByText("Active")).toBeInTheDocument();
  });

  it("supports every documented tone", () => {
    const tones = [
      "neutral", "accent", "negative", "warning", "info", "success",
    ] as const;
    for (const tone of tones) {
      const { unmount } = render(<Pill tone={tone}>x</Pill>);
      unmount();
    }
  });

  it("draws its box from the shared .ds-pill rule, which wraps inside a narrow parent", () => {
    render(<Pill tone="warning">320 bank transactions to reconcile</Pill>);
    const pill = screen.getByText("320 bank transactions to reconcile");
    expect(pill).toHaveClass("ds-pill");
    // No inline width: `max-content` used to make a pill wider than
    // its phone tile (2026-12-01).
    expect(pill.style.width).toBe("");
    const css = getComputedStyle(pill);
    expect(css.width).toBe("fit-content");
    expect(css.maxWidth).toBe("100%");
    expect(css.minWidth).toBe("0px");
  });

  it("keeps the dot beside the words", () => {
    const { container } = render(<Pill tone="accent" dot>Live</Pill>);
    expect(container.firstElementChild).toHaveClass("ds-pill", "ds-pill--dot");
    expect(container.querySelector(".ds-pill__dot")).not.toBeNull();
  });
});
