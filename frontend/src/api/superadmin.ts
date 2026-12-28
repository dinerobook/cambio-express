// Superadmin API hooks. Backed by /api/v2/superadmin/*.
//
// First slice: stores list. Controls dashboard, anomaly feed,
// audit log, announcements / discounts / feature-flag CRUD,
// and impersonation ship in subsequent PRs.

import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { canDo } from "../lib/access";
import { getCurrentIdentity } from "../lib/auth";
import type { PillTone } from "../components/ui";
import type { components } from "./openapi";

/** Resend email event → Pill tone for the superadmin email log.
 *  Delivered / opened / clicked are completed outcomes (success),
 *  not live state. */
export const EMAIL_EVENT_TONES: Record<string, PillTone> = {
  "email.sent":             "neutral",
  "email.delivered":        "success",
  "email.opened":           "success",
  "email.clicked":          "success",
  "email.delivery_delayed": "warning",
  "email.bounced":          "negative",
  "email.complained":       "negative",
};

export type SuperadminStoreDetailResponse = components["schemas"]["SuperadminStoreDetailResponse"];

// POST body — mirrors the legacy form. `plan` defaults to "trial"
// server-side if omitted, but we always send it to avoid relying
// on the default.
export interface SuperadminStoreCreateBody {
  name: string;
  slug: string;
  email?: string;
  phone?: string;
  address?: string;
  // The rest of the US address (lib/address.ts).
  address_line2?: string;
  city?: string;
  state?: string;
  zip_code?: string;
  plan?: string;
  business_type?: string;
  // The store's first Admin: the five fields every new login has
  // (components/LoginFields.tsx).
  admin_name: string;
  admin_email: string;
  admin_phone?: string;
  admin_address?: string;
  admin_address_line2?: string;
  admin_city?: string;
  admin_state?: string;
  admin_zip_code?: string;
  admin_password: string;
}

// PATCH body — every field optional. Only keys present are applied.
export interface SuperadminStoreUpdateBody {
  name?: string;
  slug?: string;
  email?: string;
  phone?: string;
  address?: string;
  // The rest of the US address (lib/address.ts).
  address_line2?: string;
  city?: string;
  state?: string;
  zip_code?: string;
  plan?: string;
  business_type?: string;
  federal_tax_rate?: number;
}

export type SuperadminStoreRow = components["schemas"]["SuperadminStoreRow"];

export type SuperadminStoreListResponse = components["schemas"]["SuperadminStoreListResponse"];

export function useSuperadminStores() {
  const identity = getCurrentIdentity();
  return useQuery<SuperadminStoreListResponse>({
    enabled: canDo("sa_stores.read"),
    queryKey: ["superadmin", "stores", identity?.user_id],
    queryFn: () =>
      api<SuperadminStoreListResponse>("/api/v2/superadmin/stores"),
  });
}

/** One page of the platform stores list: server search over name /
 *  slug / email, sort and paging. Pickers that need every store keep
 *  ``useSuperadminStores``. */
export interface SuperadminStoresQuery {
  q: string; sort?: string; dir?: string; page: number; perPage: number;
  /** "trial", "paid" (Basic or Pro) or "inactive" (cancelled). */
  plan?: string;
  /** "on" or "off": the store's switch. */
  status?: string;
}

/** One page of Platform → Stores — the request the page and its CSV
 *  export both make. */
export function fetchSuperadminStoresPage(
  opts: SuperadminStoresQuery,
): Promise<SuperadminStoreListResponse> {
  const { q, sort = "", dir = "desc", page, perPage, plan = "", status = "" } = opts;
  const qs = new URLSearchParams({
    q, sort, dir, page: String(page), per_page: String(perPage),
  });
  if (plan) qs.set("plan", plan);
  if (status) qs.set("status", status);
  return api<SuperadminStoreListResponse>(`/api/v2/superadmin/stores?${qs}`);
}

