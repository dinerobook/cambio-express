import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import type { components } from "./openapi";

// ── A store's override (the store page's module switches) ──

type StoreOverrideResponse = components["schemas"]["StoreOverrideResponse"];

export async function setStoreOverride(
  key: string,
  storeId: number,
  enabled: boolean,
): Promise<StoreOverrideResponse> {
  return api<StoreOverrideResponse>(
    `/api/v2/feature-flags/${key}/stores/${storeId}`,
    { method: "PUT", json: { enabled } },
  );
}

export async function clearStoreOverride(
  key: string,
  storeId: number,
): Promise<void> {
  await api(`/api/v2/feature-flags/${key}/stores/${storeId}`, {
    method: "DELETE",
  });
}

// ── Discounts ───────────────────────────────────────────────

export type DiscountCodeRow = components["schemas"]["DiscountCodeRow"];

interface DiscountCodeListResponse {
  rows: DiscountCodeRow[];
  total: number;
}

interface DiscountCodeResponse {
  discount: DiscountCodeRow;
}

export function useDiscounts() {
  return useQuery<DiscountCodeListResponse>({
    // Under the platform prefix, so a billing change that refreshes
    // ["superadmin"] refreshes this list too.
    queryKey: ["superadmin", "discounts"],
    queryFn: () =>
      api<DiscountCodeListResponse>("/api/v2/superadmin/discounts"),
  });
}

export async function toggleDiscount(
  discountId: number,
  isActive: boolean,
): Promise<DiscountCodeResponse> {
  return api<DiscountCodeResponse>(
    `/api/v2/superadmin/discounts/${discountId}/toggle`,
    { method: "POST", json: { is_active: isActive } },
  );
}
