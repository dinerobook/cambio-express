import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setLanguage } from "../i18n";
import { englishLeftovers } from "../test/i18n";
import { STORE_SCENE_INTERVAL_MS, StoreScene } from "./StoreScene";

// The picture on the home page: one part of the store lit at a time,
// with its name marked and one line about it.

function stubMotion(reduce: boolean) {
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: q.includes("prefers-reduced-motion") ? reduce : true,
    media: q, addEventListener() {}, removeEventListener() {},
  }));
}

const lit = () =>
  [...document.querySelectorAll('[data-lit="true"]')].map((g) => g.getAttribute("data-zone"));
const pressed = () =>
  screen.getAllByRole("button", { pressed: true }).map((b) => b.textContent);
const wait = (turns: number) =>
  act(() => { vi.advanceTimersByTime(STORE_SCENE_INTERVAL_MS * turns); });

describe("StoreScene", () => {
  beforeEach(() => { vi.useFakeTimers(); stubMotion(false); });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it("draws one zone for every name and lights the first", () => {
    render(<StoreScene />);
    expect(screen.getAllByRole("button").map((b) => b.textContent))
      .toEqual(["Fuel", "Register", "Price book", "Money services", "Office"]);
    expect(document.querySelectorAll("[data-zone]")).toHaveLength(5);
    expect(lit()).toEqual(["fuel"]);
    expect(pressed()).toEqual(["Fuel"]);
  });

  it("lights the next part by itself, and starts over", () => {
    render(<StoreScene />);
    wait(1);
    expect(lit()).toEqual(["register"]);
    expect(screen.getByText("The day's sales fill the book.")).toBeInTheDocument();
    wait(4);
    expect(lit()).toEqual(["fuel"]);
  });

  it("lights the part picked by name and stays on it", () => {
    render(<StoreScene />);
    fireEvent.click(screen.getByRole("button", { name: "Money services" }));
    expect(lit()).toEqual(["money"]);
    expect(screen.getByText("Transfers, money orders and checks.")).toBeInTheDocument();
    wait(5);
    expect(lit()).toEqual(["money"]);
  });

  it("lights the part clicked in the drawing", () => {
    render(<StoreScene />);
    fireEvent.click(document.querySelector('[data-zone="office"]')!);
    expect(pressed()).toEqual(["Office"]);
  });

  it("does not move for someone who asked for reduced motion", () => {
    stubMotion(true);
    render(<StoreScene />);
    wait(5);
    expect(lit()).toEqual(["fuel"]);
  });

  it("is fully in Spanish, signs included", () => {
    setLanguage("es");
    render(<StoreScene />);
    expect(screen.getByText("Tienda")).toBeInTheDocument();
    for (const b of screen.getAllByRole("button")) {
      fireEvent.click(b);
      expect(englishLeftovers(document.body, ["site.scene."])).toEqual([]);
    }
  });
});
