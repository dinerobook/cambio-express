import { describe, expect, it } from "vitest";

import type { ScanLookup } from "../api/catalog";
import { ITEM, scanOf } from "../test/priceBookItem";
import { invoiceLine as saved } from "../test/purchaseInvoice";
import {
  addRow, addScan, addsUpTo, asCameIn, asItWas, askedAs, asksPrice, asStoreUse, chargeLine, costOfOne,
  costsOfOne, couldBeUpc, explainGap, hasNewPrice,
  invoiceSums, isNew, isUsed, isWaiting, lineAmount, lineBody, lineFromDetail, lineProblem,
  lineTotal, lookedUp, needsCaseSize, newItemGap, newItemLines, onOneRow, patchNewItem, pieces,
  linesFromDetail, priceNow, priceToKeep, putBack, recoded, signedPaper, signedTax, stepped, taxInItsBox,
  withCaseSize, withCost, withDiscount, withPrice, withTotal, withUnit, type LineDraft,
} from "./invoiceLines";
import { gapWords } from "./invoiceWords";

// The lines of a purchase invoice while they are typed. The figures are
// made up; the shapes (a case price, a printed total that does not
// divide, a credit memo without its minus) are what vendors print.

const colaScan = scanOf({ item: ITEM }); // a case of 24 at $20.40, one $0.85
const cola = () => addScan([], colaScan, false)[0];
const unknown = (over = {}) => scanOf({ code: "070000000012", ...over });

