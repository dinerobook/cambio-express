import type { ItemUpdate, ItemWrite, PriceBookItem } from "../api/catalog";
import type { NewItemStart } from "./findItem";
import { cents, costFromCase } from "./itemPrice";

// What the item page's boxes hold, and the way there and back. A box
// for a number a person may leave empty is text; money boxes hold
// numbers (<MoneyInput>: 0 is an empty box). "" on a register box
// means "the same as the department".

export type Follows = "" | "yes" | "no";

/** What the cost of one is worked out from, beside the case and the
 *  singles in a carton (`costOf`). */
interface CostFrom {
  /** The item's own cost: typed, or the one it came with. */
  own: number;
  /** A person typed it: it stands, whatever the case or the singles say. */
  typed: boolean;
  /** It is still the last item's ("Repeat last values"), typed for that
   *  one; and which boxes of the case are. */
  lastCost: boolean;
  lastCase: readonly CaseBox[];
}
type CaseBox = "caseSize" | "caseCost" | "caseDiscount" | "caseRebate";

export interface ItemDraft {
  code: string;
  name: string;
  receiptName: string;
  departmentId: string;
  categoryId: string;
  priceGroupId: string;
  vendorId: string;
  itemNumber: string;
  size: string;
  unit: ItemWrite["unit_of_measure"];
  price: number;
  priceRequired: boolean;
  returnPrice: number;
  /** What the box shows. Only `withChange` sets it; a change that names
   *  it says that a person typed it. */
  cost: number;
  costFrom: CostFrom;
  caseSize: string;
  caseCost: number;
  caseDiscount: number;
  caseRebate: number;
  marginGoal: string;
  taxable: Follows;
  ebt: Follows;
  discountable: Follows;
  minAge: string;
  nacs: string;
  quantityAllowed: boolean;
  quantityRequired: boolean;
  linkedId: number | null;
  linkedName: string;
  forSale: boolean;
  /** Warn when no more than this many are left; "" = never. */
  stockMin: string;
  /** The item this one is a pack of (a carton of single packs). */
  packId: number | null;
  packName: string;
  /** What that one costs; 0 when the page does not know. */
  packCost: number;
  packUnits: string;
  /** A new item: how many there are now, its first count. "" = not
   *  counted. */
  inStock: string;
}

/** What the page before the item page hands it (router state). */
export interface ItemArrival extends NewItemStart {
  /** The scan found this item. */
  found?: boolean;
  /** Boxes a new item starts with: the category or price group it is
   *  added from. */
  start?: Partial<ItemDraft>;
  /** The page to go back to; the Price book when it is not said. */
  back?: string;
}

const NO_COST: CostFrom = {
  own: 0, typed: false, lastCost: false, lastCase: [],
};

export const EMPTY_ITEM: ItemDraft = {
  code: "", name: "", receiptName: "", departmentId: "", categoryId: "",
  priceGroupId: "", vendorId: "", itemNumber: "", size: "", unit: "each",
  price: 0, priceRequired: false, returnPrice: 0, cost: 0,
  costFrom: NO_COST, caseSize: "",
  caseCost: 0, caseDiscount: 0, caseRebate: 0, marginGoal: "",
  taxable: "", ebt: "", discountable: "", minAge: "", nacs: "",
  quantityAllowed: true, quantityRequired: false,
  linkedId: null, linkedName: "", forSale: true,
  stockMin: "", packId: null, packName: "", packCost: 0, packUnits: "",
  inStock: "",
};

const id = (n: number | null) => (n == null ? "" : String(n));
const follows = (b: boolean | null): Follows =>
  b == null ? "" : b ? "yes" : "no";

