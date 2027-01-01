import { useQuery, type QueryClient } from "@tanstack/react-query";

import { api, ApiError } from "../lib/api";
import { fileToBase64 } from "../lib/files";
import { BELL_QUERY_KEY } from "./bell";
import type { components } from "./openapi";

// Typed straight off the FastAPI OpenAPI spec (CLAUDE.md standard).
export type Vendor = components["schemas"]["VendorRow"];
export type PriceBookItem = components["schemas"]["ItemRow"];
export type ItemList = components["schemas"]["ItemListResponse"];
export type ItemWrite = components["schemas"]["ItemCreateRequest"];
export type ItemUpdate = components["schemas"]["ItemUpdateRequest"];
export type VendorWrite = components["schemas"]["VendorWriteRequest"];
export type VendorUpdate = components["schemas"]["VendorUpdateRequest"];

export type Category = components["schemas"]["CategoryRow"];
export type PriceGroup = components["schemas"]["PriceGroupRow"];
export type ItemChange = components["schemas"]["ItemChangeRow"];

export type ItemPurchase = components["schemas"]["ItemPurchaseRow"];
export type StockRow = components["schemas"]["StockRow"];
export type StockList = components["schemas"]["StockListResponse"];
export type ItemStock = components["schemas"]["ItemStockResponse"];
export type CountedItem = components["schemas"]["CountedItem"];
export type CostUp = components["schemas"]["CostUpRow"];
export type AtRegister = components["schemas"]["AtRegisterRow"];

type ItemPurchaseList = components["schemas"]["ItemPurchaseListResponse"];
type PriceChecks = components["schemas"]["PriceChecksResponse"];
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

/** The first few items whose name has this in it, or whose UPC begins
 *  with it (the list under `FindItem`). */
