import { describe, expect, it } from "vitest";

import { ITEM, scanOf } from "../test/priceBookItem";
import { invoiceLine as saved } from "../test/purchaseInvoice";
import {
  addScan, addsUpTo, asCharge, chargeLine, costOfOne, explainGap, isNew,
  isUsed, lineAmount, lineBody, lineFromDetail, lineProblem, lineTotal,
  needsCaseSize, newItemGap, newItemLines, patchNewItem, pieces, signedPaper, signedTax,
  stepped, taxInItsBox, withCaseSize, withCost, withTotal, withUnit, type LineDraft,
} from "./invoiceLines";
import { gapWords } from "./invoiceWords";

// The lines of a purchase invoice while they are typed. The figures are
// made up; the shapes (a case price, a printed total that does not
// divide, a credit memo without its minus) are what vendors print.

const colaScan = scanOf({ item: ITEM }); // a case of 24 at $20.40, one $0.85
const cola = () => addScan([], colaScan, false)[0];
const unknown = (over = {}) => scanOf({ code: "070000000012", ...over });

describe("a scanned item", () => {
  it("is bought by the case at the case's cost, discount off", () => {
    expect(cola()).toMatchObject({
      itemId: 9, unit: "case", caseSize: "24", quantity: "1", cost: 20.4,
    });
    const cheaper = { ...ITEM, case_discount: 2.4 };
    expect(addScan([], scanOf({ item: cheaper }), false)[0].cost).toBe(18);
  });

  it("is bought each when the price book knows no case", () => {
    const bread = { ...ITEM, case_size: null, case_cost: null };
    expect(addScan([], scanOf({ item: bread }), false)[0])
      .toMatchObject({ unit: "each", caseSize: "", cost: 0.85 });
  });

  it("a box of one bought by the piece never costs what one piece does", () => {
    const box = (lines: LineDraft[], what: ReturnType<typeof scanOf>) =>
      addScan(lines, what, false, 1, true)[0];
    // Nobody sells it yet: 50 cents a piece was typed, by the piece.
    const piece = withCost(withUnit(addScan([], unknown(), false)[0], "each"), 0.5);
    expect(box([piece], unknown())).toMatchObject({
      unit: "case", caseSize: "", cost: 0, typed: false, code: piece.code,
    });
    const known = withCaseSize(piece, "10");
    expect(box([known], unknown())).toMatchObject({ unit: "case", caseSize: "10", cost: 5 });
    // An item: what the price book says, once it says how many.
    const bread = scanOf({ item: { ...ITEM, case_size: null, case_cost: null } });
    const cases = box(addScan([], bread, false), bread);
    expect(cases).toMatchObject({ unit: "case", caseSize: "", cost: 0 });
    expect(withCaseSize(cases, "10").cost).toBe(8.5);
  });

  it("a box scanned before its item was in the price book stays a box", () => {
    const piece = withUnit(addScan([], unknown(), false)[0], "each");
    const boxed = addScan([piece], unknown(), false, 1, true);
    const spark = scanOf({ code: "070000000012", item: {
      ...ITEM, id: 77, name: "Spark", pos_code: "070000000012", cost: 0.5,
      case_size: null, case_cost: null,
    } });
    const lines = addScan(boxed, spark, false);         // a loose one
    expect(lines.map((l) => [l.itemId, l.unit, l.quantity])).toEqual([
      [77, "each", "2"], [77, "case", "1"],
    ]);
    // Only its box was scanned so far: a loose one is a line of its own.
    expect(addScan([boxed[0]], spark, false).map((l) => [l.unit, l.quantity]))
      .toEqual([["each", "1"], ["case", "1"]]);
  });

  it("asks for the case the first time it is bought", () => {
    const never = { ...ITEM, case_size: null, case_cost: null, cost: 0 };
    const [line] = addScan([], scanOf({ item: never }), false);
    expect(line).toMatchObject({ unit: "case", caseSize: "", cost: 0 });
    expect(needsCaseSize(line)).toBe(true);
    expect(lineProblem(line)).toBeNull(); // it can be saved
  });

  it("scanned again counts one more and comes back on top", () => {
    const milk = { ...ITEM, id: 10, name: "Milk", pos_code: "1" };
    let lines = addScan([], colaScan, false);
    lines = addScan(lines, scanOf({ item: milk }), false);
    lines = addScan(lines, colaScan, false, 2);
    expect(lines.map((l) => [l.name, l.quantity])).toEqual([["Cola 12oz", "3"], ["Milk", "1"]]);
  });

  it("received and sent back are two lines", () => {
    const lines = addScan(addScan([], colaScan, false), colaScan, true);
    expect(lines.map(lineAmount)).toEqual([-20.4, 20.4]);
  });

  it("keeps the total per case when one more is scanned", () => {
    const lines = addScan([withTotal(cola(), 34)], colaScan, false);
    expect(lineTotal(lines[0])).toBe(68);
  });
});