export function draftOf(item: PriceBookItem): ItemDraft {
  const makes = costFromCase(
    item.case_size ?? 0, item.case_cost ?? 0, item.case_discount ?? 0,
  );
  return {
    code: item.pos_code,
    name: item.name,
    receiptName: item.receipt_name,
    departmentId: id(item.department_id),
    categoryId: id(item.category_id),
    priceGroupId: id(item.price_group_id),
    vendorId: id(item.vendor_id),
    itemNumber: item.item_number,
    size: item.size,
    unit: item.unit_of_measure,
    price: item.price,
    priceRequired: item.price_required,
    returnPrice: item.return_price ?? 0,
    cost: item.cost,
    costFrom: {
      // None beside a case that would make one is what it was left at too.
      ...NO_COST, own: item.cost, typed: item.cost !== (makes ?? 0),
    },
    caseSize: id(item.case_size),
    caseCost: item.case_cost ?? 0,
    caseDiscount: item.case_discount ?? 0,
    caseRebate: item.case_rebate ?? 0,
    marginGoal: id(item.margin_goal),
    taxable: follows(item.is_taxable),
    ebt: follows(item.is_ebt),
    discountable: follows(item.is_discountable),
    minAge: id(item.min_age),
    nacs: item.nacs_code ?? "",
    quantityAllowed: item.quantity_allowed,
    quantityRequired: item.quantity_required,
    linkedId: item.linked_item_id,
    linkedName: item.linked_item_name,
    forSale: item.is_for_sale,
    stockMin: id(item.stock_min),
    packId: item.pack_of_item_id,
    packName: item.pack_of_name,
    packCost: 0,
    packUnits: id(item.pack_units),
    inStock: "",
  };
}

/** Who says the cost of one: the person who typed it, else the case,
 *  else the singles in a carton, else what the item came with. */
function costOf(d: ItemDraft): { cost: number; bySingles: boolean } {
  const { own, typed } = d.costFrom;
  if (typed) return { cost: own, bySingles: false };
  const byCase = costFromCase(Number(d.caseSize), d.caseCost, d.caseDiscount);
  if (byCase != null) return { cost: byCase, bySingles: false };
  const singles = d.packId == null ? 0 : cents(d.packCost * Number(d.packUnits));
  return singles > 0 ? { cost: singles, bySingles: true }
    : { cost: own, bySingles: false };
}

const EMPTY_CASE = { caseSize: "", caseCost: 0, caseDiscount: 0, caseRebate: 0 };
const CASE_BOXES = Object.keys(EMPTY_CASE) as CaseBox[];
const PACK_BOXES = ["packId", "packCost", "packUnits"] as const;

/** The item with its boxes changed, and the cost they make. The cost
 *  goes by what the boxes say, never by the keys pressed on the way. */
export function withChange(d: ItemDraft, change: Partial<ItemDraft>): ItemDraft {
  const next: ItemDraft = { ...d, ...change };
  const lastCase = d.costFrom.lastCase.filter((box) => !(box in change));
  let from: CostFrom = { ...d.costFrom, lastCase };
  const inCase = CASE_BOXES.some((box) => box !== "caseRebate" && box in change);
  const makes = costFromCase(Number(next.caseSize), next.caseCost, next.caseDiscount);
  if ("cost" in change) {
    // The case's own figure, typed or taken with "Use", goes on with it.
    from = { own: next.cost, typed: next.cost !== makes, lastCost: false, lastCase };
  } else if (inCase || PACK_BOXES.some((box) => box in change)) {
    // An empty cost gives way to whatever box says one now, the last
    // item's only to a case of this one.
    if (inCase ? from.own === 0 || from.lastCost : from.own === 0 && makes == null) {
      from.typed = false;
    }
    if (change.packId != null) {
      // The last item's cost, its case, and what that made are not this
      // carton's.
      const theirs = from.lastCost || (lastCase.length > 0 && !from.typed);
      for (const box of lastCase) Object.assign(next, { [box]: EMPTY_CASE[box] });
      from = theirs ? NO_COST : { ...from, lastCase: [] };
    }
  } else {
    next.costFrom = from;
    return next;
  }
  next.costFrom = from;
  next.cost = costOf(next).cost;
  return next;
}

/** The next item starting from the last one: everything but what is
 *  each item's own. What a carton cost is its own single's. */
