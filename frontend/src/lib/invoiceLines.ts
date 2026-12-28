import type { components } from "../api/openapi";
import type {
  InvoiceDetail, PriceBookItem, ScanLookup,
} from "../api/catalog";
import { cents } from "./itemPrice";

// The lines of a purchase invoice while they are typed
// (components/InvoiceLines.tsx), and the way there and back.
//
// What one bought unit cost is kept unrounded and is the only figure
// stored: the total is always quantity × cost. So a total typed from the
// paper ("3 cases, $34.00") and then a corrected quantity (6) give the
// right new total ($68.00).

type InvoiceLineWrite = components["schemas"]["InvoiceLineWrite"];
export type BuyUnit = InvoiceLineWrite["buy_unit"];

export interface LineDraft {
  /** The line's own name on this page, whatever happens to the others. */
  key: string;
  itemId: number | null;
  /** The item's code, or a scanned one the store has no item for. */
  code: string;
  /** The item's name; a new item's; what a charge is for. */
  name: string;
  /** A new item's department and price. */
  departmentId: number | null;
  price: number;
  /** What was bought: the quantity and the cost count that. */
  unit: BuyUnit;
  /** Its box was scanned: it is by the case for that, not because a
   *  person said so. A loose one of it is no case. */
  boxed?: boolean;
  /** How many a case holds. */
  caseSize: string;
  quantity: string;
  /** Of one case, or of one, unrounded. */
  cost: number;
  /** A person typed the cost or the total. Until then it is the price
   *  book's and follows the unit and the case. */
  typed: boolean;
  /** Goods sent back to the vendor: the line takes money off. */
  sentBack: boolean;
  /** What the price book says about the item today. */
  book: { cost: number; price: number; caseSize: number; caseCost: number };
  /** It counted already when the page opened: today's cost may be a
   *  later one, so nothing is said about the change. */
  counted: boolean;
}

const NO_BOOK = { cost: 0, price: 0, caseSize: 0, caseCost: 0 };

let made = 0;
const newKey = () => `line${++made}`;

const num = (text: string) => Number.parseFloat(text) || 0;

const blank = (): LineDraft => ({
  key: newKey(), itemId: null, code: "", name: "", departmentId: null,
  price: 0, unit: "each", caseSize: "", quantity: "1", cost: 0, typed: false,
  sentBack: false, book: NO_BOOK, counted: false,
});

/** A scanned code the store has no item for. */
export const isNew = (l: LineDraft) => l.itemId == null && l.code !== "";
/** Delivery, a deposit: money on the paper that is no item. */
export const isCharge = (l: LineDraft) => l.itemId == null && l.code === "";

export function chargeLine(sentBack: boolean): LineDraft {
  return { ...blank(), sentBack };
}

// ── The figures of one line ──────────────────────────────────

/** What the price book says one case (or one) costs. */
function bookCost(line: LineDraft): number {
  const { cost, caseSize, caseCost } = line.book;
  const one = cost || (caseSize > 0 ? caseCost / caseSize : 0);
  if (line.unit === "each") return cents(one);
  const size = num(line.caseSize);
  return size === caseSize && caseCost > 0 ? caseCost : cents(one * size);
}

const fromBook = (line: LineDraft): LineDraft =>
  (line.typed ? line : { ...line, cost: bookCost(line) });

/** By the case or by the piece. A cost somebody typed is turned into
 *  the other's; one from the price book is read there again. */
export function withUnit(line: LineDraft, unit: BuyUnit): LineDraft {
  if (unit === line.unit) return line;
  const size = num(line.caseSize);
  // Now a person says how it is bought, no box that was scanned.
  const next = { ...line, unit, boxed: false };
  if (!line.typed) return fromBook(next);
  if (!(size > 0)) return next;
  return { ...next, cost: unit === "each" ? line.cost / size : line.cost * size };
}

export function withCaseSize(line: LineDraft, text: string): LineDraft {
  return fromBook({ ...line, caseSize: text.replace(/\D/g, "").replace(/^0+/, "") });
}

/** A minus typed from the paper says it went back. */
export function withCost(line: LineDraft, cost: number): LineDraft {
  return {
    ...line, cost: Math.abs(cost), typed: true,
    sentBack: line.sentBack || cost < 0,
  };
}

