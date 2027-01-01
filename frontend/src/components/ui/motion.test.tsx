import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";

import * as account from "../../api/account";
import { getCurrentTheme } from "../../lib/theme";
import ThemeToggle from "../ThemeToggle";
import { Accordion, Disclosure } from "./Accordion";
import { Button } from "./Button";
import { Checkbox } from "./Checkbox";
import { Field } from "./Field";
import { Input } from "./Input";
import { PeriodStepper } from "./PeriodStepper";
import { SegmentedControl } from "./SegmentedControl";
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
    const queryClient = new QueryClient();
    queryClient.setQueryData(["account", "profile"], { full_name: "Ana", theme_preference: "dark" });
    render(<QueryClientProvider client={queryClient}><ThemeToggle /></QueryClientProvider>);
    const button = screen.getByRole("button");
    const before = button.dataset.shows;
    await userEvent.click(button);
    expect(button.dataset.shows).not.toBe(before);
    expect(button.querySelectorAll("svg")).toHaveLength(2);
    // Settings → Profile reads the same choice, the rest untouched.
    expect(queryClient.getQueryData(["account", "profile"]))
      .toEqual({ full_name: "Ana", theme_preference: getCurrentTheme() });
    await userEvent.click(button);
    expect(button.dataset.shows).toBe(before);
  });

  it("a period comes in from the side of the arrow pressed, once it changed", async () => {
    function Steps({ stay = false }: { stay?: boolean }) {
      const [at, setAt] = useState(3);
      const go = (next: number) => { if (!stay) setAt(next); };
      return (
        <PeriodStepper
          unit="month" onPrev={() => go(at - 1)} onNext={() => go(at + 1)}
          onToday={() => go(1)}
        >
          <span>Month {at}</span>
        </PeriodStepper>
      );
    }
    const { container, rerender } = render(<Steps />);
    const box = container.firstElementChild as HTMLElement;
    expect(box.dataset.step).toBeUndefined();
    await userEvent.click(screen.getByRole("button", { name: /next month/i }));
    expect(box.dataset.step).toBe("next");
    await userEvent.click(screen.getByRole("button", { name: /previous month/i }));
    expect(box.dataset.step).toBe("prev");
    await userEvent.click(screen.getByRole("button", { name: /today/i }));
    expect(screen.getByText("Month 1")).toBeInTheDocument();
    expect(box.dataset.step).toBeUndefined();
    // The day asked about unsaved changes, and the person stayed.
    rerender(<Steps stay />);
    await userEvent.click(screen.getByRole("button", { name: /next month/i }));
    expect(box.dataset.step).toBeUndefined();
  });

  it("the box of a choice slides to the option, and only from another one", async () => {
    function Choice({ start }: { start: string }) {
      const [value, setValue] = useState(start);
      return (
        <SegmentedControl
          aria-label="Effect" value={value} onChange={setValue}
          options={[{ value: "add", label: "Add" }, { value: "sub", label: "Subtract", tone: "warning" }]}
        />
      );
    }
    const { container, unmount } = render(<Choice start="add" />);
    const pill = () => container.querySelector<HTMLElement>("[data-slide]");
    expect(pill()!.dataset.slide).toBe("");
    await userEvent.click(screen.getByRole("button", { name: "Subtract" }));
    expect(pill()!.dataset).toMatchObject({ slide: "right", tone: "warning" });
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(pill()!.dataset.slide).toBe("left");
    unmount();

    const none = render(<Choice start="" />);
    expect(none.container.querySelector("[data-slide]")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Subtract" }));
    expect(none.container.querySelector<HTMLElement>("[data-slide]")!.dataset.slide).toBe("");
  });

  it("a field found missing gives a nudge, never under the cursor", () => {
    const field = (error?: string) => <Field label="Name" error={error}><Input /></Field>;
    const { container, rerender, unmount } = render(field());
    const box = container.firstElementChild!;
    rerender(field("Type the name."));
    expect(box).toHaveAttribute("data-nudge");
    rerender(field());
    expect(box).not.toHaveAttribute("data-nudge");
    screen.getByRole("textbox").focus();
    rerender(field("Too long."));
    expect(box).not.toHaveAttribute("data-nudge");
    unmount();
    expect(render(field("Type the name.")).container.firstElementChild).not.toHaveAttribute("data-nudge");
  });
});
