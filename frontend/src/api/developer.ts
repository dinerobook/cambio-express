import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { fmtNumber } from "../lib/formatters";
import { t, type MessageKey } from "../i18n";
import type { components } from "./openapi";

// The store's Developer tab (api/Modules/Developer): every file the
// register sent, for a superadmin signed in AS the store. The server
// refuses these routes to everyone else; the page also sends anyone
// else home.

export type DevFileRow = components["schemas"]["DevFileRow"];
export type DevFileListResponse = components["schemas"]["DevFileListResponse"];
export type DevFileDetailResponse = components["schemas"]["DevFileDetailResponse"];

export interface DevFilesQuery {
  q: string;
  status: string;
  kind: string;
  start: string;
  end: string;
  sort: string;
  direction: "asc" | "desc";
  page: number;
  perPage: number;
}

function devFilesQs(p: DevFilesQuery): string {
  const qs = new URLSearchParams();
  if (p.q) qs.set("q", p.q);
  if (p.status) qs.set("status", p.status);
  if (p.kind) qs.set("kind", p.kind);
  if (p.start) qs.set("start", p.start);
  if (p.end) qs.set("end", p.end);
  qs.set("sort", p.sort);
  qs.set("direction", p.direction);
  qs.set("page", String(p.page));
  qs.set("per_page", String(p.perPage));
  return qs.toString();
}

export function fetchDevFilesPage(p: DevFilesQuery): Promise<DevFileListResponse> {
  return api<DevFileListResponse>(`/api/v2/developer/files?${devFilesQs(p)}`);
}

export function useDevFiles(p: DevFilesQuery, enabled = true) {
  const qs = devFilesQs(p);
  return useQuery<DevFileListResponse>({
    enabled,
    queryKey: ["developer", "files", qs],
    queryFn: () => fetchDevFilesPage(p),
    placeholderData: (prev) => prev,
  });
}

export function useDevFile(id: number | null, enabled = true) {
  return useQuery<DevFileDetailResponse>({
    enabled: enabled && id != null && id > 0,
    queryKey: ["developer", "file", id],
    queryFn: () => api<DevFileDetailResponse>(`/api/v2/developer/files/${id}`),
  });
}

const EVENT_LABELS: Record<string, MessageKey> = {
  sale: "dev.event.sale",
  refund: "dev.event.refund",
  void: "dev.event.void",
  financial: "dev.event.financial",
  other: "dev.event.other",
};

/** What a file is, in words: the register event it holds, "Period
 *  report", "PDF", or "Unreadable". Call during render (language switch). */
export function devFileTypeLabel(row: Pick<DevFileRow, "kind" | "event_kind">): string {
  if (row.kind === "movement") return t("dev.kindMovement");
  if (row.kind === "pdf") return t("dev.kindPdf");
  if (row.kind === "unknown") return t("dev.kindUnknown");
  return Object.hasOwn(EVENT_LABELS, row.event_kind)
    ? t(EVENT_LABELS[row.event_kind])
    : row.event_kind || t("dev.kindJournal");
}

/** The file itself: plain text in a new tab, or the exact bytes as a
 *  download. A plain link — the sign-in cookie goes with it. */
export function devFileRawUrl(id: number, download = false): string {
  return `/api/v2/developer/files/${id}/raw${download ? "?download=1" : ""}`;
}

/** "5,123 bytes (5.0 KB)". Call during render (language switch). */
export function devFileSize(bytes: number): string {
  return t("dev.sizeValue", {
    bytes: fmtNumber(bytes),
    kb: (bytes / 1024).toFixed(1),
  });
}

// ── BOInBox: what a back office wrote for the register ───────
// Kept to be looked at; nothing here is imported or booked.

export type DevBoInBoxRow = components["schemas"]["DevBoInBoxRow"];
export type DevBoInBoxListResponse = components["schemas"]["DevBoInBoxListResponse"];
export type DevBoInBoxDetailResponse = components["schemas"]["DevBoInBoxDetailResponse"];

export const BOINBOX_KINDS = ["item", "fuel_price", "report_request", "other"] as const;

/** What a BOInBox file is, in words. Call during render. */
export function boInBoxKindLabel(kind: string): string {
  const known = BOINBOX_KINDS.find((k) => k === kind) ?? "other";
  return t(`dev.in.kind.${known}`);
}

export function useDevBoInBoxFiles(p: Omit<DevFilesQuery, "status">, enabled = true) {
  const qs = devFilesQs({ ...p, status: "" });
  return useQuery<DevBoInBoxListResponse>({
    enabled,
    queryKey: ["developer", "boinbox-files", qs],
    queryFn: () => api<DevBoInBoxListResponse>(`/api/v2/developer/boinbox-files?${qs}`),
    placeholderData: (prev) => prev,
  });
}

export function useDevBoInBoxFile(id: number | null, enabled = true) {
  return useQuery<DevBoInBoxDetailResponse>({
    enabled: enabled && id != null && id > 0,
    queryKey: ["developer", "boinbox-file", id],
    queryFn: () => api<DevBoInBoxDetailResponse>(`/api/v2/developer/boinbox-files/${id}`),
  });
}

export function devBoInBoxRawUrl(id: number, download = false): string {
  return `/api/v2/developer/boinbox-files/${id}/raw${download ? "?download=1" : ""}`;
}

// ── Delete files (a range of booked days) ────────────────────
// The preview reads only: the days that cannot be picked and, for a
// range, what it holds. The delete is a superadmin's alone
// (`can_delete`); the server re-checks every locked day.

export type DevDeletePreview = components["schemas"]["DevDeletePreviewResponse"];
export type DevDeleteResult = components["schemas"]["DevDeleteFilesResponse"];

export function useDevDeletePreview(start: string, end: string, enabled = true) {
  const qs = start && end
    ? `?${new URLSearchParams({ start, end }).toString()}` : "";
  return useQuery<DevDeletePreview>({
    enabled,
    queryKey: ["developer", "delete-preview", start, end],
    queryFn: () => api<DevDeletePreview>(
      `/api/v2/developer/files/delete-preview${qs}`,
    ),
  });
}

export function deleteDevFiles(start: string, end: string): Promise<DevDeleteResult> {
  return api<DevDeleteResult>("/api/v2/developer/files/delete", {
    method: "POST", json: { start, end },
  });
}
