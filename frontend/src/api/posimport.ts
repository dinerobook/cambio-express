import { useQuery } from "@tanstack/react-query";

import { api, ApiError, apiErrorMessage } from "../lib/api";
import type { components } from "./openapi";
import { t, type MessageKey } from "../i18n";

// A ticket's kind pill. A kind the SPA does not list shows as sent.
const KIND_PILLS: Record<string, MessageKey> = {
  refund: "posTx.kind.refund",
  void: "posTx.kind.void",
  financial: "posTx.kind.financial",
  other: "posTx.kind.other",
};
export function ticketKindLabel(kind: string): string {
  return Object.hasOwn(KIND_PILLS, kind) ? t(KIND_PILLS[kind]) : kind;
}

// What a non-sale register event was (``detail_type``), as Passport
// names it. An unknown type shows as sent.
const DETAIL_LABELS: Record<string, MessageKey> = {
  NoSale: "posTx.detail.noSale",
  open: "posTx.detail.open",
  close: "posTx.detail.close",
};
export function eventDetailLabel(detailType: string): string {
  return Object.hasOwn(DETAIL_LABELS, detailType)
    ? t(DETAIL_LABELS[detailType]) : detailType;
}

// A tender's name on a receipt, from Passport's TenderCode. An unknown
// code shows as sent.
const TENDER_LABELS: Record<string, MessageKey> = {
  cash: "posTx.tender.cash",
  creditCards: "posTx.tender.creditCards",
  debitCards: "posTx.tender.debitCards",
  outsideCredit: "posTx.tender.outsideCredit",
  outsideDebit: "posTx.tender.outsideDebit",
  outsideMobileCredit: "posTx.tender.outsideMobileCredit",
  outsideMobileDebit: "posTx.tender.outsideMobileDebit",
  houseCharges: "posTx.tender.houseCharges",
  loyaltyOffer: "posTx.tender.loyaltyOffer",
  check: "posTx.tender.check",
};
export function tenderLabel(
  code: string,
  { brand = "", program = "" }: { brand?: string; program?: string } = {},
): string {
  // A loyaltyOffer is a payment the store funds: the reward of the
  // ticket's loyalty program ("Loyalty reward (Cartzie)").
  if (code === "loyaltyOffer" && program) {
    return t("posTx.tender.loyaltyReward", { program: programName(program) });
  }
  const name = Object.hasOwn(TENDER_LABELS, code) ? t(TENDER_LABELS[code]) : code;
  // A card names its brand: "Credit card · AMEX".
  return brand ? t("posTx.tender.withBrand", { tender: name, brand }) : name;
}

/** A loyalty program as the register spells it ("CARTZIE",
 *  "CHEVRON REWARDS"), in plain capitals: "Cartzie", "Chevron
 *  Rewards". A name with its own small letters stays as sent. */
export function programName(name: string): string {
  const trimmed = name.trim();
  if (trimmed !== trimmed.toUpperCase()) return trimmed;
  return trimmed.toLowerCase().replace(/(^|\s)\S/g, (c) => c.toUpperCase());
}

// Why a line sold for less (or more): Passport's PromotionReason /
// PriceOverrideReason, in plain words. An unknown reason shows as sent.
const REASON_LABELS: Record<string, MessageKey> = {
  managerPromotion: "posTx.reason.managerPromotion",
  loyaltyDiscount: "posTx.reason.loyaltyDiscount",
  combinationOffer: "posTx.reason.combinationOffer",
};
export function promotionReasonLabel(reason: string): string {
  return reason
    .split(",")
    .map((r) => r.trim())
    .filter(Boolean)
    .map((r) => (Object.hasOwn(REASON_LABELS, r) ? t(REASON_LABELS[r]) : r))
    .join(", ");
}

/** "Noel (#91)" once the store named the number, else "#91"; "—"
 *  when the register sent none. */
export function cashierLabel(id: string, name: string): string {
  if (!id) return "—";
  return name ? t("posTx.cashierNamed", { name, id }) : `#${id}`;
}