export function withTotal(line: LineDraft, total: number): LineDraft {
  return withCost(line, total / (num(line.quantity) || 1));
}

/** One more, or one less; never none (that is Remove), and one less of
 *  half a case does not make it a whole one. */
export function stepped(line: LineDraft, by: number): LineDraft {
  const had = num(line.quantity);
  const least = had > 0 ? Math.min(1, had) : 1;
  return { ...line, quantity: String(Math.max(least, cents(had + by))) };
}

/** Not an item the store sells: its code goes, its money stays. */
export function asCharge(line: LineDraft): LineDraft {
  return {
    ...line, itemId: null, name: line.name.trim() || line.code, code: "",
    departmentId: null, price: 0, unit: "each", caseSize: "", book: NO_BOOK,
  };
}

/** What the line comes to, plus figures. */
export const lineTotal = (l: LineDraft) => cents(num(l.quantity) * l.cost);

/** Minus for goods sent back. */
export function lineAmount(line: LineDraft): number {
  const total = lineTotal(line);
  return line.sentBack && total !== 0 ? -total : total;
}

/** How many single ones the line is; 0 while the case size is missing. */
export function pieces(line: LineDraft): number {
  return num(line.quantity) * (line.unit === "case" ? num(line.caseSize) : 1);
}

/** What one came to on this line; null while it cannot be said. */
export function costOfOne(line: LineDraft): number | null {
  const units = pieces(line);
  const total = lineTotal(line);
  return units > 0 && total > 0 ? cents(total / units) : null;
}

// ── What is missing ──────────────────────────────────────────

/** An empty charge is no line. */
export const isUsed = (l: LineDraft) =>
  !isCharge(l) || l.name.trim() !== "" || lineTotal(l) > 0;

/** The server takes no more on one invoice (``MAX_INVOICE_LINES``). */
export const MOST_LINES = 1000;

/** More than this is a barcode scanned into the box. */
const MOST = 1_000_000;
const MOST_IN_A_CASE = 10_000;

export type LineProblem = "quantity" | "caseSize" | "cost" | "total" | "price";

/** What cannot be saved as it is. */
export function lineProblem(line: LineDraft): LineProblem | null {
  const quantity = num(line.quantity);
  if (!(quantity > 0) || quantity >= MOST) return "quantity";
  if (line.unit === "case" && num(line.caseSize) >= MOST_IN_A_CASE) return "caseSize";
  if (line.cost >= MOST) return "cost";
  if (line.price >= MOST) return "price";
  return lineTotal(line) >= MOST ? "total" : null;
}

/** Goods by the case need to say how many that is, before they count. */
export const needsCaseSize = (l: LineDraft) =>
  !isCharge(l) && l.unit === "case" && num(l.caseSize) < 1;

export type NewItemGap = "name" | "department" | "price";

/** What a new item still misses. A store without any department is not
 *  asked for one. */
export function newItemGap(
  line: LineDraft, departments: { id: number }[],
): NewItemGap | null {
  if (!isNew(line)) return null;
  if (!line.name.trim()) return "name";
  if (departments.length > 0
    && !departments.some((d) => d.id === line.departmentId)) return "department";
  return line.price > 0 ? null : "price";
}

/** The first line of each new code: the one that shows its boxes. */
export function newItemLines(lines: LineDraft[]): LineDraft[] {
  const seen = new Set<string>();
  return lines.filter((l) => {
    if (!isNew(l) || seen.has(l.code)) return false;
    seen.add(l.code);
    return true;
  });
}

/** A new item is one, however many lines have it. */
export function patchNewItem(
  lines: LineDraft[], code: string,
  change: Partial<Pick<LineDraft, "name" | "departmentId" | "price">>,
): LineDraft[] {
  return lines.map((l) => (isNew(l) && l.code === code ? { ...l, ...change } : l));
}

// ── A scan ───────────────────────────────────────────────────

/** A scanned item's line: bought the way it was the last time. Never
 *  bought before: by the case, whose size is on the paper. */
