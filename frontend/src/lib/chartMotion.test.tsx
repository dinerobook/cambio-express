import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { RingChart } from "../components/RingChart";
import { drawSpeed } from "./chartMotion";
import { moneyChartOptions } from "./chartOptions";

let scrollTo: (seen: boolean) => void;
let frames: FrameRequestCallback[];
const frame = (time: number) => act(() => { frames.splice(0).forEach((f) => f(time)); });

const ring = (values: Record<string, number>) => (
  <RingChart
    label="By company" caption="Last 7 days"
    parts={Object.entries(values).map(([label, value]) => (
      { label, value, series: (label.charCodeAt(0) - 64) as 1 | 2 | 3 }
    ))}
  />
);
const faces = () => [...screen.getByRole("img").querySelectorAll(":scope > path")]
  .map((p) => p.getAttribute("data-series"));
const shape = () => screen.getByRole("img").innerHTML;

beforeEach(() => {
  frames = [];
  document.documentElement.style.setProperty("--ds-dur-draw", "700ms");
  vi.stubGlobal("requestAnimationFrame", (f: FrameRequestCallback) => frames.push(f));
  vi.stubGlobal("cancelAnimationFrame", () => { frames = []; });
  vi.stubGlobal("IntersectionObserver", class {
    constructor(tell: (e: { isIntersecting: boolean }[]) => void) {
      scrollTo = (seen) => act(() => tell([{ isIntersecting: seen }]));
    }
    observe() {}
    disconnect() {}
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  document.documentElement.style.removeProperty("--ds-dur-draw");
});

describe("a chart draws itself", () => {
  it("waits until it is on the screen, with its amounts there from the start", () => {
    render(ring({ A: 750, B: 250 }));
    expect(faces()).toEqual([]);
    expect(screen.getByText("$1,000")).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument();
    scrollTo(false);
    expect(frames).toHaveLength(0);
    scrollTo(true);
    frame(0); frame(200);
    const part = shape();
    expect(faces()).toEqual(["1", "2"]);
    frame(700);
    expect(shape()).not.toBe(part);
    expect(frames).toHaveLength(0);
  });

  it("slides to the new period, and a company that left closes up in its place", () => {
    const { rerender } = render(ring({ A: 1, B: 1, C: 2 }));
    scrollTo(true); frame(0); frame(700);
    const before = shape();
    rerender(ring({ A: 1, C: 3 }));
    expect(shape()).toBe(before);
    frame(1000); frame(1200);
    expect(faces()).toEqual(["1", "2", "3"]);
    frame(1700);
    expect(faces()).toEqual(["1", "3"]);
  });

  it("is simply there for a person who asked for less motion", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    render(ring({ A: 750, B: 250 }));
    expect(faces()).toEqual(["1", "2"]);
    expect(frames).toHaveLength(0);
    expect(drawSpeed()).toBe(0);
  });

  it("raises a line's points from the left, and answers a pointer at once", () => {
    const options = moneyChartOptions("Sales");
    const { duration, delay } = options.animation as unknown as {
      duration: number; delay: (c: object) => number;
    };
    // Never sideways: the line would fold over itself on a shorter period.
    expect(options.animations).toMatchObject({ x: { duration: 0, delay: 0 } });
    const chart = { data: { labels: Array(10).fill("") } };
    const at = (dataIndex: number, mode = "default") => delay({ type: "data", mode, dataIndex, chart });
    expect(at(0)).toBe(0);
    expect(at(5)).toBeGreaterThan(at(4));
    expect(duration + at(9)).toBeLessThanOrEqual(700);
    expect(at(5, "active")).toBe(0);
  });

  it("reads the speed in seconds too, as a minified sheet writes it", () => {
    document.documentElement.style.setProperty("--ds-dur-draw", ".7s");
    expect(drawSpeed()).toBe(700);
  });
});
