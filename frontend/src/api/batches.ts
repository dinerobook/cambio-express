// Batches API hooks. Backed by /api/v2/batches.
//
// One read-side endpoint today: list-all-for-store with sort
// + precomputed transfers_total + variance + transfer_count.
// Write-side (create / edit / link transfers) stays on the
// legacy Flask path.

import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import type { components } from "./openapi";
import { getCurrentIdentity } from "../lib/auth";
import { canDo } from "../lib/access";
import { formatShortDate, weekdayNameLong } from "../lib/datetime";
import type { PillTone } from "../components/ui";
import { t, type MessageKey } from "../i18n";

/** Batch status → Pill tone (UI-STANDARDS §3). Statuses are
 *  BatchForm's list; unknown values fall back to neutral. */
export const BATCH_STATUS_TONES: Record<string, PillTone> = {
  Pending:  "warning",
  Cleared:  "success",
  Returned: "negative",
  Held:     "info",
};

/** The statuses a batch can have. Stored and sent in English; shown
 *  through ``batchStatusLabel`` (UI-STANDARDS §10). */
export const BATCH_STATUSES = ["Pending", "Cleared", "Returned", "Held"] as const;

const BATCH_STATUS_KEYS: Record<(typeof BATCH_STATUSES)[number], MessageKey> = {
  Pending: "batch.statusPending",
  Cleared: "batch.statusCleared",
  Returned: "batch.statusReturned",
  Held: "batch.statusHeld",
};

/** A stored batch status in the person's language; an unknown value
 *  is shown as stored. */
export function batchStatusLabel(value: string | null | undefined): string {
  if (!value) return "—";
  return Object.hasOwn(BATCH_STATUS_KEYS, value)
    ? t(BATCH_STATUS_KEYS[value as keyof typeof BATCH_STATUS_KEYS])
    : value;
}

/** One batch with its server-computed totals. `variance` is
 *  `ach_amount - expected_ach`; `expected_ach` is the linked sends
 *  less the debit card credit from the company's previous batch
 *  (Transfers INVARIANTS "Debit card sends"). */
export type BatchRow = components["schemas"]["BatchRow"];

export type BatchListResponse = components["schemas"]["BatchListResponse"];

export type BatchSort =
  | "ach_date" | "company" | "batch_ref" | "ach_amount" | "status" | "";
export type BatchDir = "asc" | "desc";

export interface BatchWriteBody {
  ach_date: string;
  company: string;
  batch_ref: string;
  ach_amount: number;
  transfer_dates?: string;
  status?: string;
  reconciled?: boolean;
  notes?: string;
  /** The person says it is a second pull (see ``PullHasBatch``). */
  another_pull?: boolean;
}

export function useBatch(batchId: number | undefined) {
  const identity = getCurrentIdentity();
  return useQuery<{ batch: BatchRow }>({
    enabled:
      Number.isFinite(batchId) &&
      identity?.store_id != null,
    queryKey: ["batches", "detail", identity?.store_id, batchId],
    queryFn: () => api<{ batch: BatchRow }>(`/api/v2/batches/${batchId}`),
  });
}

/** The 409 a new or changed batch gets when the company's pull of those days
 *  already has one: the person says whether it is another pull. */
export interface PullHasBatch {
  code: "pull_has_batch";
  batch_id: number;
  batch_ref: string;
  ach_date: string;
  ach_amount: number;
}

export function pullHasBatch(body: unknown): PullHasBatch | null {
  const detail = (body as { detail?: { code?: unknown } } | null)?.detail;
  return detail?.code === "pull_has_batch" ? (detail as PullHasBatch) : null;
}

export async function createBatch(
  body: BatchWriteBody,
): Promise<{ batch: BatchRow }> {
  return api<{ batch: BatchRow }>(
    "/api/v2/batches",
    { method: "POST", json: body },
  );
}

export async function updateBatch(
  batchId: number, body: BatchWriteBody,
): Promise<{ batch: BatchRow }> {
  return api<{ batch: BatchRow }>(
    `/api/v2/batches/${batchId}`,
    { method: "PUT", json: body },
  );
}

export type BatchLinkedTransferRow = components["schemas"]["BatchLinkedTransferRow"];

export interface BatchListQuery {
  sort?: BatchSort; direction?: BatchDir; page?: number; perPage?: number;
  /** The company, the reference, the status or the notes. */
  q?: string;
}

