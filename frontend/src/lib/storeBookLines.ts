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
/** What a person says for a department: a line of its own in the In or
 *  the Out column, made by the server on save if the store has none of
 *  that name (`department_line.place_departments`). */
export const IN = "in";
export const OUT = "out";

/** The departments nobody has said In, Out or "Don't show" for. */
export function waitingDepartments(data: StoreBookAccounts) {
  return data.departments.filter((d) => d.is_active && d.waiting);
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

/** The section the store's own lines sit in (Services/lines.py). */
export const OWN_SECTION = "store_lines";

/** Every line of the sheet by key, named the way a person reads it:
 *  a built-in line whose own name says little ("Purchases")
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

/** The sign a department starts with on a line: the register reports
 *  money paid out as a minus amount, so a line in Out subtracts it
 *  (`department_line.place_department`). */
export function usualEffect(data: StoreBookAccounts, line: string): 1 | -1 {
  return line === OUT
    || data.lines.find((l) => l.key === line)?.column === "tenders" ? -1 : 1;
}

/** What a person sees for a department's place: In, Out, or NONE for
 *  one with no line of its own (goods counted in Taxable / Non tax
 *  included). */
export function sideOf(data: StoreBookAccounts, line: string): string {
  if (!isLine(line)) return NONE;
  return usualEffect(data, line) === -1 ? OUT : IN;
}

// ── Ready-made lines (owner, 2026-12-22) ─────────────────────

export const STARTER_LEVELS: {
  key: StarterLevel; label: MessageKey; hint: MessageKey;
}[] = [
  { key: "basic", label: "readyLines.level.basic", hint: "readyLines.levelHint.basic" },
  { key: "more", label: "readyLines.level.more", hint: "readyLines.levelHint.more" },
  { key: "advanced", label: "readyLines.level.advanced", hint: "readyLines.levelHint.advanced" },
];
