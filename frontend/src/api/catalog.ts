import { useQuery } from "@tanstack/react-query";

import { api, ApiError } from "../lib/api";
import { fileToBase64 } from "../lib/files";
import type { components } from "./openapi";

// Typed straight off the FastAPI OpenAPI spec (CLAUDE.md standard).
export type Vendor = components["schemas"]["VendorRow"];
export type PriceBookItem = components["schemas"]["ItemRow"];
export type ItemList = components["schemas"]["ItemListResponse"];
export type ItemWrite = components["schemas"]["ItemWriteRequest"];
export type ItemUpdate = components["schemas"]["ItemUpdateRequest"];
export type VendorWrite = components["schemas"]["VendorWriteRequest"];
export type VendorUpdate = components["schemas"]["VendorUpdateRequest"];

export type Category = components["schemas"]["CategoryRow"];
export type PriceGroup = components["schemas"]["PriceGroupRow"];
export type ItemChange = components["schemas"]["ItemChangeRow"];

type ItemChangeList = components["schemas"]["ItemChangeListResponse"];
type CategoryList = components["schemas"]["CategoryListResponse"];
type PriceGroupList = components["schemas"]["PriceGroupListResponse"];
type VendorListResponse = components["schemas"]["VendorListResponse"];
type VendorResponse = components["schemas"]["VendorResponse"];
type ItemResponse = components["schemas"]["ItemResponse"];

/** The store's vendors. `withInvoices`: a deleted one that still has
 *  invoices too, to look those up by. */
export function useVendors(withInvoices = false) {
  const qs = withInvoices ? "?with_invoices=1" : "";
  return useQuery<VendorListResponse>({
    queryKey: ["catalog", "vendors", withInvoices],
    queryFn: () =>
      api<VendorListResponse>(`/api/v2/catalog/vendors${qs}`),
  });
}

export interface ItemListQuery {
  q: string;
  page: number;
  departmentId: string;
  vendorId: string;
  categoryId?: string;
  priceGroupId?: string;
  sort?: string;
  dir?: string;
  perPage?: number;
}

/** One page of the price book — the request the page and its CSV
 *  export both make. */
export function fetchItemsPage(params: ItemListQuery): Promise<ItemList> {
  const qs = new URLSearchParams({ page: String(params.page) });
  if (params.perPage) qs.set("per_page", String(params.perPage));
  if (params.sort) qs.set("sort", params.sort);
  if (params.dir) qs.set("dir", params.dir);
  if (params.q) qs.set("q", params.q);
  if (params.departmentId) qs.set("department_id", params.departmentId);
  if (params.vendorId) qs.set("vendor_id", params.vendorId);
  if (params.categoryId) qs.set("category_id", params.categoryId);
  if (params.priceGroupId) qs.set("price_group_id", params.priceGroupId);
  return api<ItemList>(`/api/v2/catalog/items?${qs}`);
}

export function useItems(params: ItemListQuery) {
  return useQuery<ItemList>({
    queryKey: ["catalog", "items", params],
    queryFn: () => fetchItemsPage(params),
    placeholderData: (prev) => prev,
  });
}

/** One item, for its page. Never from the cache: the page's boxes start
 *  from this answer, so an old one would be typed over a newer save. */
export function useItem(id: number | null) {
  return useQuery<ItemResponse>({
    queryKey: ["catalog", "item", id],
    queryFn: () => api<ItemResponse>(`/api/v2/catalog/items/${id}`),
    enabled: id != null,
    gcTime: 0,
  });
}

/** Every price and cost an item had, newest first. */
export function useItemChanges(id: number, page: number) {
  return useQuery<ItemChangeList>({
    queryKey: ["catalog", "item", id, "changes", page],
    queryFn: () =>
      api<ItemChangeList>(`/api/v2/catalog/items/${id}/changes?page=${page}`),
    placeholderData: (prev) => prev,
  });
}