export function useSuperadminStoresPage(opts: SuperadminStoresQuery) {
  const identity = getCurrentIdentity();
  const { q, sort = "", dir = "desc", page, perPage, plan = "", status = "" } = opts;
  return useQuery<SuperadminStoreListResponse>({
    enabled: canDo("sa_stores.read"),
    queryKey: [
      "superadmin", "stores", identity?.user_id, "page",
      q, sort, dir, page, perPage, plan, status,
    ],
    queryFn: () => fetchSuperadminStoresPage(opts),
    placeholderData: (prev) => prev,
  });
}

export type SuperadminAuditRow = components["schemas"]["SuperadminAuditRow"];

export type SuperadminAuditListResponse = components["schemas"]["SuperadminAuditListResponse"];

// Single-store detail (used by the edit-form prefill). Disabled
// when storeId is null/undefined so the create-form path skips
// the fetch entirely.
export function useSuperadminStore(storeId: number | null | undefined) {
  const identity = getCurrentIdentity();
  return useQuery<SuperadminStoreDetailResponse>({
    enabled:
      canDo("sa_stores.read") &&
      storeId !== null && storeId !== undefined &&
      Number.isFinite(storeId),
    queryKey: ["superadmin", "store", storeId, identity?.user_id],
    queryFn: () =>
      api<SuperadminStoreDetailResponse>(
        `/api/v2/superadmin/stores/${storeId}`,
      ),
  });
}

export async function createSuperadminStore(
  body: SuperadminStoreCreateBody,
): Promise<SuperadminStoreDetailResponse> {
  return api<SuperadminStoreDetailResponse>(
    "/api/v2/superadmin/stores",
    { method: "POST", json: body },
  );
}

export async function updateSuperadminStore(
  storeId: number, body: SuperadminStoreUpdateBody,
): Promise<SuperadminStoreDetailResponse> {
  return api<SuperadminStoreDetailResponse>(
    `/api/v2/superadmin/stores/${storeId}`,
    { method: "PATCH", json: body },
  );
}

/** One page of the platform audit log — the request the page and
 *  its CSV export both make. `q` is the search box (the server
 *  matches who, the details, the target and the action with a space
 *  for "_"); `actions` are the action slugs whose words in the
 *  reader's language hold it (`auditActionsMatching`), so a search in
 *  Spanish finds rows too. */
export function fetchSuperadminAuditLog(
  page = 1, q = "", perPage = 50, actions: string[] = [],
): Promise<SuperadminAuditListResponse> {
  const p = new URLSearchParams();
  p.set("page", String(page));
  p.set("per_page", String(perPage));
  if (q) p.set("q", q);
  if (q && actions.length > 0) p.set("actions", actions.join(","));
  return api<SuperadminAuditListResponse>(
    `/api/v2/superadmin/audit-log?${p.toString()}`,
  );
}

export function useSuperadminAuditLog(
  page = 1, q = "", perPage = 50, actions: string[] = [],
) {
  const identity = getCurrentIdentity();
  return useQuery<SuperadminAuditListResponse>({
    enabled: canDo("sa_audit_log.read"),
    queryKey: [
      "superadmin", "audit-log", identity?.user_id, page, q, perPage, actions.join(","),
    ],
    queryFn: () => fetchSuperadminAuditLog(page, q, perPage, actions),
    placeholderData: (prev) => prev,
  });
}

type Schemas = components["schemas"];

export type SuperadminDashboardData = Schemas["SuperadminDashboardResponse"];

export function useSuperadminDashboard() {
  return useQuery<SuperadminDashboardData>({
    enabled: canDo("sa_dashboard.read"),
    queryKey: ["superadmin", "dashboard"],
    queryFn: () =>
      api<SuperadminDashboardData>("/api/v2/superadmin/dashboard"),
  });
}

export type SuperadminUserRow = Schemas["SuperadminUserRow"];
type SuperadminUserListResponse = Schemas["SuperadminUserListResponse"];

/** One search over every field (owner, 2026-12-08: no role or store
 *  filter). */
