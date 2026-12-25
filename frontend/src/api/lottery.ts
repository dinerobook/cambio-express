import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import type { PillTone } from "../components/ui";
import type { components } from "./openapi";

// Typed straight off the FastAPI OpenAPI spec (CLAUDE.md standard).
export type LotteryGame = components["schemas"]["GameRow"];
export type LotteryPack = components["schemas"]["PackRow"];

/** Pack status → Pill tone. A pack on sale is live (accent). */
export const PACK_STATUS_TONES: Record<string, PillTone> = {
  received: "neutral",
  active:   "accent",
  settled:  "success",
  returned: "warning",
};
export type LotteryDayRow = components["schemas"]["DayCountRow"];
export type LotteryDaySummary = components["schemas"]["DaySummaryResponse"];

type GameListResponse = components["schemas"]["GameListResponse"];
type GameResponse = components["schemas"]["GameResponse"];
type PackListResponse = components["schemas"]["PackListResponse"];
type PackResponse = components["schemas"]["PackResponse"];

export function useLotteryGames() {
  return useQuery<GameListResponse>({
    queryKey: ["lottery", "games"],
    queryFn: () => api<GameListResponse>("/api/v2/lottery/games"),
  });
}

export function useLotteryPacks(status?: string) {
  const qs = status ? `?status=${status}` : "";
  return useQuery<PackListResponse>({
    queryKey: ["lottery", "packs", status ?? "all"],
    queryFn: () => api<PackListResponse>(`/api/v2/lottery/packs${qs}`),
  });
}

export function useLotteryDay(day: string) {
  return useQuery<LotteryDaySummary>({
    enabled: day.length === 10,
    queryKey: ["lottery", "day", day],
    queryFn: () => api<LotteryDaySummary>(`/api/v2/lottery/day/${day}`),
  });
}

export async function createLotteryGame(body: {
  game_number: string; name: string; ticket_price: number;
  tickets_per_pack: number;
}): Promise<GameResponse> {
  return api<GameResponse>("/api/v2/lottery/games", {
    method: "POST", json: body,
  });
}

export async function updateLotteryGame(
  id: number,
  body: {
    name?: string; ticket_price?: number; tickets_per_pack?: number;
  },
): Promise<GameResponse> {
  return api<GameResponse>(`/api/v2/lottery/games/${id}`, {
    method: "PUT", json: body,
  });
}

/** Off the list; refused while a pack of it is still in the store. */
export async function deleteLotteryGame(id: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/lottery/games/${id}`, { method: "DELETE" });
}

/** Receive a pack; with `activate` it goes on sale in the same save. */
export async function receiveLotteryPack(
  body: components["schemas"]["PackReceiveRequest"],
): Promise<PackResponse> {
  return api<PackResponse>("/api/v2/lottery/packs", {
    method: "POST", json: body,
  });
}

/** Fix a pack's bin or opening ticket (refused once it is counted). */
export async function updateLotteryPack(
  id: number, body: components["schemas"]["PackUpdateRequest"],
): Promise<PackResponse> {
  return api<PackResponse>(`/api/v2/lottery/packs/${id}`, {
    method: "PUT", json: body,
  });
}

export async function activateLotteryPack(
  id: number,
  body: { activated_on: string; opening_ticket: number; bin_number: string },
): Promise<PackResponse> {
  return api<PackResponse>(`/api/v2/lottery/packs/${id}/activate`, {
    method: "POST", json: body,
  });
}

export async function settleLotteryPack(
  id: number, on: string,
): Promise<PackResponse> {
  return api<PackResponse>(`/api/v2/lottery/packs/${id}/settle`, {
    method: "POST", json: { on },
  });
}

/** `nextTicket`: the next number to sell, for a pack that was on sale;
 *  the tickets sold since its last count are booked with it. */
export async function returnLotteryPack(
  id: number, on: string, nextTicket?: number | null,
): Promise<PackResponse> {
  return api<PackResponse>(`/api/v2/lottery/packs/${id}/return`, {
    method: "POST", json: { on, next_ticket: nextTicket ?? null },
  });
}

/** Undo a settle or a return pressed by mistake. */
export async function reopenLotteryPack(id: number): Promise<PackResponse> {
  return api<PackResponse>(`/api/v2/lottery/packs/${id}/reopen`, { method: "POST" });
}

/** Off the list; the days it was counted on keep their figures. */
export async function deleteLotteryPack(id: number): Promise<{ ok: boolean }> {
  return api<{ ok: boolean }>(`/api/v2/lottery/packs/${id}`, { method: "DELETE" });
}

export async function recordLotteryCount(
  day: string, body: { pack_id: number; closing_ticket: number },
): Promise<LotteryDaySummary> {
  return api<LotteryDaySummary>(`/api/v2/lottery/day/${day}/counts`, {
    method: "POST", json: body,
  });
}

// ── The day sheet (owner, 2026-12-15) ─────────────────────────
export type LotterySheet = components["schemas"]["LotterySheetResponse"];
export type LotterySheetRow = components["schemas"]["LotterySheetRow"];
export type LotterySheetWrite = components["schemas"]["LotterySheetWriteRequest"];

export function useLotterySheet(day: string) {
  return useQuery<LotterySheet>({
    enabled: day.length === 10,
    queryKey: ["lottery", "sheet", day],
    queryFn: () => api<LotterySheet>(`/api/v2/lottery/sheet/${day}`),
  });
}

export async function saveLotterySheet(
  day: string, body: LotterySheetWrite,
): Promise<LotterySheet> {
  return api<LotterySheet>(`/api/v2/lottery/sheet/${day}`, {
    method: "PUT", json: body,
  });
}

/** Take a day's receipt off again (typed on the wrong day). */
export async function clearLotterySheet(day: string): Promise<LotterySheet> {
  return api<LotterySheet>(`/api/v2/lottery/sheet/${day}`, { method: "DELETE" });
}
