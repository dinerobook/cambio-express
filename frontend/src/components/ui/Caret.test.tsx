import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";

import { Caret } from "./Caret";

describe("<Caret>", () => {
  it("is decorative and turns when open", () => {
    const { container, rerender } = render(<Caret />);
    const span = container.firstElementChild as HTMLElement;
    expect(span).toHaveAttribute("aria-hidden", "true");
    expect(span.className).not.toMatch(/open/);
    rerender(<Caret open />);
    expect((container.firstElementChild as HTMLElement).className).toMatch(/open/);
  });
});