export interface SuperadminUsersQuery {
  q?: string; page?: number; perPage?: number;
}

/** One page of Platform → Users. */
export function fetchSuperadminUsers(
  opts: SuperadminUsersQuery,
): Promise<SuperadminUserListResponse> {
  const params = new URLSearchParams();
  if (opts.q) params.set("q", opts.q);
  if (opts.page && opts.page > 1) params.set("page", String(opts.page));
  if (opts.perPage) params.set("per_page", String(opts.perPage));
  const qs = params.toString() ? `?${params}` : "";
  return api<SuperadminUserListResponse>(`/api/v2/superadmin/users${qs}`);
}

export function useSuperadminUsers(opts: SuperadminUsersQuery) {
  return useQuery<SuperadminUserListResponse>({
    enabled: canDo("sa_users.read"),
    queryKey: ["superadmin", "users", opts.q, opts.page, opts.perPage],
    queryFn: () => fetchSuperadminUsers(opts),
    placeholderData: (prev) => prev,
  });
}

export async function toggleUserActive(userId: number) {
  return api<Schemas["SuperadminToggleActiveResponse"]>(
    `/api/v2/superadmin/users/${userId}/toggle-active`,
    { method: "POST" },
  );
}

export async function resetUser2FA(userId: number) {
  return api<Schemas["OkResponse"]>(
    `/api/v2/superadmin/users/${userId}/reset-2fa`,
    { method: "POST" },
  );
}

export async function forcePasswordReset(userId: number) {
  return api<Schemas["SuperadminTempPasswordResponse"]>(
    `/api/v2/superadmin/users/${userId}/force-password-reset`,
    { method: "POST" },
  );
}

export async function revokeUserSessions(userId: number) {
  return api<Schemas["SuperadminRevokeSessionsResponse"]>(
    `/api/v2/superadmin/users/${userId}/revoke-sessions`,
    { method: "POST" },
  );
}

/** Sign in as the person; every action is recorded "via
 *  superadmin" (or "via staff"). There is no view-only session. */
export async function impersonateUser(userId: number) {
  return api<Schemas["SuperadminImpersonateResponse"]>(
    `/api/v2/superadmin/impersonate/${userId}`,
    { method: "POST" },
  );
}

/** Ends an impersonation on the server (audit row + the customer's
 *  access cookie dropped). Call through `lib/impersonation.ts`,
 *  which also restores the superadmin's own session. */
export async function stopImpersonationRequest() {
  return api<Schemas["OkResponse"]>(
    "/api/v2/superadmin/impersonate/stop",
    { method: "POST" },
  );
}

export interface ExtendTrialResponse {
  ok: boolean;
  plan: string;
  trial_ends_at: string;
  grace_ends_at: string;
  trial_status: string;
}

/** `days` counts from the later of the trial's current end and
 *  today; `endsOn` (YYYY-MM-DD) sets the end date instead. */
export async function extendTrial(
  storeId: number,
  opts: { days?: number; endsOn?: string } = {},
) {
  const json: { days?: number; ends_on?: string } = {};
  if (opts.endsOn) json.ends_on = opts.endsOn;
  else json.days = opts.days ?? 14;
  return api<ExtendTrialResponse>(
    `/api/v2/superadmin/stores/${storeId}/extend-trial`,
    { method: "POST", json },
  );
}

export interface CompPlanResponse {
  ok: boolean;
  plan: string;
  billing_cycle: string;
  comped: boolean;
  comped_at: string;
  comp_reason: string;
  /** The store's Stripe subscription was paused (collection
   *  voided) as part of this call. */
  stripe_paused: boolean;
  /** The store's Stripe subscription was resumed as part of this
   *  call. */
  stripe_resumed: boolean;
}

/** Put a store on a free Basic/Pro plan. A paying store keeps its
 *  Stripe subscription but collection is paused, so nothing is
 *  invoiced until `endComp`. 503 when Stripe is not configured,
 *  502 when the pause fails (the plan is then left untouched). */
