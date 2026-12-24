// Monthly P&L API hooks. Backed by /api/v2/monthly.

import { useQuery } from "@tanstack/react-query";

import { api, ApiError } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import { fmtMoney2 } from "../lib/formatters";
import { t, type MessageKey } from "../i18n";
import { en } from "../i18n/en";
import type { components } from "./openapi";

export type MonthlyRow = components["schemas"]["MonthlyRow"];
export type MonthlyAutoFigure = components["schemas"]["MonthlyAutoFigure"];
export type MonthlyCustomLine = components["schemas"]["MonthlyCustomLine"];

// ── The P&L's lines, in order ───────────────────────────────
//
// One list for the P&L page and the edit form. `label` is the
// FALLBACK: a store can rename most lines (Setup → Categories, /account/categories) and
// the server sends its names with the month. Every line can be typed on
// the edit form; `editable` ones are those the daily books never fill
// out of their own entries (the superadmin's starter list offers them).
// "Cash flow" lines are in neither total: what was taken out
// (profit distributed, loans paid back) reads below net profit, and
// cash carry forward is a note (owner, 2026-12-23).

export type MonthlySection = "Income" | "Expenses" | "Cash flow";

export interface MonthlyLine {
  key: keyof MonthlyRow & string;
  /** The shipped name, as a key (`pl.line.<field>`). */
  label: MessageKey;
  section: MonthlySection;
  editable: boolean;
  /** Lines of one group read as one row on the P&L, opened with the
   *  kit caret. Only how they read: each counts once in the total. */
  group?: MonthlyGroup;
  /** A line of the old spreadsheet, not offered any more: it shows
   *  only where a store has money on it or named it (the server's
   *  `OFFERED_ONLY_IN_USE`, `is_slot`). */
  onlyInUse?: boolean;
}

export type MonthlyGroup =
  "sales" | "purchases" | "payroll" | "services" | "otherExpenses";

export const MONTHLY_GROUP_LABELS: Record<MonthlyGroup, MessageKey> = {
  sales: "pl.group.sales",
  purchases: "pl.group.purchases",
  payroll: "pl.group.payroll",
  services: "pl.group.services",
  otherExpenses: "pl.group.otherExpenses",
};

const GROUPS: Record<MonthlyGroup, string[]> = {
  sales: ["taxable_sales", "non_taxable"],
  purchases: ["cash_purchases", "check_purchases"],
  payroll: ["cash_payroll", "check_payroll", "irs_payroll_tax", "texas_workforce"],
  services: ["money_order_rent", "emaginenet_tech"],
  otherExpenses: [
    "cash_expenses", "check_expenses", "other_expense_1", "other_expense_2",
    "other_expense_3", "other_expense_4", "other_expense_5",
  ],
};

const ONLY_IN_USE = new Set([
  "bill_payment_charge", "phone_recargas", "boost_mobile", "return_check_hold_fees",
  "other_income_1", "other_income_2", "other_income_3",
  "other_expense_1", "other_expense_2", "other_expense_3", "other_expense_4",
  "other_expense_5",
]);

function line(
  key: MonthlyLine["key"], label: MessageKey, section: MonthlySection,
  editable = true,
): MonthlyLine {
  const group = (Object.keys(GROUPS) as MonthlyGroup[])
    .find((g) => GROUPS[g].includes(key));
  return { key, label, section, editable, group, onlyInUse: ONLY_IN_USE.has(key) };
}

