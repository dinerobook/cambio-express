// Employees, every person at the store once — typed client for
// /api/v2/admin/employees. Shapes come from the generated
// OpenAPI types (CLAUDE.md: no hand-written interfaces).
import { useQuery, type QueryClient } from "@tanstack/react-query";

import { api } from "../lib/api";
import { getCurrentIdentity } from "../lib/auth";
import type { components } from "./openapi";

export type EmployeeRow = components["schemas"]["EmployeeRecord"];
export type EmployeeLoginInfo = components["schemas"]["EmployeeLoginInfo"];
export type EmployeesListResponse =
  components["schemas"]["EmployeesListResponse"];
export type EmployeeCreateBody =
  components["schemas"]["EmployeeCreateRequest"];
export type EmployeeUpdateBody =
  components["schemas"]["EmployeeUpdateRequest"];

export function useEmployees() {
  const identity = getCurrentIdentity();
  return useQuery<EmployeesListResponse>({
    enabled: identity?.store_id != null,
    queryKey: ["employees", identity?.store_id],
    queryFn: () =>
      api<EmployeesListResponse>("/api/v2/admin/employees"),
  });
}

/** Somebody on Employees changed: every list of the store's people is
 *  read again. The Time clock's (which Payroll offers people from) and
 *  the transfer form's keep theirs for minutes otherwise. */
export function refreshPeople(qc: QueryClient): void {
  for (const queryKey of [
    ["employees"], ["timeclock", "roster"], ["transfers", "employees"],
  ]) void qc.invalidateQueries({ queryKey });
}

export async function createEmployee(
  body: EmployeeCreateBody,
): Promise<EmployeeRow> {
  return api<EmployeeRow>(
    "/api/v2/admin/employees",
    { method: "POST", json: body },
  );
}

export async function updateEmployee(
  id: number, body: EmployeeUpdateBody,
): Promise<EmployeeRow> {
  return api<EmployeeRow>(
    `/api/v2/admin/employees/${id}`,
    { method: "PATCH", json: body },
  );
}

export async function linkEmployeeLogin(
  id: number, userId: number,
): Promise<EmployeeRow> {
  return api<EmployeeRow>(
    `/api/v2/admin/employees/${id}/link`,
    { method: "POST", json: { user_id: userId } },
  );
}

export async function unlinkEmployeeLogin(
  id: number,
): Promise<EmployeeRow> {
  return api<EmployeeRow>(
    `/api/v2/admin/employees/${id}/link`,
    { method: "DELETE" },
  );
}

/** May the viewer change the role of this person from another store, or
 *  take them off this one? Never the store's only Admin. */
export function memberIsYours(login: EmployeeLoginInfo): boolean {
  return login.from_other_store && login.can_manage && !login.is_last_admin;
}
