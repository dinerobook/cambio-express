// Bank-sync API hooks. Backed by /api/v2/bank/{transactions,accounts,rules}.
//
// Read-only for SPA-29 — connect/disconnect/sync flows still
// live on the legacy Flask /bank routes (Stripe Financial
// Connections session needs Stripe.js to drive the modal).

import { useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { t, type MessageKey } from "../i18n";
import { api, ApiError } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import type { components } from "./openapi";

export type BankAccountRow = components["schemas"]["BankAccountRow"];

export type BankRuleRow = components["schemas"]["BankRuleRow"];

export interface BankTransactionRow {
  id: number;
  posted_at: string;
  description: string;
  amount_cents: number;
  amount: number;
  currency: string;
  status: string;
  category_slug: string;
  account_id: number;
  account_label: string;
  /** Set when the category booked a line on the daily book. */
  daily_line_item_id: number | null;
  /** ISO date of the daily book the line landed on, "" if none. */
  booked_on: string;
  /** ISO date the operator (or a rule) chose for this row, "" when
   *  it books on the bank's own date. Survives a re-tag. */
  report_date_override: string;
  /** ISO date of `posted_at` — the day it books on with no
   *  override. */
  bank_date: string;
  /** Where this money stands against the daily book, only when the
   *  store has bank matching on ("" otherwise, and for P&L / other
   *  tags). */
  books_status?: BooksStatus;
  matched_entries?: MatchedEntry[];
  suggestion_count?: number;
  dismissed_at?: string;
  /** Reconcile in one place (BankSync INVARIANTS "One engine"): the
   *  row's one answer, why it still needs a person, and the ACH pull
   *  that found it. "" / null with the store's switch off. */
  answer?: string;
  review_reason?: string;
  ach_pull?: components["schemas"]["RowAchPull"] | null;
  /** Needs you: what the store tagged these words before, "" = never. */
  suggested_slug?: string;
  /** answer "transfer": the account on the other side of the pair. */
  transfer_account?: string;
  /** The vendor's invoices it paid (answer "vendor_invoice"), or the
   *  likeliest ones that fit while it waits, and how many such payments
   *  fit. Only for who may see Purchases. */
  vendor_payment?: VendorPayment | null;
  vendor_choices?: number;
}

/** `added` = the bank feed put it on the daily book; `matched` =
 *  linked to an entry someone typed; `suggested` = possible entries
 *  found, a person decides; `not_on_books` = belongs on the daily
 *  book but is not there; `dismissed` = an admin marked it handled. */
export type BooksStatus =
  | "" | "added" | "matched" | "suggested" | "not_on_books" | "dismissed";

export type MatchedEntry = components["schemas"]["MatchedEntry"];
export type MatchCandidate = components["schemas"]["MatchCandidateRow"];
export type BooksCounts = components["schemas"]["BooksCounts"];
export type PossibleDouble = components["schemas"]["PossibleDoubleRow"];
export type PossibleReturnedDouble = components["schemas"]["PossibleReturnedDoubleRow"];
export interface PossibleDoubles {
  rows: PossibleDouble[];
  /** Bank rows on a P&L line that may be a returned check. */
  returned_checks?: PossibleReturnedDouble[];
}
export type ReturnCheckRef = components["schemas"]["ReturnCheckRef"];
export type ReturnCheckCandidate = components["schemas"]["ReturnCheckCandidateRow"];

export interface BankTransactionListResponse {
  rows: BankTransactionRow[];
  total: number;
  page: number;
  per_page: number;
  total_pages: number;
  page_total_cents: number;
  uncategorized_count: number;
  /** Rows in each tab of the page inside the same filters. */
  to_reconcile_count?: number;
  reconciled_count?: number;
  /** The store's bank-matching switch and its store-wide counts. */
  matching_enabled?: boolean;
  books_counts?: BooksCounts | null;
  /** The store has Reconcile in one place on: the Expected tab and
   *  how many items it holds. */
  one_place?: boolean;
  expected_count?: number;
}

export interface BankTransactionFilters {
  posted_from?: string;
  posted_to?: string;
  account_id?: string;
  category_slug?: string;
  sign?: "" | "credit" | "debit";
  q?: string;
  uncategorized_only?: boolean;
  /** Daily-book status: review | matched | dismissed. */
  books?: "" | "review" | "matched" | "dismissed";
  /** The page's tab: still needs a person / the rest; "" = every row. */
  tab?: "" | "to_reconcile" | "reconciled";
  /** posted | description | category | amount; default newest first. */
  sort?: string;
  dir?: "asc" | "desc";
  page?: number;
  per_page?: number;
}

export function useBankAccounts(enabled = true) {
  const identity = getCurrentIdentity();
  return useQuery<{ rows: BankAccountRow[]; total: number }>({
    enabled: enabled && identity?.store_id != null,
    queryKey: ["bank", "accounts", identity?.store_id],
    queryFn: () =>
      api<{ rows: BankAccountRow[]; total: number }>("/api/v2/bank/accounts"),
  });
}

export function useBankRules(enabledOnly = false) {
  const identity = getCurrentIdentity();
  return useQuery<{ rows: BankRuleRow[]; total: number }>({
    enabled: identity?.store_id != null,
    queryKey: ["bank", "rules", identity?.store_id, enabledOnly],
    queryFn: () => {
      const qs = enabledOnly ? "?enabled_only=true" : "";
      return api<{ rows: BankRuleRow[]; total: number }>(
        `/api/v2/bank/rules${qs}`,
      );
    },
  });
}

/** One page of the bank transactions list — the request the page and
 *  its CSV export both make. */
export function fetchBankTransactions(
  filters: BankTransactionFilters,
): Promise<BankTransactionListResponse> {
  const p = new URLSearchParams();
  if (filters.posted_from)        p.set("posted_from",   filters.posted_from);
  if (filters.posted_to)          p.set("posted_to",     filters.posted_to);
  if (filters.account_id)         p.set("account_id",    filters.account_id);
  if (filters.category_slug)      p.set("category_slug", filters.category_slug);
  if (filters.sign)               p.set("sign",          filters.sign);
  if (filters.q)                  p.set("q",             filters.q);
  if (filters.uncategorized_only) p.set("uncategorized_only", "true");
  if (filters.books)              p.set("books",    filters.books);
  if (filters.tab)                p.set("tab",      filters.tab);
  if (filters.sort)               p.set("sort",     filters.sort);
  if (filters.dir)                p.set("dir",      filters.dir);
  if (filters.page)               p.set("page",     String(filters.page));
  if (filters.per_page)           p.set("per_page", String(filters.per_page));
  const qs = p.toString();
  return api<BankTransactionListResponse>(
    `/api/v2/bank/transactions${qs ? `?${qs}` : ""}`,
  );
}

export function useBankTransactions(filters: BankTransactionFilters) {
  const identity = getCurrentIdentity();
  return useQuery<BankTransactionListResponse>({
    enabled: identity?.store_id != null,
    queryKey: ["bank", "transactions", identity?.store_id, filters],
    queryFn: () => fetchBankTransactions(filters),
    placeholderData: (prev) => prev,
  });
}


// ── Reconcile → Expected (BankSync INVARIANTS "One engine") ──

export type ExpectedRow = components["schemas"]["ExpectedRow"];
export type ExpectedResponse = components["schemas"]["ExpectedResponse"];

/** What the books say should reach the bank and no bank row took
 *  yet: ACH pulls due, daily book deposits, checks to vendors. */
export function useReconcileExpected(enabled: boolean) {
  const identity = getCurrentIdentity();
  return useQuery<ExpectedResponse>({
    enabled: enabled && identity?.store_id != null,
    queryKey: ["bank", "expected", identity?.store_id],
    queryFn: () => api<ExpectedResponse>("/api/v2/bank/reconcile/expected"),
  });
}

// ── Categories ─────────────────────────────────────────────
//
// The server owns the category list (GET /bank/categories): the
// daily-book kinds that book a line, the monthly P&L lines, a shop's
// own Retail names, and the per-store bank-charge tags, only of the
// businesses the store does. The SPA used to hard-code a list here
// that had drifted from what the server accepted — never again.

export type BankCategoryOption = components["schemas"]["BankCategoryOption"];
/** ``posts_to_daily``: the group whose slugs book a daily-book line. */
export type BankCategoryGroup = components["schemas"]["BankCategoryGroup"];
/** ``past``: what rows and rules are still on and nobody can pick any
 *  more, for its name only. */
export type BankCategories = components["schemas"]["BankCategoriesResponse"];

export function useBankCategories(enabled = true) {
  const identity = getCurrentIdentity();
  return useQuery<BankCategories>({
    enabled: enabled && identity?.store_id != null,
    queryKey: ["bank", "categories", identity?.store_id],
    queryFn: () => api<BankCategories>("/api/v2/bank/categories"),
    staleTime: 5 * 60_000,
  });
}

/** The Retail names that are ours, not a store's own: in the person's
 *  language. */
const RETAIL_KINDS: Record<string, MessageKey> = {
  rec_fuel: "exp.kind.fuel", rec_lottery: "exp.kind.lottery",
  vendor_invoice: "reconcile.answerInvoice",
};

export function categoryLabel(o: BankCategoryOption): string {
  return Object.hasOwn(RETAIL_KINDS, o.slug) ? t(RETAIL_KINDS[o.slug]) : o.label;
}

/** Flat slug → label map over every group and what is no longer
 *  offered, for rendering a row's current category without walking the
 *  groups each time. */
export function categoryLabels(all: BankCategories | undefined): Map<string, string> {
  const options = [...(all?.past ?? []), ...(all?.groups ?? []).flatMap((g) => g.options)];
  return new Map(options.map((o) => [o.slug, categoryLabel(o)]));
}

/** Slugs that book a line on the daily book. */
export function dailyBookSlugs(groups: BankCategoryGroup[] | undefined): Set<string> {
  const s = new Set<string>();
  for (const g of groups ?? []) if (g.posts_to_daily) for (const o of g.options) s.add(o.slug);
  return s;
}

export interface CategorizeBody {
  target_kind: string;
  post_to_daily?: boolean;
  /** Which day the line books on. Tri-state, matching the server:
   *  omit to keep the day the row already carries, an ISO date to
   *  book on that day and remember it, `null` to clear the choice
   *  and go back to the bank's posting date. */
  report_date?: string | null;
  /** "It is different money": skip the double-count guard. */
  force?: boolean;
}

/** The 409 categorize / uncategorize return for a locked day — the
 *  day it would book on, or the day its existing line sits on. */
export interface DailyBookLockedDetail {
  code: "daily_book_locked";
  report_date: string;
  message: string;
}

export function lockedDayFromError(err: unknown): DailyBookLockedDetail | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const body = err.body as { detail?: unknown } | null;
  const d = body?.detail as Partial<DailyBookLockedDetail> | undefined;
  if (d && d.code === "daily_book_locked" && typeof d.report_date === "string") {
    return d as DailyBookLockedDetail;
  }
  return null;
}

