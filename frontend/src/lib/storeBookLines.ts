import type {
  StoreBookLineCategory, StoreBookLineColumn, StoreBookLineSource,
} from "../api/storebook";
import type { MessageKey } from "../i18n";

// The Daily book's lines as accounts (phase 3 of the owner's retail
// engine, 2026-12-10): the columns a store's own line may sit in, the
// categories and the places a figure comes from. Labels are keys,
// said with `t()` during render.

const CODE_MAX = 30;

/** Every column, also Deposit & balance and Hidden (P&L only), which
 *  have no built-in line. */
export const LINE_COLUMNS: { key: StoreBookLineColumn; label: MessageKey }[] = [
  { key: "sales", label: "sb.col.sales" },
  { key: "tenders", label: "sb.col.tenders" },
  { key: "deposit", label: "sb.col.deposit" },
  { key: "hidden", label: "sb.col.hidden" },
];

export const LINE_CATEGORIES: { key: StoreBookLineCategory; label: MessageKey }[] = [
  { key: "revenue", label: "coa.cat.revenue" },
  { key: "liability", label: "coa.cat.liability" },
  { key: "asset", label: "coa.cat.asset" },
  { key: "expense", label: "coa.cat.expense" },
  { key: "cogs", label: "coa.cat.cogs" },
  { key: "tender", label: "coa.cat.tender" },
  { key: "equity", label: "coa.cat.equity" },
];

/** A new line's category until somebody picks one (the server's
 *  `COLUMN_CATEGORY`). */
export const COLUMN_CATEGORY: Record<StoreBookLineColumn, StoreBookLineCategory> = {
  sales: "revenue", tenders: "tender", deposit: "asset", hidden: "revenue",
};

export const LINE_SOURCES: { key: StoreBookLineSource; label: MessageKey }[] = [
  { key: "entry", label: "coa.src.entry" },
  { key: "formula", label: "coa.src.formula" },
  { key: "carry", label: "coa.src.carry" },
];

/** "Lotto payout" → "LOTTO_PAYOUT": the code the server makes from a
 *  name (`formulas.code_from`). */
export function codeFromName(name: string): string {
  let code = name.toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  if (!code) code = "LINE";
  if (!/^[A-Z]/.test(code)) code = `L_${code}`;
  return code.slice(0, CODE_MAX);
}
