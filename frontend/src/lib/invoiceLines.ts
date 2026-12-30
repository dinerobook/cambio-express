import type { components } from "../api/openapi";
import type {
  InvoiceDetail, PriceBookItem, ScanLookup,
} from "../api/catalog";
import { t } from "../i18n";
import { cents, marginOf, suggestedPrice } from "./itemPrice";

// The lines of a purchase invoice while they are typed
// (components/InvoiceLines.tsx), and the way there and back.
//
// What the vendor asks for one bought unit is kept unrounded, with what
// is taken off it (the discount) beside it: the total is always quantity
// × what is left. So a total typed from the paper ("3 cases, $34.00")
// and then a corrected quantity (6) give the right new total ($68.00).

type InvoiceLineWrite = components["schemas"]["InvoiceLineWrite"];
export type BuyUnit = InvoiceLineWrite["buy_unit"];

export interface LineDraft {
  /** The line's own name on this page, whatever happens to the others. */
  key: string;
  itemId: number | null;
  /** The item's code, or a scanned one the store has no item for. */
  code: string;
  /** Scanned, or typed by hand, and nobody asked yet what it is ("Next"
   *  does): no item, and no new one either. "" = that is known. */
  lookUp: "" | "scan" | "hand";
  /** While it waits: what a person typed off the paper before its UPC was
   *  put right. {} = it was only scanned. */
  kept: Partial<Paper>;
  /** The UPC as the scanner read it, where the price book writes it
   *  another way: the same one again is one more. */
  scanned: string;
  /** The item's name; a new item's; what a charge is for. */
  name: string;
  /** No item, and a person said the store uses it itself: an expense. */
  storeUse: boolean;
  /** What of a new item's name, department and price the lookup filled
   *  in, not a person. */
  told: NewItemPart;
  /** A new item's department. */
  departmentId: number | null;
  /** What the customer pays. On the line of an item the store has it is
   *  the new price somebody typed for it or its price group, the same on
   *  every line of them, also on one that has that price already
   *  (`hasNewPrice`); 0 = nobody typed one (`priceNow`). */
  price: number;
  /** What was bought: the quantity and the cost count that. */
  unit: BuyUnit;
  /** How many a case holds. */
  caseSize: string;
  quantity: string;
  /** Of one case, or of one, unrounded, before the discount. */
  cost: number;
  /** What the vendor takes off each of them. */
  discount: number;
  /** Which of the two a person typed last, the cost or the total: that
   *  one stands when the discount is typed. Until then (false) they are
   *  the price book's and follow the unit and the case. */
  typed: false | "cost" | "total";
  /** Goods sent back to the vendor: the line takes money off. */
  sentBack: boolean;
  /** What the price book says about the item today. */
  book: Book;
  /** In the stock already, and its cost is the item's own since: nothing
   *  is said about a change. */
  counted: boolean;
}

/** How it was bought, off the paper. */
type Paper = Pick<LineDraft, "unit" | "caseSize" | "cost" | "discount" | "typed">;

interface Book {
  cost: number;
  /** null = the cashier types it: there is none to change. */
  price: number | null;
  caseSize: number;
  caseCost: number;
  caseDiscount: number;
  /** The margin it should make. */
  goal: number | null;
  /** One price for all of the group. */
  groupId: number | null;
  groupName: string;
  /** A carton: the single it holds, and how many. null = it is none. */
  packOf: number | null;
  packUnits: number;
}

const NO_BOOK: Book = {
  cost: 0, price: null, caseSize: 0, caseCost: 0, caseDiscount: 0, goal: null,
  groupId: null, groupName: "", packOf: null, packUnits: 1,
};

let made = 0;
const newKey = () => `line${++made}`;

const num = (text: string) => Number.parseFloat(text) || 0;

/** Nothing said about a new item. */
const NO_PART: NewItemPart = { name: "", departmentId: null, price: 0 };

const blank = (): LineDraft => ({
  key: newKey(), itemId: null, code: "", lookUp: "", kept: {}, scanned: "", name: "",
  storeUse: false, told: NO_PART, departmentId: null,
  price: 0, unit: "each", caseSize: "", quantity: "1", cost: 0, discount: 0,
  typed: false, sentBack: false, book: NO_BOOK, counted: false,
});

/** Scanned, and not looked up yet. */
export const isWaiting = (l: LineDraft) => l.lookUp !== "";
/** A scanned code the store has no item for. */
export const isNew = (l: LineDraft) =>
  l.itemId == null && l.code !== "" && !isWaiting(l);