/** One page of the ACH batches list — the request the list page and
 *  its CSV export both make. */
export function fetchBatchesPage({
  sort = "", direction = "desc", page = 1, perPage = 50, q = "",
}: BatchListQuery = {}): Promise<BatchListResponse> {
  const params = new URLSearchParams();
  if (sort) params.set("sort", sort);
  params.set("direction", direction);
  if (q) params.set("q", q);
  params.set("page", String(page));
  params.set("per_page", String(perPage));
  return api<BatchListResponse>(`/api/v2/batches?${params.toString()}`);
}

export function useBatches(query: BatchListQuery = {}) {
  const identity = getCurrentIdentity();
  const enabled = identity?.store_id != null;
  const { sort = "", direction = "desc", page = 1, perPage = 50, q = "" } = query;
  return useQuery<BatchListResponse>({
    enabled,
    queryKey: ["batches", "list", identity?.store_id, sort, direction, page, perPage, q],
    queryFn: () => fetchBatchesPage(query),
    placeholderData: (prev) => prev,
  });
}

// ── ACH auto-reconcile (Batches CLAUDE.md, owner 2026-12-14) ──
// Each company's ACH calendar, set once; DineroBook works out each
// pull from the daily book, finds it in the bank and reconciles it.
// `ach_auto_reconcile` is permanent (on for every store), so the
// reads always answer `enabled: true`.

export type AchSchedule = components["schemas"]["AchSchedule"];
export type AchSetup = components["schemas"]["AchSetupResponse"];
export type AchScheduleBody = components["schemas"]["AchScheduleRequest"];
export type AchPullRow = components["schemas"]["AchPullRow"];
export type AchPulls = components["schemas"]["AchPullsResponse"];
export type AchPullDetail = components["schemas"]["AchPullDetailResponse"];
export type AchDayState = components["schemas"]["AchDayState"];
export type AchDayStates = components["schemas"]["AchDayStatesResponse"];
export type AchStatus = AchPullRow["status"];
export type AchStream = AchSchedule["stream"];

/** Pull status → Pill tone (UI-STANDARDS §3): on the books = accent,
 *  a person decides = warning, missing = negative, not due = neutral. */
export const ACH_STATUS_TONES: Record<AchStatus, PillTone> = {
  reconciled: "accent",
  accepted: "accent",
  review: "warning",
  changed: "warning",
  not_seen: "negative",
  waiting: "neutral",
  by_hand: "accent",
};

const ACH_STATUS_KEYS: Record<AchStatus, MessageKey> = {
  reconciled: "ach.statusReconciled",
  accepted: "ach.statusAccepted",
  review: "ach.statusReview",
  changed: "ach.statusChanged",
  not_seen: "ach.statusNotSeen",
  waiting: "ach.statusWaiting",
  by_hand: "ach.statusByHand",
};

export function achStatusLabel(status: AchStatus): string {
  return t(ACH_STATUS_KEYS[status]);
}

const ACH_STREAM_KEYS: Record<AchStream, MessageKey> = {
  transfers: "ach.streamTransfers",
  money_orders: "ach.streamMoneyOrders",
};

export function achStreamLabel(stream: AchStream): string {
  return t(ACH_STREAM_KEYS[stream]);
}

export const ACH_PART_KEYS: Record<string, MessageKey> = {
  sends: "ach.partSends",
  tax: "ach.partTax",
  fees: "ach.partFees",
  commission: "ach.partCommission",
  debit_card: "ach.partDebitCard",
  payouts: "ach.partPayouts",
  bill_payment: "ach.partBillPayment",
  top_up: "ach.partTopUp",
  recharge: "ach.partRecharge",
  mo_amount: "ach.partMoAmount",
  mo_fees: "ach.partMoFees",
  mo_charge: "ach.partMoCharge",
};

/** A daily book figure's name; an unknown key is shown as sent. */
export function achPartLabel(key: string): string {
  return Object.hasOwn(ACH_PART_KEYS, key) ? t(ACH_PART_KEYS[key]) : key;
}

const ACH_KEY = ["batches", "ach"] as const;

/** `enabled` false skips the read (a page that shows ACH only to
 *  someone with `batches.read`). */
export function useAchSetup(enabled = true) {
  const identity = getCurrentIdentity();
  return useQuery<AchSetup>({
    enabled: enabled && identity?.store_id != null,
    queryKey: [...ACH_KEY, "setup", identity?.store_id],
    queryFn: () => api<AchSetup>("/api/v2/batches/ach/setup"),
  });
}