export async function compStore(
  storeId: number, body: { plan: "basic" | "pro"; reason: string },
) {
  return api<CompPlanResponse>(
    `/api/v2/superadmin/stores/${storeId}/comp-plan`,
    { method: "POST", json: body },
  );
}

/** End a comp: resumes Stripe collection and puts the plan back to
 *  what the subscription pays for; with no subscription the store
 *  gets a fresh trial window. 409 when the store is not comped. */
export async function endComp(storeId: number) {
  return api<CompPlanResponse>(
    `/api/v2/superadmin/stores/${storeId}/end-comp`,
    { method: "POST" },
  );
}

export interface StoreFeatureRow {
  key: string;
  label: string;
  description: string;
  kind: "module" | "addon" | "flag" | "email";
  /** What the store gets with no override: the business-type
   *  bundle for modules, the global default otherwise. */
  default: boolean;
  /** The per-store override when one is set. */
  override: boolean | null;
  /** What the store's users see right now. */
  effective: boolean;
}

export interface StoreFeatureListResponse {
  store_id: number;
  business_type: string;
  rows: StoreFeatureRow[];
}

export function useStoreFeatures(storeId: number | undefined) {
  return useQuery<StoreFeatureListResponse>({
    enabled: storeId != null,
    queryKey: ["superadmin", "store-features", storeId],
    queryFn: () =>
      api<StoreFeatureListResponse>(
        `/api/v2/superadmin/stores/${storeId}/features`,
      ),
  });
}

export type RetentionDryRunResponse = Schemas["SuperadminRetentionDryRunResponse"];

export async function retentionDryRun() {
  return api<RetentionDryRunResponse>(
    `/api/v2/superadmin/retention-dry-run`,
    { method: "GET" },
  );
}

/** "Keep this store's data": the deletion date comes off; the store
 *  stays cancelled and is listed under "Data kept". */
export async function clearStoreRetention(storeId: number) {
  return api<Schemas["SuperadminClearRetentionResponse"]>(
    `/api/v2/superadmin/stores/${storeId}/clear-retention`,
    { method: "POST" },
  );
}

/** Undo a kept store: its data gets a deletion date again, a full
 *  retention window from today. 409 for a store with a plan or a
 *  date already. */
export async function restartStoreRetention(storeId: number) {
  return api<Schemas["SuperadminRestartRetentionResponse"]>(
    `/api/v2/superadmin/stores/${storeId}/restart-retention`,
    { method: "POST" },
  );
}

export async function toggleStoreActive(storeId: number) {
  return api<Schemas["SuperadminToggleActiveResponse"]>(
    `/api/v2/superadmin/stores/${storeId}/toggle-active`,
    { method: "POST" },
  );
}

export interface StoreCreditResult {
  ok: boolean;
  amount_cents: number;
  stripe_txn_id: string;
}

// Issue a goodwill credit to a store's Stripe customer balance.
// `amountCents` is the POSITIVE credit size in cents (the backend
// negates it for Stripe). Surfaces 409 (no Stripe customer), 422
// (bad amount), 502/503 (Stripe error / not configured) as ApiError.
export async function creditStore(
  storeId: number, amountCents: number, reason: string,
) {
  return api<StoreCreditResult>(
    `/api/v2/superadmin/stores/${storeId}/credit`,
    { method: "POST", json: { amount_cents: amountCents, reason } },
  );
}

export interface StoreFreezeResult {
  ok: boolean;
  frozen: boolean;
  frozen_at: string;
  frozen_reason: string;
}

// Suspend a store (PR C). Its users get gated to a "suspended, contact
// support" screen. Re-subscribing does NOT lift it — only unfreezeStore.
export async function freezeStore(storeId: number, reason: string) {
  return api<StoreFreezeResult>(
    `/api/v2/superadmin/stores/${storeId}/freeze`,
    { method: "POST", json: { reason } },
  );
}

