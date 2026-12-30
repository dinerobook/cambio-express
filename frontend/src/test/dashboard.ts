import type { DashboardSummary } from "../api/dashboard";

/** A Dashboard answer with none of the cards; a test adds its own. */
export function dashboard(cards: Partial<DashboardSummary> = {}): DashboardSummary {
  return {
    view: "day", today: "2026-11-26", modules: ["module_money_services"],
    pl_month: null, sales: null, store_sales: null, top_departments: null,
    register: null, recent_receipts: [], purchases: null, clocked_in: null,
    stripe_accounts: null, transfers_rollup: null,
    kpis: {
      total_transfers: null, today_transfers: null, pending_ach: null,
      today_report_entered: null,
    },
    company_stats: null, recent_transfers: null, recent_batches: null,
    today_transfers: null, totals: null,
    ...cards,
  };
}
