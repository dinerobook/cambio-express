// The Retail P&L — typed client for /api/v2/retail-pl. Shapes come from
// the generated OpenAPI types; money is integer cents.
import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import type { IsoRange } from "../lib/dateRanges";
import type { components } from "./openapi";

export type RetailPL = components["schemas"]["RetailPLResponse"];
export type RetailPLLine = components["schemas"]["RetailPLLine"];
export type RetailPLFuel = components["schemas"]["RetailPLFuel"];
export type RetailPLLeftOut = components["schemas"]["RetailPLLeftOut"];
export type RetailPLEntries = components["schemas"]["RetailPLEntriesResponse"];
export type RetailPLEntry = components["schemas"]["RetailPLEntryRow"];
export type RetailPLOption = components["schemas"]["RetailPLOption"];
export type RetailPLFigureWrite = components["schemas"]["RetailPLFigureRequest"];
export type RetailPLEntryWrite = components["schemas"]["RetailPLEntryRequest"];

const URL = "/api/v2/retail-pl";

export function useRetailPL({ from, to }: IsoRange, on = true) {
  const store = getCurrentIdentity()?.store_id;
  return useQuery<RetailPL>({
    enabled: store != null && on,
    // The books change on other pages: coming back reads them again.
    staleTime: 0,
    queryKey: ["retail-pl", store, "statement", from, to],
    queryFn: () => api<RetailPL>(`${URL}?from=${from}&to=${to}`),
  });
}

/** What people typed on these dates, and what an amount can be for. */
export function useRetailPLEntries({ from, to }: IsoRange, on = true) {
  const store = getCurrentIdentity()?.store_id;
  return useQuery<RetailPLEntries>({
    enabled: store != null && on,
    // The books change on other pages: coming back reads them again.
    staleTime: 0,
    queryKey: ["retail-pl", store, "entries", from, to],
    queryFn: () => api<RetailPLEntries>(`${URL}/entries?from=${from}&to=${to}`),
  });
}

/** Type an amount, or change the one with `id`. */
export async function saveRetailPLEntry(
  id: number | null, body: RetailPLEntryWrite,
): Promise<void> {
  await api(id == null ? `${URL}/entries` : `${URL}/entries/${id}`, {
    method: id == null ? "POST" : "PUT", json: body,
  });
}

export async function deleteRetailPLEntry(id: number): Promise<void> {
  await api(`${URL}/entries/${id}`, { method: "DELETE" });
}

/** Change a month's automatic figure; null goes back to it. */
export async function changeFigure(body: RetailPLFigureWrite): Promise<void> {
  await api(`${URL}/figures`, { method: "PUT", json: body });
}

/** Count a bank category on the statement, or leave it out. */
export async function countBankLine(slug: string, counted: boolean): Promise<void> {
  await api(`${URL}/bank-lines/${encodeURIComponent(slug)}`, {
    method: "PUT", json: { counted },
  });
}