// Lift a store's suspension so its users can use the app again.
export async function unfreezeStore(storeId: number) {
  return api<StoreFreezeResult>(
    `/api/v2/superadmin/stores/${storeId}/unfreeze`,
    { method: "POST" },
  );
}

export async function emailStore(storeId: number, subject: string, message: string) {
  return api<Schemas["SuperadminStoreEmailResponse"]>(
    `/api/v2/superadmin/stores/${storeId}/email`,
    { method: "POST", json: { subject, message } },
  );
}

export async function bulkStoreAction(
  store_ids: number[],
  action: "extend_trial" | "enable" | "disable",
  days?: number,
) {
  return api<Schemas["SuperadminBulkActionResponse"]>(
    `/api/v2/superadmin/bulk-action`,
    { method: "POST", json: { store_ids, action, days } },
  );
}

// ── Store members: a person from another store works here too ──
// One login, more than one store (Auth INVARIANTS "Store members").

type SuperadminStoreMemberListResponse = Schemas["SuperadminStoreMemberListResponse"];

function storeMembersKey(storeId: number | undefined) {
  return ["superadmin", "store", storeId, "members"] as const;
}

export function useStoreMembers(storeId: number | undefined) {
  return useQuery<SuperadminStoreMemberListResponse>({
    enabled: storeId != null,
    queryKey: storeMembersKey(storeId),
    queryFn: () =>
      api<SuperadminStoreMemberListResponse>(
        `/api/v2/superadmin/stores/${storeId}/members`,
      ),
  });
}

export { storeMembersKey };

// ── A store's invites, from its page (owner, 2026-12-09) ───────
// The platform invites an email to the store with its Admin or one of
// its saved roles: the same invite the store sends from its Employees
// page. The person accepts; nobody types a password.

export function storeInvitesKey(storeId: number | undefined) {
  return ["superadmin", "store", storeId, "invites"] as const;
}

export function useSuperadminStoreInvites(storeId: number | undefined) {
  return useQuery<Schemas["StoreInviteListResponse"]>({
    enabled: storeId != null && canDo("sa_users.read"),
    queryKey: storeInvitesKey(storeId),
    queryFn: () => api<Schemas["StoreInviteListResponse"]>(
      `/api/v2/superadmin/stores/${storeId}/invites`,
    ),
  });
}

export async function sendStoreInvite(
  storeId: number, body: Schemas["InviteCreateRequest"],
): Promise<Schemas["StoreInviteRow"]> {
  return api<Schemas["StoreInviteRow"]>(
    `/api/v2/superadmin/stores/${storeId}/invites`,
    { method: "POST", json: body },
  );
}

export async function cancelStoreInvite(storeId: number, inviteId: number): Promise<void> {
  await api(`/api/v2/superadmin/stores/${storeId}/invites/${inviteId}`, { method: "DELETE" });
}

// ── A store's roles, from its page (owner, 2026-12-08) ─────────
// The superadmin makes the store's saved roles on its Roles tab (only
// the boxes of the modules switched on) and gives one to an Employee.

export type StoreRolesResponse = Schemas["AccessRoleListResponse"];
export type StoreRole = Schemas["AccessRoleRow"];
type StoreRoleMatrix = StoreRole["matrix"];

// ── The store's Admin role (owner, 2026-12-10) ─────────────────
// "admin ka bolo ya owner ka role bolo toh woo super admin edit kar
// sake": the boxes the store's Admin holds, of the areas its modules
// open. Every Retail Delete is off for every store until turned on.

export type StoreAdminRole = Schemas["SuperadminStoreAdminRoleResponse"];

export function storeAdminRoleKey(storeId: number | undefined) {
  return ["superadmin", "store", storeId, "admin-role"] as const;
}

export function useStoreAdminRole(storeId: number | undefined) {
  return useQuery<StoreAdminRole>({
    enabled: storeId != null && canDo("sa_store_permissions.read"),
    queryKey: storeAdminRoleKey(storeId),
    queryFn: () =>
      api<StoreAdminRole>(`/api/v2/superadmin/stores/${storeId}/admin-role`),
  });
}

