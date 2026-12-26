import type { components } from "../api/openapi";
import type { InvoiceDetail, PriceBookItem } from "../api/catalog";
import { cents } from "./itemPrice";

// One line of a purchase invoice while it is typed
// (components/InvoiceLines.tsx), and the way there and back. Boxes hold
// text; "" in the total = worked out from the quantity and the cost.

type InvoiceLineWrite = components["schemas"]["InvoiceLineWrite"];
export type BuyUnit = InvoiceLineWrite["buy_unit"];

export interface LineDraft {
  itemId: number | null;
  itemName: string;
  code: string;
  description: string;
  /** What was bought: the quantity and the cost count that. */
  unit: BuyUnit;
  /** How many a case holds. */
  caseSize: string;
  quantity: string;
  unitCost: string;
  lineTotal: string;
  /** Goods sent back to the vendor: the line takes money off. */
  sentBack: boolean;
  /** What the item costs in the price book, to fill the boxes from. */
  book: { caseSize: number; caseCost: number; cost: number };
}

const NO_BOOK = { caseSize: 0, caseCost: 0, cost: 0 };

/** A line for something that is no item: freight, a deposit. */
export const EMPTY_LINE: LineDraft = {
  itemId: null, itemName: "", code: "", description: "", unit: "each",
  caseSize: "", quantity: "1", unitCost: "", lineTotal: "", sentBack: false,
  book: NO_BOOK,
};

const num = (text: string) => Number.parseFloat(text) || 0;

/** An amount for a box: nothing to show is an empty box. */
export const moneyDraft = (n: number) => (n === 0 ? "" : String(n));

/** What the price book says one case (or one) costs. */
function bookCost(line: LineDraft, unit: BuyUnit): string {
  const { caseCost, caseSize, cost } = line.book;
  // A saved line knows the item's case only: one of it is its share.
  if (unit === "each") {
    return moneyDraft(cost || (caseSize > 0 ? cents(caseCost / caseSize) : 0));
  }
  return moneyDraft(caseCost || cents(cost * num(line.caseSize)));
}

/** A scanned item's line: bought the way it was the last time. */
export function lineFor(item: PriceBookItem): LineDraft {
  const book = {
    caseSize: item.case_size ?? 0,
    // What a case comes to: the vendor's discount is off it.
    caseCost: Math.max(0, cents((item.case_cost ?? 0) - (item.case_discount ?? 0))),
    cost: item.cost,
  };
  const unit = book.caseSize > 1 ? "case" : "each";
  const line: LineDraft = {
    ...EMPTY_LINE, itemId: item.id, itemName: item.name, code: item.pos_code,
    description: item.name, unit, book,
    caseSize: book.caseSize > 1 ? String(book.caseSize) : "",
  };
  return { ...line, unitCost: bookCost(line, unit) };
}

/** By the case or by the piece. A cost nobody typed follows. */
export function withUnit(line: LineDraft, unit: BuyUnit): LineDraft {
  const typed = line.unitCost !== "" && line.unitCost !== bookCost(line, line.unit);
  const next = { ...line, unit };
  return typed ? next : { ...next, unitCost: bookCost(next, unit) };
}

/** A saved line back into the boxes. The server stores every total; one
 *  that is just quantity × cost is worked out again, so it follows a
 *  changed quantity. (Half a cent of slack: the server rounds half to
 *  even.) */
export function lineFromDetail(line: InvoiceDetail["lines"][number]): LineDraft {
  const worked = line.quantity * Math.round(line.unit_cost * 100);
  const typed = Math.abs(Math.round(line.line_total * 100) - worked) > 0.5;
  const size = line.units_per_case ?? line.item_case_size;
  return {
    itemId: line.item_id,
    itemName: line.item_name,
    code: line.item_pos_code,
    description: line.description,
    unit: line.buy_unit,
    caseSize: size == null ? "" : String(size),
    quantity: String(line.quantity),
    unitCost: moneyDraft(line.unit_cost),
    lineTotal: typed ? String(line.line_total) : "",
    sentBack: line.is_return,
    book: {
      ...NO_BOOK, caseSize: line.item_case_size ?? 0,
      caseCost: line.item_case_cost ?? 0,
    },
  };
}

/** Quantity × cost in whole cents, as the server stores it: adding the
 *  fractions first made the invoice a cent off its own lines. */
export function workedOut(line: LineDraft): number {
  return Math.round(num(line.quantity) * Math.round(num(line.unitCost) * 100)) / 100;
}

/** What the line comes to; minus for goods sent back. */
export function lineAmount(line: LineDraft): number {
  const typed = Number.parseFloat(line.lineTotal);
  const plus = Number.isNaN(typed)
    ? workedOut(line) : Math.round(typed * 100) / 100;
  return line.sentBack && plus !== 0 ? -plus : plus;
}

/** What one came to on this line; null while it cannot be said. */
export function costOfOne(line: LineDraft): number | null {
  const units = num(line.quantity) * (line.unit === "case" ? num(line.caseSize) : 1);
  const amount = Math.abs(lineAmount(line));
  return units > 0 && amount > 0 ? cents(amount / units) : null;
}

/** An empty row is no line; one with only its printed total is. */
export function isUsed(line: LineDraft): boolean {
  return line.itemId != null || line.description.trim() !== ""
    || num(line.unitCost) > 0 || num(line.lineTotal) > 0;
}

/** More than this is a barcode scanned into the box. */
const MOST = 1_000_000;
const MOST_IN_A_CASE = 10_000;

export type LineProblem = "quantity" | "caseSize" | "cost" | "total";

/** What has to be typed, or typed again, before it can be saved. */
export function lineProblem(line: LineDraft): LineProblem | null {
  const quantity = num(line.quantity);
  if (!(quantity > 0) || quantity >= MOST) return "quantity";
  if (line.unit === "case") {
    const size = num(line.caseSize);
    if ((line.itemId != null && size < 1) || size >= MOST_IN_A_CASE) return "caseSize";
  }
  if (num(line.unitCost) >= MOST) return "cost";
  return num(line.lineTotal) >= MOST ? "total" : null;
}

export function lineBody(line: LineDraft): InvoiceLineWrite {
  const byCase = line.unit === "case";
  return {
    item_id: line.itemId,
    description: line.description.trim(),
    buy_unit: line.unit,
    units_per_case: byCase && num(line.caseSize) >= 1 ? num(line.caseSize) : null,
    is_return: line.sentBack,
    quantity: num(line.quantity),
    unit_cost: num(line.unitCost),
    line_total: line.lineTotal.trim() === "" ? null : num(line.lineTotal),
  };
}

/** So many more on the line. A total somebody typed grows with it. */
function more(line: LineDraft, times: number): LineDraft {
  const had = num(line.quantity);
  const total = num(line.lineTotal);
  return {
    ...line, quantity: String(had + times),
    lineTotal: had > 0 && total > 0
      ? String(cents(total / had * (had + times))) : line.lineTotal,
  };
}

/** The item scanned (`times`: that often): on the line it has already,
 *  or on a new one. */
export function addItem(
  lines: LineDraft[], item: PriceBookItem, times = 1,
): {
  lines: LineDraft[]; at: number; again: boolean;
} {
  const at = lines.findIndex((l) => l.itemId === item.id && !l.sentBack);
  if (at < 0) {
    return { lines: [...lines, more(lineFor(item), times - 1)], at: lines.length, again: false };
  }
  return {
    lines: lines.map((l, i) => (i === at ? more(l, times) : l)),
    at, again: true,
  };
}
