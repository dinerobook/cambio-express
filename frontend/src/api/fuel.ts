// The fuel book — typed client for /api/v2/fuel/*. Shapes come from
// the generated OpenAPI types. Opt-in per store (`fuel_book`): a
// store without it gets a 404, which is an answer, not a failure.
import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import type { components } from "./openapi";

export type FuelDay = components["schemas"]["FuelDayResponse"];
export type FuelDayLine = components["schemas"]["FuelDayLineRow"];
export type FuelDayLineWrite = components["schemas"]["FuelDayLineWrite"];
export type FuelDayUpdateBody = components["schemas"]["FuelDayUpdateRequest"];
export type FuelGrades = components["schemas"]["FuelGradesResponse"];
export type FuelGrade = components["schemas"]["FuelBookGrade"];
export type FuelGradeKind = FuelGrade["kind"];
export type FuelGradeUpdateBody =
  components["schemas"]["FuelGradeUpdateRequest"];

export const FUEL_GRADES_URL = "/api/v2/fuel/grades";

export function useFuelDay(day: string) {
  const identity = getCurrentIdentity();
  return useQuery<FuelDay>({
    enabled: identity?.store_id != null && Boolean(day),
    queryKey: ["fuel", "day", identity?.store_id, day],
    queryFn: () => api<FuelDay>(`/api/v2/fuel/day/${day}`),
    retry: false,
  });
}

export function useFuelGrades() {
  const identity = getCurrentIdentity();
  return useQuery<FuelGrades>({
    enabled: identity?.store_id != null,
    queryKey: ["fuel", "grades", identity?.store_id],
    queryFn: () => api<FuelGrades>(FUEL_GRADES_URL),
    retry: false,
  });
}

/** Store what a person typed: each line sent replaces that grade's
 *  five numbers (null clears one). */
export async function updateFuelDay(
  day: string, body: FuelDayUpdateBody,
): Promise<FuelDay> {
  return api<FuelDay>(`/api/v2/fuel/day/${day}`, {
    method: "PATCH", json: body,
  });
}

export async function addFuelGrade(
  code: string, name: string, kind: FuelGradeKind,
): Promise<FuelGrades> {
  return api<FuelGrades>(FUEL_GRADES_URL, {
    method: "POST", json: { code, name, kind },
  });
}

export async function updateFuelGrade(
  id: number, body: FuelGradeUpdateBody,
): Promise<FuelGrades> {
  return api<FuelGrades>(`${FUEL_GRADES_URL}/${id}`, {
    method: "PATCH", json: body,
  });
}

export async function deleteFuelGrade(id: number): Promise<FuelGrades> {
  return api<FuelGrades>(`${FUEL_GRADES_URL}/${id}`, { method: "DELETE" });
}