export const MONTHLY_LINES: MonthlyLine[] = [
  line("taxable_sales",          "pl.line.taxable_sales",          "Income"),
  line("non_taxable",            "pl.line.non_taxable",            "Income"),
  line("money_order_fees",       "pl.line.money_order_fees",       "Income", false),
  line("bill_payment_charge",    "pl.line.bill_payment_charge",    "Income"),
  line("phone_recargas",         "pl.line.phone_recargas",         "Income"),
  line("boost_mobile",           "pl.line.boost_mobile",           "Income"),
  line("check_cashing_fees",     "pl.line.check_cashing_fees",     "Income", false),
  line("return_check_hold_fees", "pl.line.return_check_hold_fees", "Income"),
  line("rebates_commissions",    "pl.line.rebates_commissions",  "Income"),
  line("mt_commission_in_bank",  "pl.line.mt_commission_in_bank", "Income"),
  line("other_income_1",         "pl.line.other_income_1",         "Income"),
  line("other_income_2",         "pl.line.other_income_2",         "Income"),
  line("other_income_3",         "pl.line.other_income_3",         "Income"),
  // An over is the store's money; a short (negative) takes it back.
  line("over_short",             "pl.line.over_short",           "Income"),
  // ACH pulls a little off the daily book, accepted in Reconcile:
  // + when the bank took less, − when it took more. Bank-fed only.
  line("ach_differences",        "pl.line.ach_differences",      "Income", false),

  line("cash_purchases",      "pl.line.cash_purchases",   "Expenses", false),
  line("check_purchases",     "pl.line.check_purchases",  "Expenses", false),
  line("cash_payroll",        "pl.line.cash_payroll",     "Expenses", false),
  line("check_payroll",       "pl.line.check_payroll",    "Expenses", false),
  line("bank_charges_total",  "pl.line.bank_charges_total",     "Expenses"),
  line("credit_card_fees",    "pl.line.credit_card_fees", "Expenses"),
  line("money_order_rent",    "pl.line.money_order_rent", "Expenses"),
  line("emaginenet_tech",     "pl.line.emaginenet_tech", "Expenses"),
  line("irs_payroll_tax",     "pl.line.irs_payroll_tax",  "Expenses"),
  line("texas_workforce",     "pl.line.texas_workforce",  "Expenses"),
  line("other_taxes",         "pl.line.other_taxes",      "Expenses"),
  line("accounting_charges",  "pl.line.accounting_charges", "Expenses"),
  line("return_check_gl",     "pl.line.return_check_gl", "Expenses", false),
  line("cash_expenses",       "pl.line.cash_expenses",    "Expenses", false),
  line("check_expenses",      "pl.line.check_expenses",   "Expenses", false),
  line("other_expense_1",     "pl.line.other_expense_1",  "Expenses"),
  line("other_expense_2",     "pl.line.other_expense_2",  "Expenses"),
  line("other_expense_3",     "pl.line.other_expense_3",  "Expenses"),
  line("other_expense_4",     "pl.line.other_expense_4",  "Expenses"),
  line("other_expense_5",     "pl.line.other_expense_5",  "Expenses"),

  line("borrowed_money_return", "pl.line.borrowed_money_return", "Cash flow"),
  line("profit_distributed",    "pl.line.profit_distributed",    "Cash flow"),
  line("cash_carry_forward",    "pl.line.cash_carry_forward",    "Cash flow"),
];

/** Where one line's figure comes from this month. */
export type MonthlyLineSource = "daily" | "bank" | "returns" | "typed";

export function monthlyLineSource(
  r: MonthlyRow, key: string,
): MonthlyLineSource {
  if ((r.own_lines ?? []).includes(key)) return "typed";
  // `?? []`: a response cached from before the daily feed shipped
  // has no `daily_fed`.
  if ((r.bank_locked ?? []).includes(key)) return "bank";
  if ((r.daily_fed ?? []).includes(key)) return "daily";
  if (key === "return_check_gl") return "returns";
  return "typed";
}

const AUTO_CAPTIONS: Record<MonthlyAutoFigure["source"], MessageKey> = {
  bank: "pl.auto.bank",
  daily: "pl.auto.daily",
  returns: "pl.auto.returns",
};

/** "From the bank: $18.50": what a line fills itself with. */
export function autoFigureText(auto: MonthlyAutoFigure): string {
  return t(AUTO_CAPTIONS[auto.source], { amount: fmtMoney2(auto.amount) });
}

export const MONTHLY_SOURCE_LABELS: Record<MonthlyLineSource, MessageKey> = {
  daily: "pl.source.daily",
  bank: "pl.source.bank",
  returns: "pl.source.returns",
  typed: "pl.source.typed",
};

/** Each half's heading, in the person's language. The section
 *  values themselves stay English: they are how lines are grouped. */
export const MONTHLY_SECTION_LABELS: Record<MonthlySection, MessageKey> = {
  Income: "pl.section.income",
  Expenses: "pl.section.expenses",
  "Cash flow": "pl.section.cashFlow",
};

const SHIPPED_NAMES: Partial<Record<string, MessageKey>> = Object.fromEntries(
  MONTHLY_LINES.map((l) => [l.key, l.label]),
);

