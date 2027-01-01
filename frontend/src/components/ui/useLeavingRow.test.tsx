import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";

import { DataTable } from "./DataTable";
import { goneAt } from "./useLeavingRow";

interface Row { id: number; name: string }
const R = (...ids: number[]): Row[] => ids.map((id) => ({ id, name: `Row ${id}` }));
const columns = [{ key: "name", header: "Name", render: (r: Row) => r.name }];
const table = (rows: Row[], rowKey: (r: Row, i: number) => number = (r) => r.id) => (
  <DataTable columns={columns} rows={rows} rowKey={rowKey} emptyTitle="Nothing here" />
);

describe("goneAt", () => {
  it.each([
    ["one in the middle", [1, 2, 3], [1, 3], 1],
    ["the last one", [1, 2, 3], [1, 2], 2],
    ["one, and the next page lent one", [1, 2, 3], [2, 3, 4], 0],
    ["nothing", [1, 2], [1, 2], -1],
    ["two at once", [1, 2, 3], [3], -1],
    ["another order", [1, 2, 3], [3, 2, 1], -1],
    ["another page", [1, 2, 3], [4, 5, 6], -1],
    ["one added at the top", [1, 2], [3, 1, 2], -1],
    ["the only one", [1], [], -1],
  ])("%s", (_, before, now, at) => {
    expect(goneAt(before, now)).toBe(at);
  });
});

describe("a row that was deleted", () => {
  const proto = Element.prototype as { getAnimations?: unknown };
  beforeEach(() => {
    vi.useFakeTimers();
    proto.getAnimations = () => [];
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    delete proto.getAnimations;
  });

  it("slides out, already gone for the keyboard and a screen reader", () => {
    const { rerender } = render(table(R(1, 2, 3)));
    rerender(table(R(1, 3)));
    const row = screen.getByText("Row 2").closest("tr")!;
    expect(row).toHaveAttribute("inert");
    expect(row.className).toMatch(/leaves/);
    expect(screen.queryByRole("row", { name: "Row 2" })).toBeNull();

    act(() => { vi.advanceTimersByTime(200); });
    expect(screen.queryByText("Row 2")).toBeNull();
    expect(screen.getByText("Row 3").closest("tr")!.className).toMatch(/closes/);
    expect(screen.getByText("Row 1").closest("tr")!.className).not.toMatch(/closes/);
  });

  it("a second one deleted right after goes the same way", () => {
    const { rerender } = render(table(R(1, 2, 3)));
    rerender(table(R(1, 3)));
    rerender(table(R(3)));
    expect(screen.queryByText("Row 2")).toBeNull();
    expect(screen.getByText("Row 1").closest("tr")).toHaveAttribute("inert");
    act(() => { vi.advanceTimersByTime(200); });
    expect(screen.queryByText("Row 1")).toBeNull();
  });

  it("is simply gone when the person turned motion off", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    const { rerender } = render(table(R(1, 2)));
    rerender(table(R(1)));
    expect(screen.queryByText("Row 2")).toBeNull();
  });

  it("is simply gone in a list whose keys are places", () => {
    const { rerender } = render(table(R(1, 2, 3), (_, i) => i));
    rerender(table(R(2, 3), (_, i) => i));
    expect(screen.queryByText("Row 1")).toBeNull();
    expect(screen.getAllByText("Row 3")).toHaveLength(1);
  });

  it("the last row leaves straight to the empty words", () => {
    const { rerender } = render(table(R(1)));
    rerender(table([]));
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
  });
});
