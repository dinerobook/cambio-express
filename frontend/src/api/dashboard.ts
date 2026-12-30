// Dashboard summary client. Hits /api/v2/dashboard/summary: one
// shape for everybody, each card null for someone who lacks its box
// or whose store has its module off.

import { useQuery } from "@tanstack/react-query";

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

/** An answer with no card in it: a server from before the one
 *  Dashboard (a deploy half done, a revert) leaves keys out. */
export const NO_CARDS: Omit<DashboardSummary, "view" | "today" | "modules"> = {
  pl_month: null, retail_pl_month: null, sales: null, store_sales: null, top_departments: null,
  register: null, recent_receipts: null, purchases: null, clocked_in: null,
  stripe_accounts: null, transfers_rollup: null,
  kpis: {
    total_transfers: null, today_transfers: null, pending_ach: null,
    today_report_entered: null,
  },
  company_stats: null, recent_transfers: null, recent_batches: null,
  today_transfers: null, totals: null,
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
    queryKey: ["dashboard", "summary"],
    // Every page's save moves a figure here: read it fresh each visit.
    staleTime: 0,
    queryFn: async () => ({
      ...NO_CARDS,
      ...await api<DashboardSummary>("/api/v2/dashboard/summary?one=1"),
    }),
  });
}
