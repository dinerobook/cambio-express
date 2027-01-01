import type { DashboardPLMonth, DashboardSummary, TransferDay } from "../../api/dashboard";
import { t, tn } from "../../i18n";
import { canAccess } from "../../lib/access";
import type { RingPart } from "../RingChart";

const COLORS = 5;

/** What each company sent since `from`, for the ring. Colours are given
 *  out over all 30 days in the store's own order of companies, so a
 *  company keeps its colour when the period changes. Past five, the
 *  smallest are one grey "Other". */
export function companyParts(
  days: TransferDay[], companies: string[], from: string, other: string,
): RingPart[] {
  const sum = (rows: TransferDay[]) => rows.reduce((total, d) => total + d.total, 0);
  const of = (name: string) => days.filter((d) => d.company === name);
  const place = (name: string) => {
    const at = companies.indexOf(name);
    return at < 0 ? companies.length : at;
  };
  const named = [...new Set(days.map((d) => d.company))].filter((name) => name && sum(of(name)) > 0);
  const own = [...named].sort((a, b) => sum(of(b)) - sum(of(a))).slice(0, COLORS)
    .sort((a, b) => place(a) - place(b) || a.localeCompare(b));
  const since = (rows: TransferDay[]) => sum(rows.filter((d) => d.date >= from));
  return [
    ...own.map((name, i) => ({
      label: name, value: since(of(name)), series: (i + 1) as RingPart["series"],
    })),
    { label: other, value: since(days.filter((d) => !own.includes(d.company))), series: 0 as const },
  ].filter((p) => p.value > 0);
}

/** What can wait for this person, each with the page it opens; `n` is
 *  how many wait now. Empty when none of it is theirs to do. */
export function todoOf(d: DashboardSummary) {
  const { pending_ach: ach, today_report_entered: book } = d.kpis;
  const rows: [number | null | undefined, string, string][] = [
    [d.to_reconcile, "/bank-transactions", tn("dash.todoBank", d.to_reconcile ?? 0)],
    [ach, "/batches", tn("dash.todoAch", ach ?? 0)],
    [book === null ? null : Number(!book), `/daily/edit?date=${d.today}`, t("dash.todoBook")],
    [d.purchases?.open_count, "/purchase-invoices?tab=not_paid",
      tn("dash.todoInvoices", d.purchases?.open_count ?? 0)],
  ];
  return rows.flatMap(([n, to, words]) => (n != null && canAccess(to) ? [{ n, to, words }] : []));
}

/** Nothing entered is not a profit of zero. */
export const isEmptyMonth = (pl: DashboardPLMonth) =>
  pl.days_entered === 0 && pl.total_income === 0 && pl.total_expenses === 0;
