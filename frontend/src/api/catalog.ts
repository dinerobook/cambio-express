import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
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
  return api<ItemList>(`/api/v2/catalog/items?${qs}`);
}

export function useItems(params: ItemListQuery) {
  return useQuery<ItemList>({
    queryKey: ["catalog", "items", params],
    queryFn: () => fetchItemsPage(params),
    placeholderData: (prev) => prev,
  });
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
