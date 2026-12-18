import { describe, expect, it } from "vitest";

import {
  DAY_LIST_PRESETS, LONG_LIST_PRESETS, matchingPreset, monthRange, presetRange,
  RANGE_PRESETS, rangeDays, rangeProblem, wholeMonth,
} from "./dateRanges";

describe("date range presets", () => {
  const today = "2026-11-27";

  it("works out every preset from the store's day", () => {
    expect(presetRange("this_month", today)).toEqual({ from: "2026-11-01", to: "2026-11-30" });
    expect(presetRange("last_month", today)).toEqual({ from: "2026-10-01", to: "2026-10-31" });
    expect(presetRange("this_quarter", today)).toEqual({ from: "2026-10-01", to: "2026-12-31" });
    expect(presetRange("last_quarter", today)).toEqual({ from: "2026-07-01", to: "2026-09-30" });
    expect(presetRange("this_year", today)).toEqual({ from: "2026-01-01", to: "2026-12-31" });
    expect(presetRange("last_year", today)).toEqual({ from: "2025-01-01", to: "2025-12-31" });
    expect(presetRange("last_30_days", today)).toEqual({ from: "2026-10-29", to: "2026-11-27" });
  });

  it("crosses the year in January", () => {
    expect(presetRange("last_month", "2026-01-15")).toEqual({ from: "2025-12-01", to: "2025-12-31" });
    expect(presetRange("last_quarter", "2026-02-01")).toEqual({ from: "2025-10-01", to: "2025-12-31" });
    expect(presetRange("last_30_days", "2026-01-10")).toEqual({ from: "2025-12-12", to: "2026-01-10" });
  });

  it("knows February and leap years", () => {
    expect(presetRange("this_month", "2028-02-10").to).toBe("2028-02-29");
    expect(presetRange("this_month", "2026-02-10").to).toBe("2026-02-28");
  });

  it("names the preset a range is", () => {
    for (const p of RANGE_PRESETS) expect(matchingPreset(presetRange(p, today), today)).toBe(p);
    expect(matchingPreset({ from: "2026-11-02", to: "2026-11-05" }, today)).toBeNull();
  });

  it("tells a whole month from any other range", () => {
    expect(wholeMonth(monthRange(2026, 2))).toEqual({ year: 2026, month: 2 });
    expect(wholeMonth({ from: "2026-11-01", to: "2026-11-29" })).toBeNull();
    expect(wholeMonth({ from: "2026-10-01", to: "2026-11-30" })).toBeNull();
  });

  it("works out the day presets of a register list", () => {
    expect(presetRange("today", today)).toEqual({ from: today, to: today });
    expect(presetRange("yesterday", "2026-03-01")).toEqual({ from: "2026-02-28", to: "2026-02-28" });
    expect(presetRange("last_7_days", today)).toEqual({ from: "2026-11-21", to: today });
    for (const p of DAY_LIST_PRESETS) {
      expect(matchingPreset(presetRange(p, today), today, DAY_LIST_PRESETS)).toBe(p);
    }
  });

  it("fits every list preset inside the server's cap", () => {
    for (const p of DAY_LIST_PRESETS) expect(rangeDays(presetRange(p, today))).toBeLessThanOrEqual(92);
    for (const p of LONG_LIST_PRESETS) expect(rangeDays(presetRange(p, today))).toBeLessThanOrEqual(366);
  });

  it("says what is wrong with a range a page cannot read", () => {
    expect(rangeDays({ from: "2026-10-01", to: "2026-12-31" })).toBe(92);
    expect(rangeProblem({ from: "2026-10-01", to: "2026-12-31" }, 92)).toBe("");
    expect(rangeProblem({ from: "2026-09-30", to: "2026-12-31" }, 92)).toBe("Pick at most 92 days");
    expect(rangeProblem({ from: "2026-12-02", to: "2026-12-01" }, 92))
      .toBe("The last day is before the first day");
    expect(rangeProblem({ from: "", to: "2026-12-01" }, 92)).toBe("Pick the first and last day");
  });
});