/** Money on the paper that is no item: delivery, a deposit, or a thing
 *  for the store's own use. */
export const isCharge = (l: LineDraft) => l.itemId == null && l.code === "";
/** Bags, cleaner: it came with the goods, and nobody sells it. */
export const isStoreUse = (l: LineDraft) => isCharge(l) && l.storeUse;
/** What a line is called, also one with no name yet. */
export const lineName = (l: LineDraft) => l.name || l.code
  || t(isStoreUse(l) ? "invForm.storeUse" : "invForm.charge");

export function chargeLine(sentBack: boolean, storeUse = false): LineDraft {
  return { ...blank(), sentBack, storeUse };
}

// ── The figures of one line ──────────────────────────────────

/** What the price book says one case (or one) costs, and its case's
 *  discount: only a whole case has one of its own. */
function bookCost(line: LineDraft): Pick<LineDraft, "cost" | "discount"> {
  const { cost, caseSize, caseCost } = line.book;
  const off = Math.min(line.book.caseDiscount, caseCost);
  const one = cost || (caseSize > 0 ? (caseCost - off) / caseSize : 0);
  if (line.unit === "each") return { cost: cents(one), discount: 0 };
  const size = num(line.caseSize);
  return size === caseSize && caseCost > 0
    ? { cost: caseCost, discount: off } : { cost: cents(one * size), discount: 0 };
}

const fromBook = (line: LineDraft): LineDraft =>
  (line.typed ? line : { ...line, ...bookCost(line) });

/** By the case or by the piece. A cost somebody typed is turned into
 *  the other's; one from the price book is read there again. */
export function withUnit(line: LineDraft, unit: BuyUnit): LineDraft {
  if (unit === line.unit) return line;
  const size = num(line.caseSize);
  const next = { ...line, unit };
  if (!line.typed) return fromBook(next);
  if (!(size > 0)) return next;
  const other = (n: number) => (unit === "each" ? n / size : n * size);
  return { ...next, cost: other(line.cost), discount: other(line.discount) };
}

export function withCaseSize(line: LineDraft, text: string): LineDraft {
  return fromBook({ ...line, caseSize: text.replace(/\D/g, "").replace(/^0+/, "") });
}

/** A minus typed from the paper says it went back. */
export function withCost(line: LineDraft, cost: number): LineDraft {
  return {
    ...line, cost: Math.abs(cost), typed: "cost",
    sentBack: line.sentBack || cost < 0,
  };
}

/** Printed with a minus or without: it comes off either way. Beside a
 *  total from the paper it is what the vendor asks that goes up. */
export function withDiscount(line: LineDraft, typed: number): LineDraft {
  const discount = Math.abs(typed);
  const paid = paidFor(line);
  return line.typed === "total" && paid > 0 ? { ...line, discount, cost: paid + discount }
    : { ...line, discount, typed: "cost" };
}

/** The discount stays: what the vendor asks is worked out from both. */
export function withTotal(line: LineDraft, total: number): LineDraft {
  const next = withCost(line, total / (num(line.quantity) || 1));
  return { ...next, cost: next.cost + line.discount, typed: "total" };
}

/** One more, or one less; never none (that is Remove), and one less of
 *  half a case does not make it a whole one. */
export function stepped(line: LineDraft, by: number): LineDraft {
  const had = num(line.quantity);
  const least = had > 0 ? Math.min(1, had) : 1;
  return { ...line, quantity: String(Math.max(least, cents(had + by))) };
}

/** Not an item the store sells: its code goes, its money stays. How many
 *  a case holds is the stock's question, so it goes too. */
export function asStoreUse(line: LineDraft): LineDraft {
  return {
    ...line, itemId: null, name: line.name.trim() || line.code, code: "", scanned: "",
    departmentId: null, price: 0, book: NO_BOOK, storeUse: true,
    caseSize: "", cost: paidFor(line), discount: 0,
  };
}

/** What one case, or one, came to after the discount. */
const paidFor = (l: LineDraft) => Math.max(l.cost - l.discount, 0);

/** What the line comes to, plus figures. */
export const lineTotal = (l: LineDraft) => cents(num(l.quantity) * paidFor(l));

/** Minus for goods sent back. */
export function lineAmount(line: LineDraft): number {
  const total = lineTotal(line);
  return line.sentBack && total !== 0 ? -total : total;
}