/** A P&L line's name for the screen. The server sends the store's
 *  name for each line: a name the store typed is shown as typed; the
 *  name we ship (or none) is shown in the person's language. A field
 *  this list does not know keeps the server's text. */
export function monthlyLineName(field: string, serverLabel?: string): string {
  const key = SHIPPED_NAMES[field];
  if (!key) return serverLabel || field;
  if (serverLabel && serverLabel !== en[key]) return serverLabel;
  return t(key);
}

/** A month, plus the store's own name for each P&L line. The
 *  labels ride along with the month so the form never renders
 *  "Other expense 1" for a beat before a second request corrects
 *  it. `report` is null only when nothing feeds the month: no saved
 *  row, no daily book day, no bank or return-check activity. */
export interface MonthlyDetail {
  report: MonthlyRow | null;
  labels: Record<string, string>;
  /** A line opens to its rows (`pl_transactions`). */
  transactions_enabled?: boolean;
  /** Set while the month is closed; `report` is what it closed with. */
  close?: MonthCloseInfo | null;
  can_close?: boolean;
  /** Who shares the profit; null without `profit_split.read`. */
  owners?: ProfitOwnerShare[] | null;
}

export function useMonthly(year: number | undefined, month: number | undefined) {
  const identity = getCurrentIdentity();
  const enabled =
    identity?.store_id != null &&
    Number.isFinite(year) &&
    Number.isFinite(month);
  return useQuery<MonthlyDetail>({
    enabled,
    queryKey: ["monthly", "report", identity?.store_id, year, month],
    // Money changed on any other page shows as soon as this one opens.
    refetchOnMount: "always",
    queryFn: async () => {
      try {
        return await api<MonthlyDetail>(
          `/api/v2/monthly/${year}/${month}`,
        );
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          return { report: null, labels: {} };
        }
        throw err;
      }
    },
  });
}

export type MonthLogged = components["schemas"]["MonthLogged"];

/** `figures`: the lines the person changed, and only those. An amount
 *  counts whatever fills the line by itself; null goes back to that. */
export type MonthlyUpdateBody = components["schemas"]["MonthlyUpdateRequest"];

export async function updateMonthly(
  year: number, month: number, body: MonthlyUpdateBody,
): Promise<MonthlyDetail> {
  return api<MonthlyDetail>(
    `/api/v2/monthly/${year}/${month}`,
    { method: "PUT", json: body },
  );
}

// ── Closing a month ────────────────────────────────────────

export type MonthCloseInfo = components["schemas"]["MonthCloseInfo"];

/** Keep the month's figures. Refused (409 with a `code`) unless it
 *  tallies; `withoutTally` closes one that cannot be tallied. */
export function closeMonth(
  year: number, month: number, withoutTally: boolean,
): Promise<MonthCloseInfo> {
  return api<MonthCloseInfo>(`/api/v2/monthly/${year}/${month}/close`, {
    method: "POST", json: { without_tally: withoutTally },
  });
}

export function reopenMonth(year: number, month: number): Promise<unknown> {
  return api(`/api/v2/monthly/${year}/${month}/reopen`, { method: "POST" });
}

// ── The owners' shares ─────────────────────────────────────

export type ProfitOwnerShare = components["schemas"]["ProfitOwnerShare"];

/** Every owner at once; the shares add up to 100, or none at all. */
export function saveProfitOwners(owners: ProfitOwnerShare[]): Promise<unknown> {
  return api("/api/v2/monthly/owners", { method: "PUT", json: { owners } });
}

// ── P&L line names ──────────────────────────────────────────
//
// The P&L's lines are fixed columns, so a store cannot add one.
// What it can do is name them — claim a blank slot as "Bank Fee",
// or rename a line it inherited from the money-transfer days.
// `field` is the column and never changes; `label` is what the
// operator reads.

export interface MonthlyLineLabel {
  field: string;
  label: string;
  /** The name we ship — what "Reset" gives back. */
  default_label: string;
  is_custom: boolean;
  section: Exclude<MonthlySection, "Cash flow">;
  /** A blank-by-design slot. Stays out of the bank-category
   *  picker until the store names it. */
  is_slot: boolean;
  /** Whether a bank rule or transaction can be tagged into it. */
  bank_taggable: boolean;
  /** The store hid it from its pickers (Setup → Categories). */
  hidden?: boolean;
}

