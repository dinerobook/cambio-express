import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import type { components } from "./openapi";

// Per-store admin endpoints — distinct from `account.ts` (store-info,
// team, passkeys) and `superadmin.ts` (platform-wide). New admin
// Controllers belong here too.

export type AdminAuditRow = components["schemas"]["AdminAuditRow"];

export type AdminAuditUserOption = components["schemas"]["AdminAuditUserOption"];

export type AdminAuditLogResponse = components["schemas"]["AdminAuditLogResponse"];

/** The search box of an audit feed: `q` is what was typed, `actions`
 *  the action slugs whose words in the reader's language hold it
 *  (`auditActionsMatching`), so a search in Spanish finds rows too. */
export interface AuditSearch { q?: string; actions?: string[] }

export function setAuditSearch(p: URLSearchParams, { q, actions }: AuditSearch): void {
  if (!q) return;
  p.set("q", q);
  if (actions?.length) p.set("actions", actions.join(","));
}

export interface AuditLogFilters extends AuditSearch {
  target?: string; action?: string; user?: string;
}

/** One page of the store audit log — the request the page and its
 *  CSV export both make. */
export function fetchAdminAuditLog(
  filters: AuditLogFilters, page = 1, perPage = 50,
): Promise<AdminAuditLogResponse> {
  const p = new URLSearchParams();
  p.set("page", String(page));
  p.set("per_page", String(perPage));
  const { target, action, user } = filters;
  if (target) p.set("target", target);
  if (action) p.set("action", action);
  if (user)   p.set("user", user);
  setAuditSearch(p, filters);
  return api<AdminAuditLogResponse>(`/api/v2/admin/audit-log?${p.toString()}`);
}

export function useAdminAuditLog(
  filters: AuditLogFilters, page = 1, perPage = 50,
) {
  return useQuery<AdminAuditLogResponse>({
    queryKey: ["admin", "audit-log", filters, page, perPage],
    queryFn: () => fetchAdminAuditLog(filters, page, perPage),
    placeholderData: (prev) => prev,
  });
}


export type ReferralRedemptionRow = components["schemas"]["ReferralRedemptionRow"];

export type ReferralCodeResponse = components["schemas"]["ReferralCodeResponse"];

export function useReferralCode() {
  return useQuery<ReferralCodeResponse>({
    queryKey: ["admin", "referrals"],
    queryFn: () => api<ReferralCodeResponse>("/api/v2/admin/referrals"),
  });
}


// ── Per-store user management ──────────────────────────────

export type AdminUserRow = components["schemas"]["AdminUserRow"];

export type AdminUserListResponse = components["schemas"]["AdminUserListResponse"];

export type AdminUserDetailResponse = components["schemas"]["AdminUserDetailResponse"];

export interface AdminUserUpdateBody {
  full_name?: string;
  address?: string;
  // The rest of the US address (lib/address.ts).
  address_line2?: string;
  city?: string;
  state?: string;
  zip_code?: string;
  role?:      string;
  is_active?: boolean;
  password?:  string;
  // PATCH semantics: omitted = unchanged; null = all modules;
  // a list = restrict to those modules.
}

export function useAdminUsers() {
  const identity = getCurrentIdentity();
  return useQuery<AdminUserListResponse>({
    enabled: identity?.store_id != null,
    queryKey: ["admin", "users", identity?.store_id],
    queryFn: () =>
      api<AdminUserListResponse>("/api/v2/admin/users"),
  });
}

export function useAdminUser(uid: number | null) {
  return useQuery<AdminUserDetailResponse>({
    enabled: uid != null && Number.isFinite(uid),
    queryKey: ["admin", "users", "detail", uid],
    queryFn: () =>
      api<AdminUserDetailResponse>(`/api/v2/admin/users/${uid}`),
  });
}

export async function updateAdminUser(
  uid: number, body: AdminUserUpdateBody,
): Promise<AdminUserRow> {
  return api<AdminUserRow>(
    `/api/v2/admin/users/${uid}`,
    { method: "PATCH", json: body },
  );
}

// ── Per-user custom access (R-1 overlay) ───────────────────

/** resource → action → allowed */
export type PermMatrix = Record<string, Record<string, boolean>>;

export type UserPermissionMatrix = components["schemas"]["UserPermissionMatrix"];

export function useAdminUserPermissions(uid: number | null) {
  return useQuery<UserPermissionMatrix>({
    enabled: uid != null && Number.isFinite(uid),
    queryKey: ["admin", "users", "permissions", uid],
    queryFn: () =>
      api<UserPermissionMatrix>(`/api/v2/admin/users/${uid}/permissions`),
  });
}

export async function setAdminUserPermissions(
  uid: number, matrix: PermMatrix,
): Promise<UserPermissionMatrix> {
  return api<UserPermissionMatrix>(
    `/api/v2/admin/users/${uid}/permissions`,
    { method: "PUT", json: { matrix } },
  );
}

export async function clearAdminUserPermissions(
  uid: number,
): Promise<UserPermissionMatrix> {
  return api<UserPermissionMatrix>(
    `/api/v2/admin/users/${uid}/permissions`,
    { method: "DELETE" },
  );
}