/** How many single ones the line is; 0 while the case size is missing. */
export function pieces(line: LineDraft): number {
  return num(line.quantity) * (line.unit === "case" ? num(line.caseSize) : 1);
}

/** What `of` singles cost when `units` came to `total`; worked out in
 *  cents as at Verify (`Bought.cost_of`), or half a cent goes the other way. */
const perOne = (total: number, units: number, of = 1) => (units > 0 && total > 0
  ? Math.floor(Math.round(total * 100) * of / units + 0.5) / 100 : null);

/** What one came to on this line; null while it cannot be said. */
export const costOfOne = (line: LineDraft) => perOne(lineTotal(line), pieces(line));

/** What one of each line's item costs once this is verified, by the
 *  line's key: a free case beside a paid one makes both cheaper, and a
 *  carton and its single have one cost, as in the price book
 *  (`item_costs.py`). What went back, or is in the stock already, is by
 *  itself. */
export function costsOfOne(lines: LineDraft[]): Map<string, number | null> {
  const itemOf = (l: LineDraft) => (isCharge(l) || l.sentBack || l.counted
    ? l.key : l.book.packOf ?? l.itemId ?? `new ${l.code}`);
  // Counted in singles.
  const came = new Map<string | number, { total: number; units: number }>();
  for (const line of lines) {
    const units = pieces(line) * line.book.packUnits;
    if (!(units > 0)) continue; // how many a case holds is not said yet
    const sum = came.get(itemOf(line)) ?? { total: 0, units: 0 };
    came.set(itemOf(line), {
      total: sum.total + lineTotal(line), units: sum.units + units,
    });
  }
  return new Map(lines.map((line) => {
    const sum = pieces(line) > 0 ? came.get(itemOf(line)) : undefined;
    return [line.key, sum ? perOne(sum.total, sum.units, line.book.packUnits) : null];
  }));
}

// ── What the customer pays ───────────────────────────────────

/** Its price is decided on this line. Not of goods sent back, nor of one
 *  that is in the stock already: its own page has it since. */
export const asksPrice = (l: LineDraft) => !isCharge(l)
  && (isNew(l) || (!l.sentBack && !l.counted && l.book.price != null));

/** The price the item has once this invoice is verified; 0 = none yet,
 *  or the cashier types it. */
export const priceNow = (l: LineDraft): number =>
  (asksPrice(l) && l.price) || (l.book.price ?? 0);

/** A price somebody typed for it, or for its price group. (Its own can be
 *  that already: the register raises one item of a group alone.) */
export const isPriced = (l: LineDraft) => !isNew(l) && asksPrice(l) && l.price > 0;
/** Its item gets another price than it has. */
export const hasNewPrice = (l: LineDraft) => isPriced(l) && l.price !== l.book.price;

/** They have one price: the same item, or one price group. */
const onePrice = (a: LineDraft, b: LineDraft): boolean => {
  if (isNew(a) || isNew(b)) return isNew(a) && isNew(b) && a.code === b.code;
  return a.itemId != null && b.itemId != null && (a.itemId === b.itemId
    || (a.book.groupId != null && a.book.groupId === b.book.groupId));
};

/** What is said once for all of them, on whichever line it is typed. It
 *  is on EVERY line of them, also on goods sent back or in the stock,
 *  which show and send no price: so none can bring back an old one. */
const saidOnce = (l: LineDraft): Partial<NewItemPart> => (isNew(l)
  ? { name: l.name, departmentId: l.departmentId, price: l.price }
  : { price: l.price });
const say = (lines: LineDraft[], of: LineDraft, said: Partial<NewItemPart>) =>
  lines.map((l) => (onePrice(l, of) ? { ...l, ...said } : l));

/** A line that comes among the others has the price that is on them. */
function withTheirPrice(line: LineDraft, lines: LineDraft[]): LineDraft {
  const other = lines.find((l) => l.key !== line.key && onePrice(l, line));
  return other ? { ...line, price: other.price } : line;
}

/** Another retail price for this line's item, on every line it is about.
 *  Back to what the box said when the cursor came in (`start`: the lines
 *  then), nothing happened; emptied or back to what the item sells for,
 *  nobody has a new price. */
