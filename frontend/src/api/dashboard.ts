// Dashboard summary client. Hits /api/v2/dashboard/summary: one
// shape for everybody, each card null for someone who lacks its box
// or whose store has its module off.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import type { components } from "./openapi";

type Schemas = components["schemas"];

export type DashboardSummary = Schemas["DashboardSummaryResponse"];
export type DashboardKpis = Schemas["DashboardKpis"];
export type CompanyStat = Schemas["CompanyStat"];
export type DashboardTransferRow = Schemas["DashboardTransferRow"];
export type DashboardBatchRow = Schemas["DashboardBatchRow"];
export type DashboardBankAccount = Schemas["DashboardBankAccount"];
export type DashboardPLMonth = Schemas["DashboardPLMonth"];
export type HourlyBlock = Schemas["HourlyBlock"];
export type SalesBlock = Schemas["SalesBlock"];
export type PurchasesBlock = Schemas["PurchasesBlock"];
export type RegisterActivityBlock = Schemas["RegisterActivityBlock"];
export type ReceiptRow = Schemas["ReceiptRow"];
export type TransfersRollup = Schemas["TransfersRollup"];
export type ClockedInRow = Schemas["ClockedInRow"];
export type TodayTransferRow = Schemas["TodayTransferRow"];
export type TransferDay = Schemas["TransferDay"];
export type DashboardCards = Schemas["DashboardCards"];
export type DashboardCardKey = DashboardCards["show"][number];
export type ProfitMonth = Schemas["ProfitMonth"];

const SUMMARY_KEY = ["dashboard", "summary"];

/** An answer with no card in it: a server from before the one
 *  Dashboard (a deploy half done, a revert) leaves keys out. */
export const NO_CARDS: Omit<DashboardSummary, "view" | "today" | "modules"> = {
  pl_month: null, retail_pl_month: null, sales: null, store_sales: null, top_departments: null,
  register: null, recent_receipts: null, purchases: null, clocked_in: null,
  stripe_accounts: null, transfers_rollup: null,
  transfer_days: null, to_reconcile: null,
  kpis: {
    total_transfers: null, today_transfers: null, pending_ach: null,
    today_report_entered: null,
  },
  company_stats: null, recent_transfers: null, recent_batches: null,
  today_transfers: null, totals: null,
  cards: { show: [], hide: [] },
};

export function useDashboardSummary() {
  // Platform logins (superadmin, staff, support) have no
  // store_id on their JWT — /api/v2/dashboard/summary 400s for them.
  // The Dashboard route component <Navigate>s them
  // away, but the hook still mounts before that branch returns, so
  // we gate the fetch here too. Belt-and-suspenders against the
  // Rules of Hooks ordering.
  const identity = getCurrentIdentity();
  const enabled =
    identity != null
    && !["superadmin", "staff"].includes(identity.role);
  return useQuery<DashboardSummary>({
    enabled,
    queryKey: SUMMARY_KEY,
    // Every page's save moves a figure here: read it fresh each visit.
    staleTime: 0,
    queryFn: async () => ({
      ...NO_CARDS,
      ...await api<DashboardSummary>("/api/v2/dashboard/summary?one=1"),
    }),
  });
}

/** The finished months beside a profit card's figure. Each is a whole
 *  P&L on the server, so only a card on the page asks. */
export function useProfitMonths(statement: "monthly" | "retail") {
  return useQuery({
    queryKey: ["dashboard", "profit-months", statement],
    queryFn: () => api<Schemas["ProfitMonthsResponse"]>(
      `/api/v2/dashboard/profit-months?statement=${statement}`,
    ),
  });
}

/** The person's own choice of cards: on the page at once, back as it
 *  was when the save is refused. Saves go one after the other, so the
 *  last choice is the one kept. */
export function useSaveDashboardCards() {
  const qc = useQueryClient();
  return useMutation({
    scope: { id: "dashboard-cards" },
    mutationFn: (cards: DashboardCards) => api<DashboardCards>(
      "/api/v2/dashboard/cards", { method: "PUT", json: cards },
    ),
    onMutate: async (cards) => {
      await qc.cancelQueries({ queryKey: SUMMARY_KEY });
      qc.setQueryData<DashboardSummary>(SUMMARY_KEY, (d) => d && { ...d, cards });
    },
    onError: () => qc.invalidateQueries({ queryKey: SUMMARY_KEY }),
  });
}