/** One daily book entry the double-count guard thinks may be the
 *  same money (409 `maybe_in_daily_book`). */
export interface DailyTwin {
  id: number;
  report_date: string;
  kind: string;
  kind_label: string;
  amount: number;
  note: string;
}

export function dailyTwinsFromError(err: unknown): DailyTwin[] | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const body = err.body as { detail?: unknown } | null;
  const d = body?.detail as { code?: string; candidates?: DailyTwin[] } | undefined;
  if (d && d.code === "maybe_in_daily_book" && Array.isArray(d.candidates)) {
    return d.candidates;
  }
  return null;
}

export async function categorizeTransaction(
  txnId: number, body: CategorizeBody,
): Promise<{ transaction: BankTransactionRow }> {
  return api<{ transaction: BankTransactionRow }>(
    `/api/v2/bank/transactions/${txnId}/categorize`,
    { method: "POST", json: body },
  );
}

export async function uncategorizeTransaction(
  txnId: number,
): Promise<{ transaction: BankTransactionRow }> {
  return api<{ transaction: BankTransactionRow }>(
    `/api/v2/bank/transactions/${txnId}/uncategorize`,
    { method: "POST", json: {} },
  );
}


// ── Matching bank transactions to daily book entries ───────
// BankSync INVARIANTS.md "Matching". Every call 403s with code
// `matching_off` unless the store has the switch on.