export function useAchPull(scheduleId: number | null, scheduledOn: string | null) {
  const identity = getCurrentIdentity();
  return useQuery<AchPullDetail>({
    enabled: identity?.store_id != null && scheduleId != null && !!scheduledOn,
    queryKey: [...ACH_KEY, "pull", identity?.store_id, scheduleId, scheduledOn],
    queryFn: () => api<AchPullDetail>(
      `/api/v2/batches/ach/pull?schedule_id=${scheduleId}&scheduled_on=${scheduledOn}`),
  });
}

/** The daily book's pill: each company's pull that takes `day`.
 *  Reading only; `enabled` false skips the request (no batches.read). */
export function useAchDay(day: string | undefined, enabled: boolean) {
  const identity = getCurrentIdentity();
  return useQuery<AchDayStates>({
    enabled: enabled && identity?.store_id != null && !!day,
    queryKey: [...ACH_KEY, "day", identity?.store_id, day],
    queryFn: () => api<AchDayStates>(`/api/v2/batches/ach/day?day=${day}`),
  });
}

export function saveAchSchedule(
  scheduleId: number | null, body: AchScheduleBody,
): Promise<{ schedule: AchSchedule }> {
  return api<{ schedule: AchSchedule }>(
    scheduleId == null ? "/api/v2/batches/ach/schedules"
      : `/api/v2/batches/ach/schedules/${scheduleId}`,
    { method: scheduleId == null ? "POST" : "PUT", json: body },
  );
}

export function deleteAchSchedule(scheduleId: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/batches/ach/schedules/${scheduleId}`,
    { method: "DELETE" });
}

export function runAch(): Promise<components["schemas"]["AchRunResponse"]> {
  return api("/api/v2/batches/ach/run", { method: "POST" });
}

export function acceptAchPull(body: {
  schedule_id: number; scheduled_on: string; bank_transaction_id: number; note?: string;
  /** The P&L line an off amount goes on ("" = not P&L money). */
  pl_slug?: string;
}): Promise<components["schemas"]["AchPullResponse"]> {
  return api<components["schemas"]["AchPullResponse"]>("/api/v2/batches/ach/pull/accept",
    { method: "POST", json: body });
}

export function unmatchAchPull(body: {
  schedule_id: number; scheduled_on: string;
}): Promise<{ pull: AchPullRow }> {
  return api<{ pull: AchPullRow }>("/api/v2/batches/ach/pull/unmatch",
    { method: "POST", json: body });
}

/** The sales days a pull took, said by a person; none = it did not
 *  run. Answers the pull that has them now. */
export function changeAchDays(
  body: components["schemas"]["AchPullDaysRequest"],
): Promise<components["schemas"]["AchPullResponse"]> {
  return api<components["schemas"]["AchPullResponse"]>("/api/v2/batches/ach/pull/days",
    { method: "PUT", json: body });
}

/** "Dec 23 to Dec 28": a pull's sales days, first to last. */
export function achDaysLabel(days: string[]): string {
  if (days.length === 0) return "—";
  const first = formatShortDate(days[0]);
  return days.length === 1
    ? first
    : t("ach.daysRange", { first, last: formatShortDate(days[days.length - 1]) });
}

/** A sales day the company does not take ("-" in `pull_days`). */
export const ACH_NOT_PULLED = "-";

/** "Thu, Fri → Mon · Sat, Sun → Tue": the calendar in one line. */
export function scheduleSummary(pullDays: string): string {
  const groups = new Map<string, number[]>();
  for (let i = 0; i < 7; i += 1) {
    const c = pullDays[i];
    if (!c || c === ACH_NOT_PULLED) continue;
    groups.set(c, [...(groups.get(c) ?? []), i]);
  }
  return [...groups.entries()]
    .map(([pull, days]) => `${days.map((d) => weekdayNameLong(d)).join(", ")} → ${weekdayNameLong(Number(pull))}`)
    .join(" · ");
}

/** The day's pulls for the daily book pill (AchDayPill), fetched
 *  once for the whole Services box; empty when the switch is off. */
export function useAchDayStates(day: string | undefined, enabled: boolean): AchDayState[] {
  const q = useAchDay(day, enabled && canDo("batches.read"));
  return q.data?.enabled ? q.data.states : [];
}