export async function saveStoreAdminRole(
  storeId: number, grants: string[],
): Promise<StoreAdminRole> {
  return api<StoreAdminRole>(
    `/api/v2/superadmin/stores/${storeId}/admin-role`,
    { method: "PUT", json: { grants } },
  );
}

export function storeRolesKey(storeId: number | undefined) {
  return ["superadmin", "store", storeId, "roles"] as const;
}

export function useStoreRoles(storeId: number | undefined) {
  return useQuery<StoreRolesResponse>({
    enabled: storeId != null && canDo("sa_store_permissions.read"),
    queryKey: storeRolesKey(storeId),
    queryFn: () =>
      api<StoreRolesResponse>(`/api/v2/superadmin/stores/${storeId}/roles`),
  });
}

export async function createStoreRole(
  storeId: number, body: { name: string; matrix: StoreRoleMatrix },
): Promise<StoreRole> {
  return api<StoreRole>(`/api/v2/superadmin/stores/${storeId}/roles`, {
    method: "POST", json: body,
  });
}

export async function updateStoreRole(
  storeId: number, roleId: number,
  body: { name?: string; matrix?: StoreRoleMatrix },
): Promise<Schemas["AccessRoleUpdateResponse"]> {
  return api<Schemas["AccessRoleUpdateResponse"]>(
    `/api/v2/superadmin/stores/${storeId}/roles/${roleId}`,
    { method: "PUT", json: body },
  );
}

export async function deleteStoreRole(
  storeId: number, roleId: number,
): Promise<Schemas["AccessRoleDeleteResponse"]> {
  return api<Schemas["AccessRoleDeleteResponse"]>(
    `/api/v2/superadmin/stores/${storeId}/roles/${roleId}`,
    { method: "DELETE" },
  );
}

/** Take a role off everyone who has it; their access stays. */
export async function unassignStoreRole(
  storeId: number, roleId: number,
): Promise<Schemas["AccessRoleUpdateResponse"]> {
  return api<Schemas["AccessRoleUpdateResponse"]>(
    `/api/v2/superadmin/stores/${storeId}/roles/${roleId}/unassign`,
    { method: "POST" },
  );
}

/** Delete one of the store's logins: its role comes off first. */
export async function deleteStoreUser(
  storeId: number, userId: number,
): Promise<Schemas["SuperadminStoreUserDeleteResponse"]> {
  return api<Schemas["SuperadminStoreUserDeleteResponse"]>(
    `/api/v2/superadmin/stores/${storeId}/users/${userId}`,
    { method: "DELETE" },
  );
}

/** Give an Employee a saved role, or take it away (`null`). */
/** What one of the store's own logins holds: `{ role: "admin" }`
 *  makes them its Admin, `{ role: "employee", role_id }` gives a saved
 *  role (an Admin then stops being one, never the store's last), and
 *  `{ role_id: null }` takes a saved role off. */
export async function assignStoreRole(
  storeId: number, userId: number, body: Schemas["SuperadminStoreRoleRequest"],
): Promise<Schemas["SuperadminStoreRoleAssignResponse"]> {
  return api<Schemas["SuperadminStoreRoleAssignResponse"]>(
    `/api/v2/superadmin/stores/${storeId}/users/${userId}/role`,
    { method: "PUT", json: body },
  );
}

type AdvancedCode = Schemas["AdvancedCodeResponse"];

/** The one code that opens Advanced settings in DineroBook Manager on
 *  every store computer (Account → Devices). */
export async function getAdvancedCode(): Promise<AdvancedCode> {
  return api<AdvancedCode>("/api/v2/superadmin/advanced-code");
}

/** Another code; the one before stops working at once. */
export async function renewAdvancedCode(): Promise<AdvancedCode> {
  return api<AdvancedCode>("/api/v2/superadmin/advanced-code/new", { method: "POST" });
}
