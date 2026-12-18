import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { canAccess, canDo } from "../lib/access";
import { getCurrentIdentity } from "../lib/auth";
import type { PillTone } from "../components/ui";
import type { components } from "./openapi";
import { t, type MessageKey } from "../i18n";

export const TICKET_STATUS_TONES: Record<string, PillTone> = {
  open: "accent",
  in_progress: "warning",
  resolved: "success",
  closed: "neutral",
};

/** Ticket categories in the order the pickers list them. */
export const TICKET_CATEGORIES: { value: string; label: MessageKey }[] = [
  { value: "bug", label: "support.catBug" },
  { value: "feature", label: "support.catFeature" },
  { value: "question", label: "support.catQuestion" },
  { value: "feedback", label: "support.catFeedback" },
];

/** Ticket statuses in the order the pickers list them. */
export const TICKET_STATUSES: { value: string; label: MessageKey }[] = [
  { value: "open", label: "support.statusOpen" },
  { value: "in_progress", label: "support.statusInProgress" },
  { value: "resolved", label: "support.statusResolved" },
  { value: "closed", label: "support.statusClosed" },
];

/** A category in the reader's language; one the SPA doesn't list
 *  shows as the server sent it. */
export function ticketCategoryLabel(value: string): string {
  const c = TICKET_CATEGORIES.find((x) => x.value === value);
  return c ? t(c.label) : value;
}

/** A status in the reader's language; one the SPA doesn't list shows
 *  as sent, with its underscore as a space. */
export function ticketStatusLabel(status: string): string {
  const s = TICKET_STATUSES.find((x) => x.value === status);
  return s ? t(s.label) : status.replace("_", " ");
}

export type TicketRow = components["schemas"]["TicketRow"];

interface TicketListResponse {
  tickets: TicketRow[];
  total: number;
  page: number;
  per_page: number;
  total_pages: number;
}

interface TicketResponse {
  ticket: TicketRow;
}

/** Total unread ticket replies for the signed-in side — drives the
 *  phone-style badge on the Support nav button. Polls once a minute
 *  (plus the standard refetch-on-focus) so the badge stays live
 *  without a websocket. */
export function useTicketsUnread() {
  const identity = getCurrentIdentity();
  return useQuery<{ unread: number }>({
    // Only for people who have the Support page at all (not the
    // accountant), so the badge never polls a refused endpoint.
    enabled: identity != null && canAccess("/account/tickets"),
    queryKey: ["tickets", "unread"],
    queryFn: () => api<{ unread: number }>("/api/v2/tickets/unread"),
    refetchInterval: 60_000,
  });
}

/** The store's own tickets, one page at a time, newest first. `q`
 *  (2+ characters) searches the subject, the text and who filed it;
 *  `status` narrows to one status. */
export function useMyTickets(opts: {
  page: number; perPage: number; q?: string; status?: string;
}) {
  const identity = getCurrentIdentity();
  const qs = new URLSearchParams({
    page: String(opts.page), per_page: String(opts.perPage),
  });
  const q = (opts.q ?? "").trim();
  if (q.length >= 2) qs.set("q", q);
  if (opts.status) qs.set("status", opts.status);
  return useQuery<TicketListResponse>({
    enabled: identity != null,
    queryKey: ["tickets", "mine", qs.toString()],
    queryFn: () => api<TicketListResponse>(`/api/v2/tickets?${qs}`),
    placeholderData: (prev) => prev,
  });
}

export interface AllTicketsFilters {
  status?: string;
  category?: string;
  /** Free-text search over subject, submitter and store name. The
   *  server ignores anything under 2 characters, so the query string
   *  leaves it out too (no refetch for a single keystroke). */
  q?: string;
  store_id?: string | number;
  page?: number;
  /** Rows per page; the server's default (50) is left out. */
  perPage?: number;
}

/** The query string for `GET /tickets/all`. Pure so it is testable:
 *  blank filters are left out, a page of 1 is left out, a search
 *  under 2 characters is left out. */
