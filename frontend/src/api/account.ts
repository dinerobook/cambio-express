// Account-side API helpers (password change, store info,
// future profile / preferences, etc.).

import { useQuery } from "@tanstack/react-query";

import { api, ApiError } from "./../lib/api";
import { canDo } from "./../lib/access";
import { getCurrentIdentity } from "./../lib/auth";
import type { components } from "./openapi";

type StatusOk = components["schemas"]["StatusOkResponse"];

export interface ChangePasswordBody {
  current_password: string;
  new_password: string;
  confirm_password: string;
}

export async function changePassword(
  body: ChangePasswordBody,
): Promise<StatusOk> {
  return api<StatusOk>(
    "/api/v2/auth/change-password",
    { method: "POST", json: body },
  );
}

export interface SignupBody {
  store_name: string;
  // The first Admin: the five fields every new login has.
  full_name: string;
  email: string;
  password: string;
  phone?: string;
  address?: string;
  // The rest of the US address (lib/address.ts).
  address_line2?: string;
  city?: string;
  state?: string;
  zip_code?: string;
  ref_code?: string;
  /** cstore | gas_station | grocery | msb_hybrid — drives which
   *  product modules the new store starts with. */
  business_type?: string;
}

export interface ReferralPreview {
  code: string;
  reward_referee_cents: number;
}

