// Store invites (owner, 2026-12-04 / 2026-12-08): a store brings
// someone in by inviting their email with a role. The store's side is
// /api/v2/admin/invites + /admin/members; the invited person's side is
// /api/v2/auth/invites (signed in) and the public sign-up link
// (/auth/invites/look-up, /auth/invites/join). Rules:
// api/Modules/Auth/Services/invites.py. Shapes come from the generated
// OpenAPI types.
import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import type { components } from "./openapi";

type Schemas = components["schemas"];

export type StoreInviteRow = Schemas["StoreInviteRow"];
export type StoreMemberRow = Schemas["StoreMemberRow"];
export type MyInviteRow = Schemas["MyInviteRow"];
export type InviteLookup = Schemas["InviteLookupResponse"];
export type InviteJoinBody = Schemas["InviteJoinRequest"];
export type InviteAccepted = Schemas["InviteAcceptResponse"];
export type JoinResult = Schemas["SignupResponse"];

/** The role picked in an invite or a member change: the store's
 *  Admin, or one of its saved roles. */
export interface RoleChoice {
  role: "admin" | "employee";
  store_role_id: number | null;
}

// ── The store's side ──────────────────────────────────────────

export function useStoreInvites() {
  const identity = getCurrentIdentity();
  return useQuery<Schemas["StoreInviteListResponse"]>({
    enabled: identity?.store_id != null,
    queryKey: ["admin", "invites", identity?.store_id],
    queryFn: () => api("/api/v2/admin/invites"),
  });
}

/** An invite's body: the email, the role, and the employee record it
 *  is for when Add employee sends it ("Can sign in"). */
export type InviteBody = { email: string; store_employee_id?: number | null } & RoleChoice;

export async function sendInvite(body: InviteBody): Promise<StoreInviteRow> {
  return api<StoreInviteRow>("/api/v2/admin/invites", {
    method: "POST", json: body,
  });
}

/** The body that sends an open invite again: same email, same role
 *  (a new invite replaces the old one and its link). */
export function againBody(r: StoreInviteRow): InviteBody {
  const body: InviteBody = {
    email: r.email,
    role: r.role === "admin" ? "admin" : "employee",
    store_role_id: r.store_role_id ?? null,
  };
  // Still for the same person's record.
  if (r.store_employee_id != null) body.store_employee_id = r.store_employee_id;
  return body;
}

export async function cancelInvite(id: number): Promise<void> {
  await api(`/api/v2/admin/invites/${id}`, { method: "DELETE" });
}

export function useStoreMembers() {
  const identity = getCurrentIdentity();
  return useQuery<Schemas["StoreMemberListResponse"]>({
    enabled: identity?.store_id != null,
    queryKey: ["admin", "members", identity?.store_id],
    queryFn: () => api("/api/v2/admin/members"),
  });
}

export async function changeMemberRole(
  userId: number, body: RoleChoice,
): Promise<void> {
  await api(`/api/v2/admin/members/${userId}`, { method: "PATCH", json: body });
}

export async function removeMember(userId: number): Promise<void> {
  await api(`/api/v2/admin/members/${userId}`, { method: "DELETE" });
}

// ── The invited person's side ─────────────────────────────────

export function useMyInvites(enabled = true) {
  const identity = getCurrentIdentity();
  return useQuery<Schemas["MyInvitesResponse"]>({
    enabled: enabled && identity != null,
    queryKey: ["me", "invites", identity?.user_id],
    queryFn: () => api("/api/v2/auth/invites"),
  });
}

export async function acceptInvite(id: number): Promise<InviteAccepted> {
  return api<InviteAccepted>(`/api/v2/auth/invites/${id}/accept`, {
    method: "POST",
  });
}

/** Accept with the email's link while signed in (the token proves
 *  the mailbox; the login's email must be the invite's). */
export async function acceptInviteLink(token: string): Promise<InviteAccepted> {
  return api<InviteAccepted>("/api/v2/auth/invites/accept-link", {
    method: "POST", json: { token },
  });
}

export async function declineInvite(id: number): Promise<void> {
  await api(`/api/v2/auth/invites/${id}/decline`, { method: "POST" });
}

export async function lookUpInvite(token: string): Promise<InviteLookup> {
  return api<InviteLookup>("/api/v2/auth/invites/look-up", {
    method: "POST", json: { token },
  });
}

export async function joinWithInvite(body: InviteJoinBody): Promise<JoinResult> {
  return api<JoinResult>("/api/v2/auth/invites/join", {
    method: "POST", json: body,
  });
}
