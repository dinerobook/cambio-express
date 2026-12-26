import { describe, expect, it } from "vitest";

import {
  costFromCase, marginOf, priceAfterCost, priceForMargin, suggestedPrice,
} from "./itemPrice";

describe("item prices", () => {
  it("works out one from the case, after the discount", () => {
    expect(costFromCase(24, 36, 0)).toBe(1.5);
    expect(costFromCase(24, 36, 2.4)).toBe(1.4);
    expect(costFromCase(10, 5, 9)).toBe(0);
    expect(costFromCase(0, 36, 0)).toBeNull();
    expect(costFromCase(24, 0, 0)).toBeNull();
  });

  it("says no margin without a cost", () => {
    expect(marginOf(2.5, 1.5)).toBe(40);
    expect(marginOf(1, 1.5)).toBe(-50);
    expect(marginOf(2.5, 0)).toBeNull();
    expect(marginOf(0, 1.5)).toBeNull();
  });

  it("goes back from the margin to the price", () => {
    expect(priceForMargin(1.5, 40)).toBe(2.5);
    expect(priceForMargin(1.5, 100)).toBeNull();
    expect(priceForMargin(0, 40)).toBeNull();
  });

  it("suggests a price ending in 9 that reaches the goal", () => {
    expect(suggestedPrice(1.5, 40)).toBe(2.59);
    expect(suggestedPrice(1.494, 40)).toBe(2.49);
    expect(suggestedPrice(1.5, 0)).toBeNull();
    for (let cost = 0.05; cost < 20; cost += 0.37) {
      const price = suggestedPrice(cost, 33)!;
      expect(Math.round(price * 100) % 10).toBe(9);
      expect(marginOf(price, cost)!).toBeGreaterThanOrEqual(33 - 1e-6);
      expect(marginOf(price - 0.1, cost) ?? -1).toBeLessThan(33);
    }
  });

  it("offers the price that keeps the goal, or the margin it had", () => {
    const item = { price: 1.99, cost: 1.5, cost_was: 1.2, margin_goal: null };
    // 1.20 of 1.99 was 39.7%: with 1.50 that takes 2.49.
    expect(priceAfterCost(item)).toBe(2.49);
    expect(priceAfterCost({ ...item, margin_goal: 30 })).toBe(2.19);
    // Never a lower price than now, and none out of thin air.
    expect(priceAfterCost({ ...item, margin_goal: 5 })).toBe(1.99);
    expect(priceAfterCost({ ...item, cost_was: 0 })).toBeNull();
  });
});
