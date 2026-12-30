import type { ExpenseSection, PaidBy } from "../api/expenses";
import { t, type MessageKey } from "../i18n";
import { canDo } from "./access";

/** The four kinds every Retail store has: their names are ours, so they
 *  are read in the person's language. */
const BUILT_IN: Record<string, MessageKey> = {
  goods: "exp.kind.goods", fuel: "exp.kind.fuel",
  lottery: "exp.kind.lottery", bank_charges: "exp.kind.bank_charges",
};

/** What an expense or other income is for: the store's own word, or the
 *  built-in kind's. */
export function expenseName(slug: string, name: string): string {
  return Object.hasOwn(BUILT_IN, slug) ? t(BUILT_IN[slug]) : name || t("exp.kind.none");
}

export const SECTIONS: ExpenseSection[] = ["expense", "income"];

/** The four answers, and their words. */
export const HOW_PAID: { value: PaidBy; label: MessageKey }[] = [
  { value: "check", label: "exp.how.check" },
  { value: "bank", label: "exp.how.bank" },
  { value: "card", label: "exp.how.card" },
  { value: "cash", label: "exp.how.cash" },
];

/** How it was paid. One typed before anybody was asked shows a dash. */
export function howPaid(by: PaidBy | null): string {
  const said = HOW_PAID.find((h) => h.value === by);
  return said ? t(said.label) : "—";
}

/** The Chart of accounts' tab with a shop's own expense names. */
export const EXPENSE_CATEGORIES = "/account/chart-of-accounts?tab=categories";

/** That tab is for whoever holds one of its boxes (the page has other
 *  tabs, with boxes of their own). */
export function canNameExpenses(): boolean {
  return canDo("expense_categories.update") || canDo("expense_categories.delete");
}
