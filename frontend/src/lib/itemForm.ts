import type {
  ItemUpdate, ItemWrite, PriceBookItem, ScanLookup,
} from "../api/catalog";
import { costFromCase } from "./itemPrice";

// What the item page's boxes hold, and the way there and back. A box
// for a number a person may leave empty is text; money boxes hold
// numbers (<MoneyInput>: 0 is an empty box). "" on a register box
// means "the same as the department".

export type Follows = "" | "yes" | "no";

/** A cost in the box, and whether the page put it there. */
type CostSaid = Pick<ItemDraft, "cost" | "costFilled">;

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
  cost: number;
  /** The page put the cost there: the last item's, or what the singles
   *  in a carton cost. Nobody typed it for this item, so a carton does
   *  not send it: it costs what its singles do. */
  costFilled: boolean;
  /** While the case says the cost: what it was before, and is again when
   *  the case says none. Typing a cost ends it. */
  noCase: CostSaid | null;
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
  packUnits: string;
}

/** What the page before the item page hands it (router state). */
export interface ItemArrival {
  /** What the scanned code is, for a new item. */
  scan?: ScanLookup;
  /** The scan found this item. */
  found?: boolean;
  /** Boxes a new item starts with: the category or price group it is
   *  added from. */
  start?: Partial<ItemDraft>;
  /** The page to go back to; the Price book when it is not said. */
  back?: string;
}

export const EMPTY_ITEM: ItemDraft = {
  code: "", name: "", receiptName: "", departmentId: "", categoryId: "",
  priceGroupId: "", vendorId: "", itemNumber: "", size: "", unit: "each",
  price: 0, priceRequired: false, returnPrice: 0, cost: 0,
  costFilled: false, noCase: null, caseSize: "",
  caseCost: 0, caseDiscount: 0, caseRebate: 0, marginGoal: "",
  taxable: "", ebt: "", discountable: "", minAge: "", nacs: "",
  quantityAllowed: true, quantityRequired: false,
  linkedId: null, linkedName: "", forSale: true,
  stockMin: "", packId: null, packName: "", packUnits: "",
};

const id = (n: number | null) => (n == null ? "" : String(n));
const follows = (b: boolean | null): Follows =>
  b == null ? "" : b ? "yes" : "no";

export function draftOf(item: PriceBookItem): ItemDraft {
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
    costFilled: false,
    noCase: null,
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
    packUnits: id(item.pack_units),
  };
}

/** No cost, and no case that says one. */
export const NO_COST = {
  cost: 0, caseSize: "", caseCost: 0, caseDiscount: 0, caseRebate: 0,
} satisfies Partial<ItemDraft>;

/** The case's new boxes, with the cost they make. It fills the cost of
 *  one until a person types another. */
export function withCase(d: ItemDraft, change: Partial<ItemDraft>): Partial<ItemDraft> {
  const says = ({ caseSize, caseCost, caseDiscount }: ItemDraft) =>
    costFromCase(Number(caseSize), caseCost, caseDiscount);
  const { cost, costFilled } = d;
  const free = cost === 0 || costFilled || cost === says(d);
  const noCase = d.noCase ?? (free ? { cost, costFilled } : null);
  if (noCase == null) return change;
  const next = says({ ...d, ...change });
  return { ...change, ...(next == null ? noCase : { cost: next }), noCase };
}

/** The cost of an item that nobody typed one for and whose case says
 *  none: the page has a new one. */
export function withCost(d: ItemDraft, said: CostSaid): Partial<ItemDraft> {
  if (d.noCase) return { noCase: said };
  return d.cost === 0 || d.costFilled ? said : {};
}

/** The next item starting from the last one: everything but what is
 *  each item's own. What a carton cost is its own single's. */
export function repeatOf(last: ItemDraft): ItemDraft {
  return {
    ...last, code: "", name: "", receiptName: "", itemNumber: "",
    packId: null, packName: "", packUnits: "", noCase: null,
    ...(last.packId == null ? { costFilled: true }
      : { ...NO_COST, caseSize: last.caseSize, costFilled: false }),
  };
}

const idOf = (s: string) => (s === "" ? null : Number(s));
const some = (n: number) => (n > 0 ? n : null);
const answer = (f: Follows) => (f === "" ? null : f === "yes");

/** A carton at what its singles cost: no cost of its own. */
const isSingles = (d: ItemDraft) => d.costFilled && d.packId != null;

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
  if (isSingles(d)) delete changes.cost;
  return changes as ItemUpdate;
}

/** What the server is sent for a new item: everything. */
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
    cost: isSingles(d) ? 0 : d.cost,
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