export function useMonthlyLabels() {
  const identity = getCurrentIdentity();
  return useQuery<{ lines: MonthlyLineLabel[] }>({
    enabled: identity?.store_id != null,
    queryKey: ["monthly", "labels", identity?.store_id],
    queryFn: () => api<{ lines: MonthlyLineLabel[] }>("/api/v2/monthly/labels"),
    staleTime: 60_000,
  });
}

type LineNames = Record<string, string>;
type LineFlags = Record<string, boolean>;

/** Partial save: only the lines present are touched, and an empty
 *  string resets one to its shipped default. The second map hides a
 *  line from the store's pickers (true) or shows it again (false). */
export async function updateMonthlyLabels(
  labels: LineNames, hidden: LineFlags = {},
): Promise<{ lines: MonthlyLineLabel[] }> {
  return api<{ lines: MonthlyLineLabel[] }>(
    "/api/v2/monthly/labels",
    { method: "PUT", json: { labels, hidden } },
  );
}

// ── Any date range ─────────────────────────────────────────
//
// The Period P&L, merged into this page (Monthly INVARIANTS "Any date
// range"): read-only, a month inside the range whole, a cut month by
// its days with its typed lines in `left_out`.

export type MonthlyRangeResponse = components["schemas"]["MonthlyRangeResponse"];
export type MonthlyLeftOut = components["schemas"]["MonthlyLeftOut"];

export function useMonthlyRange(range: { from: string; to: string } | null) {
  const identity = getCurrentIdentity();
  return useQuery<MonthlyRangeResponse>({
    enabled: identity?.store_id != null && range != null,
    queryKey: ["monthly", "range", identity?.store_id, range?.from, range?.to],
    refetchOnMount: "always",
    queryFn: () => api<MonthlyRangeResponse>(
      `/api/v2/monthly/range?from=${range!.from}&to=${range!.to}`,
    ),
  });
}

export function useLoggedMonths() {
  const identity = getCurrentIdentity();
  return useQuery<{ months: MonthLogged[] }>({
    enabled: identity?.store_id != null,
    queryKey: ["monthly", "months", identity?.store_id],
    queryFn: () => api<{ months: MonthLogged[] }>(`/api/v2/monthly/months`),
    staleTime: 60_000,
  });
}

// ── One line's rows ────────────────────────────────────────
//
// Every dollar of the month, one row each (Monthly INVARIANTS
// "Transactions"). Counted rows add up to the statement.

export type PLTransactionRow = components["schemas"]["PLTransactionRow"];
export type PLTransactionsResponse = components["schemas"]["PLTransactionsResponse"];
export type PLTransactionView = "review" | "in_pl" | "not_pl" | "all";

export interface PLTransactionFilters {
  view: PLTransactionView;
  line: string;
  q: string;
  page: number;
  per_page: number;
}

export function fetchPLTransactions(
  year: number, month: number, f: PLTransactionFilters,
): Promise<PLTransactionsResponse> {
  const p = new URLSearchParams();
  p.set("view", f.view);
  if (f.line) p.set("line", f.line);
  if (f.q.length >= 2) p.set("q", f.q);
  p.set("page", String(f.page));
  p.set("per_page", String(f.per_page));
  return api<PLTransactionsResponse>(
    `/api/v2/monthly/${year}/${month}/transactions?${p.toString()}`,
  );
}

export function usePLTransactions(
  year: number | undefined, month: number | undefined,
  f: PLTransactionFilters, enabled: boolean,
) {
  const identity = getCurrentIdentity();
  return useQuery<PLTransactionsResponse>({
    enabled: enabled && identity?.store_id != null && !!year && !!month,
    queryKey: ["monthly", "transactions", identity?.store_id, year, month, f],
    refetchOnMount: "always",
    queryFn: () => fetchPLTransactions(year!, month!, f),
  });
}

export type PLAcceptResponse = components["schemas"]["PLAcceptResponse"];

/** Put daily book entries on the line the last entry with the same
 *  note was put on; none = every suggestion of the month. Bank rows
 *  are answered in Reconcile. */
export function acceptPLSuggestions(
  year: number, month: number, entryIds: number[] = [],
): Promise<PLAcceptResponse> {
  return api<PLAcceptResponse>(
    `/api/v2/monthly/${year}/${month}/transactions/accept`,
    { method: "POST", json: { entry_ids: entryIds } },
  );
}