function itemLine(item: PriceBookItem, sentBack: boolean): LineDraft {
  const book = bookOf({
    item_cost: item.cost, item_price: item.price_required ? null : item.price,
    item_case_size: item.case_size,
    // What a case comes to: the vendor's discount is off it.
    item_case_cost: Math.max(0, cents((item.case_cost ?? 0) - (item.case_discount ?? 0))),
  });
  return fromBook({
    ...blank(), itemId: item.id, code: item.pos_code, name: item.name, book,
    sentBack, unit: book.caseSize > 1 || book.cost === 0 ? "case" : "each",
    caseSize: book.caseSize > 1 ? String(book.caseSize) : "",
  });
}

function newLine(found: ScanLookup, sentBack: boolean): LineDraft {
  const sold = found.register_item;
  return {
    ...blank(), code: found.code, unit: "case", sentBack,
    name: found.product?.name || sold?.name || "",
    departmentId: sold?.department_id ?? null, price: sold?.price ?? 0,
  };
}

/** What was scanned (`times`: that often) goes on top: one more on the
 *  line it has already, or a new line. `box`: its whole box was scanned,
 *  so that is a case, also of an item bought by the piece so far. */
export function addScan(
  lines: LineDraft[], found: ScanLookup, sentBack: boolean, times = 1,
  box = false,
): LineDraft[] {
  const { item } = found;
  // Added to the price book since its code was scanned: it is that item.
  const now = item == null ? lines : lines.map((l) => (
    isNew(l) && l.code === item.pos_code ? becomes(l, item) : l
  ));
  const fresh = item != null
    ? itemLine(item, sentBack)
    : withKnown(newLine(found, sentBack), now);
  const line = box ? inCases(fresh) : fresh;
  const same = now.filter((l) => l.sentBack === sentBack && (
    item != null ? l.itemId === item.id : isNew(l) && l.code === found.code
  ));
  const had = same.find((l) => l.unit === line.unit)
    ?? (box ? undefined : same.find((l) => !l.boxed));
  if (had) {
    return [
      { ...had, quantity: String(cents(num(had.quantity) + times)) },
      ...now.filter((l) => l !== had),
    ];
  }
  return [{ ...line, quantity: String(times) }, ...now];
}

/** A box of it, bought by the piece so far. How many are in it is not
 *  known yet: what one costs is not what the box does. */
function inCases(line: LineDraft): LineDraft {
  if (line.unit === "case") return line;
  const known = num(line.caseSize) > 0;
  return {
    ...withUnit(known ? line : { ...line, cost: 0, typed: false }, "case"),
    boxed: true,
  };
}

/** Received and sent back: what was typed about the new item stays. */
function withKnown(line: LineDraft, lines: LineDraft[]): LineDraft {
  const known = lines.find((l) => isNew(l) && l.code === line.code);
  return known ? {
    ...line, name: known.name, departmentId: known.departmentId,
    price: known.price, unit: known.unit, caseSize: known.caseSize,
    cost: known.cost, typed: known.typed,
  } : line;
}

function becomes(line: LineDraft, item: PriceBookItem): LineDraft {
  const fresh = itemLine(item, line.sentBack);
  // What was typed about it stays; the rest is the price book's now.
  return line.typed || line.caseSize || line.boxed ? fromBook({
    ...fresh, key: line.key, quantity: line.quantity, unit: line.unit,
    boxed: line.boxed,
    caseSize: line.caseSize, cost: line.cost, typed: line.typed,
  }) : { ...fresh, key: line.key, quantity: line.quantity };
}

// ── Saved lines ──────────────────────────────────────────────

type SavedLine = InvoiceDetail["lines"][number];

function bookOf(line: Pick<
  SavedLine, "item_cost" | "item_price" | "item_case_size" | "item_case_cost"
>): LineDraft["book"] {
  return {
    cost: line.item_cost ?? 0, price: line.item_price ?? 0,
    caseSize: line.item_case_size ?? 0, caseCost: line.item_case_cost ?? 0,
  };
}

/** A saved line back into the boxes. (Half a cent of slack: the server
 *  rounds half to even.) */
export function lineFromDetail(line: SavedLine, counted: boolean): LineDraft {
  const worked = line.quantity * Math.round(line.unit_cost * 100);
  const derived = Math.abs(Math.round(line.line_total * 100) - worked) <= 0.5;
  const size = line.units_per_case ?? line.item_case_size;
  return {
    ...blank(),
    itemId: line.item_id,
    code: line.item_id != null ? line.item_pos_code : line.new_code,
    name: line.item_id != null ? line.item_name : line.description,
    departmentId: line.new_department_id,
    price: line.new_price ?? 0,
    unit: line.buy_unit,
    boxed: line.boxed,
    caseSize: size != null && size > 1 ? String(size) : line.units_per_case ? "1" : "",
    quantity: String(line.quantity),
    cost: derived ? line.unit_cost : line.line_total / line.quantity,
    typed: line.line_total !== 0 || line.unit_cost !== 0,
    sentBack: line.is_return,
    book: bookOf(line),
    counted,
  };
}

