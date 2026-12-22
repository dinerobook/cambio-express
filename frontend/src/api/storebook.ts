// Store Daily Book (D-2) — typed client for /api/v2/storebook/*.
// Shapes come from the generated OpenAPI types (CLAUDE.md: no
// hand-written interfaces).
import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import type { components } from "./openapi";
import { t, type MessageKey } from "../i18n";
import { en } from "../i18n/en";

export type StoreBookDay = components["schemas"]["StoreBookDayResponse"];
export type StoreBookMonth =
  components["schemas"]["StoreBookMonthResponse"];
export type StoreBookMonthRow =
  components["schemas"]["StoreBookMonthRow"];
export type StoreBookField = components["schemas"]["StoreBookFieldSpec"];
export type StoreBookTotals = components["schemas"]["StoreBookTotals"];
export type StoreBookUpdateBody =
  components["schemas"]["StoreBookUpdateRequest"];
export type StoreBookRegisterDay =
  components["schemas"]["StoreBookRegisterDay"];
export type StoreBookRegisterItem =
  components["schemas"]["StoreBookRegisterItem"];
// From the day's transactions (owner, 2026-12-16): a day's sales two
// ways (S4) and a card line by brand (P5).
export type StoreBookSalesCheck =
  components["schemas"]["StoreBookSalesCheck"];
export type StoreBookCardBrandList =
  components["schemas"]["StoreBookCardBrandList"];
export type StoreBookCardBrand =
  components["schemas"]["StoreBookCardBrand"];

/** One day's sheet. The layout ships with it, so the page never
 *  holds its own copy of the field list. */
/** The day sheet's layout comes from the server in English. A
 *  column (`sb.col.<column>`), section or field (`sb.<key>`) we ship
 *  words for shows in the reader's language; one the server added or
 *  renamed shows as sent, so a server change is never hidden. */
export function storeBookLabel(
  key: string, serverLabel: string, kind: "column" | "item" = "item",
): string {
  const k = (kind === "column" ? `sb.col.${key}` : `sb.${key}`) as MessageKey;
  if (!Object.hasOwn(en, k) || serverLabel !== en[k]) return serverLabel;
  return t(k);
}

export function useStoreBookDay(day: string) {
  const identity = getCurrentIdentity();
  return useQuery<StoreBookDay>({
    enabled: identity?.store_id != null && Boolean(day),
    queryKey: ["storebook", "day", identity?.store_id, day],
    queryFn: () => api<StoreBookDay>(`/api/v2/storebook/${day}`),
  });
}

export function useStoreBookMonth(year: number, month: number) {
  const identity = getCurrentIdentity();
  return useQuery<StoreBookMonth>({
    enabled: identity?.store_id != null,
    queryKey: ["storebook", "month", identity?.store_id, year, month],
    queryFn: () =>
      api<StoreBookMonth>(
        `/api/v2/storebook/month?year=${year}&month=${month}`,
      ),
    placeholderData: (prev) => prev,
  });
}

export async function updateStoreBookDay(
  day: string, body: StoreBookUpdateBody,
): Promise<StoreBookDay> {
  return api<StoreBookDay>(`/api/v2/storebook/${day}`, {
    method: "PATCH", json: body,
  });
}

export async function setStoreBookLock(
  day: string, locked: boolean,
): Promise<StoreBookDay> {
  return api<StoreBookDay>(`/api/v2/storebook/${day}/lock`, {
    method: "POST", json: { locked },
  });
}

/** Take the register's imported number back for one field. */
export async function restoreStoreBookField(
  day: string, fieldKey: string,
): Promise<StoreBookDay> {
  return api<StoreBookDay>(`/api/v2/storebook/${day}/restore`, {
    method: "POST", json: { field_key: fieldKey },
  });
}

/** Take the register's day close onto the sheet: empty boxes are
 *  filled, a box somebody typed in keeps its number. The page calls
 *  it when a day opens with `register_day.pending`, and from its
 *  Refresh button. */
export async function pullStoreBookRegister(
  day: string,
): Promise<StoreBookDay> {
  return api<StoreBookDay>(`/api/v2/storebook/${day}/register`, {
    method: "POST",
  });
}

// ── Chart of accounts ────────────────────────────────────────
// Which daily book line each register department's sales go to,
// added or subtracted. Only a store with the register feed has it.

export type StoreBookAccounts =
  components["schemas"]["StoreBookAccountsResponse"];
export type StoreBookAccountDepartment =
  components["schemas"]["StoreBookAccountDepartment"];
