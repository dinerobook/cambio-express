// Maintenance mode (System → Maintenance). The switch shows a banner
// to every signed-in person; it does not stop anyone from working.

import { useQuery } from "@tanstack/react-query";

import { getCurrentIdentity } from "../lib/auth";
import type { components } from "./openapi";

export type MaintenanceState = components["schemas"]["MaintenanceState"];

/** The banner's query. The Maintenance page invalidates it on save,
 *  so the person who flips the switch sees the banner at once. */
export const MAINTENANCE_STATUS_KEY = ["maintenance", "status"] as const;

/** `/maintenance-status` (public, rate limited). A refused or failed
 *  answer is an error, never "off": the banner keeps what it last
 *  knew. */
export async function fetchMaintenanceStatus(): Promise<MaintenanceState> {
  const r = await fetch("/api/v2/maintenance-status");
  if (!r.ok) throw new Error(`maintenance-status ${r.status}`);
  return (await r.json()) as MaintenanceState;
}

/** Polled every minute, like the announcements banner but sooner: a
 *  maintenance window is news people need before they start work. */
export function useMaintenanceStatus() {
  const identity = getCurrentIdentity();
  return useQuery<MaintenanceState>({
    enabled: !!identity,
    queryKey: MAINTENANCE_STATUS_KEY,
    queryFn: fetchMaintenanceStatus,
    refetchInterval: 60 * 1000,
    refetchIntervalInBackground: false,
    staleTime: 30 * 1000,
  });
}
