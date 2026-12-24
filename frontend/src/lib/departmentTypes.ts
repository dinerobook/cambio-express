// A department's type, as the person sees it (Account → Departments,
// the Modisoft department import, the chart of accounts). The owner,
// 2026-12-23: a person picks one of FIVE, Merchandise, Lottery,
// Service, Fuel, Misc (Other Income). They are the
// groups of `/dayclose/department-types` (one list for every retail
// store); the rows inside a group are the rules behind it (a money
// order is owed, its fee is income), which the server works out from
// the name, the "Negative department" tick and the commission. A rule
// row's own name shows only on the ready-made lines.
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

// The starting rule rows, in English and Spanish while the superadmin
// keeps the name they started with. A type the
// superadmin made or renamed shows its own name, untranslated, like
// every name a person typed.
const SEED: Record<string, { name: string; label: MessageKey }> = {
  merchandise: { name: "Merchandise", label: "dept.type.merchandise" },
  fuel: { name: "Fuel", label: "dept.type.fuel" },
  lottery_sell: { name: "Lottery Sales", label: "dept.type.lottery_sell" },
  lottery_cash: { name: "Lottery Paid Out", label: "dept.type.lottery_cash" },
  lotto_sell: { name: "Lotto Sales", label: "dept.type.lotto_sell" },
  lotto_cash: { name: "Lotto Paid Out", label: "dept.type.lotto_cash" },
  money_order: { name: "Money order", label: "dept.type.money_order" },
  money_order_fee: { name: "Money order fee", label: "dept.type.money_order_fee" },
  money_transfer: { name: "Money transfer", label: "dept.type.money_transfer" },
  money_transfer_fee: { name: "Money transfer fee", label: "dept.type.money_transfer_fee" },
  check_cash_fee: { name: "Check cashing fee", label: "dept.type.check_cash_fee" },
  service: { name: "Other service", label: "dept.type.service" },
  misc: { name: "Misc", label: "dept.type.misc" },
  other_money: { name: "Bills and other money", label: "dept.type.other_money" },
  commission_sale: { name: "Commission sales", label: "dept.type.commission_sale" },
  money_paid_out: { name: "Money paid out for others", label: "dept.type.money_paid_out" },
};

/** A rule row's name in the person's language. Call during render. */
export function typeName(key: string, types?: Pick<DepartmentTypeInfo, "key" | "name">[]): string {
  const row = types?.find((x) => x.key === key);
  const seed = SEED[key];
  if (seed && (!row || row.name === seed.name)) return t(seed.label);
  return row?.name ?? key;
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