export function withPrice(
  lines: LineDraft[], line: LineDraft, price: number, start = lines,
): LineDraft[] {
  const was = start.find((l) => l.key === line.key);
  const same = was != null && price > 0 && price === priceNow(was);
  return say(lines, line, {
    price: same ? was.price : price === line.book.price ? 0 : price,
  });
}

/** A scan went into a box of this line: the line is what it was when the
 *  scan began. */
export const asItWas = (lines: LineDraft[], was: LineDraft): LineDraft[] =>
  say(lines.map((l) => (l.key === was.key ? was : l)), was, saidOnce(was));

/** Undo: these lines (`gone`) as they were, in their place if they are
 *  still there, else at `at`. `before` = the list they went from. A line
 *  of theirs that stayed has the last word on what is said once. One that
 *  came later does not: a scan fills in what the register calls it. */
export function putBack(
  lines: LineDraft[], before: LineDraft[], gone: LineDraft[], at: number,
): LineDraft[] {
  const isGone = (l: LineDraft) => gone.some((g) => g.key === l.key);
  const lost = gone.filter((g) => !lines.some((l) => l.key === g.key));
  const rest = lines.map((l) => gone.find((g) => g.key === l.key) ?? l);
  return gone.reduce((cur, g) => {
    const others = lines.filter((l) => !isGone(l) && onePrice(l, g));
    if (others.length === 0) return cur;
    const theirs = saidOnce(others[0]);
    const stayed = others.some((l) => before.some((b) => b.key === l.key));
    return say(cur, g, stayed ? theirs : {
      ...theirs, ...Object.fromEntries(Object.entries(saidOnce(g)).filter(([, v]) => v)),
    });
  }, [...rest.slice(0, at), ...lost, ...rest.slice(at)]);
}

/** Goods that were to go back came in after all. */
export const asCameIn = (lines: LineDraft[], line: LineDraft): LineDraft[] =>
  lines.map((l) => (l.key === line.key ? { ...l, sentBack: false } : l));

/** The margin it made before this invoice, in percent; null = not said
 *  by the price book, or no news any more. */
export function marginBefore(line: LineDraft): number | null {
  return isNew(line) || line.counted ? null
    : marginOf(line.book.price ?? 0, line.book.cost);
}

/** Less than this is no other margin: a price is a whole cent. */
const SAME_MARGIN = 0.05;
export const otherMargin = (a: number, b: number) => Math.abs(a - b) >= SAME_MARGIN;

/** What to sell it for when it makes less than it did, at what `one`
 *  costs now: the next price ending in 9 that reaches its goal, else the
 *  margin it had. */
export function priceToKeep(
  line: LineDraft, one: number | null,
): { margin: number; isGoal: boolean; price: number } | null {
  const was = marginBefore(line);
  const makes = one == null ? null : marginOf(priceNow(line), one);
  if (one == null || was == null || makes == null) return null;
  const margin = line.book.goal ?? was;
  if (Math.min(was, margin) - makes < SAME_MARGIN) return null;
  const price = suggestedPrice(one, margin);
  return price == null || price === priceNow(line) ? null
    : { margin, isGoal: line.book.goal != null, price };
}

/** What one of a line's sells for once this is verified. Goods that go
 *  back show no price, and theirs is the new one of their group too. */
function sellsAt(line: LineDraft, lines: LineDraft[]): number {
  const goesWith = line.sentBack && !line.counted && line.book.price != null
    && lines.find((l) => isPriced(l) && onePrice(l, line));
  return goesWith ? goesWith.price : priceNow(line);
}

/** What the goods of an invoice cost and sell for. Delivery, a deposit
 *  and what the store uses itself are not sold; goods with no cost or no
 *  price are in neither (`left`: how many). A free case beside a paid
 *  one has a cost: its share. null = no goods. */
export function invoiceSums(lines: LineDraft[]): {
  cost: number; retail: number; margin: number | null; left: number;
} | null {
  const goods = lines.filter((l) => !isCharge(l));
  if (goods.length === 0) return null;
  const costs = costsOfOne(lines);
  let cost = 0, retail = 0, left = 0;
  for (const line of goods) {
    const sells = pieces(line) * sellsAt(line, lines);
    if (!(sells > 0) || (!(line.cost > 0) && costs.get(line.key) == null)) left += 1;
    else {
      cost += lineAmount(line);
      retail += line.sentBack ? -cents(sells) : cents(sells);
    }
  }
  return {
    cost: cents(cost), retail: cents(retail), left,
    // More went back than came: the same margin, both ways round.
    margin: cost * retail > 0 ? marginOf(Math.abs(retail), Math.abs(cost)) : null,
  };
}

