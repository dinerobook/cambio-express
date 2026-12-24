import { describe, expect, it } from "vitest";

import { splitAmount } from "./profitSplit";

describe("splitAmount", () => {
  it.each([
    [10260, [50, 50], [5130, 5130]],
    [100, [33.34, 33.33, 33.33], [33.34, 33.33, 33.33]],
    [0.01, [50, 50], [0.01, 0]],
    [-100.01, [50, 50], [-50.01, -50]],
    [0, [60, 40], [0, 0]],
    [100, [], []],
  ])("splits %s by %s", (amount, percents, parts) => {
    expect(splitAmount(amount, percents)).toEqual(parts);
  });

  it("always adds up to the amount, to the cent", () => {
    const shares = [12.5, 20.01, 33.33, 34.16];
    for (let cents = 1; cents < 3000; cents += 7) {
      const sum = splitAmount(cents / 100, shares).reduce((n, p) => n + Math.round(p * 100), 0);
      expect(sum).toBe(cents);
    }
  });
});