export type PLEntryTarget = components["schemas"]["PLEntryTarget"];

/** Put a daily expense / purchase entry on another expense line of
 *  the P&L ("" = back on its own). Monthly INVARIANTS "Daily entries
 *  on another line". */
export function setEntryCategory(
  entryId: number, slug: string,
): Promise<components["schemas"]["PLEntryCategoryResponse"]> {
  return api(`/api/v2/monthly/entries/${entryId}/category`, {
    method: "PUT", json: { slug },
  });
}

// ── Month-end tally ────────────────────────────────────────

export type TallyResponse = components["schemas"]["TallyResponse"];
export type TallyReason = components["schemas"]["TallyReason"];

/** The money counted against the P&L (Monthly INVARIANTS "Month-end
 *  tally"). */
export function useTally(year: number, month: number) {
  const identity = getCurrentIdentity();
  return useQuery<TallyResponse>({
    enabled: identity?.store_id != null,
    queryKey: ["monthly", "tally", identity?.store_id, year, month],
    refetchOnMount: "always",
    queryFn: () => api<TallyResponse>(`/api/v2/monthly/${year}/${month}/tally`),
  });
}

// ── The store's own P&L categories ─────────────────────────
//
// Unlimited, per store, `pl_transactions` only (Monthly INVARIANTS
// "Store categories"). Each is a bank category (`plc_<id>`) counted
// in its half of the P&L. Archived ones leave the picker; their rows
// keep counting.

export type PLCategoryRow = components["schemas"]["PLCategoryRow"];
export type PLCategoryList = components["schemas"]["PLCategoryListResponse"];
type PLCategoryResponse = components["schemas"]["PLCategoryResponse"];

const CATS_URL = "/api/v2/monthly/categories/custom";

export function usePLCategories() {
  const identity = getCurrentIdentity();
  return useQuery<PLCategoryList>({
    enabled: identity?.store_id != null,
    queryKey: ["monthly", "categories", identity?.store_id],
    queryFn: () => api<PLCategoryList>(CATS_URL),
  });
}

/** Add a category; with `parent` (a built-in line's field or a
 *  category's `plc_<id>`) a sub-category, in its parent's half. */
export function createPLCategory(
  name: string, section: PLCategoryRow["section"], parent?: string,
): Promise<PLCategoryResponse> {
  return api<PLCategoryResponse>(CATS_URL, {
    method: "POST", json: parent ? { name, section, parent } : { name, section },
  });
}

export function renamePLCategory(id: number, name: string): Promise<PLCategoryResponse> {
  return api<PLCategoryResponse>(`${CATS_URL}/${id}`, { method: "PUT", json: { name } });
}

export function setPLCategoryArchived(
  id: number, archived: boolean,
): Promise<PLCategoryResponse> {
  return api<PLCategoryResponse>(
    `${CATS_URL}/${id}/${archived ? "archive" : "restore"}`, { method: "POST" },
  );
}

// ── Starting categories (owner, 2026-12-18) ──────────────────
//
// One list per kind of business, kept by the superadmin; a store takes
// one or more on Setup → Categories (Monthly INVARIANTS "Starting
// categories").

/** The kinds of business a starting list is kept for. */
export const STARTER_KINDS: Array<{ key: string; label: MessageKey }> = [
  { key: "msb", label: "starter.kind.msb" },
  { key: "cstore", label: "starter.kind.cstore" },
  { key: "gas_station", label: "starter.kind.gas_station" },
  { key: "grocery", label: "starter.kind.grocery" },
];

export type StarterTypes = components["schemas"]["StarterTypesResponse"];
export type StarterApplied = components["schemas"]["StarterApplyResponse"];

const STARTER_URL = "/api/v2/monthly/categories/starter";

export function useStarterTypes(enabled: boolean) {
  const identity = getCurrentIdentity();
  return useQuery<StarterTypes>({
    enabled: enabled && identity?.store_id != null,
    queryKey: ["monthly", "starter", identity?.store_id],
    queryFn: () => api<StarterTypes>(STARTER_URL),
  });
}

/** Take the starting categories of the kinds picked (names the store
 *  already has are skipped). */
export function applyStarterCategories(kinds: string[]): Promise<StarterApplied> {
  return api<StarterApplied>(STARTER_URL, { method: "POST", json: { business_types: kinds } });
}