type TxnResponse = { transaction: BankTransactionRow };

export function useMatchCandidates(txnId: number | null) {
  return useQuery<{ candidates: MatchCandidate[] }>({
    enabled: txnId != null,
    queryKey: ["bank", "candidates", txnId],
    queryFn: () =>
      api<{ candidates: MatchCandidate[] }>(
        `/api/v2/bank/transactions/${txnId}/candidates`,
      ),
  });
}

/** Re-read what an answer to a bank row can move: every bank list
 *  and the Monthly P&L. Every screen that answers one calls this. */
export function useRefreshBank(): () => Promise<void> {
  const qc = useQueryClient();
  return useCallback(async () => {
    await Promise.all([
      ["bank"], ["monthly"],
      // A bank row may be a returned check, or what paid a vendor's
      // invoice: the two are linked.
      ["return-checks"], ["catalog", "invoices"], ["catalog", "invoice"],
    ].map((queryKey) => qc.invalidateQueries({ queryKey })));
  }, [qc]);
}

export function usePossibleDoubles(enabled: boolean) {
  const identity = getCurrentIdentity();
  return useQuery<PossibleDoubles>({
    enabled: enabled && identity?.store_id != null,
    queryKey: ["bank", "doubles", identity?.store_id],
    queryFn: () => api<PossibleDoubles>("/api/v2/bank/reconcile/doubles"),
  });
}

