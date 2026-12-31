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
export type RetailPLFigureWrite = components["schemas"]["RetailPLFigureRequest"];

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
