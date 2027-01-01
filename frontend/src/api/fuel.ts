// The fuel book — typed client for /api/v2/fuel/*. Shapes come from
// the generated OpenAPI types. A store's `fuel_book` switch may be off: a
// store without it gets a 404, which is an answer, not a failure.
import { useQuery, type QueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import type { components } from "./openapi";

export type FuelDay = components["schemas"]["FuelDayResponse"];
export type FuelDayLine = components["schemas"]["FuelDayLineRow"];
export type FuelDayLineWrite = components["schemas"]["FuelDayLineWrite"];
export type FuelDayUpdateBody = components["schemas"]["FuelDayUpdateRequest"];
export type FuelGrades = components["schemas"]["FuelGradesResponse"];
export type FuelGrade = components["schemas"]["FuelBookGrade"];
export type FuelGradeKind = FuelGrade["kind"];
export type FuelGradeCreateBody =
  components["schemas"]["FuelGradeCreateRequest"];
export type FuelGradeUpdateBody =
  components["schemas"]["FuelGradeUpdateRequest"];

export const FUEL_GRADES_URL = "/api/v2/fuel/grades";

export function useFuelDay(day: string) {
  const identity = getCurrentIdentity();
  return useQuery<FuelDay>({
    enabled: identity?.store_id != null && Boolean(day),
    queryKey: ["fuel", "day", identity?.store_id, day],
    queryFn: () => api<FuelDay>(`/api/v2/fuel/day/${day}`),
    retry: false,
  });
}

export function useFuelGrades() {
  const identity = getCurrentIdentity();
  return useQuery<FuelGrades>({
    enabled: identity?.store_id != null,
    queryKey: ["fuel", "grades", identity?.store_id],
    queryFn: () => api<FuelGrades>(FUEL_GRADES_URL),
    retry: false,
  });
}

/** After a refused save: somebody may have changed the grades, so each
 *  fuel page reads afresh the next time it is opened. Nothing is read
 *  behind the page that is open: what is typed on it stays. */
export function readAgainWhenOpened(qc: QueryClient): void {
  void qc.invalidateQueries({ queryKey: ["fuel"], refetchType: "none" });
}

/** Store what a person typed: a line changes only the numbers sent
 *  with it (null clears one). */
export async function updateFuelDay(
  day: string, body: FuelDayUpdateBody,
): Promise<FuelDay> {
  return api<FuelDay>(`/api/v2/fuel/day/${day}`, {
    method: "PATCH", json: body,
  });
}

export async function addFuelGrade(
  code: string, name: string, kind: FuelGradeKind,
  blend?: FuelGradeCreateBody["blend"],
): Promise<FuelGrades> {
  const body: FuelGradeCreateBody = { code, name, kind, ...(blend ? { blend } : {}) };
  return api<FuelGrades>(FUEL_GRADES_URL, { method: "POST", json: body });
}

export async function updateFuelGrade(
  id: number, body: FuelGradeUpdateBody,
): Promise<FuelGrades> {
  return api<FuelGrades>(`${FUEL_GRADES_URL}/${id}`, {
    method: "PATCH", json: body,
  });
}

export async function deleteFuelGrade(id: number): Promise<FuelGrades> {
  return api<FuelGrades>(`${FUEL_GRADES_URL}/${id}`, { method: "DELETE" });
}

// ── Invoices (owner, 2026-12-15) ─────────────────────────────
export type FuelInvoice = components["schemas"]["FuelInvoiceRow"];
export type FuelInvoiceList = components["schemas"]["FuelInvoiceListResponse"];
export type FuelInvoiceWrite = components["schemas"]["FuelInvoiceWriteRequest"];
type FuelInvoiceResponse = components["schemas"]["FuelInvoiceResponse"];

export const FUEL_INVOICES_URL = "/api/v2/fuel/invoices";

export function fetchFuelInvoicesPage({
  q = "", page = 1, perPage = 50,
}: { q?: string; page?: number; perPage?: number } = {}): Promise<FuelInvoiceList> {
  const qs = new URLSearchParams({ page: String(page), per_page: String(perPage) });
  if (q) qs.set("q", q);
  return api<FuelInvoiceList>(`${FUEL_INVOICES_URL}?${qs.toString()}`);
}

export function useFuelInvoices(query: { q?: string; page?: number; perPage?: number }) {
  const identity = getCurrentIdentity();
  const { q = "", page = 1, perPage = 50 } = query;
  return useQuery<FuelInvoiceList>({
    enabled: identity?.store_id != null,
    queryKey: ["fuel", "invoices", identity?.store_id, q, page, perPage],
    queryFn: () => fetchFuelInvoicesPage({ q, page, perPage }),
    retry: false,
  });
}

export function saveFuelInvoice(
  id: number | null, body: FuelInvoiceWrite,
): Promise<FuelInvoiceResponse> {
  return id == null
    ? api<FuelInvoiceResponse>(FUEL_INVOICES_URL, { method: "POST", json: body })
    : api<FuelInvoiceResponse>(`${FUEL_INVOICES_URL}/${id}`, { method: "PUT", json: body });
}

export function deleteFuelInvoice(id: number): Promise<unknown> {
  return api(`${FUEL_INVOICES_URL}/${id}`, { method: "DELETE" });
}

// ── Payments (owner, 2026-12-15) ─────────────────────────────
export type FuelOpen = components["schemas"]["FuelOpenResponse"];
export type FuelCardRow = components["schemas"]["FuelCardRow"];
export type FuelOwnFee = components["schemas"]["FuelOwnFeeRow"];
export type FuelPayment = components["schemas"]["FuelPaymentRow"];
export type FuelPaymentList = components["schemas"]["FuelPaymentListResponse"];
export type FuelPaymentWrite = components["schemas"]["FuelPaymentWriteRequest"];

const PAYMENTS_URL = "/api/v2/fuel/payments";

export function useFuelOpen() {
  const identity = getCurrentIdentity();
  return useQuery<FuelOpen>({
    enabled: identity?.store_id != null,
    queryKey: ["fuel", "payments", "open", identity?.store_id],
    queryFn: () => api<FuelOpen>(`${PAYMENTS_URL}/open`),
    retry: false,
  });
}

export function useFuelPayments(query: { page?: number; perPage?: number; q?: string } = {}) {
  const identity = getCurrentIdentity();
  const { page = 1, perPage = 50, q = "" } = query;
  return useQuery<FuelPaymentList>({
    enabled: identity?.store_id != null,
    queryKey: ["fuel", "payments", "made", identity?.store_id, page, perPage, q],
    // Every payment, page by page: an old one can still be undone.
    queryFn: () => api<FuelPaymentList>(
      `${PAYMENTS_URL}?page=${page}&per_page=${perPage}${q ? `&q=${encodeURIComponent(q)}` : ""}`,
    ),
    // The list stays on screen while a search asks for the next one.
    placeholderData: (prev) => prev,
    retry: false,
  });
}

export function setFuelCardFee(body: { day: string; code: string; fee_cents: number }) {
  return api<FuelOpen>(`${PAYMENTS_URL}/card-fee`, { method: "PUT", json: body });
}

export function addFuelFee(body: { day: string; fee_cents: number; note: string }) {
  return api<FuelOpen>(`${PAYMENTS_URL}/fees`, { method: "POST", json: body });
}

export function deleteFuelFee(id: number) {
  return api<FuelOpen>(`${PAYMENTS_URL}/fees/${id}`, { method: "DELETE" });
}

export function createFuelPayment(body: FuelPaymentWrite) {
  return api<{ payment: FuelPayment }>(PAYMENTS_URL, { method: "POST", json: body });
}

export function deleteFuelPayment(id: number) {
  return api(`${PAYMENTS_URL}/${id}`, { method: "DELETE" });
}