// ── A bank row that is a returned check ─────────────────────

/** The checks a bank row is linked to, or could be. */
export function useReturnCheckCandidates(txnId: number) {
  const identity = getCurrentIdentity();
  return useQuery<components["schemas"]["ReturnCheckCandidatesResponse"]>({
    enabled: identity?.store_id != null,
    queryKey: ["bank", "return-checks", identity?.store_id, txnId],
    queryFn: () => api(`/api/v2/bank/transactions/${txnId}/return-checks`),
  });
}

/** A returned check's bank row, or the rows it could be. */
export function useCheckBank(checkId: number, enabled: boolean) {
  const identity = getCurrentIdentity();
  return useQuery<components["schemas"]["ReturnCheckBankResponse"]>({
    enabled: enabled && identity?.store_id != null,
    queryKey: ["bank", "return-check", identity?.store_id, checkId],
    queryFn: () => api(`/api/v2/bank/return-checks/${checkId}`),
  });
}

/** "Yes, this check": counted once, through the check. */
export function linkReturnChecks(txnId: number, checkIds: number[]): Promise<TxnResponse> {
  return api<TxnResponse>(`/api/v2/bank/transactions/${txnId}/return-checks`, {
    method: "POST", json: { check_ids: checkIds },
  });
}

/** "Not a returned check": never asked again. */
export function rejectReturnCheck(txnId: number): Promise<TxnResponse> {
  return api<TxnResponse>(`/api/v2/bank/transactions/${txnId}/return-checks/reject`, {
    method: "POST", json: {},
  });
}

// ── A bank row that paid a vendor's invoice ─────────────────

export type VendorInvoiceRef = components["schemas"]["VendorInvoiceRef"];
export type VendorPayment = components["schemas"]["VendorPaymentRow"];

/** The invoices a bank row is joined to, or the payments that fit it. */
export function useVendorPayments(txnId: number) {
  const identity = getCurrentIdentity();
  return useQuery<components["schemas"]["VendorPaymentsResponse"]>({
    enabled: identity?.store_id != null,
    queryKey: ["bank", "vendor-invoices", identity?.store_id, txnId],
    queryFn: () => api(`/api/v2/bank/transactions/${txnId}/vendor-invoices`),
  });
}

/** One vendor's invoices that no bank row has, to tick. */
export function useVendorInvoicesToPick(txnId: number, vendorId: number | null) {
  const identity = getCurrentIdentity();
  return useQuery<components["schemas"]["VendorInvoicesToPickResponse"]>({
    enabled: identity?.store_id != null && vendorId != null,
    queryKey: ["bank", "vendor-invoices", identity?.store_id, txnId, "of", vendorId],
    queryFn: () => api(`/api/v2/bank/transactions/${txnId}/vendor-invoices/of/${vendorId}`),
  });
}

/** "Yes, this invoice": paid, on the bank's day, and counted once. */
export function joinVendorInvoices(txnId: number, invoiceIds: number[]): Promise<TxnResponse> {
  return api<TxnResponse>(`/api/v2/bank/transactions/${txnId}/vendor-invoices`, {
    method: "POST", json: { invoice_ids: invoiceIds },
  });
}