// ── Register computers (Account → Devices) ──────────────────
// Typed straight off the FastAPI OpenAPI spec (CLAUDE.md standard).
type AgentKeyListResponse = components["schemas"]["AgentKeyListResponse"];
export type AgentKeyRow = components["schemas"]["AgentKeyRow"];
export type AgentPairing = components["schemas"]["AgentPairingResponse"];

export function useAgentKeys(enabled = true) {
  return useQuery<AgentKeyListResponse>({
    enabled,
    queryKey: ["posimport", "agent-keys"],
    queryFn: () => api<AgentKeyListResponse>("/api/v2/posimport/agent-keys"),
  });
}

/** A one-time connect code for DineroBook Manager on a store PC
 * (10 minutes, one use): the person there scans it, nobody types a
 * name or a password. */
export async function createAgentPairing(): Promise<AgentPairing> {
  return api<AgentPairing>("/api/v2/posimport/agent-pairing", { method: "POST" });
}

export async function revokeAgentKey(
  id: number,
): Promise<AgentKeyListResponse> {
  return api<AgentKeyListResponse>(
    `/api/v2/posimport/agent-keys/${id}/revoke`, { method: "POST" },
  );
}

// ── Price-book warm start (P2-3) ─────────────────────────────

export type PriceBookHarvest =
  components["schemas"]["PriceBookHarvestResponse"];
export type PriceBookSeedResult =
  components["schemas"]["PriceBookSeedResponse"];

export async function previewPriceBookSeed(): Promise<PriceBookHarvest> {
  return api<PriceBookHarvest>("/api/v2/posimport/pricebook/preview");
}

export async function commitPriceBookSeed(): Promise<PriceBookSeedResult> {
  return api<PriceBookSeedResult>("/api/v2/posimport/pricebook/commit", {
    method: "POST",
  });
}

// The longest ranges the register's lists read: Transactions and its
// Items view (transactions.py MAX_RANGE_DAYS), Item movement (a
// year). The pages check a range against them before asking.
export const TRANSACTIONS_MAX_DAYS = 92;
export const ITEM_MOVEMENT_MAX_DAYS = 366;

/** What a register list says when it cannot load: the server's own
 *  reason when it refused the request (a 422 names what is wrong with
 *  it), else the page's "Could not load …". */
export function listErrorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError && error.status === 422
    ? apiErrorMessage(error, fallback)
    : fallback;
}

// ── Item movement (G-2) ──────────────────────────────────────

export type ItemMovement =
  components["schemas"]["ItemMovementResponse"];

export interface ItemMovementQuery {
  start: string; end: string; q: string; page: number; perPage?: number;
}

/** One page of item movement — the request the page and its CSV
 *  export both make. */
export function fetchItemMovementPage(params: ItemMovementQuery): Promise<ItemMovement> {
  const p = new URLSearchParams({
    start: params.start, end: params.end,
    page: String(params.page),
    per_page: String(params.perPage ?? 50),
  });
  if (params.q) p.set("q", params.q);
  return api<ItemMovement>(`/api/v2/posimport/item-movement?${p.toString()}`);
}

/** `enabled` false holds the request (a range the page refused). */
export function useItemMovement(params: ItemMovementQuery, enabled = true) {
  return useQuery<ItemMovement>({
    enabled: enabled && Boolean(params.start && params.end),
    queryKey: ["posimport", "item-movement", params],
    placeholderData: (prev) => prev,
    queryFn: () => fetchItemMovementPage(params),
  });
}

// ── Transactions (G-6) ──────────────────────────────────────

export type PosTransactionRow = components["schemas"]["PosTransactionRow"];
export type PosTransactionDetail =
  components["schemas"]["PosTransactionDetail"];
export type PosCashierRow = components["schemas"]["PosCashierRow"];
type PosCashierListResponse = components["schemas"]["PosCashierListResponse"];

type PosTransactionListResponse =
  components["schemas"]["PosTransactionListResponse"];
type PosTransactionDetailResponse =
  components["schemas"]["PosTransactionDetailResponse"];

export interface PosTransactionQuery {
  start: string;
  end: string;
  q?: string;
  kind?: string;
  registerId?: string;
  voidedOnly?: boolean;
  page?: number;
  perPage?: number;
}

