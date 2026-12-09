import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { Accordion } from "./Accordion";

const box = (title: string) => screen.getByText(title).closest("details")!;

describe("<Accordion>", () => {
  it("is closed by default; its header carries the title, the line under it and the meta", () => {
    render(
      <Accordion title="Cashier" subtitle="Made by the owner" meta={<span>2 people</span>}>
        <p>Body</p>
      </Accordion>,
    );
    expect(box("Cashier")).not.toHaveAttribute("open");
    const summary = box("Cashier").querySelector("summary")!;
    expect(summary).toHaveTextContent("Cashier");
    expect(summary).toHaveTextContent("Made by the owner");
    expect(summary).toHaveTextContent("2 people");
    expect(summary).not.toHaveTextContent("Body");
  });

  it("opens and closes from its header", async () => {
    render(<Accordion title="Roles"><p>Body</p></Accordion>);
    const summary = box("Roles").querySelector("summary")!;
    await userEvent.click(summary);
    expect(box("Roles")).toHaveAttribute("open");
    await userEvent.click(summary);
    expect(box("Roles")).not.toHaveAttribute("open");
  });

  it("defaultOpen starts open; open forces it", () => {
    const { rerender } = render(
      <>
        <Accordion title="First" defaultOpen><p>a</p></Accordion>
        <Accordion title="Second" open={false}><p>b</p></Accordion>
      </>,
    );
    expect(box("First")).toHaveAttribute("open");
    expect(box("Second")).not.toHaveAttribute("open");
    rerender(
      <>
        <Accordion title="First" defaultOpen><p>a</p></Accordion>
        <Accordion title="Second" open><p>b</p></Accordion>
      </>,
    );
    expect(box("Second")).toHaveAttribute("open");
  });
});