describe("a scanned item", () => {
  it("is bought by the case at the case's cost", () => {
    expect(cola()).toMatchObject({
      itemId: 9, unit: "case", caseSize: "24", quantity: "1", cost: 20.4,
    });
  });

  it("comes with the case cost and discount of the last time", () => {
    const line = addScan([], scanOf({ item: { ...ITEM, case_discount: 2.4 } }), false, 2)[0];
    expect(line).toMatchObject({ cost: 20.4, discount: 2.4 });
    expect(lineTotal(line)).toBe(36);
  });

  it("is bought each when the price book knows no case", () => {
    const bread = { ...ITEM, case_size: null, case_cost: null };
    expect(addScan([], scanOf({ item: bread }), false)[0])
      .toMatchObject({ unit: "each", caseSize: "", cost: 0.85 });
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

describe("by the case, or each", () => {
  const each = scanOf({ item: { ...ITEM, case_size: null } });

  it("the same way of buying picked again changes nothing", () => {
    const line = withCost(cola(), 20);
    expect(withUnit(line, "case")).toBe(line);
  });

  it("where a person said it is by the case, the next one is a case", () => {
    const now = [withUnit(addScan([], each, false)[0], "case")];
    expect(addScan(now, each, false).map((l) => [l.unit, l.quantity]))
      .toEqual([["case", "2"]]);
  });

  it("a roll and the can in it have two codes: two items, two lines", () => {
    const can = { ...ITEM, id: 20, name: "Snuff can", pos_code: "070000000029", cost: 3 };
    const roll = { ...ITEM, id: 21, name: "Snuff roll", pos_code: "070000000036", cost: 14 };
    let lines = addScan([], scanOf({ item: can }), false);
    lines = addScan(lines, scanOf({ item: roll }), false);
    lines = addScan(lines, scanOf({ item: can }), false);
    expect(lines.map((l) => [l.name, l.quantity])).toEqual([["Snuff can", "2"], ["Snuff roll", "1"]]);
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

  it("can be for store use instead: the money stays, the code goes", () => {
    const fresh = { ...addScan([], unknown(), false, 2)[0], departmentId: 7, price: 3 };
    const line = asStoreUse(withTotal(fresh, 9));
    expect(line).toMatchObject({ departmentId: null, price: 0 });
    // Two cases came, whatever a case of bags holds.
    expect(lineBody(line)).toEqual({
      item_id: null, description: "070000000012", new_code: "",
      new_department_id: null, new_price: null, buy_unit: "case",
      units_per_case: null, is_return: false, store_use: true, quantity: 2,
      unit_cost: 4.5, discount: 0, line_total: 9,
    });
    expect(needsCaseSize(line)).toBe(false);
    // A UPC scanned into the case box went with it: nothing asks for a box
    // that is not there any more.
    const scannedIn = withCaseSize(fresh, "070000000012");
    expect(lineProblem(scannedIn)).toBe("caseSize");
    expect(lineProblem(asStoreUse(scannedIn))).toBeNull();
    // Only what is no item is for store use: an item never says so.
    expect(lineBody({ ...cola(), storeUse: true }).store_use).toBe(false);
    expect(lineBody(chargeLine(false))).toMatchObject({ store_use: false, buy_unit: "each" });
  });
});

describe("no item any more", () => {
  it("can be for store use instead: the discount is in its cost", () => {
    const fresh = addScan([], unknown(), false, 2)[0];
    const bags = asStoreUse(withDiscount(withCost(fresh, 45.6), 2.4));
    // It has no discount box: what it came to is its cost.
    expect(bags).toMatchObject({ cost: 43.2, discount: 0, price: 0 });
    expect(lineTotal(bags)).toBe(86.4);
    // A total from the paper keeps its cents.
    const odd = asStoreUse(withTotal(withDiscount({ ...fresh, quantity: "3" }, 1), 34));
    expect(lineBody(odd)).toMatchObject({ discount: 0, line_total: 34, store_use: true });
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

  it("the discount comes off each case", () => {
    const two = withDiscount(withCost({ ...cola(), quantity: "2" }, 45.6), 2.4);
    expect(lineTotal(two)).toBe(86.4);
    expect(costOfOne(two)).toBe(1.8);
    expect(lineBody(two)).toMatchObject({ unit_cost: 45.6, discount: 2.4, line_total: 86.4 });
    // Printed with its minus, it comes off all the same.
    expect(withDiscount(two, -2.4).discount).toBe(2.4);
  });

  it("a typed total says the case cost, the discount stays", () => {
    const line = withTotal(withDiscount({ ...cola(), quantity: "2" }, 2.4), 86.4);
    expect(line).toMatchObject({ cost: 45.6, discount: 2.4 });
    expect(lineTotal(line)).toBe(86.4);
    // Typed before the discount it is still the paper's: what the vendor
    // asks for a case is more by as much. A cost typed after it wins.
    let first = withTotal({ ...cola(), quantity: "2" }, 86.4);
    for (const digits of [2, 2.4]) first = withDiscount(first, digits);
    expect(first).toMatchObject({ cost: expect.closeTo(45.6, 5), discount: 2.4 });
    expect(lineTotal(first)).toBe(86.4);
    expect(lineTotal(withDiscount(withCost(first, 45), 1))).toBe(88);
    // A discount taken away again leaves the paper's total too.
    expect(lineTotal(withDiscount(first, 0))).toBe(86.4);
    // To the cent, also where it does not divide.
    const odd = withTotal(withDiscount({ ...cola(), quantity: "3" }, 1), 34);
    expect(lineBody(odd)).toMatchObject({ unit_cost: 12.33, discount: 1, line_total: 34 });
  });

  it("by the piece the discount is of one", () => {
    const line = withDiscount(withCost(cola(), 24), 2.4);
    const each = withUnit(line, "each");
    expect(each).toMatchObject({ cost: 1, discount: expect.closeTo(0.1, 5) });
    expect(withUnit(each, "case")).toMatchObject({ cost: 24, discount: expect.closeTo(2.4, 5) });
  });

  it("a discount over the cost is said at its box", () => {
    expect(lineProblem(withDiscount(cola(), 20.41))).toBe("discount");
    expect(lineProblem(withDiscount(cola(), 20.4))).toBeNull(); // free goods
    expect(lineTotal(withDiscount(cola(), 20.41))).toBe(0); // never under it
  });

  it("a scan of an item with a discount typed keeps it", () => {
    const typed = withDiscount(withCost(cola(), 24), 2.4);
    expect(addScan([typed], colaScan, false)[0])
      .toMatchObject({ quantity: "2", cost: 24, discount: 2.4 });
    // A new code that became an item: the discount typed is its too.
    const fresh = withDiscount(withTotal(withCaseSize(addScan([], unknown(), false)[0], "12"), 18), 1);
    const spark = { ...ITEM, id: 77, name: "Spark", pos_code: "070000000012" };
    expect(addScan([fresh], scanOf({ code: "070000000012", item: spark }), false)[0])
      .toMatchObject({ itemId: 77, quantity: "2", discount: 1 });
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

  it("a free case beside a paid one makes both cheaper, as in the price book", () => {
    const paid = { ...withCost(cola(), 48), key: "paid" }; // $2.00 each
    const free = { ...withDiscount(paid, 48), key: "free" };
    const costs = (...lines: LineDraft[]) => [...costsOfOne(lines).values()];
    expect(costs(paid, free)).toEqual([1, 1]);
    expect(costs(free)).toEqual([null]); // all free says no cost
    // By itself: another item, one that went back, one in the stock, a charge.
    const milk = { ...withCost(cola(), 24), key: "milk", itemId: 10 };
    const back = { ...withCost(cola(), 12), key: "back", sentBack: true };
    const counted = { ...withCost(cola(), 36), key: "in", counted: true };
    expect(costs(paid, milk, back, counted, withTotal(chargeLine(false), 5)))
      .toEqual([2, 1, 0.5, 1.5, 5]);
    // How many a case holds is not said yet: it changes nobody's.
    expect(costs(paid, { ...paid, key: "open", caseSize: "" })).toEqual([2, null]);
    // A new item on two lines is one item.
    const fresh = withCost(withCaseSize(addScan([], unknown(), false)[0], "12"), 24);
    expect(costs(
      { ...fresh, key: "a" }, { ...withDiscount(fresh, 24), key: "b" },
    )).toEqual([1, 1]);
  });

  it("half a cent goes up, as at Verify", () => {
    const two = { ...cola(), unit: "each" as const, quantity: "2" };
    for (const [total, one] of [[4.27, 2.14], [4.35, 2.18], [8.03, 4.02], [2.01, 1.01]]) {
      expect(costOfOne(withTotal(two, total))).toBe(one);
      expect([...costsOfOne([withTotal(two, total)]).values()]).toEqual([one]);
    }
  });

  it("a carton and its single on one invoice have one cost, each its part of it", () => {
    // A roll of 10 at $60.00 and 10 cans at $7.00: 130.00 / 20.
    const can = addScan([], scanOf({ item: {
      ...ITEM, id: 12, pos_code: "1", cost: 7, case_size: null, case_cost: null,
    } }), false, 10)[0];
    const roll = lineFromDetail(saved({
      item_id: 13, item_pos_code: "2", item_pack_of_item_id: 12, item_pack_units: 10,
      item_cost: 70, buy_unit: "each", units_per_case: null, quantity: 1,
      unit_cost: 60, line_total: 60,
    }));
    const costs = (...lines: LineDraft[]) => [...costsOfOne(lines).values()];
    expect(costs(roll, can)).toEqual([65, 6.5]);
    expect(costs(roll)).toEqual([60]);
    expect(costs(roll, { ...can, sentBack: true })).toEqual([60, 7]);
    expect(costs(roll, { ...can, counted: true })).toEqual([60, 7]);
    // Scanned, it is a carton too.
    const scanned = addScan([], scanOf({ item: {
      ...ITEM, id: 13, pos_code: "2", pack_of_item_id: 12, pack_units: 10,
      cost: 60, case_size: null, case_cost: null,
    } }), false)[0];
    expect(costs(scanned, can)).toEqual([65, 6.5]);
  });

  it("steps never go under one", () => {
    expect(stepped(cola(), -1).quantity).toBe("1");
    expect(stepped({ ...cola(), quantity: "2.5" }, 1).quantity).toBe("3.5");
    expect(stepped({ ...cola(), quantity: "" }, 1).quantity).toBe("1");
    expect(stepped({ ...cola(), quantity: "0.5" }, -1).quantity).toBe("0.5");
  });

  it("stops a UPC scanned into a number box", () => {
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
      saved({ discount: 2.4, line_total: 36 }),
      saved({ new_price: 2.29 }),
      saved({ units_per_case: 1 }),
      saved({ item_id: null, item_name: "", item_pos_code: "", item_case_size: null, item_case_cost: null, item_cost: null, item_price: null, description: "Fuel charge", buy_unit: "each", units_per_case: null, quantity: 1, unit_cost: 2.21, line_total: 2.21 }),
      saved({ item_id: null, item_name: "", item_pos_code: "", item_case_size: null, item_case_cost: null, item_cost: null, item_price: null, description: "Spark", new_code: "070000000012", new_department_id: 2, new_price: 2.49, units_per_case: 12 }),
      saved({ item_id: null, item_name: "", item_pos_code: "", item_case_size: null, item_case_cost: null, item_cost: null, item_price: null, description: "Bags", store_use: true, units_per_case: null }),
    ]) {
      expect(lineBody(lineFromDetail(line))).toEqual({
        item_id: line.item_id,
        description: line.description, new_code: line.new_code,
        new_department_id: line.new_department_id, new_price: line.new_price,
        buy_unit: line.buy_unit, units_per_case: line.units_per_case,
        is_return: line.is_return, store_use: line.store_use, quantity: line.quantity,
        unit_cost: line.unit_cost, discount: line.discount, line_total: line.line_total,
      });
    }
  });

  it("a discount goes there and back", () => {
    const line = lineFromDetail(saved({ discount: 2.4, line_total: 36 }));
    expect(line).toMatchObject({ cost: 20.4, discount: 2.4 });
    expect(lineTotal(line)).toBe(36);
    expect(costOfOne(line)).toBe(0.75);
    expect(lineBody(line)).toMatchObject({ unit_cost: 20.4, discount: 2.4, line_total: 36 });
  });

  it("sends the price somebody typed, and none that nobody did", () => {
    expect(lineBody(cola()).new_price).toBeNull();
    expect(lineBody({ ...cola(), price: 2.29 }).new_price).toBe(2.29);
    // Not of goods sent back, nor of one that is in the stock already.
    expect(lineBody({ ...cola(), price: 2.29, sentBack: true }).new_price).toBeNull();
    expect(lineBody({ ...cola(), price: 2.29, counted: true }).new_price).toBeNull();
    const fresh = addScan([], unknown(), false)[0];
    expect(lineBody({ ...fresh, price: 1.99 }).new_price).toBe(1.99);
    expect(lineBody({ ...fresh, price: 0 }).new_price).toBeNull(); // not typed yet
  });

  it("one saved without a cost still takes the price book's", () => {
    const line = lineFromDetail(saved({ unit_cost: 0, line_total: 0 }));
    expect(withUnit(line, "each").cost).toBe(0.85);
  });
});

describe("what the customer pays", () => {
  // A cola costs $0.85 and sells at $1.99: 57.3%.
  const group = { price_group_id: 5, price_group_name: "20 oz soda" };
  const inGroup = (id: number, name: string) => addScan(
    [], scanOf({ code: String(id), item: { ...ITEM, ...group, id, name, pos_code: String(id) } }), false,
  )[0];

  const keepOf = (line: LineDraft) => priceToKeep(line, costOfOne(line));

  it("offers the price that keeps the margin, when it makes less", () => {
    expect(keepOf(cola())).toBeNull(); // nothing changed
    const dearer = withCost(cola(), 24); // one is $1.00
    const keep = keepOf(dearer)!;
    expect(keep).toMatchObject({ isGoal: false, price: 2.39 });
    expect(keep.margin).toBeCloseTo(57.29, 1);
    // At that price there is nothing more to offer; a cost that fell
    // makes more, not less.
    expect(keepOf({ ...dearer, price: 2.39 })).toBeNull();
    expect(keepOf(withCost(cola(), 18))).toBeNull();
    // No cost yet, and one that was never bought: nobody can say.
    expect(keepOf(withCost(cola(), 0))).toBeNull();
    expect(keepOf({ ...dearer, book: { ...dearer.book, cost: 0 } })).toBeNull();
  });

  it("with a goal the price offered reaches it", () => {
    const line = withCost({ ...cola(), book: { ...cola().book, goal: 40 } }, 48); // one is $2.00
    expect(keepOf(line)).toEqual({ margin: 40, isGoal: true, price: 3.39 });
    // Still over its goal: nothing to do, whatever it made before.
    expect(keepOf(withCost(line, 24))).toBeNull();
  });

  it("a price typed is of the item and of its group, on every line", () => {
    const lines = [inGroup(21, "Cola 20oz"), inGroup(22, "Lemon 20oz"), cola()];
    expect(withPrice(lines, lines[0], 2.29).map((l) => l.price)).toEqual([2.29, 2.29, 0]);
    // Its own price again, or an emptied box, is no new price.
    const typed = withPrice(lines, lines[0], 2.29);
    expect(withPrice(typed, typed[1], 1.99).map(priceNow)).toEqual([1.99, 1.99, 1.99]);
    expect(withPrice(typed, typed[1], 0).map((l) => l.price)).toEqual([0, 0, 0]);
    // Not of one that is in the stock already.
    const counted = [lines[0], { ...lines[1], counted: true }];
    const both = withPrice(counted, counted[0], 2.29);
    expect(both.map(priceNow)).toEqual([2.29, 1.99]);
    expect(both.map((l) => lineBody(l).new_price)).toEqual([2.29, null]);
  });

  it("the group has the price of one of them, and it is said again there", () => {
    // The register raised the cola alone.
    const lemon = inGroup(22, "Lemon 20oz");
    const raised = { ...inGroup(21, "Cola 20oz"), book: { ...lemon.book, price: 2.19 } };
    const lines = withPrice([raised, lemon], lemon, 2.19);
    expect(lines.map(hasNewPrice)).toEqual([false, true]);
    // Both say it: the lemon may be taken off, and the others of the
    // group are on no line.
    expect(lines.map((l) => lineBody(l).new_price)).toEqual([2.19, 2.19]);
    expect(withPrice(lines, lines[0], 2.19).map(priceNow)).toEqual([2.19, 2.19]);
    expect(withPrice(lines, lines[0], 0).map(priceNow)).toEqual([2.19, 1.99]);
  });

  const GUM = { ...ITEM, id: 40, name: "Gum", pos_code: "40" };
  const scanned = (lines: LineDraft[], id: number, over = {}) => addScan(lines, scanOf({
    code: String(id), item: { ...ITEM, ...group, id, name: `Item ${id}`, pos_code: String(id), ...over },
  }), false);

  it.each<[string, (lines: LineDraft[]) => LineDraft[]]>([
    ["the same item is scanned", (l) => scanned(l, 21)],
    ["another of its group is scanned", (l) => scanned(l, 22)],
    ["something else is scanned", (l) => addScan(l, scanOf({ code: "40", item: GUM }), false)],
    ["a charge is added", (l) => [...l, chargeLine(false, false)]],
    ["the price of another item is typed", (l) => {
      const more = addScan(l, scanOf({ code: "40", item: GUM }), false);
      return withPrice(more, more[0], 5);
    }],
  ])("taken off, then %s and Undo: the price typed stays", (_what, then) => {
    // Alone on the invoice, and beside one the register raised to it.
    const cola21 = scanned([], 21);
    const raised = scanned(cola21, 23, { price: 2.29 });
    for (const start of [cola21, raised]) {
      const lines = withPrice(start, start.find((l) => l.itemId === 21)!, 2.29);
      const gone = lines.find((l) => l.itemId === 21)!;
      const left = lines.filter((l) => l !== gone);
      const back = putBack(then(left), left, [gone], 0);
      expect(back.filter((l) => l.book.groupId != null).map(priceNow))
        .toEqual(back.filter((l) => l.book.groupId != null).map(() => 2.29));
    }
  });

  it("a new item made one of the group meanwhile has the group's new price", () => {
    const spark = { ...ITEM, ...group, id: 24, name: "Spark", pos_code: "070000000012", price: 1.99 };
    let lines = addScan(scanned([], 21, { price: 1.99 }), unknown(), false);
    lines = withPrice(lines, lines[1], 2.29);
    lines = addScan(lines, scanOf({ code: "070000000012", item: spark }), false);
    expect(lines.map((l) => [l.itemId, l.quantity, lineBody(l).new_price]))
      .toEqual([[24, "2", 2.29], [21, "1", 2.29]]);
  });

  // Any order of things on one invoice, held against a hand count that is
  // one number for the whole group: the price somebody typed, 0 = none.
  const picker = (seed: number) => {
    let n = seed;
    return (many: number) => {
      n = (n * 48271) % 2147483647;
      return n % many;
    };
  };
  type Undo = (lines: LineDraft[]) => LineDraft[];

  it("a price group has one new price or none, whatever is done in whatever order", () => {
    // Of one group: the register raised 22 and marked 23 down, the cashier
    // types the price of 24, and 25 is in the stock already.
    const OWN: Record<number, number | null> = { 21: 1.99, 22: 2.19, 23: 1.89, 24: null, 25: 1.99 };
    const scan = (lines: LineDraft[], id: number, back: boolean) => addScan(lines, scanOf({
      code: String(id),
      item: {
        ...ITEM, ...group, id, name: `Item ${id}`, pos_code: String(id),
        price: OWN[id] ?? 0, price_required: OWN[id] == null,
      },
    }), back, 1, new Set([25]));
    for (let seed = 1; seed <= 600; seed += 1) {
      const pick = picker(seed);
      let lines: LineDraft[] = [];
      let typed = 0;
      let undos: Undo[] = [];
      const did: string[] = [];
      const asked = () => lines.filter(asksPrice);
      const at = (key: string) => lines.find((l) => l.key === key)!;
      for (let step = 0; step < 25; step += 1) {
        const any = lines[pick(lines.length || 1)];
        const line = asked()[pick(asked().length || 1)];
        const what = any ? pick(11) : 0;
        if (what <= 1) {
          const id = 21 + pick(5);
          did.push(`scan ${id}`);
          lines = scan(lines, id, pick(5) === 0);
        } else if (what <= 4 && line) {
          // Typed key by key; the last key is what stands.
          const said = [0, 1.89, 1.99, 2.19, 2.49, priceNow(line)][pick(6)];
          did.push(`type ${said} on ${line.itemId}`);
          const start = lines;
          const showed = priceNow(line);
          for (const key of [2, 2.1, said]) lines = withPrice(lines, at(line.key), key, start);
          if (said !== showed) typed = said === OWN[line.itemId!] ? 0 : said;
        } else if (what === 5) {
          did.push(`remove ${any.itemId}`);
          const [before, place, was] = [lines, lines.indexOf(any), typed];
          lines = lines.filter((l) => l !== any);
          if (lines.length === 0) typed = 0;
          undos.push((now) => {
            const stayed = now.some((l) => before.some((b) => b.key === l.key));
            if (!stayed) typed = was || typed;
            return putBack(now, before, [any], place);
          });
        } else if (what === 6 && undos.length > 0) {
          did.push("undo");
          [lines] = undos.splice(pick(undos.length), 1).map((back) => back(lines));
        } else if (what === 7) {
          did.push(`send back ${any.itemId}`);
          lines = lines.map((l) => (l === any ? { ...l, sentBack: true } : l));
        } else if (what === 8) {
          did.push(`receive ${any.itemId}`);
          lines = asCameIn(lines, any);
        } else if (what === 9) {
          // The first digits of the next scan land in the box.
          did.push(`scan with the cursor in ${any.itemId}`);
          if (asksPrice(any)) lines = withPrice(lines, any, 7);
          lines = scan(asItWas(lines, any), 21, false);
        } else if (what === 10) {
          did.push("save and open");
          if (asked().length === 0) typed = 0; // no line that says it
          lines = linesFromDetail(lines.map((l) => saved({
            item_id: l.itemId, item_price: OWN[l.itemId!], new_price: lineBody(l).new_price,
            item_price_group_id: 5, is_return: l.sentBack, in_stock: l.counted,
          })));
          undos = [];
        }
        const story = `seed ${seed}: ${did.join(", ")}`;
        expect(lines.map((l) => [l.itemId, priceNow(l)]), story).toEqual(lines.map((l) => [
          l.itemId, (asksPrice(l) && typed) || (OWN[l.itemId!] ?? 0),
        ]));
        expect(lines.map((l) => lineBody(l).new_price), story)
          .toEqual(lines.map((l) => (asksPrice(l) && typed ? typed : null)));
        // The foot: goods that go back are off at the group's new price.
        const goesIn = asked().length > 0 ? typed : 0;
        const retail = lines.reduce((sum, l) => {
          const own = OWN[l.itemId!] ?? 0;
          const sells = own > 0 && !l.counted ? goesIn || own : own;
          return sum + (l.sentBack ? -1 : 1) * 24 * Number(l.quantity) * sells;
        }, 0);
        expect(invoiceSums(lines)?.retail ?? 0, story).toBeCloseTo(retail, 2);
      }
    }
  });

  it("a new item is one, with one name and price, whatever is done in whatever order", () => {
    // The register sold it, under a name of its own.
    const SOLD = { name: "SPRK 16", price: 8.99 };
    const spark = unknown({ register_item: { ...SOLD, department_id: null } });
    for (let seed = 1; seed <= 300; seed += 1) {
      const pick = picker(seed);
      let lines: LineDraft[] = [];
      let is = SOLD;
      const undos: Undo[] = [];
      const did: string[] = [];
      for (let step = 0; step < 20; step += 1) {
        const any = lines[pick(lines.length || 1)];
        const what = any ? pick(7) : 0;
        if (what <= 1) {
          did.push("scan");
          lines = addScan(lines, spark, pick(2) === 0);
        } else if (what === 2) {
          const price = pick(4);
          did.push(`type the price ${price}`);
          lines = withPrice(lines, any, price);
          is = { ...is, price };
        } else if (what === 3) {
          const name = ["", "Spark", "Spark 16oz"][pick(3)];
          did.push(`name it "${name}"`);
          lines = patchNewItem(lines, any.code, { name });
          is = { ...is, name };
        } else if (what === 4) {
          did.push("remove");
          const [before, place, was] = [lines, lines.indexOf(any), is];
          lines = lines.filter((l) => l !== any);
          if (lines.length === 0) is = SOLD;
          undos.push((now) => {
            if (!now.some((l) => before.some((b) => b.key === l.key))) {
              is = { name: was.name || is.name, price: was.price || is.price };
            }
            return putBack(now, before, [any], place);
          });
        } else if (what === 5 && undos.length > 0) {
          did.push("undo");
          [lines] = undos.splice(pick(undos.length), 1).map((back) => back(lines));
        } else if (what === 6) {
          did.push("scan with the cursor in its price");
          lines = addScan(asItWas(withPrice(lines, any, 7), any), spark, false);
        }
        expect(lines.map((l) => ({ name: l.name, price: l.price })),
          `seed ${seed}: ${did.join(", ")}`).toEqual(lines.map(() => is));
      }
    }
  });

  it("two prices saved before the two were one group: the last, as at Verify", () => {
    const one = { item_price_group_id: 5, item_price: 1.99 };
    expect(linesFromDetail([
      saved({ ...one, item_id: 21, new_price: 2.29 }),
      saved({ ...one, item_id: 22, new_price: 2.49 }),
    ]).map(priceNow)).toEqual([2.49, 2.49]);
  });

  it("an item of the group scanned later has the group's new price", () => {
    const first = inGroup(21, "Cola 20oz");
    const typed = withPrice([first], first, 2.29);
    const lemon = { ...ITEM, ...group, id: 22, name: "Lemon 20oz", pos_code: "22" };
    const lines = addScan(typed, scanOf({ code: "22", item: lemon }), false);
    expect(lines.map((l) => [l.name, priceNow(l)])).toEqual([["Lemon 20oz", 2.29], ["Cola 20oz", 2.29]]);
  });

  it("a price typed on goods that go back after all waits for goods that come", () => {
    const cola20 = inGroup(21, "Cola 20oz");
    const typed = withPrice([cola20], cola20, 12)[0];
    const back = withCost(typed, -20.4);
    expect(back.sentBack).toBe(true);
    const lemon = scanOf({ code: "22", item: {
      ...ITEM, ...group, id: 22, name: "Lemon 20oz", pos_code: "22",
    } });
    const lines = addScan([back], lemon, false);
    // The goods that go back say none themselves.
    expect(lines.map((l) => lineBody(l).new_price)).toEqual([12, null]);
    expect(asCameIn(lines, lines[1]).map((l) => [l.sentBack, priceNow(l)]))
      .toEqual([[false, 12], [false, 12]]);
    // Another one typed meanwhile is the group's.
    const dearer = withPrice(lines, lines[0], 2.49);
    expect(asCameIn(dearer, dearer[1]).map((l) => lineBody(l).new_price)).toEqual([2.49, 2.49]);
    expect(asCameIn([back], back).map(priceNow)).toEqual([12]);
  });

  it("one that is in the stock already is so when it is scanned again", () => {
    const lines = addScan([], colaScan, false, 1, new Set([9]));
    expect(lines[0].counted).toBe(true);
    expect(asksPrice(lines[0])).toBe(false);
    const other = withPrice([inGroup(21, "Cola 20oz")], inGroup(21, "Cola 20oz"), 2.29);
    const known = scanOf({ code: "22", item: { ...ITEM, ...group, id: 22, pos_code: "22" } });
    expect(addScan(other, known, false, 1, new Set([22])).map(priceNow)).toEqual([1.99, 2.29]);
    expect(addScan([], colaScan, false, 1, new Set([22]))[0].counted).toBe(false);
  });

  it("is asked of what is sold and came in", () => {
    expect(asksPrice(cola())).toBe(true);
    expect(asksPrice({ ...cola(), sentBack: true })).toBe(false);
    expect(asksPrice({ ...cola(), counted: true })).toBe(false);
    expect(asksPrice(chargeLine(false))).toBe(false);
    expect(asksPrice(chargeLine(false, true))).toBe(false);
    const typedByCashier = { ...ITEM, price: 0, price_required: true };
    expect(asksPrice(addScan([], scanOf({ item: typedByCashier }), false)[0])).toBe(false);
    expect(asksPrice(addScan([], unknown(), false)[0])).toBe(true);
  });
});

describe("what an invoice comes to", () => {
  it("an invoice says what its goods sell for", () => {
    // Two cases of 24 colas at $1.99, and a case sent back.
    const goods = addScan([], colaScan, false, 2);
    expect(invoiceSums(goods)).toEqual({
      cost: 40.8, retail: 95.52, left: 0, margin: expect.closeTo(57.29, 1),
    });
    const all = [
      ...goods, addScan([], colaScan, true)[0],
      withTotal(chargeLine(false), 5), withTotal(chargeLine(false, true), 20),
    ];
    expect(invoiceSums(all)).toMatchObject({ cost: 20.4, retail: 47.76, left: 0 });
    // One came in at a new price and one went back: nothing is sold.
    const swap = addScan(addScan([], colaScan, false), colaScan, true);
    expect(invoiceSums(withPrice(swap, swap[1], 2.49))).toMatchObject({ cost: 0, retail: 0 });
    // The discount is in the cost, the price typed in the retail.
    const typed = { ...withDiscount(goods[0], 2.4), price: 2 };
    expect(invoiceSums([typed])).toMatchObject({ cost: 36, retail: 96, margin: 62.5 });
    // A credit memo: both are minus, the margin is what it is.
    expect(invoiceSums(addScan([], colaScan, true))).toMatchObject({
      cost: -20.4, retail: -47.76, margin: expect.closeTo(57.29, 1),
    });
  });

  it("goods with no price yet are left out of both", () => {
    const fresh = withTotal(withCaseSize(addScan([], unknown(), false)[0], "12"), 18);
    expect(invoiceSums([...addScan([], colaScan, false), fresh]))
      .toMatchObject({ cost: 20.4, retail: 47.76, left: 1 });
    expect(invoiceSums([withCost(cola(), 0)])).toEqual({ cost: 0, retail: 0, margin: null, left: 1 });
    // A free case typed with no cost has its share of the paid one's.
    expect(invoiceSums([cola(), { ...withCost(cola(), 0), key: "free" }]))
      .toMatchObject({ cost: 20.4, retail: 95.52, left: 0 });
    // Free goods cost nothing, and they are sold.
    expect(invoiceSums([withDiscount(cola(), 20.4)])).toMatchObject({ cost: 0, retail: 47.76, left: 0 });
  });

  it("an invoice of a delivery alone says nothing", () => {
    expect(invoiceSums([withTotal(chargeLine(false), 5)])).toBeNull();
    expect(invoiceSums([])).toBeNull();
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
    // Bags are no fee: something came in, so it is a bill.
    expect(signedTax(1.65, [memo[0], withTotal(chargeLine(false, true), 5)])).toBe(1.65);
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

  it("one case is missing by what it comes to", () => {
    const lines = [withDiscount(cola(), 2.4)]; // 20.40 less 2.40
    expect(explainGap(lines, 18)).toMatchObject({ kind: "is", lines: [{ one: true }] });
    expect(explainGap(lines, 20.4)).toBeNull();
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

// ── Only scanning, and "Next" (owner, 2026-12-30) ────────────

const ROLL = "070000000036";
const CAN = "070000000029";
const CIGS = { ...ITEM, id: 10, pos_code: "070000000043", name: "Cigarettes", case_cost: 60, case_size: 10 };
const row = (...codes: string[]) => codes.reduce<LineDraft[]>(
  (all, code) => addRow(all, code, false, "scan"), []);
/** "Next", where these are in the price book; all others are new. */
const next = (lines: LineDraft[], known: Record<string, Partial<ScanLookup>> = {}) =>
  lookedUp(lines, new Map(lines.filter(isWaiting).map((l) => [
    askedAs(l), scanOf({ code: l.code, ...known[l.code] }),
  ])));
const COLA = { [ITEM.pos_code]: { item: ITEM } };

describe("only scanning", () => {
  it.each(["", "cola", "0", "0000", "00-00 0", "9".repeat(65), "https://a.b/01/" + "1".repeat(60)])(
    "%j is no UPC", (text) => { expect(couldBeUpc(text)).toBe(false); });

  it.each(["5", "012345678905", "0-12345-67890-5", "AB-1234", "9".repeat(64)])(
    "%j may be one", (text) => { expect(couldBeUpc(text)).toBe(true); });

  it("a row says nothing but its UPC: no item, and no new one either", () => {
    const [line] = row(ROLL);
    expect(line).toMatchObject({ code: ROLL, itemId: null, quantity: "1", unit: "case" });
    expect([isWaiting(line), isNew(line), newItemLines([line]).length]).toEqual([true, false, 0]);
    // Saved like that all the same, its UPC is not lost.
    expect(lineBody(line)).toMatchObject({ item_id: null, new_code: ROLL, quantity: 1 });
  });

  it("the same UPC is one more of its usual unit, on a line it has already", () => {
    const paid = { ...cola(), key: "paid" };
    const single = { ...withUnit(cola(), "each"), key: "single" };
    const [first, ...rest] = addRow([single, paid], ITEM.pos_code, false, "scan");
    expect([first.key, first.quantity, first.unit]).toEqual(["paid", "2", "case"]);
    expect(rest).toEqual([single]);
    // An empty quantity is none yet.
    expect(addRow([{ ...paid, quantity: "" }], ITEM.pos_code, false, "scan")[0].quantity).toBe("1");
  });

  it("scanned after it was typed, it is no vendor's number", () => {
    const typed = addRow([], "7712", false, "hand");
    expect(typed[0].lookUp).toBe("hand");
    expect(addRow(typed, "7712", false, "scan")[0]).toMatchObject({ lookUp: "scan", quantity: "2" });
    expect(addRow(row("7712"), "7712", false, "hand")[0].lookUp).toBe("scan");
  });
});

describe("Next", () => {
  it("fills what is known and marks what is new, in their places", () => {
    const lines = next([...row(ROLL, ITEM.pos_code), ...row(CAN)], {
      ...COLA, [CAN]: { register_item: { name: "CAN", department_id: 4, price: 5 } },
    });
    expect(lines.map((l) => [l.name, l.itemId, l.cost, isNew(l)])).toEqual([
      ["Cola 12oz", 9, 20.4, false], ["", null, 0, true], ["CAN", null, 0, true]]);
    expect(lines[2]).toMatchObject({ departmentId: 4, price: 5 });
    expect(lines.some(isWaiting)).toBe(false);
  });

  it("two UPCs are never one line, whatever links them", () => {
    const can = { ...ITEM, id: 21, pos_code: CAN };
    const roll = { ...ITEM, id: 22, pos_code: ROLL, pack_of_item_id: 21, pack_units: 5 };
    const known: Record<string, Partial<ScanLookup>>[] = [{}, { [CAN]: { item: can } }, { [CAN]: { item: can }, [ROLL]: { item: roll } }];
    for (const one of known) {
      expect(next(row(ROLL, CAN, CAN), one).map((l) => [l.code, l.quantity]))
        .toEqual([[CAN, "2"], [ROLL, "1"]]);
    }
  });

  it("an answer for another UPC, or none, leaves the row waiting", () => {
    const lines = row(ROLL, CAN);
    const said = new Map([[askedAs(lines[0]), scanOf({ code: CAN })]]);
    expect(lookedUp(lines, said).map(isWaiting)).toEqual([false, true]);
    expect(lookedUp(lines, new Map())).toEqual(lines);
  });

  it("a short and a long barcode of one item are one line, new or known", () => {
    const [short, long] = ["04963406", "049000006346"];
    for (const item of [null, { ...ITEM, pos_code: long }]) {
      const lines = next(row(short, long, long), {
        [short]: { code: long, item }, [long]: { code: long, item },
      });
      expect(lines.map((l) => [l.code, l.quantity])).toEqual([[long, "3"]]);
      // Scanned again, either way: the same line.
      expect(addRow(addRow(lines, short, false, "scan"), long, false, "scan"))
        .toMatchObject([{ quantity: "5" }]);
    }
  });

  it("a new item received and sent back is one item on two lines", () => {
    const came = patchNewItem(next(row(ROLL)), ROLL, { name: "Roll", departmentId: 4, price: 9 });
    const lines = next(addRow(came, ROLL, true, "scan"));
    expect(lines.map((l) => [l.name, l.departmentId, l.price, l.sentBack])).toEqual([
      ["Roll", 4, 9, true], ["Roll", 4, 9, false]]);
  });

  it("added to the price book since, the new item's line is that item", () => {
    const first = next(row(ITEM.pos_code));
    expect(isNew(first[0])).toBe(true);
    const lines = next(addRow(withCost(first[0], 19) && [withCost(first[0], 19)],
      ITEM.pos_code, true, "scan"), COLA);
    expect(lines.map((l) => [l.itemId, l.cost, l.sentBack])).toEqual([[9, 20.4, true], [9, 19, false]]);
  });

  it("goods in the stock already say so, scanned again", () => {
    const [line] = lookedUp(row(ITEM.pos_code), new Map([
      [`scan ${ITEM.pos_code}`, scanOf({ item: ITEM })]]), new Set([9]));
    expect(line.counted).toBe(true);
  });
});

describe("a UPC that is put right", () => {
  const right = (lines: LineDraft[], code: string) => recoded(lines, lines[0].key, code, "scan");

  it("another UPC keeps what the paper says, and drops what the wrong item said", () => {
    const wrong = withPrice([{
      ...withDiscount(withCost(withCaseSize(cola(), "30"), 55), 5), quantity: "3",
    }], cola(), 2.5);
    const [line] = right([{ ...wrong[0], price: 2.5 }], CIGS.pos_code);
    expect(line).toMatchObject({
      code: CIGS.pos_code, itemId: null, name: "", price: 0, quantity: "3",
      unit: "case", caseSize: "30", cost: 55, discount: 5, lookUp: "scan",
    });
    expect(next([line], { [CIGS.pos_code]: { item: CIGS } })[0]).toMatchObject({
      itemId: 10, name: "Cigarettes", quantity: "3", caseSize: "30", cost: 55, discount: 5,
    });
    // Nothing typed: the other one's case and cost.
    expect(next(right([cola()], CIGS.pos_code), { [CIGS.pos_code]: { item: CIGS } })[0])
      .toMatchObject({ caseSize: "10", cost: 60 });
  });

  it("how many are in a case is the item's own, unless somebody typed it", () => {
    const paid = withCost(cola(), 55); // Cola's case is 24
    const said = { [CIGS.pos_code]: { item: CIGS } };
    const [line] = right([paid], CIGS.pos_code);
    expect(line).toMatchObject({ caseSize: "", unit: "case", cost: 55 });
    expect(next([line], said)[0]).toMatchObject({ caseSize: "10", unit: "case", cost: 55 });
    // Nobody sells it yet: Verify asks how many.
    expect(needsCaseSize(next(right([paid], CAN))[0])).toBe(true);
    // Beside a line of it: two, each with its own cost. The very same cost
    // typed on both: one.
    const cigs = next(row(CIGS.pos_code), said)[0];
    const beside = (other: LineDraft) =>
      next(recoded([paid, other], paid.key, CIGS.pos_code, "scan"), said);
    expect(beside(cigs).map((l) => [l.caseSize, l.cost, l.quantity]))
      .toEqual([["10", 55, "1"], ["10", 60, "1"]]);
    expect(beside(withCost(cigs, 55))).toMatchObject([{ caseSize: "10", cost: 55, quantity: "2" }]);
    // A cost typed for a case is one of a case, also where the right item
    // was always bought by the piece.
    const gum = { ...CIGS, case_size: null, case_cost: null };
    expect(next([line], { [CIGS.pos_code]: { item: gum } })[0])
      .toMatchObject({ unit: "case", caseSize: "", cost: 55 });
    // Typed by the piece, it is the cost of a piece.
    const [piece] = right([withCost(withUnit(cola(), "each"), 3)], CIGS.pos_code);
    expect(next([piece], said)[0]).toMatchObject({ unit: "each", cost: 3 });
  });

  // The item bought by the piece, never by the case.
  const GUM = { ...ITEM, id: 30, pos_code: CAN, name: "Gum", cost: 0.5, case_size: null, case_cost: null };
  const GUMS = { [CAN]: { item: GUM } };

  it("what was typed about a case is never about a piece", () => {
    const thirty = { ...withCaseSize(cola(), "30"), quantity: "3" };
    const case_ = next(right([thirty], CAN), GUMS)[0];
    expect(case_).toMatchObject({ unit: "case", caseSize: "30", quantity: "3", cost: 15 });
    expect(pieces(case_)).toBe(90);
    // "Case" picked, and nothing else said: Verify asks how many.
    const gum = next(row(CAN), GUMS)[0];
    expect(gum.unit).toBe("each");
    const other = { ...GUM, id: 31, pos_code: ROLL };
    const picked = next(right([withUnit(gum, "case")], ROLL), { [ROLL]: { item: other } })[0];
    expect([picked.unit, needsCaseSize(picked)]).toEqual(["case", true]);
    // Not picked: the way each item is always bought.
    expect(next(right([gum], ITEM.pos_code), COLA)[0]).toMatchObject({ unit: "case", caseSize: "24" });
    expect(next(right([cola()], CAN), GUMS)[0]).toMatchObject({ unit: "each", cost: 0.5 });
    // Put right twice, it is still there.
    const twice = right(right([thirty], ROLL), CAN);
    expect(next(twice, GUMS)[0]).toMatchObject({ unit: "case", caseSize: "30" });
  });

  it("cases and pieces, or cases of 24 and of 30, are never added up", () => {
    const two = { ...cola(), quantity: "2" };
    const wrong = { ...next(row(CAN), GUMS)[0], quantity: "3" };
    const ways = [withCost(wrong, 1), withUnit(withCaseSize(wrong, "30"), "case")];
    for (const typed of ways) {
      for (const both of [[two, typed], [typed, two]]) {
        const lines = next(recoded(both, typed.key, ITEM.pos_code, "scan"), COLA);
        expect(lines.map((l) => [l.itemId, l.quantity, l.unit]).sort())
          .toEqual([[9, "2", "case"], [9, "3", typed.unit]]);
        expect(lines.reduce((sum, l) => sum + pieces(l), 0)).toBe(48 + pieces(typed));
      }
    }
    // Also where a case and a piece cost the same.
    expect(next(recoded([withCost(two, 1), withCost(wrong, 1)], wrong.key, ITEM.pos_code, "scan"), COLA)
      .map((l) => [l.quantity, l.unit])).toEqual([["2", "case"], ["3", "each"]]);
    // Nor a case of 24 and one of 30 for the same money, nor with another
    // discount.
    const twenty = withCost(cola(), 20);
    for (const typed of [withCaseSize(twenty, "30"), withDiscount(twenty, 1)]) {
      const lines = [twenty, { ...typed, key: "wrong", itemId: 30, code: CAN }];
      expect(next(recoded(lines, "wrong", ITEM.pos_code, "scan"), COLA)).toHaveLength(2);
    }
    // Waiting both, nobody knows yet how the item is bought: Next does.
    const waits = recoded([...row(ITEM.pos_code), withCost(wrong, 1)], wrong.key, ITEM.pos_code, "scan");
    expect(waits).toHaveLength(2);
    expect(next(waits, COLA)).toHaveLength(2);
    expect(next(waits, { [ITEM.pos_code]: { item: { ...GUM, pos_code: ITEM.pos_code } } })
      .map((l) => [l.unit, l.cost, l.quantity])).toEqual([["each", 0.5, "1"], ["each", 1, "3"]]);
    // "Case" picked on one of them is not lost on the other.
    const picked = withUnit(wrong, "case");
    expect(next(recoded([...row(ITEM.pos_code), picked], picked.key, ITEM.pos_code, "scan"),
      { [ITEM.pos_code]: { item: { ...GUM, pos_code: ITEM.pos_code } } })
      .map((l) => [l.unit, l.quantity])).toEqual([["each", "1"], ["case", "3"]]);
    // The next scan is one more of the usual.
    expect(addRow(waits, ITEM.pos_code, false, "scan").map((l) => [l.quantity, l.cost]))
      .toEqual([["2", 0], ["3", 1]]);
  });

  it("Undo gives back a charge, a typed price and two lines as they were", () => {
    const bags = { ...withCost(chargeLine(false, true), 15), name: "Bags" };
    const two = { ...cola(), quantity: "2" };
    for (const other of [two, ...row(ITEM.pos_code)]) {
      expect(onOneRow([other, bags], [bags], [other, bags])).toEqual([other, bags]);
    }
    const priced = { ...cola(), price: 2.49 };
    const lines = next(onOneRow(
      putBack(row(ITEM.pos_code), [priced], [priced], 0), [priced], [priced]), COLA);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatchObject({ itemId: 9, price: 2.49, quantity: "2", unit: "case" });
    // Undo of something else leaves two rows of one UPC two.
    const mine = { ...withCost(withUnit(cola(), "each"), 1), key: "wrong", code: CAN };
    const since = recoded([...row(ITEM.pos_code), mine], "wrong", ITEM.pos_code, "scan");
    expect(since).toHaveLength(2);
    expect(onOneRow([...since, bags], [bags], [since[1], bags])).toEqual([...since, bags]);
    // Two rows of it before are two rows after, also while one waits.
    const [scans] = row(ITEM.pos_code);
    const typed = withCost(withUnit(cola(), "each"), 1);
    expect(onOneRow([typed, scans], [typed], [typed, scans])).toEqual([typed, scans]);
    const cheap = withCost(cola(), 19);
    expect(onOneRow([two, cheap], [cheap], [two, cheap])).toHaveLength(2);
  });

  it("a figure of one line never comes to another one", () => {
    const fresh = next(row(ROLL))[0];
    const asRoll = (roll: LineDraft, wrong: LineDraft) =>
      next(recoded([roll, wrong], wrong.key, ROLL, "scan"));
    // A new item by the case at $45, and pieces of it whose cost nobody typed.
    const cases = { ...withCost(withCaseSize(fresh, "30"), 45), quantity: "3" };
    const five = { ...withUnit(cola(), "each"), quantity: "5" };
    expect(asRoll(cases, five).map((l) => [l.quantity, l.unit, l.cost]))
      .toEqual([["3", "case", 45], ["5", "each", 0]]);
    // The other way round.
    const piece = withCost(withUnit(fresh, "each"), 1);
    expect(asRoll(piece, { ...withCaseSize(cola(), "30"), quantity: "2" })
      .map((l) => [l.quantity, l.unit, l.caseSize, l.cost]))
      .toEqual([["1", "each", "", 1], ["2", "case", "30", 0]]);
    // Nothing typed on the wrong one: it is one more, as if it was scanned.
    expect(asRoll(piece, cola())).toMatchObject([{ quantity: "2", unit: "each", cost: 1 }]);
    // Two totals of the paper stay what they are, to the cent.
    const each = (total: number, line: LineDraft) =>
      withTotal({ ...withUnit(line, "each"), quantity: "24" }, total);
    const [a, b] = [each(12, cola()), each(11.95, next(row(CIGS.pos_code), { [CIGS.pos_code]: { item: CIGS } })[0])];
    expect(next(recoded([a, b], b.key, ITEM.pos_code, "scan"), COLA).map(lineTotal))
      .toEqual([12, 11.95]);
  });

  it("the order of the rows changes nothing", () => {
    const wrong = (line: LineDraft) => ({ ...line, itemId: 30, code: CAN });
    const orders = <T,>([a, b, c]: T[]) => [[a, b, c], [a, c, b], [b, a, c], [b, c, a], [c, a, b], [c, b, a]];
    const three = [{ ...cola(), quantity: "2" }, wrong(withCost(cola(), 19)), wrong(withCost(cola(), 20))];
    for (const rows of [three, [...row(ITEM.pos_code), ...three.slice(1)]]) {
      const ends = orders(rows).map((lines) => next(
        rows.slice(1).reduce((all, { key }) => recoded(all, key, ITEM.pos_code, "scan"), lines), COLA)
        .map((l) => [l.quantity, l.cost]).sort());
      expect(new Set(ends.map((e) => JSON.stringify(e))).size).toBe(1);
      expect(ends[0].map(([, cost]) => cost).sort()).toEqual([19, 20, 20.4]);
    }
    // A scan goes on the line nobody typed anything on, wherever it is.
    const thirty = withCaseSize(cola(), "30");
    for (const lines of [[cola(), thirty], [thirty, cola()]]) {
      expect(addRow(lines, ITEM.pos_code, false, "scan")[0]).toMatchObject({ caseSize: "24", quantity: "2" });
      expect(addScan(lines, colaScan, false)[0]).toMatchObject({ caseSize: "24", quantity: "2" });
    }
    // A cost typed on both: on the usual one, the case.
    const [case_, each] = [withCost(cola(), 19), withCost(withUnit(cola(), "each"), 1)];
    for (const lines of [[case_, each], [each, case_]]) {
      expect(addRow(lines, ITEM.pos_code, false, "scan")[0]).toMatchObject({ unit: "case", quantity: "2" });
    }
    // Off a saved invoice, ten paid and one free: a paid one more, and a
    // free one whose UPC was wrong is free.
    const paidTen = lineFromDetail(saved({ quantity: 10, line_total: 204 }));
    const free = lineFromDetail(saved({ quantity: 1, unit_cost: 0, line_total: 0 }));
    for (const lines of [[paidTen, free], [free, paidTen]]) {
      for (const more of [addRow(lines, ITEM.pos_code, false, "scan"), addScan(lines, colaScan, false)]) {
        expect(more.map((l) => [l.quantity, l.cost])).toEqual([["11", 20.4], ["1", 0]]);
      }
    }
    // The same by the piece, and of a new item.
    const pieces24 = { buy_unit: "each" as const, units_per_case: null };
    const unsold = { item_id: null, item_pos_code: "", new_code: ITEM.pos_code, item_cost: null, item_case_cost: null, item_case_size: null };
    for (const way of [pieces24, { ...unsold, units_per_case: null }]) {
      const [gift, sold] = [
        lineFromDetail(saved({ ...way, quantity: 2, unit_cost: 0, line_total: 0 })),
        lineFromDetail(saved({ ...way, quantity: 24, unit_cost: 1, line_total: 24 }))];
      for (const lines of [[gift, sold], [sold, gift]]) {
        expect(addRow(lines, ITEM.pos_code, false, "scan").map((l) => [l.quantity, l.cost]))
          .toEqual([["25", 1], ["2", 0]]);
      }
    }
    expect(next(recoded([free], free.key, CIGS.pos_code, "scan"), { [CIGS.pos_code]: { item: CIGS } }))
      .toMatchObject([{ itemId: 10, cost: 0, quantity: "1" }]);
    // A new item has no cost of its own: its $0 is one nobody typed yet.
    const unsaid = lineFromDetail(saved({ ...unsold, units_per_case: null, quantity: 1, unit_cost: 0, line_total: 0 }));
    expect(next(recoded([unsaid], unsaid.key, CIGS.pos_code, "scan"), { [CIGS.pos_code]: { item: CIGS } }))
      .toMatchObject([{ itemId: 10, cost: 60, caseSize: "10" }]);
    // The can's short barcode, scanned beside a line of it with a cost.
    const long = "049000006346";
    const [line] = next(row(long), { [long]: { code: long } });
    expect(next([...row("04963406"), withCost(line, 9)], { "04963406": { code: long } }))
      .toMatchObject([{ code: long, quantity: "2", cost: 9 }]);
    // The same of an item: the cost typed on its line is this case's too.
    expect(next([...row("04963406"), withCost(cola(), 19)], { "04963406": { item: ITEM } }))
      .toMatchObject([{ itemId: ITEM.id, quantity: "2", cost: 19 }]);
    // A new item put right with a cost, and one sent back, both new here:
    // that cost was not said of the other one.
    const seven = wrong(withCost(cola(), 7));
    const put = recoded(
      [seven, ...addRow([], ROLL, true, "scan")], seven.key, ROLL, "scan");
    expect(put.map((l) => l.code)).toEqual([ROLL, ROLL]);
    for (const lines of [put, [...put].reverse()]) {
      expect(next(lines).map((l) => [l.sentBack, l.cost]).sort()).toEqual([[false, 7], [true, 0]]);
    }
    // A new item with a cost, and a row of it sent back: that cost.
    const paid = withCost(next(row(ROLL))[0], 9);
    const [back] = addRow([], ROLL, true, "scan");
    for (const lines of [[paid, back], [back, paid]]) {
      expect(next(lines).map((l) => l.cost)).toEqual([9, 9]);
    }
  });

  it("the name typed for a wrong UPC is on every line of the right one", () => {
    const came = next(addRow(row(ROLL), ROLL, true, "scan")); // received, sent back
    const wrong = patchNewItem(next(row(CAN)), CAN, { name: "Snuff", departmentId: 4, price: 5 })[0];
    expect(recoded([...came, wrong], wrong.key, ROLL, "scan").map((l) => [l.name, l.departmentId, l.price]))
      .toEqual([["Snuff", 4, 5], ["Snuff", 4, 5]]);
  });

  it("a row that Undo brings back joins the one scanned since", () => {
    const [gone] = row(ROLL, ROLL);
    const now = [...row(ROLL), ...row(CAN)];
    const back = onOneRow([gone, ...now], [gone], [gone]);
    expect(back.map((l) => [l.code, l.quantity])).toEqual([[ROLL, "3"], [CAN, "1"]]);
    // Another way, another row; and what is not there stays away.
    const sent = { ...gone, sentBack: true };
    expect(onOneRow([sent, ...now], [sent], [sent])).toHaveLength(3);
    expect(onOneRow(now, [gone], [gone])).toBe(now);
  });

  it("two rows of one UPC are one line after Next, also beside one sent back", () => {
    const [a, b] = [row(ITEM.pos_code)[0], row(ITEM.pos_code, ITEM.pos_code)[0]];
    const back = { ...row(ITEM.pos_code)[0], sentBack: true };
    expect(next([a, back, b], COLA).map((l) => [l.itemId, l.sentBack, l.quantity]))
      .toEqual([[9, false, "3"], [9, true, "1"]]);
  });

  it("another UPC keeps the name a person typed for a new item", () => {
    const known = { [ROLL]: { register_item: { name: "ROLL", department_id: 4, price: 9 } } };
    const heard = next(row(ROLL), known);
    // What the register calls the wrong one goes with it.
    expect(right(heard, CAN)[0]).toMatchObject({ name: "", departmentId: null, price: 0 });
    const typed = patchNewItem(heard, ROLL, { name: "Snuff", price: 5 });
    expect(next(right(typed, CAN), {
      [CAN]: { register_item: { name: "CAN", department_id: 2, price: 1 } },
    })[0]).toMatchObject({ name: "Snuff", departmentId: 2, price: 5, code: CAN });
  });

  it("the same UPC, or the way it was scanned, changes nothing", () => {
    const lines = next(row("04963406"), { "04963406": { code: "049000006346" } });
    expect(right(lines, "049000006346")).toBe(lines);
    expect(right(lines, "04963406")).toBe(lines);
    expect(recoded(lines, "gone", ROLL, "scan")).toBe(lines);
  });

  it("two costs typed for one UPC stay two lines", () => {
    const [a, b] = [withCost(cola(), 19), { ...withCost(cola(), 21), code: ROLL, itemId: 30 }];
    const lines = next(recoded([a, b], b.key, ITEM.pos_code, "scan"), COLA);
    expect(lines.map((l) => [l.itemId, l.cost])).toEqual([[9, 19], [9, 21]]);
    // The same cost, or one of them typed: one line, and its cost.
    for (const other of [withCost(cola(), 19), cola()]) {
      const wrong = { ...other, code: ROLL, itemId: 30 };
      for (const both of [[a, wrong], [wrong, a]]) {
        expect(next(recoded(both, wrong.key, ITEM.pos_code, "scan"), COLA)
          .map((l) => [l.itemId, l.cost, l.quantity])).toEqual([[9, 19, "2"]]);
      }
    }
  });
});