describe("a scanned box", () => {
  const each = scanOf({ item: { ...ITEM, case_size: null } });
  const some = (lines: LineDraft[]) => lines.map((l) => [l.unit, l.quantity]);

  it("counts cases, and leaves the pieces bought singly alone", () => {
    const one = addScan(addScan([], each, false), each, false, 3, true);
    expect(some(one)).toEqual([["case", "3"], ["each", "1"]]);
    expect(some(addScan(one, each, false))).toEqual([["each", "2"], ["case", "3"]]);
    expect(some(addScan(one, each, false, 1, true))).toEqual([["case", "4"], ["each", "1"]]);
  });

  it("in whatever order they are scanned, a loose one is no case", () => {
    const box = addScan([], each, false, 1, true);
    const both = addScan(box, each, false);
    expect(some(both)).toEqual([["each", "1"], ["case", "1"]]);
    expect(some(addScan(both, each, false, 1, true))).toEqual([["case", "2"], ["each", "1"]]);
  });

  it("the same way of buying picked again changes nothing", () => {
    const box = withCost(addScan([], each, false, 1, true)[0], 20);
    expect(withUnit(box, "case")).toBe(box);
  });

  it("where a person said it is by the case, the next one is a case", () => {
    const now = [withUnit(addScan([], each, false)[0], "case")];
    expect(some(addScan(now, each, false))).toEqual([["case", "2"]]);
  });
});

describe("a code the store does not sell", () => {
  it("is a line at once, with what the register knows", () => {
    const [line] = addScan([], unknown({
      register_item: { department_id: 2, name: "SPARK 16OZ", price: 2.49 },
    }), false);
    expect(isNew(line)).toBe(true);
    expect(line).toMatchObject({
      code: "070000000012", name: "SPARK 16OZ", departmentId: 2, price: 2.49,
      unit: "case", caseSize: "",
    });
  });

  it("scanned twice is two, sent back too it is still one new item", () => {
    let lines = addScan([], unknown(), false);
    lines = addScan(lines, unknown(), false);
    expect(lines[0].quantity).toBe("2");
    lines = patchNewItem(lines, "070000000012", { name: "Spark", departmentId: 2, price: 2.49 });
    lines = addScan(lines, unknown(), true);
    expect(lines).toHaveLength(2);
    expect(lines[0]).toMatchObject({ sentBack: true, name: "Spark", price: 2.49 });
    expect(newItemLines(lines)).toHaveLength(1);
  });

  it("says what is missing, one thing after the other", () => {
    const departments = [{ id: 2 }];
    const [line] = addScan([], unknown(), false);
    expect(newItemGap(line, departments)).toBe("name");
    expect(newItemGap({ ...line, name: "Spark" }, departments)).toBe("department");
    // One that was deleted since is none.
    expect(newItemGap({ ...line, name: "Spark", departmentId: 7 }, departments)).toBe("department");
    expect(newItemGap({ ...line, name: "Spark", departmentId: 2 }, departments)).toBe("price");
    // A store without departments is not asked for one.
    expect(newItemGap({ ...line, name: "Spark" }, [])).toBe("price");
    expect(newItemGap({ ...line, name: "Spark", price: 2 }, [])).toBeNull();
    expect(newItemGap(cola(), departments)).toBeNull();
  });

  it("added to the price book meanwhile, its line is that item's", () => {
    const typed = withTotal(withCaseSize(addScan([], unknown(), false)[0], "12"), 18);
    const spark = { ...ITEM, id: 77, name: "Spark", pos_code: "070000000012" };
    const lines = addScan([typed], scanOf({ code: "070000000012", item: spark }), false);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatchObject({
      key: typed.key, itemId: 77, name: "Spark", quantity: "2", caseSize: "12", cost: 18,
    });
  });

  it("with only the case typed, it takes the price book's cost for that case", () => {
    const typed = withCaseSize(addScan([], unknown(), false)[0], "12");
    const spark = {
      ...ITEM, id: 77, name: "Spark", pos_code: "070000000012",
      cost: 1.5, case_size: 24, case_cost: 36, case_discount: null,
    };
    const [line] = addScan([typed], scanOf({ code: "070000000012", item: spark }), false);
    expect(line).toMatchObject({ caseSize: "12", cost: 18 });
  });

  it("a second new item takes nothing from the first", () => {
    const first = withCost({ ...addScan([], unknown(), false)[0], name: "Spark", price: 2.49 }, 9);
    const [second, , ...none] = addScan([first], unknown({ code: "070000000029" }), false);
    expect(second).toMatchObject({ code: "070000000029", name: "", price: 0, cost: 0 });
    expect(none).toEqual([]);
    // The first one sent back too: that is the same item.
    expect(addScan([first], unknown(), true)[0])
      .toMatchObject({ name: "Spark", price: 2.49, cost: 9, sentBack: true });
  });

  it("can be a charge instead: the money stays, the code goes", () => {
    const line = asCharge(withTotal(addScan([], unknown(), false, 2)[0], 9));
    expect(lineBody(line)).toEqual({
      item_id: null, description: "070000000012", new_code: "",
      new_department_id: null, new_price: null, buy_unit: "each",
      units_per_case: null, boxed: false, is_return: false, quantity: 2,
      unit_cost: 4.5, line_total: 9,
    });
  });
});

