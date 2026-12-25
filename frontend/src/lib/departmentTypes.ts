// A department's type, as the person sees it (Setup → Departments,
// the Modisoft department import, the chart of accounts). The owner,
// 2026-12-23: a person picks one of FIVE, Merchandise, Lottery,
// Service, Fuel, Misc (Other Income). They are the
// groups of `/dayclose/department-types` (one list for every retail
// store); the rows inside a group are the rules behind it (a money
// order is owed, its fee is income), which the server works out from
// the name, the "Negative department" tick and the commission; their
// own names are never shown.
import type { DepartmentTypeGroup, DepartmentTypeInfo } from "../api/dayclose";
import { t, type MessageKey } from "../i18n";

/** The types whose sales are not all the store's: they open the
 *  commission box. */
export const LOTTERY = "lottery";
export const SERVICE = "services";
/** Opens the Taxable / Non taxable box. */
export const MERCHANDISE_GROUP = "merchandise";

// The words in English and Spanish. A row whose stored words are others
// shows them as they are.
const SEED_GROUPS: Record<string, {
  name: string; label: MessageKey; example: string; words: MessageKey;
}> = {
  merchandise: {
    name: "Merchandise", label: "dept.group.merchandise",
    example: "Beer, cigarettes, snacks, car wash", words: "dept.groupEx.merchandise",
  },
  lottery: {
    name: "Lottery", label: "dept.group.lottery",
    example: "Scratch-offs and Lotto, sold or paid out", words: "dept.groupEx.lottery",
  },
  services: {
    name: "Service", label: "dept.group.services",
    example: "Money orders, money transfers, check cashing and their fees",
    words: "dept.groupEx.services",
  },
  fuel: {
    name: "Fuel", label: "dept.group.fuel",
    example: "Gas and diesel", words: "dept.groupEx.fuel",
  },
  misc: {
    name: "Misc (Other Income)", label: "dept.group.misc",
    example: "Coupons, bottle deposits, store supplies, donations",
    words: "dept.groupEx.misc",
  },
};

/** A type's name in the person's language. Call during render. */
export function groupName(group: Pick<DepartmentTypeGroup, "key" | "name">): string {
  const seed = SEED_GROUPS[group.key];
  return seed && group.name === seed.name ? t(seed.label) : group.name;
}

/** What belongs under it, in a few words. Call during render. */
export function groupExample(
  group: Pick<DepartmentTypeGroup, "key" | "example">,
): string {
  const seed = SEED_GROUPS[group.key];
  return seed && group.example === seed.example ? t(seed.words) : group.example;
}

/** The type's name by its key, "" for one that is gone. */
export function groupNameOf(
  key: string, groups: DepartmentTypeGroup[] = [],
): string {
  const group = groups.find((g) => g.key === key);
  return group ? groupName(group) : "";
}

/** The type a department's rule row sits in, by name. */
export function groupOfType(
  type: string,
  list: { types: DepartmentTypeInfo[]; groups: DepartmentTypeGroup[] } | undefined,
): string {
  const row = list?.types.find((x) => x.key === type);
  return row ? groupNameOf(row.group_key, list?.groups) : "";
}

/** A stored rate (a fraction, 0.0825) as the percent a person types
 *  and reads ("8.25"): up to four decimals, no trailing zeros. */
export function ratePercentText(rate: number): string {
  return String(Number((rate * 100).toFixed(4)));
}

/** The typed percent as a stored fraction; null when the box is empty,
 *  NaN when it isn't a rate from 0 to 100. */
export function parseRatePercent(text: string): number | null {
  const s = text.trim().replace(/%$/, "").trim();
  if (s === "") return null;
  if (!/^\d{1,3}(\.\d{1,4})?$|^\.\d{1,4}$/.test(s)) return Number.NaN;
  const pct = Number(s);
  if (!(pct >= 0 && pct <= 100)) return Number.NaN;
  return Number((pct / 100).toFixed(6));
}

/** "Taxable · 8.25%", "Taxable" with no percent said, "Non taxable". */
export function taxText(d: { is_taxable: boolean | null; tax_rate: number | null }): string {
  if (!d.is_taxable) return t("dept.nonTaxable");
  return d.tax_rate != null
    ? t("dept.taxableAt", { rate: ratePercentText(d.tax_rate) }) : t("dept.taxable");
}
