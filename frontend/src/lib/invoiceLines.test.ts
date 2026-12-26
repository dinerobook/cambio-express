import { describe, expect, it } from "vitest";

import { ITEM } from "../test/priceBookItem";
import {
  addItem, costOfOne, EMPTY_LINE, lineAmount, lineBody, lineFor, lineProblem,
  withUnit,
} from "./invoiceLines";

describe("invoice lines", () => {
  it("prefills a case or a piece from the price book", () => {
    expect(lineFor(ITEM)).toMatchObject({
      unit: "case", caseSize: "24", unitCost: "20.4", quantity: "1",
    });
    // A case nobody priced: twenty four times the cost of one.
    expect(lineFor({ ...ITEM, case_cost: null }).unitCost).toBe("20.4");
    expect(lineFor({ ...ITEM, case_size: null, case_cost: null })).toMatchObject({
      unit: "each", caseSize: "", unitCost: "0.85",
    });
    // A discount with no price for the case takes nothing off.
    expect(lineFor({ ...ITEM, case_cost: null, case_discount: 2 }).unitCost).toBe("20.4");
    // A new item has no cost: the box is empty, never $0.
    expect(lineFor({ ...ITEM, case_size: null, cost: 0 }).unitCost).toBe("");
  });

  it("follows the unit until a cost is typed", () => {
    const line = lineFor(ITEM);
    expect(withUnit(line, "each").unitCost).toBe("0.85");
    expect(withUnit({ ...line, unitCost: "30" }, "each").unitCost).toBe("30");
  });

  it("a saved line changed to the piece takes its share of the case", () => {
    // A saved line knows the item's case, not its cost.
    const saved = {
      ...lineFor(ITEM), book: { caseSize: 24, caseCost: 20.4, cost: 0 },
    };
    expect(withUnit(saved, "each").unitCost).toBe("0.85");
  });

  it("says what one comes to, the printed total first", () => {
    const line = { ...lineFor(ITEM), quantity: "2", unitCost: "24" };
    expect(costOfOne(line)).toBe(1);
    expect(costOfOne({ ...line, lineTotal: "36" })).toBe(0.75);
    expect(costOfOne({ ...line, sentBack: true })).toBe(1);
    expect(costOfOne({ ...line, caseSize: "" })).toBeNull();
  });

  it("a line sent back takes money off", () => {
    const line = { ...EMPTY_LINE, quantity: "3", unitCost: "2.5", sentBack: true };
    expect(lineAmount(line)).toBe(-7.5);
    expect(Object.is(lineAmount({ ...line, unitCost: "" }), 0)).toBe(true);
    // The server is told the same as a plain amount with the mark.
    expect(lineBody(line)).toMatchObject({ is_return: true, unit_cost: 2.5 });
  });

  it("refuses no quantity, a barcode as one, and a case of nothing", () => {
    const line = lineFor(ITEM);
    expect(lineProblem(line)).toBeNull();
    expect(lineProblem({ ...line, quantity: "" })).toBe("quantity");
    expect(lineProblem({ ...line, quantity: "049000006346" })).toBe("quantity");
    expect(lineProblem({ ...line, caseSize: "" })).toBe("caseSize");
    expect(lineProblem({ ...line, caseSize: "", unit: "each" })).toBeNull();
    // A barcode in any other box.
    expect(lineProblem({ ...line, caseSize: "049000006346" })).toBe("caseSize");
    expect(lineProblem({ ...line, unitCost: "49000006346" })).toBe("cost");
    expect(lineProblem({ ...line, lineTotal: "49000006346" })).toBe("total");
  });

  it("one more makes a typed total grow with it", () => {
    const line = { ...lineFor(ITEM), quantity: "2", lineTotal: "45" };
    expect(addItem([line], ITEM).lines[0]).toMatchObject({
      quantity: "3", lineTotal: "67.5",
    });
  });

  it("the same item again adds one, never to the one sent back", () => {
    const back = { ...lineFor(ITEM), sentBack: true };
    const first = addItem([back], ITEM);
    expect(first).toMatchObject({ at: 1, again: false });
    const second = addItem(first.lines, ITEM);
    expect(second).toMatchObject({ at: 1, again: true });
    expect(second.lines.map((l) => l.quantity)).toEqual(["1", "2"]);
    expect(addItem(second.lines, ITEM, 3).lines[1].quantity).toBe("5");
    expect(addItem([], ITEM, 3).lines[0].quantity).toBe("3");
  });
});