export function lineBody(line: LineDraft): InvoiceLineWrite {
  const size = num(line.caseSize);
  const fresh = isNew(line);
  return {
    item_id: line.itemId,
    description: line.itemId == null ? line.name.trim() : "",
    new_code: fresh ? line.code : "",
    new_department_id: fresh ? line.departmentId : null,
    new_price: fresh && line.price > 0 ? line.price : null,
    buy_unit: line.unit,
    units_per_case: line.unit === "case" && size >= 1 ? size : null,
    boxed: line.unit === "case" && line.boxed === true,
    is_return: line.sentBack,
    quantity: num(line.quantity),
    unit_cost: cents(line.cost),
    line_total: lineTotal(line),
  };
}

// ── Against the paper ────────────────────────────────────────

/** The lines and the tax, to the cent. */
export function addsUpTo(lines: LineDraft[], tax: number): number {
  return cents(lines.reduce((sum, l) => sum + lineAmount(l), 0) + tax);
}

/** A credit memo: something went back and no goods came. A fee for
 *  taking them back may stand on it. */
export function isCredit(lines: LineDraft[]): boolean {
  const used = lines.filter(isUsed);
  return used.some((l) => l.sentBack)
    && used.every((l) => l.sentBack || isCharge(l))
    && addsUpTo(used, 0) <= 0;
}

/** Its tax and its total as money owed. A credit memo is often printed
 *  without a minus anywhere: 47.08 for goods sent back is −47.08, and
 *  so is the tax in it. */
export function signedTax(typed: number, lines: LineDraft[]): number {
  return isCredit(lines) ? -Math.abs(typed) || 0 : typed;
}

export function signedPaper(
  typed: number, lines: LineDraft[], adds: number,
): number {
  const paper = cents(typed);
  if (!(paper > 0)) return paper;
  return isCredit(lines) || cents(paper + adds) === 0 ? -paper : paper;
}

/** The saved tax back in its box. A figure stands there as it was saved,
 *  its minus too. But where nobody typed the total yet, the minus may be
 *  ours: goods sent back were scanned first, and it goes again when those
 *  that came are. */
export function taxInItsBox(
  tax: number, paper: number | null, lines: LineDraft[],
): number {
  return paper == null && isCredit(lines) ? Math.abs(tax) : tax;
}

/** What explains the difference to the paper: a line or two that come
 *  to just that (`one`: a single case or piece of it), or goods on the
 *  wrong side. */
export type GapReason =
  | { kind: "is"; lines: { line: LineDraft; one: boolean }[] }
  | { kind: "wentBack" | "cameIn"; line: LineDraft };

/** `gap`: the paper minus the lines, so plus = something is missing, and
 *  on a credit memo minus is: more went back than stands here. */
export function explainGap(lines: LineDraft[], gap: number): GapReason | null {
  const is: { line: LineDraft; one: boolean }[] = [];
  const turned: { kind: "wentBack" | "cameIn"; line: LineDraft }[] = [];
  const off = Math.abs(gap);
  if (off === 0) return null;
  // The side the paper is about, and whether too much stands on it.
  const back = isCredit(lines);
  const tooMuch = back ? gap > 0 : gap < 0;
  for (const line of lines) {
    const total = lineTotal(line);
    if (total === 0) continue;
    if (line.sentBack === back && cents(line.cost) === off) {
      is.push({ line, one: true });
    } else if (line.sentBack === back && tooMuch && total === off) {
      is.push({ line, one: false });
    } else if (cents(2 * total) === off && line.sentBack === (gap > 0)) {
      turned.push({ kind: gap > 0 ? "cameIn" : "wentBack", line });
    }
  }
  if (is.length > 0) return is.length < 3 ? { kind: "is", lines: is } : null;
  return turned.length === 1 ? turned[0] : null;
}