export function useCategories(enabled = true) {
  return useQuery<CategoryList>({
    queryKey: ["catalog", "categories"],
    queryFn: () => api<CategoryList>("/api/v2/catalog/categories"),
    enabled,
  });
}

export function usePriceGroups(enabled = true) {
  return useQuery<PriceGroupList>({
    queryKey: ["catalog", "price-groups"],
    queryFn: () => api<PriceGroupList>("/api/v2/catalog/price-groups"),
    enabled,
  });
}

/** Add a category, or give one another name. */
export async function saveCategory(
  id: number | null, body: { name: string },
): Promise<Category> {
  const res = await api<components["schemas"]["CategoryResponse"]>(
    `/api/v2/catalog/categories${id == null ? "" : `/${id}`}`,
    { method: id == null ? "POST" : "PUT", json: body },
  );
  return res.category;
}

/** Its items stay, with no category. */
export async function deleteCategory(id: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/catalog/categories/${id}`, {
    method: "DELETE",
  });
}

/** Add a price group, or change one. A price goes on every item in it. */
export async function savePriceGroup(
  id: number | null, body: { name: string; price?: number },
): Promise<PriceGroup> {
  const res = await api<components["schemas"]["PriceGroupResponse"]>(
    `/api/v2/catalog/price-groups${id == null ? "" : `/${id}`}`,
    { method: id == null ? "POST" : "PUT", json: body },
  );
  return res.price_group;
}

/** Its items stay, each at the price it has. */
export async function deletePriceGroup(id: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/catalog/price-groups/${id}`, {
    method: "DELETE",
  });
}

/** Put items in a category or price group and take others out. An item
 *  that joins a group takes its price; `price` only when the group has
 *  none yet. */
export async function changeListItems(
  kind: "category" | "group", id: number,
  body: { add?: number[]; remove?: number[]; price?: number },
): Promise<Category | PriceGroup> {
  if (kind === "category") {
    const res = await api<components["schemas"]["CategoryResponse"]>(
      `/api/v2/catalog/categories/${id}/items`, { method: "POST", json: body },
    );
    return res.category;
  }
  const res = await api<components["schemas"]["PriceGroupResponse"]>(
    `/api/v2/catalog/price-groups/${id}/items`, { method: "POST", json: body },
  );
  return res.price_group;
}

/** Saving a price that other items of its price group share asks first
 *  (409 `price_group`): how many more change, and the group's name. */
export function groupPriceQuestion(
  err: unknown,
): { group: string; count: number } | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const detail = (err.body as { detail?: unknown } | null)?.detail as
    { code?: string; group?: string; count?: number } | undefined;
  return detail?.code === "price_group"
    ? { group: detail.group ?? "", count: detail.count ?? 0 } : null;
}

export async function createVendor(body: VendorWrite): Promise<VendorResponse> {
  return api<VendorResponse>("/api/v2/catalog/vendors", {
    method: "POST", json: body,
  });
}

export async function updateVendor(
  id: number, body: VendorUpdate,
): Promise<VendorResponse> {
  return api<VendorResponse>(`/api/v2/catalog/vendors/${id}`, {
    method: "PUT", json: body,
  });
}

/** Off the list for good; its invoices keep its name, its items stay
 *  with no vendor. */
export async function deleteVendor(id: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/catalog/vendors/${id}`, {
    method: "DELETE",
  });
}

export async function createItem(body: ItemWrite): Promise<ItemResponse> {
  return api<ItemResponse>("/api/v2/catalog/items", {
    method: "POST", json: body,
  });
}

export async function updateItem(
  id: number, body: ItemUpdate,
): Promise<ItemResponse> {
  return api<ItemResponse>(`/api/v2/catalog/items/${id}`, {
    method: "PUT", json: body,
  });
}

/** Off the price book; past sales and invoices keep their figures. */
export async function deleteItem(id: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/catalog/items/${id}`, {
    method: "DELETE",
  });
}

// ── Universal products: scan lookup + Modisoft import ────────

