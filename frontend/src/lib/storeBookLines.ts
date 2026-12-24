import {
  storeBookLabel, type StarterLevel, type StoreBookAccounts,
  type StoreBookLineCategory, type StoreBookLineColumn,
  type StoreBookLineSource,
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

// ── Lines by name, for a picker ──────────────────────────────

/** Not a line: the sales stay in the register's tax report split. */
export const MERCHANDISE = "merchandise";
/** On no line of the sheet. */
export const NONE = "none";
/** The department form's two other answers: what the type says, and a
 *  line the person names now (DayClose `BookLineChoice`). */
export const LINE_TYPE = "type";
export const LINE_NEW = "new";

/** The departments on no line because nobody chose one; "No line"
 *  picked by a person over what the type says is an answer. */
export function withoutLine(data: StoreBookAccounts) {
  return data.departments.filter(
    (d) => d.is_active && d.line === NONE && d.is_default,
  );
}

/** What the register puts on a line today: the departments on it (their
 *  discounts and refunds too), and whether its own totals do. */
export function fedBy(data: StoreBookAccounts, line: string) {
  return {
    departments: data.departments.filter((d) => d.is_active
      && [d.line, d.discount_line, d.refund_line].includes(line)).map((d) => d.name),
    totals: data.fixed.some((f) => f.line === line),
  };
}

export function isLine(line: string): boolean {
  return line !== MERCHANDISE && line !== NONE;
}

export type LineGroup = {
  label: string;
  lines: { key: string; label: string; hidden: boolean }[];
};

// The section the store's own lines sit in (Services/lines.py).
const OWN_SECTION = "store_lines";

/** Every line of the sheet by key, named the way a person reads it:
 *  a built-in line whose own name says little ("Amount", "Purchases")
 *  carries its section's name; the store's own line is its name. */
export function lineNaming(data: StoreBookAccounts): Map<string, string> {
  const names = new Map<string, string>();
  for (const column of data.layout) {
    for (const section of column.sections) {
      const sectionName = storeBookLabel(section.key, section.label);
      for (const field of section.fields) {
        const name = storeBookLabel(field.key, field.label);
        let label = name;
        if (section.key === OWN_SECTION) {
          label = name;
        } else if (section.fields.length === 1) {
          if (sectionName.length > name.length) label = sectionName;
        } else if (!name.toLowerCase().startsWith(sectionName.toLowerCase())) {
          label = `${sectionName} · ${name}`;
        }
        names.set(field.key, label);
      }
    }
  }
  return names;
}

/** The lines a department may be put on, grouped by column. A hidden
 *  line is marked: a row offers it only while it is that row's choice. */
export function lineGroups(
  data: StoreBookAccounts, names: Map<string, string>,
): LineGroup[] {
  const targets = new Set(data.targets);
  const hidden = new Set(data.lines.filter((l) => l.hidden).map((l) => l.key));
  const groups: LineGroup[] = [];
  for (const column of data.layout) {
    const lines: LineGroup["lines"] = [];
    for (const section of column.sections) {
      for (const field of section.fields) {
        if (!targets.has(field.key)) continue;
        lines.push({
          key: field.key,
          label: names.get(field.key) ?? field.label,
          hidden: hidden.has(field.key),
        });
      }
    }
    if (lines.length > 0) {
      groups.push({
        label: storeBookLabel(column.column, column.label, "column"),
        lines,
      });
    }
  }
  return groups;
}

/** The line a department's type puts it on today, null when there is
 *  none yet: the type's built-in place, else the store's own line for
 *  it (a payout line first for a department that pays money out). Same
 *  rule as the server's `accounts.default_target`. */
export function typePlace(
  data: StoreBookAccounts, type: string, builtIn: string | null,
  negative: boolean,
): string | null {
  if (builtIn) return builtIn;
  const own = data.lines.filter((l) => l.type_key === type);
  const line = (negative ? own.find((l) => l.type_payout) : undefined)
    ?? own.find((l) => !l.type_payout);
  return line?.key ?? null;
}

/** The sign a department starts with on a line: the register reports
 *  money paid out as a minus amount, so a line in Out subtracts it
 *  (`department_line.place_department`). */
export function usualEffect(data: StoreBookAccounts, line: string): 1 | -1 {
  return data.lines.find((l) => l.key === line)?.column === "tenders" ? -1 : 1;
}

// ── Ready-made lines (owner, 2026-12-22) ─────────────────────

export const STARTER_LEVELS: {
  key: StarterLevel; label: MessageKey; hint: MessageKey;
}[] = [
  { key: "basic", label: "readyLines.level.basic", hint: "readyLines.levelHint.basic" },
  { key: "more", label: "readyLines.level.more", hint: "readyLines.levelHint.more" },
  { key: "advanced", label: "readyLines.level.advanced", hint: "readyLines.levelHint.advanced" },
];

export type Way = "in" | "out" | null;

/** Which way a line's money goes: the Daily book's own two columns;
 *  null for a line in neither (Deposit & balance, P&L only). */
export function wayOfLine(data: StoreBookAccounts, line: string): Way {
  if (line === MERCHANDISE) return "in";
  const column = data.lines.find((l) => l.key === line)?.column;
  return column === "sales" ? "in" : column === "tenders" ? "out" : null;
}
