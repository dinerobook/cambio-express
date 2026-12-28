import { describe, expect, it } from "vitest";

import {
  bodyOf, changesOf, draftOf, EMPTY_ITEM, repeatOf, withChange, type ItemDraft,
} from "./itemForm";
import { ITEM } from "../test/priceBookItem";

// The cost of one fills itself: from the case, or from the singles in a
// carton. Pinned here:
//   - It goes by what the boxes say in the end, whatever keys were
//     pressed on the way.
//   - What a person typed stands, and is sent; what the singles say is
//     shown and never sent.

type Change = Partial<ItemDraft>;
const PICK: Change = { packId: 12, packName: "Single pack", packCost: 6.1, stockMin: "" };
const REMOVE: Change = { packId: null, packName: "", packCost: 0, packUnits: "" };
const after = (d: ItemDraft, ...changes: Change[]) => changes.reduce(withChange, d);

const saved = (cost: number, size: number | null = 24) => draftOf({
  ...ITEM, cost, case_size: size, case_cost: size && 40.8, case_discount: null,
});
const STARTS: Record<string, ItemDraft> = {
  "a new item": EMPTY_ITEM,
  "a new carton": after(EMPTY_ITEM, PICK, { packUnits: "10" }),
  "one whose case makes its cost": saved(1.7),
  "one with another cost than its case": saved(1.65),
  "one with a cost and no case": saved(1.65, null),
  "one without a cost": saved(0, null),
  "one without a cost beside its case": saved(0),
  "the last item again": repeatOf(saved(1.7)),
  "the last item again, its cost typed": repeatOf(saved(1.65)),
};

/** The same dice every time. */
function dice(seed: number) {
  let at = seed * 7919;
  return <T,>(from: T[]): T => {
    at = (at * 1103515245 + 12345) % 2147483648;
    return from[Math.floor((at / 2147483648) * from.length)];
  };
}
function keys(d: ItemDraft, pick: <T>(from: T[]) => T): Change {
  return pick<Change>([
    { caseSize: pick(["", "1", "2", "12", "24", "0"]) },
    { caseCost: pick([0, 4, 40.8, 38.7, 387]) },
    { caseDiscount: pick([0, 1, 2.5, 50]) },
    ...(d.packId == null ? [PICK]
      : [REMOVE, { packUnits: pick(["", "1", "10", "12"]) }]),
  ]);
}
/** What the page shows for a carton with no cost and no case. */
const costFromSingles = (d: ItemDraft, size: number | null) => (
  size == null && d.packId != null
    ? Math.round(d.packCost * Number(d.packUnits) * 100) / 100 : 0
);
const SEEDS = Array.from({ length: 300 }, (_, i) => i + 1);