describe("cost, total and quantity", () => {
  it("a total from the paper that does not divide keeps its cents", () => {
    let line = withTotal({ ...cola(), quantity: "3" }, 34);
    expect(lineTotal(line)).toBe(34);
    expect(lineBody(line)).toMatchObject({ unit_cost: 11.33, line_total: 34 });
    line = { ...line, quantity: "6" };
    expect(lineTotal(line)).toBe(68);
  });

  it("a typed cost is turned into the other unit's", () => {
    const typed = withCost(cola(), 24);
    expect(withUnit(typed, "each").cost).toBe(1);
    expect(withUnit(withUnit(typed, "each"), "case").cost).toBe(24);
    // Without the size nobody can say: it stays as typed.
    expect(withUnit({ ...typed, caseSize: "" }, "each").cost).toBe(24);
  });

  it("a cost nobody typed follows the unit and the case", () => {
    expect(withUnit(cola(), "each").cost).toBe(0.85);
    expect(withCaseSize(cola(), "12").cost).toBe(10.2);
    expect(withCaseSize(withCaseSize(cola(), "12"), "24").cost).toBe(20.4);
    expect(withCaseSize(withCost(cola(), 22), "12").cost).toBe(22);
  });

  it("a minus typed from the paper means it went back", () => {
    const line = withTotal(chargeLine(false), -16.6);
    expect(line).toMatchObject({ cost: 16.6, sentBack: true });
    expect(lineAmount(line)).toBe(-16.6);
    // A plus never turns it round: a credit memo often prints none.
    expect(withTotal(line, 20).sentBack).toBe(true);
  });

  it("says what one came to, and how many there are", () => {
    const line = withTotal({ ...cola(), quantity: "2" }, 40.99);
    expect(pieces(line)).toBe(48);
    expect(costOfOne(line)).toBe(0.85);
    expect(costOfOne({ ...line, caseSize: "" })).toBeNull();
  });

  it("steps never go under one", () => {
    expect(stepped(cola(), -1).quantity).toBe("1");
    expect(stepped({ ...cola(), quantity: "2.5" }, 1).quantity).toBe("3.5");
    expect(stepped({ ...cola(), quantity: "" }, 1).quantity).toBe("1");
    expect(stepped({ ...cola(), quantity: "0.5" }, -1).quantity).toBe("0.5");
  });

  it("stops a barcode scanned into a number box", () => {
    expect(lineProblem({ ...cola(), quantity: "070000000012" })).toBe("quantity");
    expect(lineProblem({ ...cola(), quantity: "0" })).toBe("quantity");
    expect(lineProblem(withCaseSize(cola(), "070000000012"))).toBe("caseSize");
    expect(lineProblem(withCost(cola(), 70000000012))).toBe("cost");
    expect(lineProblem({ ...cola(), price: 70000000012 })).toBe("price");
    expect(lineProblem(cola())).toBeNull();
  });

  it("an empty charge is no line", () => {
    expect(isUsed(chargeLine(false))).toBe(false);
    expect(isUsed(withTotal(chargeLine(false), 2.21))).toBe(true);
    expect(isUsed(cola())).toBe(true);
  });
});

