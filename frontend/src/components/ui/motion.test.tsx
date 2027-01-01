import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import * as account from "../../api/account";
import ThemeToggle from "../ThemeToggle";
import { Accordion, Disclosure } from "./Accordion";
import { Button } from "./Button";
import { Checkbox } from "./Checkbox";
import uiCss from "./ui.css?raw";

// UI-STANDARDS §5 "Motion": what the small movements hang on. How they
// look is CSS, which jsdom does not draw.

describe("small movements", () => {
  it("a busy button keeps its words for a screen reader and its size", () => {
    render(<Button busy>Save changes</Button>);
    const button = screen.getByRole("button", { name: "Save changes" });
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toHaveTextContent("Save changes");
    expect(uiCss).toContain('.ds-btn[aria-busy="true"]::after');
  });

  it("a tick box is painted, and left to the system in forced colours", () => {
    render(<Checkbox defaultChecked>Paid</Checkbox>);
    expect(screen.getByRole("checkbox").parentElement).toHaveClass("ds-checkbox");
    const painted = uiCss.indexOf(".ds-checkbox > input {");
    expect(uiCss.lastIndexOf("@media not (forced-colors: active)", painted)).toBeGreaterThan(-1);
  });

  it("a section unfolds once the person opens it, not when the page comes", async () => {
    render(
      <>
        <Accordion title="Roles" defaultOpen>Body</Accordion>
        <Disclosure summary="More">Rest</Disclosure>
      </>,
    );
    for (const words of ["Roles", "More"]) {
      const details = screen.getByText(words).closest("details")!;
      expect(details).not.toHaveAttribute("data-unfolds");
      await userEvent.click(screen.getByText(words));
      expect(details).toHaveAttribute("data-unfolds");
    }
  });

  it("the sun and the moon change places", async () => {
    vi.spyOn(account, "updateProfile").mockResolvedValue({} as never);
    render(<ThemeToggle />);
    const button = screen.getByRole("button");
    const before = button.dataset.shows;
    await userEvent.click(button);
    expect(button.dataset.shows).not.toBe(before);
    expect(button.querySelectorAll("svg")).toHaveLength(2);
    await userEvent.click(button);
    expect(button.dataset.shows).toBe(before);
  });
});
