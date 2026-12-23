import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import { fileToBase64 } from "../lib/files";
import type { components } from "./openapi";

// Typed straight off the FastAPI OpenAPI spec (CLAUDE.md standard).
export type Department = components["schemas"]["DepartmentRow"];

export type DepartmentType = Department["department_type"];
// The server fills every field but the name with its default, so a
// caller may send only what it sets (the generated type marks
// defaulted fields as present).
type DepartmentWriteSchema = components["schemas"]["DepartmentWriteRequest"];
export type DepartmentWrite =
  Pick<DepartmentWriteSchema, "name"> & Partial<Omit<DepartmentWriteSchema, "name">>;
export type DepartmentUpdate = components["schemas"]["DepartmentUpdateRequest"];

type DepartmentListResponse = components["schemas"]["DepartmentListResponse"];
type DepartmentResponse = components["schemas"]["DepartmentResponse"];

// The superadmin's department types and their rules (owner,
// 2026-12-10): one list for every retail store.
export type DepartmentTypeInfo = components["schemas"]["DepartmentTypeRow"];
// The headings the types sit under, the superadmin's list too (owner,
// 2026-12-14).
export type DepartmentTypeGroup = components["schemas"]["DepartmentTypeGroupRow"];
type DepartmentTypeListResponse = components["schemas"]["DepartmentTypeListResponse"];

export function useDepartmentTypes() {
  return useQuery<DepartmentTypeListResponse>({
    queryKey: ["dayclose", "department-types"],
    queryFn: () =>
      api<DepartmentTypeListResponse>("/api/v2/dayclose/department-types"),
    staleTime: 5 * 60_000,
  });
}

// What a department's name says it is, and the type each of the
// superadmin's answers gives it (owner, 2026-12-23). `department_type`
// null = the name leaves a doubt, so a person says it.
export type DepartmentSuggestion =
  components["schemas"]["DepartmentSuggestionResponse"];

export function useDepartmentSuggestion(name: string) {
  return useQuery<DepartmentSuggestion>({
    enabled: name !== "",
    queryKey: ["dayclose", "departments", "suggest", name],
    queryFn: () => api<DepartmentSuggestion>(
      `/api/v2/dayclose/departments/suggest?${new URLSearchParams({ name })}`,
    ),
    // The answer stays on screen while the next letter is looked up.
    placeholderData: keepPreviousData,
    // No answer is an answer: the person picks, nobody waits.
    retry: false,
    staleTime: 5 * 60_000,
  });
}

export function useDepartments(includeInactive = false) {
  const qs = includeInactive ? "?include_inactive=1" : "";
  return useQuery<DepartmentListResponse>({
    queryKey: ["dayclose", "departments", includeInactive],
    queryFn: () =>
      api<DepartmentListResponse>(`/api/v2/dayclose/departments${qs}`),
  });
}

// Register department numbers that sold in the last 30 days and no
// department holds (the bell's "not set up" item), for "Set up".
export type MissingDepartmentNumber =
  components["schemas"]["MissingDepartmentNumber"];
type MissingDepartmentNumbersResponse =
  components["schemas"]["MissingDepartmentNumbersResponse"];

export function useMissingDepartmentNumbers(enabled = true) {
  return useQuery<MissingDepartmentNumbersResponse>({
    enabled,
    queryKey: ["dayclose", "departments", "missing"],
    queryFn: () =>
      api<MissingDepartmentNumbersResponse>(
        "/api/v2/dayclose/departments/missing",
      ),
  });
}

export async function createDepartment(
  body: DepartmentWrite,
): Promise<DepartmentResponse> {
  return api<DepartmentResponse>("/api/v2/dayclose/departments", {
    method: "POST", json: body,
  });
}

/** Delete a department (owner, 2026-12-10: no Active / Inactive).
 *  The days it sold on keep their numbers; its register numbers,
 *  Daily book line, sub-departments and items are freed. */
export async function deleteDepartment(id: number): Promise<void> {
  await api(`/api/v2/dayclose/departments/${id}`, { method: "DELETE" });
}

// PATCH-style: an omitted field is left unchanged. parent_id 0 and
// min_age 0 clear the value; pos_codes is the complete new list.
export async function updateDepartment(
  id: number,
  body: DepartmentUpdate,
): Promise<DepartmentResponse> {
  return api<DepartmentResponse>(`/api/v2/dayclose/departments/${id}`, {
    method: "PUT", json: body,
  });
}


// ── Modisoft department import ─────────────────────────────
// Check the export (writes nothing), then import the rows the person
// kept with the type they chose. Rules: api/Modules/DayClose/Services/
// modisoft_departments.py.
export type DepartmentImportCheck = components["schemas"]["DepartmentImportCheckResponse"];
export type DepartmentImportCheckRow = components["schemas"]["DepartmentImportCheckRow"];
export type DepartmentImportRow = components["schemas"]["DepartmentImportRow"];
export type DepartmentImportResult = components["schemas"]["DepartmentImportResponse"];

export async function checkModisoftDepartments(file: File): Promise<DepartmentImportCheck> {
  return api<DepartmentImportCheck>("/api/v2/dayclose/departments/import/modisoft/check", {
    method: "POST", json: { content_base64: await fileToBase64(file) },
  });
}

export async function importDepartments(
  rows: DepartmentImportRow[],
): Promise<DepartmentImportResult> {
  return api<DepartmentImportResult>("/api/v2/dayclose/departments/import/modisoft", {
    method: "POST", json: { rows },
  });
}
