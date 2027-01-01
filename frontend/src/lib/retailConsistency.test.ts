import { describe, expect, it } from "vitest";

import { en } from "../i18n/en";
import { es } from "../i18n/es";
import type { MessageKey } from "../i18n";

// Retail does each thing one way on every page (owner, 2026-12-28:
// "pure retail k module mein consistency nahi ha ... kahi per barcode
// kahi per upc kahi per scan code"). The table is UI-STANDARDS §7b
// "Retail — one way on every page"; a failure here names the file or
// the words, the fix is in that table.

const sources = import.meta.glob(
  ["../routes/*.tsx", "../components/*.tsx", "!../**/*.test.tsx"],
  { query: "?raw", import: "default", eager: true },
) as Record<string, string>;

/** Every screen of Retail, with Departments and Chart of accounts. */
const RETAIL_PAGES = [
  "PriceBook", "ItemPage", "ItemListPage", "CountStock", "ModisoftImportModal",
  "PurchaseInvoices", "PurchaseInvoiceForm", "Transactions", "TransactionItems",
  "TransactionDetail", "ItemMovement", "Departments", "StoreBookAccounts",
  "StoreBookMonth", "StoreBookDay", "StoreBookExpenses", "FuelDay", "FuelInvoices", "FuelPayments",
  "FuelGrades", "RetailPL", "SuperadminProducts", "SuperadminStarterLines",
];
const RETAIL_PARTS = [
  "AddItemModal", "AddPaymentType", "CashierNamesModal", "CountBoxes", "DayLinks", "DefaultDepartmentsModal", "DepartmentAnswerFields", "DepartmentImportModal",
  "DepartmentModal", "DepartmentPicker", "DepartmentTaxFields", "DepartmentsManager",
  "DepartmentsToAnswer", "ExpenseCategories", "ExpenseForm", "FindItem", "FuelTabs",
  "InvoiceBar", "InvoiceLine", "InvoiceLines", "InvoiceNewItem", "InvoiceQuantity", "InvoiceRemove",
  "InvoiceScan", "InvoiceScanned", "InvoiceSums", "InvoiceTicks", "InvoiceView", "ItemForm", "ItemFormCards", "ItemLists", "ItemPicker",
  "ItemPurchases", "ItemStockCard", "MarginInput", "NumberFitsModal", "PayVendor", "PaymentFields", "PickOrAdd",
  "PriceBookForms", "PriceChecksTab", "Receipt", "ReceiptPanel", "RegisterFigure",
  "RegisterRangeField",
  "RetailPLFigureForm", "ScanBox", "StockTab", "StoreBookLines", "StoreBookMonthStepper",
  "StoreBookPaymentTypes", "StoreBookSetupSteps", "StoreBookTabs", "TimezoneFirst", "TransactionsHeader",
  "VendorInvoiceMatch",
];
/** Named like one of them, and shows no words. */
const NOT_A_SCREEN = ["../components/InvoiceIcons.tsx"];
const files: [string, string][] = [
  ...RETAIL_PAGES.map((n) => `../routes/${n}.tsx`),
  ...RETAIL_PARTS.map((n) => `../components/${n}.tsx`),
].map((path) => [path, sources[path]]);

const isKey = (k: string): k is MessageKey => k in en;

/** The keys in a piece of source: t("a.b"), and any other "a.b" that is one. */
const keysIn = (src: string) =>
  [...src.matchAll(/"([a-zA-Z]+(?:\.[A-Za-z0-9_]+)+)"/g)].map((m) => m[1]).filter(isKey);

/** The names only Retail's words have, for a key a screen builds. */
const PREFIX = /^(pb|starterLine|dept|deptImport|item|itemList|inv|invForm|bought|count|stock|checks|move|posTx|posItems|coa|pay|sb|sbDay|sbMonth|sbLines|fuel|rpl|exp|expCat|find|prod|vendorPaid)\./;
const words = [...new Set([
  ...files.flatMap(([, src]) => keysIn(src ?? "")),
  ...(Object.keys(en) as MessageKey[]).filter((k) => PREFIX.test(k)),
])];