// ── What is missing ──────────────────────────────────────────

/** An empty charge is no line. */
export const isUsed = (l: LineDraft) =>
  !isCharge(l) || l.name.trim() !== "" || lineTotal(l) > 0;

/** The server takes no more on one invoice (``MAX_INVOICE_LINES``). */
export const MOST_LINES = 1000;

/** More than this is a UPC scanned into the box. */
const MOST = 1_000_000;
const MOST_IN_A_CASE = 10_000;

export type LineProblem =
  | "quantity" | "caseSize" | "cost" | "discount" | "total" | "price";

/** What cannot be saved as it is. */
export function lineProblem(line: LineDraft): LineProblem | null {
  const quantity = num(line.quantity);
  if (!(quantity > 0) || quantity >= MOST) return "quantity";
  if (line.unit === "case" && num(line.caseSize) >= MOST_IN_A_CASE) return "caseSize";
  if (line.cost >= MOST) return "cost";
  if (cents(line.discount) > cents(line.cost)) return "discount";
  if (asksPrice(line) && line.price >= MOST) return "price";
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

/** The first line of each new code. */
export function newItemLines(lines: LineDraft[]): LineDraft[] {
  const seen = new Set<string>();
  return lines.filter((l) => {
    if (!isNew(l) || seen.has(l.code)) return false;
    seen.add(l.code);
    return true;
  });
}

/** What a person says about a new item. */
export type NewItemPart = Pick<LineDraft, "name" | "departmentId" | "price">;

/** One that is put in by hand: its number too. */
export interface NewItemDraft extends NewItemPart { code: string }

export const NO_ITEM: NewItemDraft = { ...NO_PART, code: "" };

/** A new item is one, however many lines have it. */
export function patchNewItem(
  lines: LineDraft[], code: string, change: Partial<NewItemPart>,
): LineDraft[] {
  return lines.map((l) => (isNew(l) && l.code === code ? { ...l, ...change } : l));
}

// ── A scan ───────────────────────────────────────────────────

/** By the case or by the piece, the way it was the last time. Never
 *  bought before: by the case, whose size is on the paper. */
const filled = (book: Book): Pick<LineDraft, "unit" | "caseSize"> => ({
  unit: book.caseSize > 1 || book.cost === 0 ? "case" : "each",
  caseSize: book.caseSize > 1 ? String(book.caseSize) : "",
});

/** Only what a person typed, a free case's $0 too; the rest is the item's
 *  own word. All of it was typed for this unit, so it never goes anywhere
 *  without it. */
function typedOf(l: LineDraft): Partial<Paper> {
  if (isWaiting(l)) return l.kept;
  const usual = filled(l.book);
  const { unit, caseSize, cost, discount, typed } = l;
  const said: Partial<Paper> = {
    ...((typed !== false || cost !== bookCost(l).cost)
      && { cost, discount, typed: typed || "cost" }),
    ...(caseSize !== usual.caseSize && caseSize !== "" && { caseSize }),
  };
  return unit !== usual.unit || Object.keys(said).length > 0 ? { ...said, unit } : {};
}

/** Nobody typed anything about how it was bought. */
const isPlain = (l: LineDraft) => Object.keys(typedOf(l)).length === 0;

/** Where one more of it goes, of the lines it has: the one nobody typed
 *  anything on, else the usual case or piece, else the one there is. Not
 *  a free one while another one is paid. */
function scanGoesOn(same: LineDraft[]): LineDraft | undefined {
  const paid = same.filter((l) => isWaiting(l) || l.cost > 0);
  const some = paid.length > 0 ? paid : same;
  return some.find(isPlain)
    ?? some.find((l) => !isWaiting(l) && l.unit === filled(l.book).unit) ?? some[0];
}

/** What is known about `line` now, in its place: what was typed off the
 *  paper stays on it. */
const inPlaceOf = (line: LineDraft, fresh: LineDraft): LineDraft => ({
  ...fromBook({ ...fresh, ...typedOf(line) }),
  key: line.key, quantity: line.quantity, scanned: line.scanned,
});

/** A scanned item's line. */
function itemLine(
  item: PriceBookItem, sentBack: boolean, counted = false,
): LineDraft {
  const book = bookOf({
    item_cost: item.cost, item_price: item.price_required ? null : item.price,
    item_case_size: item.case_size, item_case_cost: item.case_cost,
    item_case_discount: item.case_discount, item_margin_goal: item.margin_goal,
    item_price_group_id: item.price_group_id,
    item_price_group_name: item.price_group_name,
    item_pack_of_item_id: item.pack_of_item_id, item_pack_units: item.pack_units,
  });
  return fromBook({
    ...blank(), itemId: item.id, code: item.pos_code, name: item.name, book,
    sentBack, counted, ...filled(book),
  });
}

function newLine(found: ScanLookup, sentBack: boolean): LineDraft {
  const sold = found.register_item;
  const told = {
    name: found.product?.name || sold?.name || "",
    departmentId: sold?.department_id ?? null, price: sold?.price ?? 0,
  };
  return { ...blank(), ...told, told, code: found.code, unit: "case", sentBack };
}

/** Added to the price book since its code was scanned, or picked by its
 *  name while its row still waits for "Next": it is that item. */
const withItem = (
  lines: LineDraft[], item: PriceBookItem, counted: boolean, alsoWaiting = true,
) => lines.map((l) => (
  (isNew(l) || (alsoWaiting && isWaiting(l))) && l.code === item.pos_code
    ? withTheirPrice(inPlaceOf(l, itemLine(item, l.sentBack, counted)), lines) : l));

/** What was scanned (`times`: that often) goes on top: one more on the
 *  line it has already, or a new line. `inStock`: the items a Verify of
 *  this invoice put in the stock; taken off and scanned again, one says
 *  nothing new. */
export function addScan(
  lines: LineDraft[], found: ScanLookup, sentBack: boolean, times = 1,
  inStock: ReadonlySet<number | null> = new Set(),
): LineDraft[] {
  const { item } = found;
  const now = item == null ? lines : withItem(lines, item, inStock.has(item.id));
  const line = item != null
    ? withTheirPrice(itemLine(item, sentBack, inStock.has(item.id)), now)
    : withKnown(newLine(found, sentBack), now);
  const same = now.filter((l) => l.sentBack === sentBack && (
    item != null ? l.itemId === item.id : isNew(l) && l.code === found.code
  ));
  const had = scanGoesOn(same);
  if (had) {
    return [
      { ...had, quantity: added(had, times) }, ...now.filter((l) => l !== had),
    ];
  }
  return [{
    ...line, quantity: String(times), scanned: otherWay(found.code, line.code),
  }, ...now];
}

const otherWay = (read: string, code: string) => (read === code ? "" : read);

const added = (line: LineDraft, more: number) =>
  String(cents(num(line.quantity) + more) || "");

/** Received and sent back: what was typed about the new item stays. */
function withKnown(line: LineDraft, lines: LineDraft[]): LineDraft {
  const known = lines.find((l) => isNew(l) && l.code === line.code);
  return known ? {
    ...line, name: known.name, departmentId: known.departmentId,
    price: known.price, unit: known.unit, caseSize: known.caseSize,
    cost: known.cost, discount: known.discount, typed: known.typed,
  } : line;
}

// ── Only scanning: a row for every UPC ───────────────────────

/** No word, no row of zeros, no square code with a whole address in it:
 *  what the server looks up (`normalize_scan_code`). */
export const couldBeUpc = (text: string) =>
  text.length <= 64 && /\d/.test(text) && !/^[0\s-]*$/.test(text);

/** The very same UPC, the same way round. Another one is another
 *  product, always: a roll has its own, and the can in it. */
const sameUpc = (l: LineDraft, code: string, sentBack: boolean) =>
  l.sentBack === sentBack && !isCharge(l) && (l.code === code || l.scanned === code);

/** `row` is more of what `had` is: how many. (What a scanner reads is no
 *  vendor's number.) */
const moreOf = (had: LineDraft, row: LineDraft): LineDraft => ({
  ...had, quantity: added(had, num(row.quantity)),
  scanned: had.scanned || row.scanned,
  lookUp: isWaiting(had) && row.lookUp === "scan" ? "scan" : had.lookUp,
  // What was typed about a new item is about this one.
  ...(had.itemId == null && {
    name: had.name || row.name, price: had.price || row.price,
    departmentId: had.departmentId ?? row.departmentId,
  }),
});

/** The same, in the list: one row, in the place of `had`. */
function onto(lines: LineDraft[], had: LineDraft, row: LineDraft): LineDraft[] {
  const one = moreOf(had, row);
  return say(lines.flatMap((l) => (
    l.key === had.key ? [one] : l.key === row.key ? [] : [l])), one, saidOnce(one));
}

// When are two rows one? A row nobody typed anything on is only scans,
// and those go where the next scan would. One with a figure of the paper
// on it stays a row of its own; "Next" makes it one with a line that says
// the very same.

/** A UPC that was scanned goes on top as it is, or is one more of the
 *  row that has it. Nobody is asked what it is. */
export function addRow(
  lines: LineDraft[], code: string, sentBack: boolean, by: "scan" | "hand",
): LineDraft[] {
  const row: LineDraft = { ...blank(), code, lookUp: by, unit: "case", sentBack };
  const had = scanGoesOn(lines.filter((l) => sameUpc(l, code, sentBack)));
  return [had ? moreOf(had, row) : row, ...lines.filter((l) => l !== had)];
}

/** Back on the list (Undo) where the same UPC was scanned again since
 *  (`before`: the list they went from): as if it had never been away. */
export function onOneRow(
  lines: LineDraft[], back: LineDraft[], before: LineDraft[],
): LineDraft[] {
  const among = (some: LineDraft[], l: LineDraft) => some.some((s) => s.key === l.key);
  return lines.reduce((all, row) => {
    const had = isWaiting(row) && isPlain(row) && !among(before, row)
      ? scanGoesOn(all.filter((l) => among(back, l) && sameUpc(l, row.code, row.sentBack)))
      : undefined;
    return had ? onto(all, had, row) : all;
  }, lines);
}

/** Another UPC on the row that has the wrong one. How many came and what
 *  they cost is on the paper, so it stays; what the wrong item said goes,
 *  but not what a person typed about a new one. */
export function recoded(
  lines: LineDraft[], key: string, code: string, by: "scan" | "hand",
): LineDraft[] {
  const line = lines.find((l) => l.key === key);
  if (!line || code === line.code || code === line.scanned) return lines;
  const { told } = line;
  const kept = typedOf(line);
  const next: LineDraft = {
    ...blank(), key, code, lookUp: by, unit: "case",
    quantity: line.quantity, sentBack: line.sentBack, ...kept, kept,
    ...(line.itemId == null && {
      name: line.name === told.name ? "" : line.name,
      departmentId: line.departmentId === told.departmentId ? null : line.departmentId,
      price: line.price === told.price ? 0 : line.price,
    }),
  };
  const had = isPlain(next) ? scanGoesOn(lines.filter((l) => (
    l !== line && sameUpc(l, code, line.sentBack)))) : undefined;
  return had ? onto(lines, had, next) : lines.map((l) => (l === line ? next : l));
}

/** The same UPC is asked about once. */
export const askedAs = (l: LineDraft) => `${l.lookUp} ${l.code}`;

/** The same item, bought the same way for the same money. */
const saysTheSame = (a: LineDraft, b: LineDraft) => a.unit === b.unit
  && (a.unit === "each" || a.caseSize === b.caseSize)
  && a.cost === b.cost && a.discount === b.discount
  && (a.typed === false) === (b.typed === false);

/** "Next": what each UPC that waited is (`answers`, by `askedAs`), in its
 *  place and with what was typed about it. Two spellings of one item are
 *  one line; two UPCs of two items never are. */
export function lookedUp(
  lines: LineDraft[], answers: ReadonlyMap<string, ScanLookup>,
  inStock: ReadonlySet<number | null> = new Set(),
): LineDraft[] {
  const listed = new Set(lines.filter((l) => !isWaiting(l)).map((l) => l.key));
  return lines.reduce((all, row) => {
    const found = isWaiting(row) ? answers.get(askedAs(row)) : undefined;
    if (!found) return all;
    const { item } = found;
    // (The others that wait have their own turn.)
    const now = item == null ? all
      : withItem(all, item, inStock.has(item.id), false);
    // In the list before this "Next": a scan goes there, as always.
    const before = now.filter((l) => listed.has(l.key));
    const fresh = item != null
      ? withTheirPrice(itemLine(item, row.sentBack, inStock.has(item.id)), now)
      : isPlain(row) ? withKnown(newLine(found, row.sentBack), before)
        : newLine(found, row.sentBack);
    // Received and sent back, a new item is one: what is said about it
    // there comes first, then what was typed here.
    const said = now.find((l) => isNew(l) && l.code === found.code);
    const part: NewItemPart = {
      name: said?.name || row.name || fresh.name,
      departmentId: said?.departmentId ?? row.departmentId ?? fresh.departmentId,
      price: said?.price || row.price || fresh.price,
    };
    const line = inPlaceOf({
      ...row,
      // Typed off the paper, it may have been the vendor's number.
      scanned: row.lookUp === "scan" ? otherWay(row.code, fresh.code) : "",
    }, fresh);
    const isIt = (l: LineDraft) => l.sentBack === row.sentBack && (
      item != null ? l.itemId === item.id : isNew(l) && l.code === fresh.code);
    const had = (isPlain(row) ? scanGoesOn(before.filter(isIt)) : undefined)
      ?? now.find((l) => isIt(l) && saysTheSame(l, line));
    const out = had ? onto(now, had, line)
      : now.map((l) => (l.key === row.key ? line : l));
    return item != null ? out : patchNewItem(out, fresh.code, part);
  }, lines);
}

// ── Saved lines ──────────────────────────────────────────────

type SavedLine = InvoiceDetail["lines"][number];

function bookOf(line: Pick<
  SavedLine, "item_cost" | "item_price" | "item_case_size" | "item_case_cost"
  | "item_case_discount" | "item_margin_goal" | "item_price_group_id"
  | "item_price_group_name" | "item_pack_of_item_id" | "item_pack_units"
>): Book {
  return {
    cost: line.item_cost ?? 0, price: line.item_price,
    caseSize: line.item_case_size ?? 0, caseCost: line.item_case_cost ?? 0,
    caseDiscount: line.item_case_discount ?? 0, goal: line.item_margin_goal,
    groupId: line.item_price_group_id, groupName: line.item_price_group_name,
    packOf: line.item_pack_of_item_id,
    packUnits: line.item_pack_of_item_id == null ? 1 : line.item_pack_units ?? 1,
  };
}

/** A saved line back into the boxes. (Half a cent of slack: the server
 *  rounds half to even.) */
export function lineFromDetail(line: SavedLine): LineDraft {
  const worked = line.quantity * Math.round((line.unit_cost - line.discount) * 100);
  const derived = Math.abs(Math.round(line.line_total * 100) - worked) <= 0.5;
  const size = line.units_per_case ?? line.item_case_size;
  return {
    ...blank(),
    itemId: line.item_id,
    code: line.item_id != null ? line.item_pos_code : line.new_code,
    name: line.item_id != null ? line.item_name : line.description,
    storeUse: line.store_use,
    departmentId: line.new_department_id,
    price: line.new_price ?? 0,
    unit: line.buy_unit,
    caseSize: size != null && size > 1 ? String(size) : line.units_per_case ? "1" : "",
    quantity: String(line.quantity),
    cost: derived ? line.unit_cost
      : line.line_total / line.quantity + line.discount,
    discount: line.discount,
    typed: line.line_total === 0 && line.unit_cost === 0 ? false
      : derived ? "cost" : "total",
    sentBack: line.is_return,
    book: bookOf(line),
    counted: line.in_stock,
  };
}

/** All of them. Two prices saved for one price group (it was made one
 *  since): the last one, as at Verify (`put_prices`). */
export function linesFromDetail(saved: SavedLine[]): LineDraft[] {
  const lines = saved.map(lineFromDetail);
  return lines.reduce((all, l) => (
    l.price > 0 ? say(all, l, { price: l.price }) : all), lines);
}

export function lineBody(line: LineDraft): InvoiceLineWrite {
  const size = num(line.caseSize);
  const fresh = isNew(line);
  // Goods sent back, or in the stock already, say no price.
  const priced = fresh ? line.price > 0 : isPriced(line);
  return {
    item_id: line.itemId,
    description: line.itemId == null ? line.name.trim() : "",
    new_code: line.itemId == null ? line.code : "",
    new_department_id: fresh ? line.departmentId : null,
    new_price: priced ? line.price : null,
    buy_unit: line.unit,
    units_per_case: line.unit === "case" && size >= 1 ? size : null,
    is_return: line.sentBack,
    store_use: isStoreUse(line),
    quantity: num(line.quantity),
    unit_cost: cents(line.cost),
    discount: cents(line.discount),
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
    && used.every((l) => l.sentBack || (isCharge(l) && !l.storeUse))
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
    if (line.sentBack === back && cents(paidFor(line)) === off) {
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
