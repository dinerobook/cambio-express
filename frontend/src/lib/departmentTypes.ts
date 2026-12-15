// A department's type, as the person sees it (Account → Departments,
// the Modisoft department import, the chart of accounts). The list is
// the superadmin's (`/dayclose/department-types`, owner 2026-12-10:
// one list for every retail store, each type with its rules), grouped
// under the superadmin's groups (owner 2026-12-14: "superadmin khud
// group bana aur badal sake"). The five starting groups are Modisoft's;
// their `key` matches the import's `type_group`.
import type { DepartmentTypeGroup, DepartmentTypeInfo } from "../api/dayclose";
import { t, type MessageKey } from "../i18n";

// The starting groups, in English and Spanish while the superadmin keeps
// the name they started with. A group the superadmin made or renamed
// shows its own name, untranslated, like every name a person typed.
const SEED_GROUPS: Record<string, { name: string; label: MessageKey }> = {
  merchandise: { name: "Merchandise", label: "dept.group.merchandise" },
  fuel: { name: "Fuel", label: "dept.group.fuel" },
  lottery: { name: "Lottery", label: "dept.group.lottery" },
  services: { name: "Services", label: "dept.group.services" },
  misc: { name: "Misc", label: "dept.group.misc" },
};

/** A group's name in the person's language. Call during render. */
export function groupName(group: Pick<DepartmentTypeGroup, "key" | "name">): string {
  const seed = SEED_GROUPS[group.key];
  return seed && group.name === seed.name ? t(seed.label) : group.name;
}

// The starting types every store has, in English and Spanish while the
// superadmin keeps the name they started with (`SEED_NAME`). A type the
// superadmin made or renamed shows its own name, untranslated, like
// every name a person typed.
const SEED: Record<string, { name: string; label: MessageKey; hint: MessageKey }> = {
  merchandise: { name: "Merchandise", label: "dept.type.merchandise", hint: "dept.typeHint.merchandise" },
  fuel: { name: "Fuel", label: "dept.type.fuel", hint: "dept.typeHint.fuel" },
  lottery_sell: { name: "Lottery sales", label: "dept.type.lottery_sell", hint: "dept.typeHint.lottery_sell" },
  lottery_cash: { name: "Lottery cashed", label: "dept.type.lottery_cash", hint: "dept.typeHint.lottery_cash" },
  lotto_sell: { name: "Lotto sales", label: "dept.type.lotto_sell", hint: "dept.typeHint.lotto_sell" },
  lotto_cash: { name: "Lotto cashed", label: "dept.type.lotto_cash", hint: "dept.typeHint.lotto_cash" },
  money_order: { name: "Money order", label: "dept.type.money_order", hint: "dept.typeHint.money_order" },
  money_order_fee: { name: "Money order fee", label: "dept.type.money_order_fee", hint: "dept.typeHint.money_order_fee" },
  money_transfer: { name: "Money transfer", label: "dept.type.money_transfer", hint: "dept.typeHint.money_transfer" },
  money_transfer_fee: { name: "Money transfer fee", label: "dept.type.money_transfer_fee", hint: "dept.typeHint.money_transfer_fee" },
  check_cash_fee: { name: "Check cashing fee", label: "dept.type.check_cash_fee", hint: "dept.typeHint.check_cash_fee" },
  service: { name: "Other service", label: "dept.type.service", hint: "dept.typeHint.service" },
  misc: { name: "Misc", label: "dept.type.misc", hint: "dept.typeHint.misc" },
};

/** A type's name in the person's language. Call during render. */
export function typeName(key: string, types?: DepartmentTypeInfo[]): string {
  const row = types?.find((x) => x.key === key);
  const seed = SEED[key];
  if (seed && (!row || row.name === seed.name)) return t(seed.label);
  return row?.name ?? key;
}

/** One line under the picker: what a department of this type holds
 *  (starting types only; a type the superadmin made has none). */
export function typeHint(key: string): string | undefined {
  const seed = SEED[key];
  return seed ? t(seed.hint) : undefined;
}

/** The types in the superadmin's group order. Empty groups are left
 *  out unless `keepEmpty` (the superadmin's own list shows them). With
 *  `only`, just that group, or every group when it holds no type (a
 *  Modisoft group the superadmin removed). */
export function groupedTypes(
  types: DepartmentTypeInfo[],
  groups: DepartmentTypeGroup[],
  { only, keepEmpty = false }: { only?: string; keepEmpty?: boolean } = {},
): { group: DepartmentTypeGroup; types: DepartmentTypeInfo[] }[] {
  const all = groups.map((group) => ({
    group, types: types.filter((x) => x.group_key === group.key),
  }));
  const narrowed = only ? all.filter((g) => g.group.key === only && g.types.length) : [];
  const shown = narrowed.length ? narrowed : all;
  return keepEmpty ? shown : shown.filter((g) => g.types.length > 0);
}

/** A stored rate (a fraction, 0.0825) as the percent a person types
 *  and reads ("8.25"): up to four decimals, no trailing zeros. */
export function ratePercentText(rate: number): string {
  return String(Number((rate * 100).toFixed(4)));
}
