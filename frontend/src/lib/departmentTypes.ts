// A department's type, as the person sees it (Account → Departments,
// the Modisoft department import, the chart of accounts). The list is
// the superadmin's (`/dayclose/department-types`, owner 2026-12-10:
// one list for every retail store, each type with its rules), grouped
// under the superadmin's groups (owner 2026-12-14: "superadmin khud
// group bana aur badal sake"). The groups are the answers to the
// department form's one question, "What is this department?" (owner
// 2026-12-23); the type inside one comes from the department's name.
import type { DepartmentTypeGroup, DepartmentTypeInfo } from "../api/dayclose";
import { t, type MessageKey } from "../i18n";

// The starting groups, in English and Spanish while the superadmin keeps
// the name they started with. A group the superadmin made or renamed
// shows its own name, untranslated, like every name a person typed.
const SEED_GROUPS: Record<string, {
  name: string; label: MessageKey; example: string; exampleLabel: MessageKey;
}> = {
  merchandise: {
    name: "Store sales", label: "dept.group.merchandise",
    example: "Food, drinks, tobacco, car wash", exampleLabel: "dept.groupEx.merchandise",
  },
  fuel: {
    name: "Gas", label: "dept.group.fuel",
    example: "Gas and diesel", exampleLabel: "dept.groupEx.fuel",
  },
  lottery: {
    name: "Lottery or Lotto sold", label: "dept.group.lottery",
    example: "Scratch and Lotto tickets", exampleLabel: "dept.groupEx.lottery",
  },
  lottery_paid: {
    name: "Lottery or Lotto prizes paid", label: "dept.group.lottery_paid",
    example: "You paid a winner", exampleLabel: "dept.groupEx.lottery_paid",
  },
  services: {
    name: "Money for others", label: "dept.group.services",
    example: "Money orders, money transfers, bills", exampleLabel: "dept.groupEx.services",
  },
  fees: {
    name: "Fees we keep", label: "dept.group.fees",
    example: "Money order fee, check fee, ATM", exampleLabel: "dept.groupEx.fees",
  },
};

/** A group's name in the person's language. Call during render. */
export function groupName(group: Pick<DepartmentTypeGroup, "key" | "name">): string {
  const seed = SEED_GROUPS[group.key];
  return seed && group.name === seed.name ? t(seed.label) : group.name;
}

/** What belongs under a group, in a few words ("" = not said). */
export function groupExample(group: Pick<DepartmentTypeGroup, "key" | "example">): string {
  const seed = SEED_GROUPS[group.key];
  return seed && group.example === seed.example ? t(seed.exampleLabel) : group.example;
}

/** The answer a department's type belongs to, null for a type that is
 *  gone (or while the list loads). */
export function groupOfType(
  key: string, types: DepartmentTypeInfo[] = [], groups: DepartmentTypeGroup[] = [],
): DepartmentTypeGroup | null {
  const wanted = types.find((x) => x.key === key)?.group_key;
  return groups.find((g) => g.key === wanted) ?? null;
}

// The starting types every store has, in English and Spanish while the
// superadmin keeps the name they started with (`SEED_NAME`). A type the
// superadmin made or renamed shows its own name, untranslated, like
// every name a person typed.
const SEED: Record<string, { name: string; label: MessageKey }> = {
  merchandise: { name: "Merchandise", label: "dept.type.merchandise" },
  fuel: { name: "Fuel", label: "dept.type.fuel" },
  lottery_sell: { name: "Lottery sales", label: "dept.type.lottery_sell" },
  lottery_cash: { name: "Lottery cashed", label: "dept.type.lottery_cash" },
  lotto_sell: { name: "Lotto sales", label: "dept.type.lotto_sell" },
  lotto_cash: { name: "Lotto cashed", label: "dept.type.lotto_cash" },
  money_order: { name: "Money order", label: "dept.type.money_order" },
  money_order_fee: { name: "Money order fee", label: "dept.type.money_order_fee" },
  money_transfer: { name: "Money transfer", label: "dept.type.money_transfer" },
  money_transfer_fee: { name: "Money transfer fee", label: "dept.type.money_transfer_fee" },
  check_cash_fee: { name: "Check cashing fee", label: "dept.type.check_cash_fee" },
  service: { name: "Other service", label: "dept.type.service" },
  misc: { name: "Misc", label: "dept.type.misc" },
  other_money: { name: "Bills and other money", label: "dept.type.other_money" },
  commission_sale: { name: "Commission sales", label: "dept.type.commission_sale" },
};

/** A type's name in the person's language. Call during render. */
export function typeName(key: string, types?: DepartmentTypeInfo[]): string {
  const row = types?.find((x) => x.key === key);
  const seed = SEED[key];
  if (seed && (!row || row.name === seed.name)) return t(seed.label);
  return row?.name ?? key;
}

/** The types in the superadmin's group order. Empty groups are left
 *  out unless `keepEmpty` (the superadmin's own list shows them). */
export function groupedTypes(
  types: DepartmentTypeInfo[],
  groups: DepartmentTypeGroup[],
  { keepEmpty = false }: { keepEmpty?: boolean } = {},
): { group: DepartmentTypeGroup; types: DepartmentTypeInfo[] }[] {
  const all = groups.map((group) => ({
    group, types: types.filter((x) => x.group_key === group.key),
  }));
  return keepEmpty ? all : all.filter((g) => g.types.length > 0);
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