/** "No": not asked about these again. */
export function rejectVendorInvoices(txnId: number): Promise<TxnResponse> {
  return api<TxnResponse>(`/api/v2/bank/transactions/${txnId}/vendor-invoices/reject`, {
    method: "POST", json: {},
  });
}

/** Tag these rows with what the store picked for the same words. */
export function acceptBankSuggestions(
  txnIds: number[],
): Promise<components["schemas"]["AcceptSuggestionsResponse"]> {
  return api("/api/v2/bank/suggestions/accept", { method: "POST", json: { txn_ids: txnIds } });
}

/** "Yes, same money". */
export function matchTransaction(txnId: number, lineIds: number[]): Promise<TxnResponse> {
  return api<TxnResponse>(`/api/v2/bank/transactions/${txnId}/match`, {
    method: "POST", json: { line_ids: lineIds },
  });
}

/** "No, different" — never suggested again. */
export function rejectMatch(txnId: number, lineIds: number[]): Promise<TxnResponse> {
  return api<TxnResponse>(`/api/v2/bank/transactions/${txnId}/reject`, {
    method: "POST", json: { line_ids: lineIds },
  });
}

export function unmatchTransaction(txnId: number): Promise<TxnResponse> {
  return api<TxnResponse>(`/api/v2/bank/transactions/${txnId}/unmatch`, {
    method: "POST", json: {},
  });
}

/** In twice: keep the typed entry, remove the one the bank added. */
export function keepTypedEntry(txnId: number, lineId: number): Promise<TxnResponse> {
  return api<TxnResponse>(`/api/v2/bank/transactions/${txnId}/use-entry`, {
    method: "POST", json: { line_id: lineId },
  });
}

export function dismissTransactions(
  body: { ids: number[] } | { before: string },
): Promise<{ dismissed: number; skipped: number }> {
  return api<{ dismissed: number; skipped: number }>(
    "/api/v2/bank/transactions/dismiss", { method: "POST", json: body },
  );
}

export function restoreTransaction(txnId: number): Promise<TxnResponse> {
  return api<TxnResponse>(`/api/v2/bank/transactions/${txnId}/restore`, {
    method: "POST", json: {},
  });
}

export function runMatching(): Promise<{ matched: number }> {
  return api<{ matched: number }>("/api/v2/bank/reconcile/run", {
    method: "POST", json: {},
  });
}


// ── Rule CRUD ──────────────────────────────────────────────

/** Description match operators — must agree with `DESC_MATCH_TYPES`
 *  in `api/Modules/BankSync/Services/matcher.py`. */
export const MATCH_TYPE_OPTIONS: ReadonlyArray<{ value: string; label: MessageKey }> = [
  { value: "contains",    label: "rule.matchContains" },
  { value: "starts_with", label: "rule.matchStartsWith" },
  { value: "ends_with",   label: "rule.matchEndsWith" },
  { value: "equals",      label: "rule.matchEquals" },
  { value: "regex",       label: "rule.matchRegex" },
];

export interface BankRuleWriteBody {
  enabled: boolean;
  priority: number;
  desc_match_type: string;
  desc_match_value: string;
  sign_filter: string;
  amount_min_cents: number | null;
  amount_max_cents: number | null;
  account_filter_id: number | null;
  target_kind: string;
  auto_post: boolean;
  post_date_offset_days: number;
  description: string;
  /** Create only: run the rule over existing uncategorized rows. */
  apply_to_existing?: boolean;
}

export type BankRuleApplyReport = components["schemas"]["BankRuleApplyReport"];

export type BankRuleResponse = components["schemas"]["BankRuleResponse"];

export async function createRule(
  body: BankRuleWriteBody,
): Promise<BankRuleResponse> {
  return api<BankRuleResponse>("/api/v2/bank/rules", {
    method: "POST",
    json: body,
  });
}

export async function applyRule(ruleId: number): Promise<BankRuleResponse> {
  return api<BankRuleResponse>(`/api/v2/bank/rules/${ruleId}/apply`, {
    method: "POST",
    json: {},
  });
}

