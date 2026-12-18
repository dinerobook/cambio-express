// Announcements API hooks. Backed by /api/v2/announcements/*.
//
// Superadmin-scoped CRUD over the global banner.
//
// Types are sourced from ``openapi.d.ts`` (regenerate with
// ``npm run generate-types``) so request/response shapes stay in
// lockstep with the Pydantic schemas on the backend. See
// ``docs/architecture/openapi-types.md`` for the workflow.

import { useQuery, type QueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";
import { canDo } from "../lib/access";
import { getCurrentIdentity } from "../lib/auth";
import { parseTimestamp } from "../lib/datetime";
import type { components } from "./openapi";
import type { PillTone } from "../components/ui";

export type AnnouncementRow = components["schemas"]["AnnouncementRow"];

/** Banner level → Pill tone. */
export const ANNOUNCEMENT_LEVEL_TONES: Record<string, PillTone> = {
  info:    "info",
  warning: "warning",
  error:   "negative",
  success: "success",
};
export type AnnouncementListResponse =
  components["schemas"]["AnnouncementListResponse"];
export type CreateAnnouncementBody =
  components["schemas"]["AnnouncementCreateRequest"];
type AnnouncementResponse = components["schemas"]["AnnouncementResponse"];
export type ActiveAnnouncementRow =
  components["schemas"]["ActiveAnnouncementRow"];
export type ActiveAnnouncementsResponse =
  components["schemas"]["ActiveAnnouncementsResponse"];

type RecipientCount = components["schemas"]["AnnouncementRecipientCountResponse"];

/** How long a just-posted email counts as "sending" while its run has
 *  not written its counts. An older row with no counts never finished
 *  (or is from before the counts were kept). */
export const BROADCAST_SENDING_MS = 15 * 60 * 1000;

/** True while a posted email is still going out. */
export function broadcastSending(row: AnnouncementRow, now = Date.now()): boolean {
  if (!row.broadcast_requested || row.broadcast_sent_at) return false;
  if (row.broadcast_recipient_count != null) return false;
  const made = parseTimestamp(row.created_at);
  return made != null && now - made.getTime() < BROADCAST_SENDING_MS;
}

export function useAnnouncements() {
  const identity = getCurrentIdentity();
  return useQuery<AnnouncementListResponse>({
    enabled: canDo("sa_announcements.read"),
    queryKey: ["announcements", "list", identity?.user_id],
    queryFn: () =>
      api<AnnouncementListResponse>("/api/v2/announcements"),
    // The email goes out after the post answers: look again until
    // every row says how many went.
    refetchInterval: (q) =>
      (q.state.data?.rows ?? []).some((r) => broadcastSending(r)) ? 5000 : false,
  });
}

/** After a post, a switch or a delete: the list AND the banner over
 *  every page, so the poster sees their banner at once. */
export function refreshAnnouncements(qc: QueryClient): void {
  void qc.invalidateQueries({ queryKey: ["announcements", "list"] });
  void qc.invalidateQueries({ queryKey: ["announcements", "active"] });
}

/** How many people the email would reach for this audience (empty =
 *  every store). Asked only while "Also email" is ticked. */
export function useAnnouncementRecipientCount(storeIds: number[], enabled: boolean) {
  const ids = [...storeIds].sort((a, b) => a - b);
  return useQuery<RecipientCount>({
    enabled: enabled && canDo("sa_announce_email.update"),
    queryKey: ["announcements", "recipient-count", ids],
    queryFn: () => {
      const qs = ids.map((id) => `target_store_ids=${id}`).join("&");
      return api<RecipientCount>(
        `/api/v2/announcements/recipient-count${qs ? `?${qs}` : ""}`,
      );
    },
    staleTime: 30 * 1000,
  });
}

// Currently-visible banners for the AppShell top zone. Polled every
// 5 minutes — banner urgency is "we'd like the cashier to see this
// soon," not "right this second." Disabled when no identity is
// loaded so we don't 401-spam during the unauth phase.
export function useActiveAnnouncements() {
  const identity = getCurrentIdentity();
  return useQuery<ActiveAnnouncementsResponse>({
    enabled: !!identity,
    queryKey: ["announcements", "active", identity?.user_id],
    queryFn: () =>
      api<ActiveAnnouncementsResponse>("/api/v2/announcements/active"),
    refetchInterval: 5 * 60 * 1000,
    refetchIntervalInBackground: false,
    staleTime: 60 * 1000,
  });
}

export async function createAnnouncement(
  body: CreateAnnouncementBody,
): Promise<AnnouncementResponse> {
  return api<AnnouncementResponse>(
    "/api/v2/announcements",
    { method: "POST", json: body },
  );
}

export async function toggleAnnouncement(
  id: number, isActive: boolean,
): Promise<AnnouncementResponse> {
  return api<AnnouncementResponse>(
    `/api/v2/announcements/${id}/toggle`,
    { method: "POST", json: { is_active: isActive } },
  );
}

export async function deleteAnnouncement(id: number): Promise<void> {
  await api<void>(`/api/v2/announcements/${id}`, { method: "DELETE" });
}