export async function previewReferral(
  code: string,
): Promise<ReferralPreview | null> {
  try {
    return await api<ReferralPreview>(
      `/api/v2/auth/referral/${encodeURIComponent(code)}`,
    );
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export type SignupResponse = components["schemas"]["SignupResponse"];

export async function signup(body: SignupBody): Promise<SignupResponse> {
  return api<SignupResponse>(
    "/api/v2/auth/signup",
    { method: "POST", json: body },
  );
}

export interface StoreLookup {
  store_id: number;
  name: string;
  slug: string;
}

export type TotpEnrollStartResponse = components["schemas"]["TotpEnrollStartResponse"];

export async function totpEnrollStart(
  pending_token: string,
): Promise<TotpEnrollStartResponse> {
  return api<TotpEnrollStartResponse>(
    "/api/v2/auth/login/totp/enroll/start",
    { method: "POST", json: { pending_token } },
  );
}

export async function totpEnrollFinish(
  pending_token: string, code: string,
): Promise<{ recovery_codes: string[] }> {
  return api<{ recovery_codes: string[] }>(
    "/api/v2/auth/login/totp/enroll/finish",
    { method: "POST", json: { pending_token, code } },
  );
}

export async function totpEnrollConfirm(
  pending_token: string,
): Promise<{ access_token: string; role: string; store_id: number | null }> {
  return api<{ access_token: string; role: string; store_id: number | null }>(
    "/api/v2/auth/login/totp/enroll/confirm",
    { method: "POST", json: { pending_token } },
  );
}

export async function lookupStoreBySlug(
  slug: string,
): Promise<StoreLookup | null> {
  try {
    return await api<StoreLookup>(
      `/api/v2/auth/store-by-slug/${encodeURIComponent(slug)}`,
    );
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}


export interface TaxExportYears {
  years:        number[];
  default_year: number;
}

export function useTaxExportYears() {
  return useQuery<TaxExportYears>({
    queryKey: ["admin", "tax-export", "years"],
    queryFn: () => api<TaxExportYears>("/api/v2/admin/tax-export/years"),
  });
}

export type StoreInfoRow = components["schemas"]["StoreInfoRow"];

/** One money-transfer company on the store roster. `enabled: false`
 *  hides it from the daily book + transfer form without deleting
 *  the name (historical data keeps referencing it). `money_orders:
 *  false` leaves it off the daily book's Money orders tab only. */
export type MTCompanyEntry = components["schemas"]["MTCompanyEntry"];

export type StoreHourEntry = components["schemas"]["StoreHourEntry"];

export interface StoreInfoUpdateBody {
  name?: string;
  email?: string;
  phone?: string;
  address?: string;
  // The rest of the US address (lib/address.ts).
  address_line2?: string;
  city?: string;
  state?: string;
  zip_code?: string;
  federal_tax_rate?: number;
  sales_tax_rate?: number;
  receipt_logo_url?: string;
  receipt_footer?:   string;
  receipt_tax_id?:   string;
  timezone?:         string;
  store_hours?:      StoreHourEntry[];
  enforce_business_hours?: boolean;
  timeclock_require_passkey?: boolean;
  timeclock_geofence_lat?:       number | null;
  timeclock_geofence_lng?:       number | null;
  timeclock_geofence_radius_m?:  number;
  timeclock_require_geofence?:   boolean;
  timeclock_late_minutes_threshold?: number;
  legal_name?:       string;
  ein?:              string;
  business_address?: string;
  mt_companies?:     MTCompanyEntry[];
  transfer_countries?: string[];
}

// Allowed values for the per-user theme toggle. Dark is the
// design-system default; light is opt-in.
export type ThemePreference = "dark" | "light";

export type ProfileResponse = components["schemas"]["ProfileResponse"];

export interface ProfileUpdateBody {
  full_name?:        string;
  email?:            string;
  phone?:            string;
  timezone?:         string;
  theme_preference?: ThemePreference;
  /** "en" | "es" — the person's app language (UI-STANDARDS §10). */
  language?:         ProfileResponse["language"];
}

export function useProfile() {
  return useQuery<ProfileResponse>({
    queryKey: ["account", "profile"],
    queryFn: () => api<ProfileResponse>("/api/v2/auth/profile"),
  });
}

// Store-gate status (PR C). Every authed role polls this on app load so
// the shell can lock a frozen / lapsed-subscription store's users out to
// a re-subscribe / suspended screen. `reason`: "frozen" | "subscription"
// | "". Superadmin (no store) is never gated.
/** `timezone`: the IANA zone every date and time renders in (the
 *  store's, else the person's own, else "" = the device's).
 *  `features`: module flags ON for this store, gating nav + routes.
 *  `permissions`: the LIVE effective list the shell adopts over the
 *  one cached at login. `trial`: topbar countdown, null when paid.
 *  `impersonation`: set while a superadmin (or staff) is signed in
 *  AS this person. */
export type SessionStatus = components["schemas"]["SessionStatusResponse"];

export type TrialBanner = components["schemas"]["TrialBanner"];

/** The live session check's query key: the shell re-runs it to learn
 *  the session is still alive (`useSessionWatch`). */
export const SESSION_STATUS_KEY = ["account", "session-status"] as const;

export function useSessionStatus() {
  return useQuery<SessionStatus>({
    queryKey: SESSION_STATUS_KEY,
    queryFn: () => api<SessionStatus>("/api/v2/auth/session-status"),
  });
}

export async function updateProfile(
  body: ProfileUpdateBody,
): Promise<ProfileResponse> {
  return api<ProfileResponse>("/api/v2/auth/profile", {
    method: "PUT", json: body,
  });
}


export type NotificationsResponse = components["schemas"]["NotificationsResponse"];
export type NotificationsUpdateBody = components["schemas"]["NotificationsUpdateRequest"];

export function useNotifications() {
  return useQuery<NotificationsResponse>({
    queryKey: ["account", "notifications"],
    queryFn: () => api<NotificationsResponse>("/api/v2/auth/notifications"),
  });
}

export async function updateNotifications(
  body: NotificationsUpdateBody,
): Promise<NotificationsResponse> {
  return api<NotificationsResponse>("/api/v2/auth/notifications", {
    method: "PUT", json: body,
  });
}


// ── Push subscriptions ────────────────────────────────────

export type PushStatusResponse = components["schemas"]["PushStatusResponse"];

export function usePushStatus() {
  return useQuery<PushStatusResponse>({
    queryKey: ["account", "push-status"],
    queryFn:  () => api<PushStatusResponse>("/api/v2/auth/push/status"),
  });
}

export function subscribePush(input: {
  endpoint: string; p256dh: string; auth: string; user_agent?: string;
}): Promise<PushStatusResponse> {
  return api<PushStatusResponse>("/api/v2/auth/push/subscribe", {
    method: "POST",
    json: { user_agent: "", ...input },
  });
}

export function unsubscribePush(
  input: { endpoint: string },
): Promise<PushStatusResponse> {
  return api<PushStatusResponse>("/api/v2/auth/push/subscribe", {
    method: "DELETE",
    json: input,
  });
}


export type StoreInfoResponse = components["schemas"]["StoreInfoResponse"];

export function useStoreInfo() {
  const identity = getCurrentIdentity();
  return useQuery<StoreInfoResponse>({
    // settings.read is what the server checks; without it (an
    // accountant) the topbar simply has no referral badge.
    enabled: identity?.store_id != null && canDo("settings.read"),
    queryKey: ["admin", "store-info", identity?.store_id],
    queryFn: () =>
      api<StoreInfoResponse>("/api/v2/admin/store-info"),
  });
}

export async function updateStoreInfo(
  body: StoreInfoUpdateBody,
): Promise<{ store: StoreInfoRow }> {
  return api<{ store: StoreInfoRow }>(
    "/api/v2/admin/store-info",
    { method: "PUT", json: body },
  );
}

export async function forgotPassword(
  email: string,
): Promise<StatusOk> {
  return api<StatusOk>(
    "/api/v2/auth/forgot-password",
    { method: "POST", json: { email } },
  );
}

export interface ResetPasswordBody {
  token: string;
  new_password: string;
  confirm_password: string;
}

export async function resetPassword(
  body: ResetPasswordBody,
): Promise<StatusOk> {
  return api<StatusOk>(
    "/api/v2/auth/reset-password",
    { method: "POST", json: body },
  );
}


// ── My activity feed ─────────────────────────────────────────
// Cross-store per-user audit log. Powers /app/account/activity.

export type MyActivityRow = components["schemas"]["MyActivityRow"];
export type MyActivityResponse = components["schemas"]["MyActivityResponse"];

export interface ActivityFilters {
  target?: string;
  action?: string;
  page?:   number;
  perPage?: number;
}

export function useMyActivity(filters: ActivityFilters = {}) {
  const qs = new URLSearchParams();
  if (filters.target) qs.set("target", filters.target);
  if (filters.action) qs.set("action", filters.action);
  if (filters.page && filters.page > 1) qs.set("page", String(filters.page));
  if (filters.perPage) qs.set("per_page", String(filters.perPage));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return useQuery<MyActivityResponse>({
    queryKey: ["account", "activity", filters.target ?? "",
               filters.action ?? "", filters.page ?? 1, filters.perPage ?? 50],
    queryFn: () =>
      api<MyActivityResponse>(`/api/v2/auth/activity${suffix}`),
    placeholderData: (prev) => prev,
  });
}


// ── Active sessions / devices ───────────────────────────────

export type ActiveSessionRow = components["schemas"]["ActiveSessionRow"];

export type ActiveSessionsResponse = components["schemas"]["ActiveSessionsResponse"];

export type SessionRevokeResponse = components["schemas"]["SessionRevokeResponse"];

export function useActiveSessions() {
  return useQuery<ActiveSessionsResponse>({
    queryKey: ["account", "sessions"],
    queryFn: () => api<ActiveSessionsResponse>("/api/v2/auth/sessions"),
  });
}

export async function revokeSession(
  sessionId: string,
): Promise<SessionRevokeResponse> {
  return api<SessionRevokeResponse>(
    `/api/v2/auth/sessions/${encodeURIComponent(sessionId)}`,
    { method: "DELETE" },
  );
}

export async function revokeOtherSessions(): Promise<SessionRevokeResponse> {
  return api<SessionRevokeResponse>(
    "/api/v2/auth/sessions/others",
    { method: "DELETE" },
  );
}