export function repeatOf(last: ItemDraft): ItemDraft {
  return {
    ...last, code: "", name: "", receiptName: "", itemNumber: "",
    packId: null, packName: "", packCost: 0, packUnits: "", inStock: "",
    ...(last.packId == null ? {
      costFrom: {
        own: last.cost, typed: last.costFrom.typed, lastCost: true, lastCase: CASE_BOXES,
      },
    } : {
      ...EMPTY_CASE, caseSize: last.caseSize, cost: 0, costFrom: NO_COST,
    }),
  };
}

const idOf = (s: string) => (s === "" ? null : Number(s));
const some = (n: number) => (n > 0 ? n : null);
const answer = (f: Follows) => (f === "" ? null : f === "yes");

export function goalOf(d: ItemDraft): number {
  const goal = Number.parseFloat(d.marginGoal);
  return goal > 0 && goal < 100 ? goal : 0;
}

/** What the server is sent for an item it has: what was changed here,
 *  an emptied box too. What nobody touched may have moved since the page
 *  was opened (an invoice was verified, a sale said the price), and is
 *  no cost or price typed now. Boxes that say one thing together go
 *  together: the case with the cost it makes, a price group with the
 *  price the person saw beside it. */
export function changesOf(
  d: ItemDraft, opened: ItemDraft, wholeGroup = false,
): ItemUpdate {
  const was: Record<string, unknown> = bodyOf(opened);
  const now = bodyOf(d, wholeGroup);
  const changes: Partial<ItemWrite> = Object.fromEntries(
    Object.entries(now).filter(([key, value]) => value !== was[key]),
  );
  const { case_size, case_cost, case_discount, cost, price } = now;
  const oneCase = { case_size, case_cost, case_discount };
  if (Object.keys(oneCase).some((key) => key in changes)) {
    Object.assign(changes, oneCase);
    const makes = costFromCase(Number(d.caseSize), d.caseCost, d.caseDiscount);
    if (makes === d.cost) changes.cost = cost;
  }
  if (changes.price_group_id != null) changes.price = price;
  if (costOf(d).bySingles) delete changes.cost;
  return changes as ItemUpdate;
}

/** The first count of a new item; null = nobody counted it. A carton has
 *  none: what it holds is counted. */
export const firstCount = (d: ItemDraft): number | null =>
  (d.packId != null || d.inStock === "" ? null : Number(d.inStock));

/** What the server is sent for an item: everything but its count. */
export function bodyOf(d: ItemDraft, wholeGroup = false): ItemWrite {
  return {
    pos_code: d.code.trim(),
    name: d.name.trim(),
    receipt_name: d.receiptName.trim(),
    department_id: idOf(d.departmentId),
    category_id: idOf(d.categoryId),
    price_group_id: idOf(d.priceGroupId),
    vendor_id: idOf(d.vendorId),
    item_number: d.itemNumber.trim(),
    size: d.size.trim(),
    unit_of_measure: d.unit,
    price: d.price,
    price_whole_group: wholeGroup,
    price_required: d.priceRequired,
    return_price: some(d.returnPrice),
    // A carton costs what its singles do: that is no cost of its own.
    cost: costOf(d).bySingles ? 0 : d.cost,
    case_size: some(Number(d.caseSize)),
    case_cost: some(d.caseCost),
    case_discount: some(d.caseDiscount),
    case_rebate: some(d.caseRebate),
    margin_goal: some(goalOf(d)),
    is_taxable: answer(d.taxable),
    is_ebt: answer(d.ebt),
    is_discountable: answer(d.discountable),
    min_age: idOf(d.minAge),
    nacs_code: d.nacs.trim() || null,
    quantity_allowed: d.quantityAllowed,
    quantity_required: d.quantityAllowed && d.quantityRequired,
    linked_item_id: d.linkedId,
    is_for_sale: d.forSale,
    stock_min: d.packId == null ? idOf(d.stockMin) : null,
    pack_of_item_id: d.packId,
    pack_units: d.packId == null ? null : some(Number(d.packUnits)),
  };
}