describe("a saved line", () => {
  it("comes back as it was and sends the same again", () => {
    for (const line of [
      saved(),
      saved({ quantity: 3, unit_cost: 11.33, line_total: 34 }),
      saved({ buy_unit: "each", units_per_case: null, quantity: 5, unit_cost: 0.85, line_total: 4.25 }),
      saved({ is_return: true }),
      saved({ boxed: true }),
      saved({ units_per_case: 1 }),
      saved({ item_id: null, item_name: "", item_pos_code: "", item_case_size: null, item_case_cost: null, item_cost: null, item_price: null, description: "Fuel charge", buy_unit: "each", units_per_case: null, quantity: 1, unit_cost: 2.21, line_total: 2.21 }),
      saved({ item_id: null, item_name: "", item_pos_code: "", item_case_size: null, item_case_cost: null, item_cost: null, item_price: null, description: "Spark", new_code: "070000000012", new_department_id: 2, new_price: 2.49, units_per_case: 12 }),
    ]) {
      expect(lineBody(lineFromDetail(line, false))).toEqual({
        item_id: line.item_id,
        description: line.description, new_code: line.new_code,
        new_department_id: line.new_department_id, new_price: line.new_price,
        buy_unit: line.buy_unit, units_per_case: line.units_per_case,
        boxed: line.boxed, is_return: line.is_return, quantity: line.quantity,
        unit_cost: line.unit_cost, line_total: line.line_total,
      });
    }
  });

  it("sends a price for a new item only", () => {
    expect(lineBody({ ...cola(), price: 1.99 }).new_price).toBeNull();
    const fresh = addScan([], unknown(), false)[0];
    expect(lineBody({ ...fresh, price: 1.99 }).new_price).toBe(1.99);
    expect(lineBody({ ...fresh, price: 0 }).new_price).toBeNull(); // not typed yet
  });

  it("one saved without a cost still takes the price book's", () => {
    const line = lineFromDetail(saved({ unit_cost: 0, line_total: 0 }), false);
    expect(withUnit(line, "each").cost).toBe(0.85);
  });
});