export function allTicketsQueryString(f: AllTicketsFilters): string {
  const params = new URLSearchParams();
  if (f.status) params.set("status", f.status);
  if (f.category) params.set("category", f.category);
  const q = (f.q ?? "").trim();
  if (q.length >= 2) params.set("q", q);
  if (f.store_id) params.set("store_id", String(f.store_id));
  if (f.page && f.page > 1) params.set("page", String(f.page));
  if (f.perPage && f.perPage !== 50) params.set("per_page", String(f.perPage));
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

export function useAllTickets(filters: AllTicketsFilters = {}) {
  const identity = getCurrentIdentity();
  const qs = allTicketsQueryString(filters);
  return useQuery<TicketListResponse>({
    // The superadmin always; a platform staff login when its role
    // shows Tickets.
    enabled:
      identity != null &&
      (identity.role === "superadmin" || canDo("sa_tickets.read")),
    queryKey: ["tickets", "all", qs],
    queryFn: () => api<TicketListResponse>(`/api/v2/tickets/all${qs}`),
    placeholderData: (prev) => prev,
  });
}

export async function createTicket(body: {
  category: string;
  subject: string;
  body: string;
}): Promise<TicketResponse> {
  return api<TicketResponse>("/api/v2/tickets", {
    method: "POST",
    json: body,
  });
}

export async function updateTicket(
  id: number,
  body: {
    status?: string;
    /** "" clears it. */
    priority?: string;
    admin_reply?: string;
  },
): Promise<TicketResponse> {
  return api<TicketResponse>(`/api/v2/tickets/${id}`, {
    method: "PUT",
    json: body,
  });
}

// ── Conversation thread ──────────────────────────────────────

/** One reply in a ticket's thread. `author_kind` is "user" (store
 *  side) or "staff" (platform side) — drives the bubble side. */
export interface TicketMessageRow {
  id: number;
  ticket_id: number;
  author_name: string;
  author_kind: string;
  body: string;
  created_at: string;
}

interface MessageListResponse {
  messages: TicketMessageRow[];
  total: number;
}

/** The ticket's thread, oldest first. `enabled` gates the fetch so
 *  collapsed rows don't fan out requests. */
export function useTicketMessages(ticketId: number, enabled: boolean) {
  return useQuery<MessageListResponse>({
    enabled,
    queryKey: ["tickets", "thread", ticketId],
    queryFn: () =>
      api<MessageListResponse>(`/api/v2/tickets/${ticketId}/messages`),
  });
}

/** Mark the thread read for the caller's side (clears that side's
 *  unread badge). Only someone who may reply calls it: the server
 *  refuses a view-only login, whose reading must not hide new replies
 *  from the people who answer them. */
export async function markTicketRead(id: number): Promise<void> {
  await api(`/api/v2/tickets/${id}/read`, { method: "POST" });
}

/** Reply into the thread. Returns the ticket — a store-side reply to
 *  a resolved ticket auto-reopens it, so the status may have changed. */
export async function postTicketMessage(
  id: number, body: string,
): Promise<TicketResponse> {
  return api<TicketResponse>(`/api/v2/tickets/${id}/messages`, {
    method: "POST",
    json: { body },
  });
}

/** Reopen a CLOSED ticket (409 otherwise). */
export async function reopenTicket(id: number): Promise<TicketResponse> {
  return api<TicketResponse>(`/api/v2/tickets/${id}/reopen`, {
    method: "POST",
  });
}

/** Claim a ticket (platform staff): marks who is working it. 409 when
 *  a support person tries to take over someone else's claim. */
export async function claimTicket(id: number): Promise<TicketResponse> {
  return api<TicketResponse>(`/api/v2/tickets/${id}/claim`, {
    method: "POST",
  });
}

/** Release a claim (own claim for support; any for superadmin). */
export async function releaseTicket(id: number): Promise<TicketResponse> {
  return api<TicketResponse>(`/api/v2/tickets/${id}/release`, {
    method: "POST",
  });
}