function posTransactionsQs(params: PosTransactionQuery): string {
  const qs = new URLSearchParams({
    start: params.start,
    end: params.end,
    page: String(params.page ?? 1),
    per_page: String(params.perPage ?? 50),
  });
  if (params.q) qs.set("q", params.q);
  if (params.kind) qs.set("kind", params.kind);
  if (params.registerId) qs.set("register_id", params.registerId);
  if (params.voidedOnly) qs.set("voided_only", "true");
  return qs.toString();
}

/** One page of POS transactions — the request the page and its CSV
 *  export both make. */
export function fetchPosTransactionsPage(
  params: PosTransactionQuery,
): Promise<PosTransactionListResponse> {
  return api<PosTransactionListResponse>(
    `/api/v2/posimport/transactions?${posTransactionsQs(params)}`,
  );
}

/** `enabled` false holds the request (a range the page refused). */
export function useTransactions(params: PosTransactionQuery, enabled = true) {
  const qs = posTransactionsQs(params);
  return useQuery<PosTransactionListResponse>({
    // Both dates must be present or the server 422s on the range.
    enabled: enabled && params.start.length === 10 && params.end.length === 10,
    queryKey: ["posimport", "transactions", qs],
    queryFn: () => fetchPosTransactionsPage(params),
    placeholderData: (prev) => prev,
  });
}

export function useTransaction(id: number | null) {
  return useQuery<PosTransactionDetailResponse>({
    enabled: id != null && id > 0,
    queryKey: ["posimport", "transaction", id],
    queryFn: () => api<PosTransactionDetailResponse>(
      `/api/v2/posimport/transactions/${id}`,
    ),
  });
}

// ── Cashier names ───────────────────────────────────────────

export const CASHIERS_KEY = ["posimport", "cashiers"] as const;

export function useCashiers(enabled = true) {
  return useQuery<PosCashierListResponse>({
    enabled,
    queryKey: CASHIERS_KEY,
    queryFn: () => api<PosCashierListResponse>("/api/v2/posimport/cashiers"),
  });
}

/** Name the register's cashier numbers; a blank name forgets one. */
export function saveCashierNames(
  cashiers: Array<{ cashier_id: string; name: string }>,
): Promise<PosCashierListResponse> {
  return api<PosCashierListResponse>("/api/v2/posimport/cashiers", {
    method: "PUT", json: { cashiers },
  });
}

// ── Items view: every line sold ─────────────────────────────

export type PosLineRow = components["schemas"]["PosLineRow"];
type PosLineListResponse = components["schemas"]["PosLineListResponse"];

export interface PosLineQuery {
  start: string;
  end: string;
  q?: string;
  department?: string;
  show?: string;
  sort?: string;
  dir?: string;
  page?: number;
  perPage?: number;
}

function posLinesQs(params: PosLineQuery): string {
  const qs = new URLSearchParams({
    start: params.start,
    end: params.end,
    page: String(params.page ?? 1),
    per_page: String(params.perPage ?? 50),
  });
  if (params.q) qs.set("q", params.q);
  if (params.department) qs.set("department", params.department);
  if (params.show) qs.set("show", params.show);
  if (params.sort) qs.set("sort", params.sort);
  if (params.dir) qs.set("dir", params.dir);
  return qs.toString();
}

/** One page of item lines — the request the Items view and its CSV
 *  export both make. */
export function fetchPosLinesPage(params: PosLineQuery): Promise<PosLineListResponse> {
  return api<PosLineListResponse>(
    `/api/v2/posimport/transaction-lines?${posLinesQs(params)}`,
  );
}

/** `enabled` false holds the request (a range the page refused). */
export function useTransactionLines(params: PosLineQuery, enabled = true) {
  const qs = posLinesQs(params);
  return useQuery<PosLineListResponse>({
    enabled: enabled && params.start.length === 10 && params.end.length === 10,
    queryKey: ["posimport", "transaction-lines", qs],
    queryFn: () => fetchPosLinesPage(params),
    placeholderData: (prev) => prev,
  });
}