describe("the cost of one", () => {
  it.each(Object.keys(STARTS))("goes by the boxes, not by the keys: %s", (name) => {
    const start = STARTS[name];
    for (const seed of SEEDS) {
      const pick = dice(seed);
      const done: Change[] = [];
      let d = start;
      for (let n = 0; n < 9; n += 1) {
        done.push(keys(d, pick));
        d = withChange(d, done[n]);
      }
      const { packId, packUnits, caseSize, caseCost, caseDiscount } = d;
      const atOnce = after(
        start,
        // A cost carried over from the last item goes with the first pick.
        ...(done.includes(PICK) ? [PICK] : []),
        ...(packId == null ? [REMOVE] : [{ packUnits }]),
        ...(done.some((c) => "caseSize" in c || "caseCost" in c || "caseDiscount" in c)
          ? [{ caseSize, caseCost, caseDiscount }] : []),
      );
      expect({ seed, cost: d.cost, sent: bodyOf(d).cost })
        .toEqual({ seed, cost: atOnce.cost, sent: bodyOf(atOnce).cost });
    }
  });

  it.each(Object.keys(STARTS))("stands once a person typed it: %s", (name) => {
    for (const seed of SEEDS) {
      const pick = dice(seed);
      let d = STARTS[name];
      for (let n = 0; n < 3; n += 1) d = withChange(d, keys(d, pick));
      d = withChange(d, { cost: 7.77 });
      for (let n = 0; n < 4; n += 1) d = withChange(d, keys(d, pick));
      expect({ seed, cost: d.cost, sent: bodyOf(d).cost })
        .toEqual({ seed, cost: 7.77, sent: 7.77 });
    }
  });

  it("is the person's, else the case's, else the singles'", () => {
    const carton = STARTS["a new carton"];
    expect([carton.cost, bodyOf(carton).cost]).toEqual([61, 0]);
    const own = after(carton, { caseSize: "6" }, { caseCost: 387 });
    expect([own.cost, bodyOf(own).cost]).toEqual([64.5, 64.5]);
    expect(after(own, { packUnits: "12" }).cost).toBe(64.5);
    const erased = after(own, { packUnits: "12" }, { caseCost: 0 });
    expect([erased.cost, bodyOf(erased).cost]).toEqual([73.2, 0]);
    expect(after(erased, REMOVE).cost).toBe(0);
  });

  it("typed key by key leaves no half of it behind", () => {
    // 1.70 is what the case makes too; "1" and "1.7" came before it.
    const d = after(saved(1.65), { cost: 0 }, { cost: 1 }, { cost: 1.7 });
    expect(after(d, { caseSize: "12" }).cost).toBe(3.4);
    expect(after(d, { caseSize: "" }).cost).toBe(1.7);
  });

  it("of a carton of the last item is not made by the last item's case", () => {
    const again = repeatOf(saved(1.7));
    const carton = after(again, { caseSize: "6" }, PICK, { packUnits: "10" });
    expect(carton).toMatchObject({ caseSize: "6", caseCost: 0, cost: 61 });
    expect(bodyOf(carton).cost).toBe(0);
    // A case typed whole for it says its cost, picked before or after.
    for (const typed of [
      after(again, { caseSize: "6" }, { caseCost: 387 }, PICK, { packUnits: "10" }),
      after(again, PICK, { packUnits: "10" }, { caseSize: "6" }, { caseCost: 387 }),
    ]) expect(bodyOf(typed).cost).toBe(64.5);
  });

  it.each([
    [0, 24], [1.65, 24], [1.7, 24], [0, null], [1.65, null],
  ])("of an open item (%s, case %s) is sent only once it or its case is touched", (cost, size) => {
    const item = saved(cost, size);
    for (const opened of [
      item, { ...item, packId: 12, packName: "Single pack", packUnits: "10" },
    ]) {
      for (const seed of SEEDS) {
        const pick = dice(seed);
        let d = opened;
        for (let n = 0; n < 6; n += 1) {
          d = withChange(d, pick<Change>([
            PICK, REMOVE, { packUnits: pick(["", "1", "12"]) }, { name: "Cola" }, { caseRebate: 2 },
          ]));
        }
        expect({ seed, sent: "cost" in changesOf(d, opened) }).toEqual({ seed, sent: false });
        expect(d.cost).toBe(cost || costFromSingles(d, size));
      }
    }
  });

  it("goes on with the case once a person took the case's figure", () => {
    for (const start of [saved(1.65), repeatOf(saved(1.65))]) {
      const used = after(start, { cost: 1.7 });
      expect(after(used, { caseCost: 45.6 }).cost).toBe(1.9);
      expect(after(used, { caseCost: 45.6 }, { caseCost: 0 }).cost).toBe(1.7);
    }
    // The last item's case figure is not its carton's, taken or not.
    const carton = after(
      repeatOf(saved(1.65)), { cost: 1.7 }, PICK, { packUnits: "10" },
    );
    expect([carton.cost, bodyOf(carton).cost]).toEqual([61, 0]);
  });

  it("emptied stays empty until a box says one again", () => {
    const d = after(saved(1.7), { cost: 0 });
    expect(d.cost).toBe(0);
    expect(after(d, { name: "Cola" }).cost).toBe(0);
    expect(changesOf(d, saved(1.7))).toEqual({ cost: 0 });
    expect(after(d, { caseSize: "12" }).cost).toBe(3.4);
  });

  it("is back as it was, and not sent, when all of it is undone", () => {
    const opened = saved(1.7);
    const d = after(opened, { caseSize: "12" }, PICK, REMOVE, { caseSize: "" });
    expect(d.cost).toBe(1.7);
    expect(changesOf(d, opened)).not.toHaveProperty("cost");
    // Nothing but its name changed: no figure is worked out anew.
    const priced = draftOf({ ...ITEM, cost: 0, case_size: 24, case_cost: 40.8 });
    expect(after(priced, { name: "Cola" }).cost).toBe(0);
  });
});
