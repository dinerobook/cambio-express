import { storeBookLabel, type StarterLevel, type StoreBookAccounts } from "../api/storebook";
import type { MessageKey } from "../i18n";

// The Daily book's lines by name, where a department's money goes, and
// the levels of the superadmin's ready-made lines. Labels are keys,
// said with `t()` during render.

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
 *  (`department_line.place_departments`). */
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

export const STARTER_LEVELS: { key: StarterLevel; label: MessageKey }[] = [
  { key: "basic", label: "starterLine.level.basic" },
  { key: "more", label: "starterLine.level.more" },
  { key: "advanced", label: "starterLine.level.advanced" },
];