/** `key: words` of every one of Retail's words that is wrong. */
const wrong = (bad: (english: string, spanish: string, key: string) => boolean) =>
  words.filter((k) => bad(en[k], es[k], k)).map((k) => `${k}: ${en[k]} | ${es[k]}`);

/** The words of the keys that stand in `pattern`'s matches. */
function inMarkup(pattern: RegExp, bad: (english: string, spanish: string, key: string) => boolean) {
  let seen = 0;
  const out = files.flatMap(([path, src]) =>
    [...src.matchAll(pattern)].flatMap((m) => keysIn(m[0]))
      .filter((k) => { seen += 1; return bad(en[k], es[k], k); })
      .map((k) => `${path} ${k}: ${en[k]} | ${es[k]}`));
  // A pattern that finds nothing at all guards nothing.
  expect(seen).toBeGreaterThan(0);
  return out;
}

describe("Retail — one way on every page", () => {
  it("knows its screens", () => {
    expect(files.filter(([, src]) => !src).map(([path]) => path)).toEqual([]);
    // A new page or part of these names is one of them.
    const like = /\/(PriceBook|Item|Purchase|Invoice|Fuel|StoreBook|Expense|RetailPL|Transaction|Department|CountStock|Stock)[A-Za-z]*\.tsx$/;
    const known = new Set(files.map(([path]) => path));
    expect(Object.keys(sources).filter((p) => like.test(p) && !known.has(p))).toEqual(NOT_A_SCREEN);
  });

  it("calls the number UPC", () => {
    expect(wrong((e, s) => /scan ?code|bar ?code|\bPLU\b/i.test(e)
      || /c[oó]digos? de (barras?|escaneo)/i.test(s))).toEqual([]);
    // Nor "code" alone, where the words are about an item: what a page
    // says of one, and what the server answers about one.
    const ITEMS = /^(pb|item|itemList|inv|invForm|bought|count|stock|checks|move|find|prod)\.|^srv\.(item|product|pack)/;
    const about = (Object.keys(en) as MessageKey[]).filter((k) => ITEMS.test(k));
    expect(about.filter((k) => k.startsWith("srv.")).length).toBeGreaterThan(3);
    // "{code}" is where the number itself goes, not a word.
    const said = (text: string) => text.replace(/\{\w+\}/g, "");
    expect(about.filter((k) => /\bcodes?\b/i.test(said(en[k])) || /c[oó]digos?\b/i.test(said(es[k])))
      .map((k) => `${k}: ${en[k]} | ${es[k]}`)).toEqual([]);
  });

  it("calls each figure of an item by one name", () => {
    // What one costs, what the vendor bills for a case, what comes off,
    // the line, and what the customer pays (owner, 2026-12-29: "naming
    // convention sahi rakho"). What a transaction sold at is the
    // register's: "Sold at".
    const ITEMS = /^(pb|item|itemList|inv|invForm|bought|count|stock|checks|find|posItems)\./;
    expect(wrong((e, _s, k) => ITEMS.test(k)
      && /\b(cost of one|one costs|you charge|your profit|selling price)\b/i.test(e)))
      .toEqual([]);
    // A label is never "Price", "Cost" or "Margin" alone. A charge on an
    // invoice has a cost and nothing else; "Total" is the whole invoice's.
    expect(wrong((e, _s, k) => ITEMS.test(k) && k !== "invForm.cost" && k !== "inv.colTotal"
      && /^(price|cost|margin|total|sells at)$/i.test(e))).toEqual([]);
  });

  it("writes “quantity” out", () => {
    expect(wrong((e, s) => /\bqty\b/i.test(e) || /\bcant\./i.test(s))).toEqual([]);
  });

  it("adds with “+ Add ...”", () => {
    expect(wrong((e, s) => e.startsWith("+")
      && !(e.startsWith("+ Add ") && s.startsWith("+ Agregar ")))).toEqual([]);
  });

  it("titles the popup and its button with the same words", () => {
    // "fuel.inv.add" opens what "fuel.inv.addTitle" names; it may say
    // where too ("Add line to In").
    expect(words.filter((k) => isKey(`${k}Title`) && en[k].startsWith("+")).filter((k) => {
      const title = `${k}Title` as MessageKey;
      return !en[title].startsWith(en[k].slice(2)) || !es[title].startsWith(es[k].slice(2));
    })).toEqual([]);
    // Every "+ Add x" has its "Add x".
    const said = new Set<string>(words.map((k) => en[k]));
    expect(wrong((e) => /^\+ Add [^{]*$/.test(e) && !said.has(e.slice(2)))
      // These two put a line in the list, and open nothing.
      .filter((w) => !/^invForm\.add(Charge|StoreUse):/.test(w))).toEqual([]);
    expect(inMarkup(/<(?:PageHeader|Modal)\b[\s\S]{0,300}?\btitle=\{[^}]*\}/g,
      (e) => /^(New|Create|Record) |^Add an? /.test(e))).toEqual([]);
  });

  it("hides no “add” among a picker's choices, and asks for a choice in one word", () => {
    expect(inMarkup(/<option[^>]*>\s*\{[^}]*\}/g, (e) => e.startsWith("+"))).toEqual([]);
    // A filter starts with "All"; a department's own sales line is the
    // one list whose empty choice is an answer.
    const NOTHING_PICKED = ["common.selectPlaceholder", "pb.all", "coa.apart.inSales"];
    expect(inMarkup(/<option\s+value=""[^>]*>[\s\S]*?<\/option>/g,
      (_e, _s, key) => !NOTHING_PICKED.includes(key))).toEqual([]);
  });

  it("gives every page the same width", () => {
    expect(files.filter(([, src]) => /<PageShell[^>]*maxWidth/.test(src)).map(([p]) => p)).toEqual([]);
  });

  it("steps through days and months with the same two arrows", () => {
    const steppers = files.flatMap(([path, src]) =>
      [...src.matchAll(/<PeriodStepper\b[\s\S]*?>\r?\n/g)].map((m) => [path, m[0]]));
    expect(steppers.length).toBeGreaterThan(2);
    expect(steppers.filter(([, tag]) => !tag.includes('variant="chevrons"')).map(([path]) => path))
      .toEqual([]);
  });

  it("puts no (i) into a title by hand", () => {
    expect(files.filter(([, src]) =>
      /title=\{\s*\(?\s*<>[\s\S]{0,200}?<InfoTip/.test(src)
      || /const \w*[tT]itle = \(?\s*<>[\s\S]{0,200}?<InfoTip/.test(src)
      || /navWord\([^)]*\)\}\s*<InfoTip/.test(src)).map(([p]) => p)).toEqual([]);
  });

  it("counts on a tab through the kit, not in its name", () => {
    const tab = (k: string) => /\.tabs?\./.test(k);
    expect(words.filter(tab).length).toBeGreaterThan(3);
    expect(wrong((e, _s, k) => tab(k) && /\{(count|n)\}/.test(e))).toEqual([]);
  });

  it("says in the search box what it looks through", () => {
    const hint = (k: string) => /searchPlaceholder$/.test(k);
    expect(words.filter(hint).length).toBeGreaterThan(5);
    expect(wrong((e, s, k) => hint(k) && (/^Search|…$|\.$/.test(e) || /^Buscar|…$|\.$/.test(s)))).toEqual([]);
    // The box itself is always labelled.
    expect(files.filter(([, src]) => /type="search"[^>]*aria-label/.test(src)).map(([p]) => p)).toEqual([]);
  });

  it("ends no empty list's title with a full stop", () => {
    expect(inMarkup(/(?:emptyTitle|<EmptyState\s+title)=\{[^}]*\}/g,
      (e, s) => /\.$/.test(e) || /\.$/.test(s))).toEqual([]);
  });

  it("marks what is needed with the star alone", () => {
    expect(wrong((e, s) => /\(optional\)/i.test(e) || /\(opcional\)/i.test(s))).toEqual([]);
  });

  it("writes a column's name out", () => {
    expect(inMarkup(/header: t\("[^"]+"\)/g, (e, s, k) => k !== "dept.colPos"
      && (/#|\bno\.?$|\bQty\b/i.test(e) || /#|N\.º|Cant\./.test(s)))).toEqual([]);
  });
});
