import { act, fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { renderRoute } from "../test/renderRoute";
import { HelpCenter } from "./HelpCenter";

// The round help button in the bottom-right of every signed-in page,
// and its answer panel. On a phone it steps out of the way while the
// person scrolls down (owner, 2026-12-12: it covered the Amount on
// Check deposits); the phone CSS hides it on `tucked`.

function scrollWindowTo(y: number) {
  act(() => {
    Object.defineProperty(window, "scrollY", { value: y, configurable: true });
    fireEvent.scroll(document);
  });
}

afterEach(() => {
  Object.defineProperty(window, "scrollY", { value: 0, configurable: true });
});

describe("<HelpCenter>", () => {
  it("opens the help panel and closes it with Escape", async () => {
    renderRoute(<HelpCenter />, { path: "/x" });
    await userEvent.click(screen.getByRole("button", { name: "Help" }));
    expect(screen.getByRole("dialog", { name: "Help center" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("says when a search matches nothing", async () => {
    renderRoute(<HelpCenter />, { path: "/x" });
    await userEvent.click(screen.getByRole("button", { name: "Help" }));
    await userEvent.type(screen.getByRole("searchbox"), "zzqqxxnothing");
    expect(screen.getByText(/No matches/)).toBeInTheDocument();
  });

  it("tucks away while the page scrolls down and comes back on scroll up", () => {
    renderRoute(<HelpCenter />, { path: "/x" });
    const bubble = screen.getByRole("button", { name: "Help" });
    scrollWindowTo(0);
    expect(bubble.className).not.toMatch(/tucked/);
    scrollWindowTo(300);
    expect(bubble.className).toMatch(/tucked/);
    scrollWindowTo(120);
    expect(bubble.className).not.toMatch(/tucked/);
  });

  it("follows a box that scrolls inside the page too", () => {
    renderRoute(
      <>
        <div data-testid="box" />
        <HelpCenter />
      </>,
      { path: "/x" },
    );
    const box = screen.getByTestId("box");
    const bubble = screen.getByRole("button", { name: "Help" });
    act(() => { box.scrollTop = 0; fireEvent.scroll(box); });
    act(() => { box.scrollTop = 200; fireEvent.scroll(box); });
    expect(bubble.className).toMatch(/tucked/);
    act(() => { box.scrollTop = 50; fireEvent.scroll(box); });
    expect(bubble.className).not.toMatch(/tucked/);
  });
});
