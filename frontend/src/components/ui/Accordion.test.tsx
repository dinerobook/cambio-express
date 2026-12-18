import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { Accordion, Disclosure } from "./Accordion";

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

  it("stays open when defaultOpen later turns false", () => {
    // The store page's module group: its last switch turned off makes
    // "something is on" false, and the card must not shut under the click.
    const { rerender } = render(<Accordion title="Retail" defaultOpen><p>a</p></Accordion>);
    expect(box("Retail")).toHaveAttribute("open");
    rerender(<Accordion title="Retail" defaultOpen={false}><p>a</p></Accordion>);
    expect(box("Retail")).toHaveAttribute("open");
  });
});

// One open/close look across the app (owner, 2026-12-13): the caret
// is the first thing in the header, on the left, like an opening
// table row.
describe("the caret leads", () => {
  it("is the first thing in an Accordion's header", () => {
    render(<Accordion title="Roles" icon={<svg />}><p>Body</p></Accordion>);
    const summary = box("Roles").querySelector("summary")!;
    expect(summary.firstElementChild?.querySelector("svg polyline")).not.toBeNull();
  });
});

describe("<Disclosure>", () => {
  it("is closed by default, opens from its line and closes again", async () => {
    render(<Disclosure summary="Need a new link?"><p>Make a new link</p></Disclosure>);
    const details = box("Need a new link?");
    expect(details).not.toHaveAttribute("open");
    const summary = details.querySelector("summary")!;
    expect(summary.firstElementChild?.querySelector("svg polyline")).not.toBeNull();
    await userEvent.click(summary);
    expect(details).toHaveAttribute("open");
    expect(screen.getByText("Make a new link")).toBeVisible();
    await userEvent.click(summary);
    expect(details).not.toHaveAttribute("open");
  });

  it("can start open", () => {
    render(<Disclosure summary="More" defaultOpen><p>x</p></Disclosure>);
    expect(box("More")).toHaveAttribute("open");
  });
});
