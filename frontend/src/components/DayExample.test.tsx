import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setLanguage } from "../i18n";
import { dayTotals, EXAMPLE_DAYS } from "../lib/exampleDays";
import { englishLeftovers } from "../test/i18n";
import { DAY_EXAMPLE_INTERVAL_MS, DayExample } from "./DayExample";

// The example day on the public pages: one sheet per kind of store,
// moving on by itself, holding still while someone reads it, and
// stopping once they pick their own.

function stubScreen({ reduce = false, wide = true } = {}) {
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: q.includes("prefers-reduced-motion") ? reduce : wide,
    media: q, addEventListener() {}, removeEventListener() {},
  }));
}

const shown = () =>
  screen.getAllByRole("tab").findIndex((t) => t.getAttribute("aria-selected") === "true");
const wait = (turns: number) =>
  act(() => { vi.advanceTimersByTime(DAY_EXAMPLE_INTERVAL_MS * turns); });

describe("DayExample", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    stubScreen();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("offers every kind of store sign-up offers, starting with a convenience store", () => {
    render(<DayExample />);
    expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual([
      "Convenience store", "Gas station", "Grocery", "Money services",
    ]);
    expect(shown()).toBe(0);
    expect(screen.getByText("Lottery sales")).toBeInTheDocument();
  });

  it("shows the picked store's own lines and where each figure comes from", () => {
    render(<DayExample />);
    fireEvent.click(screen.getByRole("tab", { name: "Money services" }));
    expect(screen.getByText("Checks cashed")).toBeInTheDocument();
    expect(screen.getByText("From your transfers")).toBeInTheDocument();
    expect(screen.queryByText("From the register")).not.toBeInTheDocument();
    expect(screen.queryByText("Lottery sales")).not.toBeInTheDocument();
  });

  it.each(EXAMPLE_DAYS.map((d, i) => [d.key, i] as const))(
    "adds up the %s day: over / short is Out minus In", (_key, i) => {
      render(<DayExample />);
      fireEvent.click(screen.getAllByRole("tab")[i]);
      const day = EXAMPLE_DAYS[i];
      const add = (ls: { cents: number }[]) => ls.reduce((n, l) => n + l.cents, 0);
      const { overShort } = dayTotals(day);
      expect(overShort).toBe(add(day.moneyOut) - add(day.moneyIn));
      // An example day is off by a few dollars at most.
      expect(Math.abs(overShort)).toBeLessThan(500);
      const word = overShort === 0 ? "The day balances" : overShort > 0 ? "Over" : "Short";
      expect(screen.getByText(word)).toBeInTheDocument();
      expect(screen.getByTestId("over-short"))
        .toHaveTextContent(`$${(Math.abs(overShort) / 100).toFixed(2)}`);
    },
  );

  it("moves on by itself and wraps round", () => {
    render(<DayExample />);
    wait(1);
    expect(shown()).toBe(1);
    wait(EXAMPLE_DAYS.length - 1);
    expect(shown()).toBe(0);
  });

  it("holds still while the pointer or the keyboard is on it", () => {
    render(<DayExample />);
    const panel = screen.getByRole("region", { name: "Example day" });
    fireEvent.mouseEnter(panel);
    wait(3);
    expect(shown()).toBe(0);
    // Leaving with the pointer does not restart it under the keyboard.
    fireEvent.focus(screen.getAllByRole("tab")[0]);
    fireEvent.mouseLeave(panel);
    wait(3);
    expect(shown()).toBe(0);
    fireEvent.blur(screen.getAllByRole("tab")[0]);
    wait(1);
    expect(shown()).toBe(1);
  });

  it("stays on the store the visitor picked", () => {
    render(<DayExample />);
    fireEvent.click(screen.getByRole("tab", { name: "Gas station" }));
    wait(5);
    expect(shown()).toBe(1);
  });

  it("never moves for someone who asked for reduced motion", () => {
    stubScreen({ reduce: true });
    render(<DayExample />);
    wait(5);
    expect(shown()).toBe(0);
  });

  it("never moves on a phone, where a shorter day would shift the page", () => {
    stubScreen({ wide: false });
    render(<DayExample />);
    wait(5);
    expect(shown()).toBe(0);
    fireEvent.click(screen.getByRole("tab", { name: "Grocery" }));
    expect(shown()).toBe(2);
  });

  it("is fully in Spanish for every store", () => {
    setLanguage("es");
    render(<DayExample />);
    for (const tab of screen.getAllByRole("tab")) {
      fireEvent.click(tab);
      expect(englishLeftovers(document.body, ["site.day.", "site.from.", "site.line."]))
        .toEqual([]);
    }
  });
});