export type ScanLookup = components["schemas"]["ScanLookupResponse"];
export type ModisoftImportReport = components["schemas"]["ModisoftImportResponse"];
export type ImportIssue = components["schemas"]["ImportIssueRow"];

/** What a scanned code is: this store's item (any spelling of the
 *  barcode) and/or the shared product. Read-only. */
export function lookupScanCode(code: string): Promise<ScanLookup> {
  const qs = new URLSearchParams({ code });
  return api<ScanLookup>(`/api/v2/catalog/products/lookup?${qs}`);
}

/** Check (`apply: false`, writes nothing) or import a Modisoft price
 *  book export. The same file is sent both times. */
export async function importModisoftPriceBook(
  file: File, opts: { apply: boolean; updateExisting: boolean },
): Promise<ModisoftImportReport> {
  return api<ModisoftImportReport>("/api/v2/catalog/import/modisoft", {
    method: "POST",
    json: {
      content_base64: await fileToBase64(file),
      apply: opts.apply,
      update_existing: opts.updateExisting,
    },
  });
}

// ── Purchase invoices (P3) ───────────────────────────────────

export type InvoiceRow = components["schemas"]["InvoiceRow"];
export type InvoiceDetail = components["schemas"]["InvoiceDetail"];
export type InvoiceLineRow = components["schemas"]["InvoiceLineRow"];
export type InvoiceList = components["schemas"]["InvoiceListResponse"];
export type InvoiceWrite = components["schemas"]["InvoiceWriteRequest"];
export type InvoiceUpdate = components["schemas"]["InvoiceUpdateRequest"];
type InvoiceResponse = components["schemas"]["InvoiceResponse"];

export interface InvoiceListQuery {
  q: string;
  page: number;
  vendorId: string;
  status: string;
  sort?: string;
  dir?: string;
  perPage?: number;
}

/** One page of the purchase invoices list — the request the page and
 *  its CSV export both make. */
export function fetchInvoicesPage(params: InvoiceListQuery): Promise<InvoiceList> {
  const qs = new URLSearchParams({ page: String(params.page) });
  if (params.perPage) qs.set("per_page", String(params.perPage));
  if (params.sort) qs.set("sort", params.sort);
  if (params.dir) qs.set("dir", params.dir);
  if (params.q) qs.set("q", params.q);
  if (params.vendorId) qs.set("vendor_id", params.vendorId);
  if (params.status) qs.set("status", params.status);
  return api<InvoiceList>(`/api/v2/catalog/invoices?${qs}`);
}

export function useInvoices(params: InvoiceListQuery) {
  return useQuery<InvoiceList>({
    queryKey: ["catalog", "invoices", params],
    queryFn: () => fetchInvoicesPage(params),
    placeholderData: (prev) => prev,
  });
}

export function useInvoice(id: number | null) {
  return useQuery<InvoiceResponse>({
    enabled: id != null,
    queryKey: ["catalog", "invoice", id],
    // The form copies the invoice once, so it never starts from an old
    // copy (paid since from the list, changed by somebody else).
    gcTime: 0,
    queryFn: () => api<InvoiceResponse>(`/api/v2/catalog/invoices/${id}`),
  });
}

export async function createInvoice(
  body: InvoiceWrite,
): Promise<InvoiceResponse> {
  return api<InvoiceResponse>("/api/v2/catalog/invoices", {
    method: "POST", json: body,
  });
}

export async function updateInvoice(
  // Partial: openapi-typescript marks server-defaulted fields
  // (clear_due_date, update_item_costs) required; the API treats
  // absent fields as "leave unchanged".
  id: number, body: Partial<InvoiceUpdate>,
): Promise<InvoiceResponse> {
  return api<InvoiceResponse>(`/api/v2/catalog/invoices/${id}`, {
    method: "PUT", json: body,
  });
}

export async function deleteInvoice(id: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/catalog/invoices/${id}`, {
    method: "DELETE",
  });
}
