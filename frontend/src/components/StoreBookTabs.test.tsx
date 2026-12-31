import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { signInAs } from "../test/renderRoute";
import { StoreBookTabs } from "./StoreBookTabs";

const show = (at: string) => render(
  <MemoryRouter initialEntries={[at]}><StoreBookTabs /></MemoryRouter>,
);
const tabs = () => screen.queryAllByRole("tab").map((a) => a.textContent);

describe("the Daily book's two tabs", () => {
  it("shows each tab to whoever may open it", () => {
    show("/store-book/expenses?year=2026&month=11&q=rent");
    expect(tabs()).toEqual(["Daily", "Expenses"]);
    // The month goes along, a search does not.
    expect(screen.getByRole("tab", { name: "Daily" }))
      .toHaveAttribute("href", "/store-book?year=2026&month=11");
    expect(screen.getByRole("tab", { name: "Expenses" }))
      .toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("tab", { name: "Daily" })).not.toHaveAttribute("aria-current");
    cleanup();

    // Only the Expenses box: no Daily tab that would refuse them.
    signInAs({ role: "employee", permissions: ["expenses.read"] });
    show("/store-book/expenses");
    expect(tabs()).toEqual(["Expenses"]);
    cleanup();

    // Only the Daily book: one page, so no tabs.
    signInAs({ role: "employee", permissions: ["day_close.read"] });
    show("/store-book");
    expect(tabs()).toEqual([]);
  });
});
