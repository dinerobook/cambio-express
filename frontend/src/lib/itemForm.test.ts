import { describe, expect, it } from "vitest";

import { EMPTY_ITEM, withCase, type ItemDraft } from "./itemForm";

// A case is typed key by key. Whatever stood in its boxes on the way,
// the cost of one is what the case says in the end, and what it was
// before when that says none.

const CASE = { caseSize: "24", caseCost: 40.8 };
const STARTS: Record<string, Partial<ItemDraft>> = {
  "nothing typed": {},
  "made by its case": { ...CASE, cost: 1.7 },
  "typed over its case": { ...CASE, cost: 1.65 },
  "typed, no case": { cost: 1.65 },
  "a carton at its singles' cost": { cost: 61, costFilled: true, packId: 12, packUnits: "10" },
  "the last item's": { ...CASE, cost: 1.7, costFilled: true },
};
const SIZES = ["", "1", "2", "12", "24", "0"];
const COSTS = [0, 4, 40.8, 38.7, 387];
const DISCOUNTS = [0, 1, 2.5, 50];

/** The same dice every time. */
function dice(seed: number) {
  let at = seed;
  return <T,>(from: T[]): T => {
    at = (at * 1103515245 + 12345) % 2147483648;
    return from[Math.floor((at / 2147483648) * from.length)];
  };
}
const typed = (d: ItemDraft, change: Partial<ItemDraft>): ItemDraft => ({
  ...d, noCase: null, costFilled: false, ...change,
});
const step = (d: ItemDraft, change: Partial<ItemDraft>): ItemDraft => {
  const next = withCase(d, change);
  return "cost" in next ? typed(d, next) : { ...d, ...next };
};

describe("the cost a case makes", () => {
  it.each(Object.keys(STARTS))("depends on the case, not on the keys: %s", (start) => {
    const opened: ItemDraft = { ...EMPTY_ITEM, ...STARTS[start] };
    for (let seed = 1; seed <= 200; seed += 1) {
      const pick = dice(seed * 7919);
      let d = opened;
      for (let n = 0; n < 8; n += 1) {
        d = step(d, pick<Partial<ItemDraft>>([
          { caseSize: pick(SIZES) }, { caseCost: pick(COSTS) }, { caseDiscount: pick(DISCOUNTS) },
        ]));
      }
      const { caseSize, caseCost, caseDiscount } = d;
      const atOnce = step(opened, { caseSize, caseCost, caseDiscount });
      expect({ seed, cost: d.cost, filled: d.costFilled })
        .toEqual({ seed, cost: atOnce.cost, filled: atOnce.costFilled });
    }
  });
});
