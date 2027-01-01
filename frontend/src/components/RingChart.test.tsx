import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { companyParts } from "./dashboard/figures";
import { RingChart } from "./RingChart";

const day = (date: string, company: string, total: number) => ({ date, company, total, count: 1 });

describe("RingChart", () => {
  const draw = (values: number[]) => render(
    <RingChart
      label="By company" caption="Last 7 days"
      parts={values.map((value, i) => ({ label: `C${i}`, value, series: (i + 1) as 1 | 2 | 3 }))}
    />,
  );

  it("writes every part with its amount and share, and the total in the middle", () => {
    draw([750, 249, 1]);
    expect(screen.getByRole("img", { name: "By company" })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "C0$75075%", "C1$24925%", "C2$1<1%",
    ]);
    expect(screen.getByText("$1,000")).toBeInTheDocument();
  });

  it("draws one part as a whole ring and a sliver without breaking", () => {
    for (const values of [[10], [1_000_000, 1]]) {
      const { container, unmount } = draw(values);
      const paths = [...container.querySelectorAll("path")].map((p) => p.getAttribute("d"));
      expect(paths.join(" ")).not.toMatch(/NaN|Infinity/);
      unmount();
    }
  });

  it("lights the part the mouse is on, and a finger only scrolls past", () => {
    draw([750, 250]);
    const [, second] = screen.getAllByRole("listitem");
    const middle = screen.getByText("Last 7 days").parentElement!;
    fireEvent.pointerEnter(second, { pointerType: "touch" });
    expect(within(middle).getByText("$1,000")).toBeInTheDocument();
    fireEvent.pointerEnter(second, { pointerType: "mouse" });
    expect(within(middle).getByText("C1")).toBeInTheDocument();
    expect(within(middle).getByText("$250")).toBeInTheDocument();
    fireEvent.pointerLeave(second);
    expect(within(middle).getByText("$1,000")).toBeInTheDocument();
  });
});

describe("companyParts", () => {
  const STORE = ["Intermex", "Maxi", "Barri"];

  it("keeps a company's colour when the period leaves another out", () => {
    const days = [day("2026-11-01", "Intermex", 5), day("2026-11-20", "Barri", 7), day("2026-11-20", "Maxi", 9)];
    const of = (from: string) => companyParts(days, STORE, from, "Other").map((p) => [p.label, p.series, p.value]);
    expect(of("2026-11-01")).toEqual([["Intermex", 1, 5], ["Maxi", 2, 9], ["Barri", 3, 7]]);
    expect(of("2026-11-15")).toEqual([["Maxi", 2, 9], ["Barri", 3, 7]]);
    expect(of("2026-11-21")).toEqual([]);
  });

  it("puts the smallest past five, and sends with no company, in Other", () => {
    const days = [..."ABCDEFG"].map((c, i) => day("2026-11-20", c, 100 - i)).concat(day("2026-11-20", "", 3));
    const parts = companyParts(days, [], "2026-11-01", "Other");
    expect(parts.map((p) => p.label)).toEqual(["A", "B", "C", "D", "E", "Other"]);
    expect(parts.at(-1)).toMatchObject({ series: 0, value: 95 + 94 + 3 });
  });
});