export function useItemsNamed(name: string, enabled: boolean) {
  return useQuery<ItemList>({
    queryKey: ["catalog", "items", "named", name],
    queryFn: () => fetchItemsPage({
      q: name, page: 1, perPage: 8, departmentId: "", vendorId: "",
    }),
    enabled,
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

/** Every time the store bought an item, newest first. */
export function useItemPurchases(id: number, page: number, q = "") {
  return useQuery<ItemPurchaseList>({
    queryKey: ["catalog", "item", id, "purchases", page, q],
    queryFn: () => api<ItemPurchaseList>(
      `/api/v2/catalog/items/${id}/purchases?page=${page}${q ? `&q=${encodeURIComponent(q)}` : ""}`,
    ),
    placeholderData: (prev) => prev,
  });
}

/** A purchase invoice saved or deleted changes costs, stock, the
 *  prices to check and their bell, the Retail P&L and what sales made. */
export function purchasesChanged(qc: QueryClient) {
  for (const queryKey of [
    ["catalog"], ["retail-pl"], ["posimport"],
    // One paid from the register's cash is on the day's Cash Purchases.
    ["storebook"], BELL_QUERY_KEY,
    // Reconcile asks which bank row paid it.
    ["bank"],
  ]) {
    void qc.invalidateQueries({ queryKey });
  }
}

// ── Stock ────────────────────────────────────────────────────

/** An item's shelf, or the single's when it is a carton. */
export function fetchItemStock(id: number): Promise<ItemStock> {
  return api<ItemStock>(`/api/v2/catalog/items/${id}/stock`);
}

export function useItemStock(id: number) {
  return useQuery<ItemStock>({
    queryKey: ["catalog", "item", id, "stock"],
    queryFn: () => fetchItemStock(id),
  });
}

export interface StockListQuery {
  q: string;
  page: number;
  departmentId: string;
  low: boolean;
  perPage?: number;
}

/** One page of the counted items: the Stock tab and its CSV export. */
export function fetchStockPage(params: StockListQuery): Promise<StockList> {
  const qs = new URLSearchParams({ page: String(params.page) });
  if (params.perPage) qs.set("per_page", String(params.perPage));
  if (params.q) qs.set("q", params.q);
  if (params.departmentId) qs.set("department_id", params.departmentId);
  if (params.low) qs.set("low", "1");
  return api<StockList>(`/api/v2/catalog/stock?${qs}`);
}

export function useStock(params: StockListQuery) {
  return useQuery<StockList>({
    queryKey: ["catalog", "stock", params],
    queryFn: () => fetchStockPage(params),
    placeholderData: (prev) => prev,
  });
}

/** How many are on the shelf now, in single items. */
export function countItem(id: number, quantity: number): Promise<ItemStock> {
  return api<ItemStock>(`/api/v2/catalog/items/${id}/count`, {
    method: "POST", json: { quantity },
  });
}

/** Stop counting it: it leaves the Stock tab. */
export function forgetCounts(id: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/catalog/items/${id}/count`, {
    method: "DELETE",
  });
}

// ── Prices to check ──────────────────────────────────────────

export function usePriceChecks(enabled = true) {
  return useQuery<PriceChecks>({
    queryKey: ["catalog", "price-checks"],
    queryFn: () => api<PriceChecks>("/api/v2/catalog/price-checks"),
    enabled,
  });
}

/** The price a person decided on for the item and its price group;
 *  null keeps the one it has. */
export function decidePrice(
  id: number, price: number | null,
): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/catalog/items/${id}/price`, {
    method: "POST", json: { price },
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

/** What a 409 asks the person before it saves, or null. */
function questionOf<T extends object>(
  err: unknown, code: string,
): Partial<T> | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const detail = (err.body as { detail?: unknown } | null)?.detail as
    (Partial<T> & { code?: string }) | undefined;
  return detail?.code === code ? detail : null;
}

/** Saving a price that other items of its price group share asks first
 *  (409 `price_group`): how many more change, and the group's name. */
export function groupPriceQuestion(
  err: unknown,
): { group: string; count: number } | null {
  const asked = questionOf<{ group: string; count: number }>(err, "price_group");
  return asked && { group: asked.group ?? "", count: asked.count ?? 0 };
}

/** Verifying an invoice whose goods were counted the day they came asks
 *  if they came after the count (409 `counted_same_day`): the item, how
 *  many more there are, and that day. */
export function countQuestion(
  err: unknown,
): { item: string; more: number; date: string } | null {
  const asked = questionOf<{ item: string; more: number; date: string }>(
    err, "counted_same_day",
  );
  return asked && {
    item: asked.item ?? "", more: asked.more ?? 0, date: asked.date ?? "",
  };
}

export interface SameInvoice {
  invoice_id: number; number: string; date: string; total: number;
}

/** Saving an invoice that looks like one saved already asks if it is the
 *  same paper (409 `same_invoice`): that one. */
export function sameInvoiceQuestion(err: unknown): SameInvoice | null {
  const asked = questionOf<SameInvoice>(err, "same_invoice");
  return asked?.invoice_id == null ? null : {
    invoice_id: asked.invoice_id, number: asked.number ?? "",
    date: asked.date ?? "", total: asked.total ?? 0,
  };
}

/** The box of an invoice the server refused it for, or null: the same
 *  number of the same vendor twice, a vendor deleted meanwhile. */
export function refusedBox(err: unknown): "number" | "vendor" | null {
  if (!(err instanceof ApiError)) return null;
  if (/^Invoice .* already exists/.test(err.message)) return "number";
  return err.message.startsWith("Vendor not found") ? "vendor" : null;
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
 *  UPC) and/or the shared product. Read-only. `byHand`: a person typed
 *  it, so it may be the vendor's own number for an item; on an invoice,
 *  of its vendor. */
export function lookupScanCode(
  code: string, byHand = false, vendorId: number | null = null,
): Promise<ScanLookup> {
  const qs = new URLSearchParams({
    code, ...(byHand && { by_hand: "true" }),
    ...(byHand && vendorId != null && { vendor_id: String(vendorId) }),
  });
  return api<ScanLookup>(`/api/v2/catalog/products/lookup?${qs}`);
}

export type ScannedCode = components["schemas"]["ScannedCode"];

/** The same for everything that was scanned for an invoice, in one go:
 *  an answer for each, in their order. It is a POST only because so many
 *  codes fit in no address; it writes nothing. */
export async function lookupScanCodes(
  codes: ScannedCode[], vendorId: number | null,
): Promise<ScanLookup[]> {
  const answer = await api<components["schemas"]["ScanLookupsResponse"]>(
    "/api/v2/catalog/products/lookup",
    { method: "POST", json: { codes, vendor_id: vendorId } },
  );
  return answer.found;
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
export type InvoiceCounts = components["schemas"]["InvoiceTabCounts"];
export type VendorOwed = components["schemas"]["VendorOwedRow"];
export type InvoiceSaved = components["schemas"]["InvoiceResponse"];
type VendorsOwed = components["schemas"]["VendorsOwedResponse"];
type PayInvoices = components["schemas"]["PayInvoicesRequest"];
type PaidInvoices = components["schemas"]["PaidInvoicesResponse"];

export interface InvoiceListQuery {
  q: string;
  page: number;
  vendorId?: string;
  /** "" = every invoice; to_verify, not_paid, cash, check, bank. */
  tab: string;
  /** The first and the last invoice date; both "" = all of them. */
  start?: string;
  end?: string;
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
  if (params.tab) qs.set("tab", params.tab);
  if (params.start) qs.set("start", params.start);
  if (params.end) qs.set("end", params.end);
  return api<InvoiceList>(`/api/v2/catalog/invoices?${qs}`);
}

export function useInvoices(params: InvoiceListQuery) {
  return useQuery<InvoiceList>({
    queryKey: ["catalog", "invoices", params],
    queryFn: () => fetchInvoicesPage(params),
    placeholderData: (prev) => prev,
  });
}

/** What each vendor is still owed, the next one due on top. */
export function useVendorsOwed(enabled: boolean) {
  return useQuery<VendorsOwed>({
    queryKey: ["catalog", "invoices", "owed"],
    queryFn: () => api<VendorsOwed>("/api/v2/catalog/invoices/owed"),
    enabled,
  });
}

/** A vendor's unpaid invoices, all of them, the first due on top. */
export function useUnpaidInvoices(vendorId: number) {
  return useQuery<InvoiceList>({
    queryKey: ["catalog", "invoices", "unpaid", vendorId],
    queryFn: () => fetchInvoicesPage({
      q: "", page: 1, perPage: 200, tab: "not_paid", vendorId: String(vendorId),
      sort: "due", dir: "asc",
    }),
  });
}

/** One payment for one invoice or several of one vendor. */
export async function payInvoices(body: PayInvoices): Promise<PaidInvoices> {
  return api<PaidInvoices>("/api/v2/catalog/invoices/pay", {
    method: "POST", json: body,
  });
}

/** Takes a payment back: they are not paid yet. */
export async function unpayInvoices(ids: number[]): Promise<PaidInvoices> {
  return api<PaidInvoices>("/api/v2/catalog/invoices/unpay", {
    method: "POST", json: { invoice_ids: ids },
  });
}

export function useInvoice(id: number | null) {
  return useQuery<InvoiceSaved>({
    enabled: id != null,
    queryKey: ["catalog", "invoice", id],
    // The form copies the invoice once, so it never starts from an old
    // copy (paid since from the list, changed by somebody else).
    gcTime: 0,
    queryFn: () => api<InvoiceSaved>(`/api/v2/catalog/invoices/${id}`),
  });
}

export async function createInvoice(
  body: InvoiceWrite,
): Promise<InvoiceSaved> {
  return api<InvoiceSaved>("/api/v2/catalog/invoices", {
    method: "POST", json: body,
  });
}

export async function updateInvoice(
  // Partial: openapi-typescript marks server-defaulted fields
  // (clear_due_date) required; the API treats absent fields as
  // "leave unchanged".
  id: number, body: Partial<InvoiceUpdate>,
): Promise<InvoiceSaved> {
  return api<InvoiceSaved>(`/api/v2/catalog/invoices/${id}`, {
    method: "PUT", json: body,
  });
}

export async function deleteInvoice(id: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/catalog/invoices/${id}`, {
    method: "DELETE",
  });
}
