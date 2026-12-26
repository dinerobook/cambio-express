import { describe, expect, it } from "vitest";

import { countBoxes, countTotal, isScanCode } from "./stockCount";

const PACK = {
  item_id: 9, pos_code: "012345678905", name: "Marlboro", case_size: 600,
  packs: [{ item_id: 10, pos_code: "012345678912", name: "Carton", units: 10 }],
};

describe("counting an item", () => {
  it("has a box for each way it stands on the shelf, the largest first", () => {
    expect(countBoxes(PACK).map((b) => [b.key, b.units])).toEqual([
      ["case", 600], ["pack-10", 10], ["one", 1],
    ]);
    expect(countBoxes({ ...PACK, case_size: 1, packs: [] })).toHaveLength(1);
  });

  it("adds them up in single items", () => {
    expect(countTotal(PACK, { case: "1", "pack-10": "3", one: "7" })).toBe(637);
    expect(countTotal(PACK, { one: "0" })).toBe(0);
  });

  it("is nothing while nothing, or a barcode, is typed", () => {
    expect(countTotal(PACK, {})).toBeNull();
    expect(countTotal(PACK, { one: "" })).toBeNull();
    expect(isScanCode("012345678905")).toBe(true);
    expect(countTotal(PACK, { "pack-10": "2", one: "012345678905" })).toBeNull();
  });
});