export async function reorderRules(
  ids: number[],
): Promise<{ rows: BankRuleRow[]; total: number }> {
  return api<{ rows: BankRuleRow[]; total: number }>("/api/v2/bank/rules/reorder", {
    method: "POST",
    json: { ids },
  });
}

export async function updateRule(
  ruleId: number, body: BankRuleWriteBody,
): Promise<BankRuleResponse> {
  return api<BankRuleResponse>(`/api/v2/bank/rules/${ruleId}`, {
    method: "PUT",
    json: body,
  });
}

export async function toggleRule(
  ruleId: number, enabled: boolean,
): Promise<{ rule: BankRuleRow }> {
  return api<{ rule: BankRuleRow }>(
    `/api/v2/bank/rules/${ruleId}/toggle`,
    { method: "POST", json: { enabled } },
  );
}

export async function deleteRule(ruleId: number): Promise<void> {
  await api<void>(`/api/v2/bank/rules/${ruleId}`, { method: "DELETE" });
}


// ── Stripe FC connect lifecycle ────────────────────────────
//
// 5 endpoints under /api/v2/bank/* drive the Stripe Financial
// Connections flow.  All admin-role gated; all audited.
//
//   POST /api/v2/bank/connect            — mint a new FC session
//   POST /api/v2/bank/connect/complete   — persist the linked
//                                          accounts (after Stripe.js)
//   POST /api/v2/bank/disconnect/{id}    — soft-disconnect an account
//   POST /api/v2/bank/refresh            — manual balance refresh
//   POST /api/v2/bank/sync-transactions  — pull recent txns
//
// Replaces the legacy /bank/stripe/* Flask form-POST endpoints
// that went away in PR #550.

export type BankConnectResponse = components["schemas"]["BankConnectResponse"];

export type BankConnectCompleteResponse = components["schemas"]["BankConnectCompleteResponse"];

export type BankRefreshResponse = components["schemas"]["BankRefreshResponse"];

export type BankSyncTransactionsResponse = components["schemas"]["BankSyncTransactionsResponse"];

export async function startStripeConnect(): Promise<BankConnectResponse> {
  return api<BankConnectResponse>("/api/v2/bank/connect", {
    method: "POST",
    json: {},
  });
}

export async function completeStripeConnect(
  sessionId: string,
): Promise<BankConnectCompleteResponse> {
  return api<BankConnectCompleteResponse>(
    "/api/v2/bank/connect/complete",
    { method: "POST", json: { sessionId } },
  );
}

export async function disconnectBankAccount(
  accountId: number,
): Promise<void> {
  await api<void>(
    `/api/v2/bank/disconnect/${accountId}`,
    { method: "POST", json: {} },
  );
}

export async function refreshBankBalances(): Promise<BankRefreshResponse> {
  return api<BankRefreshResponse>(
    "/api/v2/bank/refresh",
    { method: "POST", json: {} },
  );
}

export async function syncBankTransactions(): Promise<BankSyncTransactionsResponse> {
  return api<BankSyncTransactionsResponse>(
    "/api/v2/bank/sync-transactions",
    { method: "POST", json: {} },
  );
}

export async function setBankAccountNickname(
  accountId: number, nickname: string,
): Promise<BankAccountRow> {
  return api<BankAccountRow>(
    `/api/v2/bank/accounts/${accountId}/nickname`,
    { method: "PUT", json: { nickname } },
  );
}

// ── The bank's own rules (Bank & rules) ────────────────────

export type BuiltinRulesResponse = components["schemas"]["BuiltinRulesResponse"];
export type BuiltinRuleRow = components["schemas"]["BuiltinRuleRow"];

/** The bank the store's money services run through and its own
 *  rules, each on or off for this store. */
export function useBuiltinRules() {
  const identity = getCurrentIdentity();
  return useQuery<BuiltinRulesResponse>({
    enabled: identity?.store_id != null,
    queryKey: ["bank", "builtin-rules", identity?.store_id],
    queryFn: () => api<BuiltinRulesResponse>("/api/v2/bank/builtin-rules"),
  });
}

export async function switchBuiltinRule(
  words: string, on: boolean,
): Promise<BuiltinRulesResponse> {
  return api<BuiltinRulesResponse>("/api/v2/bank/builtin-rules", {
    method: "PUT", json: { words, on },
  });
}