describe("against the paper", () => {
  const two = (): LineDraft[] => {
    const milk = { ...ITEM, id: 10, name: "Milk", pos_code: "1", case_size: 6, case_cost: 30.48 };
    return addScan(addScan([], colaScan, false, 2), scanOf({ item: milk }), false);
  };

  it("adds up the lines and the tax", () => {
    expect(addsUpTo(two(), 1.5)).toBe(72.78);
    expect(addsUpTo(addScan([], colaScan, true), 0)).toBe(-20.4);
  });

  it("reads a credit memo printed without its minus", () => {
    const back = addScan([], colaScan, true);
    expect(signedPaper(20.4, back, -20.4)).toBe(-20.4);
    expect(signedPaper(25, back, -20.4)).toBe(-25); // everything went back
    const mixed = addScan(back, scanOf({ item: { ...ITEM, id: 10, case_cost: 10.4 } }), false);
    expect(signedPaper(10, mixed, -10)).toBe(-10);
    expect(signedPaper(12, mixed, -10)).toBe(12);
    expect(signedPaper(-20.4, back, -20.4)).toBe(-20.4);
    expect(signedPaper(40, two(), 71.28)).toBe(40);
    // Its costs are not typed yet.
    expect(signedPaper(20.4, [withCost(back[0], 0)], 0)).toBe(-20.4);
  });

  it("takes the tax off too, where everything went back", () => {
    const back = addScan([], colaScan, true);
    expect(signedTax(1.65, back)).toBe(-1.65);
    expect(signedTax(-1.65, back)).toBe(-1.65);
    expect(signedTax(0, back)).toBe(0);
    expect(signedTax(1.65, two())).toBe(1.65);
    expect(signedTax(1.65, [])).toBe(1.65); // a bill with no items
  });

  it("is one with a fee for taking the goods back on it", () => {
    const fee = withTotal(chargeLine(false), 5);
    const memo = [...addScan([], colaScan, true), fee];
    const adds = addsUpTo(memo, signedTax(1.65, memo));
    expect(adds).toBe(-17.05);
    expect(signedPaper(17.05, memo, adds)).toBe(-17.05);
    expect(signedPaper(18, memo, adds)).toBe(-18);
    // A fee that is more than the goods, and a fee alone, are owed.
    expect(signedTax(1.65, [memo[0], withTotal(fee, 30)])).toBe(1.65);
    expect(signedTax(1.65, [fee])).toBe(1.65);
  });

  it("keeps a minus that was saved; one nobody typed goes when goods came", () => {
    const back = addScan([], colaScan, true);
    expect(taxInItsBox(-1.65, -22.05, back)).toBe(-1.65);
    expect(taxInItsBox(-1.65, 88, back)).toBe(-1.65); // the paper says so
    expect(taxInItsBox(-1.65, null, back)).toBe(1.65); // no total typed: ours
    expect(taxInItsBox(-1.65, null, two())).toBe(-1.65);
    const later = addScan(back, scanOf({ item: { ...ITEM, id: 10, case_cost: 50 } }), false);
    expect(signedTax(1.65, later)).toBe(1.65);
    expect(signedPaper(31.25, later, addsUpTo(later, 1.65))).toBe(31.25);
  });

  it("goods sent back that nobody scanned yet are missing, not too much", () => {
    expect(gapWords(60, 40)).toBe("$20.00 is missing");
    expect(gapWords(40, 60)).toBe("$20.00 too much");
    expect(gapWords(-60, -40)).toBe("$20.00 is missing");
    expect(gapWords(-40, -60)).toBe("$20.00 too much");
    expect(gapWords(-40, 0)).toBe("$40.00 is missing");
    expect(gapWords(-40, 20)).toBe("$60.00 too much"); // goods that came stand on it
    expect(gapWords(20, -40)).toBe("$60.00 is missing");
  });

  it("names the line that explains it on a credit memo too", () => {
    const back = addScan([], colaScan, true, 2); // 2 cases, $40.80
    const names = (gap: number) => {
      const why = explainGap(back, gap);
      return why?.kind === "is" ? why.lines.map((l) => [l.line.name, l.one]) : why?.kind;
    };
    expect(names(-20.4)).toEqual([["Cola 12oz", true]]); // a third one went back
    expect(names(20.4)).toEqual([["Cola 12oz", true]]); // one too many
    expect(names(40.8)).toEqual([["Cola 12oz", false]]); // all of it
    expect(names(-40.8)).toBeUndefined();
  });

  it("names the line that explains the difference", () => {
    const names = (gap: number) => {
      const why = explainGap(two(), gap);
      return why?.kind === "is"
        ? why.lines.map((l) => [l.line.name, l.one]) : why && [why.kind, why.line.name];
    };
    expect(names(20.4)).toEqual([["Cola 12oz", true]]); // one more case
    expect(names(-20.4)).toEqual([["Cola 12oz", true]]); // one too many
    expect(names(-40.8)).toEqual([["Cola 12oz", false]]); // all of it
    expect(names(40.8)).toBeNull();
    expect(names(-60.96)).toEqual(["wentBack", "Milk"]);
    expect(names(5)).toBeNull();
    expect(names(0)).toBeNull();
  });

  it("asks if goods sent back really came in", () => {
    const why = explainGap(addScan([], colaScan, true), 40.8);
    expect(why).toMatchObject({ kind: "cameIn" });
  });

  it("three lines that fit explain nothing", () => {
    const lines = [1, 2, 3].reduce<LineDraft[]>(
      (cur, id) => addScan(cur, scanOf({ item: { ...ITEM, id } }), false), [],
    );
    expect(explainGap(lines, 20.4)).toBeNull();
  });
});