export type StoreBookAccountChange =
  components["schemas"]["StoreBookAccountChange"];
// The register's payment type numbers and where each goes (owner,
// 2026-12-14): each store's own Passport setup.
export type StoreBookPaymentType =
  components["schemas"]["StoreBookPaymentType"];
export type StoreBookPaymentPlace =
  components["schemas"]["StoreBookPaymentTypeChange"]["place"];
export type StoreBookPaymentTypeChange =
  components["schemas"]["StoreBookPaymentTypeChange"];

export const STORE_BOOK_ACCOUNTS_URL = "/api/v2/storebook/accounts";

export function useStoreBookAccounts(enabled = true) {
  const identity = getCurrentIdentity();
  return useQuery<StoreBookAccounts>({
    enabled: enabled && identity?.store_id != null,
    queryKey: ["storebook", "accounts", identity?.store_id],
    queryFn: () => api<StoreBookAccounts>(STORE_BOOK_ACCOUNTS_URL),
    // A 404 is the answer "this store has no register feed", not a
    // failure worth asking the server again for.
    retry: false,
  });
}

/** Put departments on other lines (`line: null` puts one back on
 *  what its type says) and say what payment type numbers are. Send
 *  either list or both; all of it lands or none. */
export async function saveStoreBookAccounts(changes: {
  departments?: StoreBookAccountChange[];
  payment_types?: StoreBookPaymentTypeChange[];
}): Promise<StoreBookAccounts> {
  return api<StoreBookAccounts>(STORE_BOOK_ACCOUNTS_URL, {
    method: "PUT", json: changes,
  });
}

// ── The store's own lines ────────────────────────────────────
// A store adds lines to its daily book, hides the ones it does not
// use, renames or deletes its own. Every call answers with the whole
// chart of accounts, so the page shows one consistent picture.

export type StoreBookLineRow = components["schemas"]["StoreBookLineRow"];
export type StoreBookLineColumn = StoreBookLineRow["column"];
export type StoreBookLineCategory = StoreBookLineRow["category"];
export type StoreBookLineSource = StoreBookLineRow["source"];
export type StoreBookLineCreate =
  components["schemas"]["StoreBookLineCreateRequest"];
export type StoreBookLineUpdate =
  components["schemas"]["StoreBookLineUpdateRequest"];

/** Add a line of the store's own: a name and a column, and its
 *  account (code, category, in the total, where its figure comes
 *  from). A formula that does not work out is a 422 saying why. */
export async function addStoreBookLine(
  line: StoreBookLineCreate,
): Promise<StoreBookAccounts> {
  return api<StoreBookAccounts>("/api/v2/storebook/lines", {
    method: "POST", json: line,
  });
}

/** Change the store's own line, or hide / show any line. */
export async function updateStoreBookLine(
  key: string, change: StoreBookLineUpdate,
): Promise<StoreBookAccounts> {
  return api<StoreBookAccounts>(
    `/api/v2/storebook/lines/${encodeURIComponent(key)}`,
    { method: "PATCH", json: change },
  );
}

/** Delete one of the store's own lines that nothing uses yet. */
export async function deleteStoreBookLine(
  key: string,
): Promise<StoreBookAccounts> {
  return api<StoreBookAccounts>(
    `/api/v2/storebook/lines/${encodeURIComponent(key)}`,
    { method: "DELETE" },
  );
}

// ── Ready-made lines (owner, 2026-12-22) ─────────────────────
// The superadmin's list (System → Starting lines), basic to advanced;
// a store ticks what it needs and gets it as lines of its own.

export type StarterLineRow = components["schemas"]["StarterLineRow"];
export type StarterLevel = StarterLineRow["level"];
export type StoreBookStarterLines =
  components["schemas"]["StoreBookStarterLinesResponse"];

const STARTER_LINES_URL = "/api/v2/storebook/starter-lines";

export function useStarterLines() {
  const identity = getCurrentIdentity();
  return useQuery<StoreBookStarterLines>({
    // Under "accounts", so a line added or deleted by hand is seen.
    queryKey: ["storebook", "accounts", identity?.store_id, "starter-lines"],
    queryFn: () => api<StoreBookStarterLines>(STARTER_LINES_URL),
    staleTime: 0,
  });
}

/** Give the store the ticked lines; one it has already is left alone. */
export async function takeStarterLines(ids: number[]): Promise<StoreBookAccounts> {
  return api<StoreBookAccounts>(STARTER_LINES_URL, {
    method: "POST", json: { ids },
  });
}
