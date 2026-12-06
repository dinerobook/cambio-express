// Platform staff — typed client for /api/v2/superadmin/staff*:
// staff roles (what a staff login may do) and staff logins. Shapes
// come from the generated OpenAPI types (api/Modules/Staff).
import { useQuery } from "@tanstack/react-query";

import { api } from "../lib/api";
import type { components } from "./openapi";

export type StaffAreas = components["schemas"]["StaffAreasResponse"];
export type StaffAreaGroup = components["schemas"]["StaffAreaGroupRow"];
export type StaffRoleRow = components["schemas"]["StaffRoleRow"];
export type StaffRoleList = components["schemas"]["StaffRoleListResponse"];
export type StaffRoleDetail = components["schemas"]["StaffRoleDetailResponse"];
export type StaffRow = components["schemas"]["StaffRow"];
export type StaffList = components["schemas"]["StaffListResponse"];
export type StaffCreateBody = components["schemas"]["StaffCreateRequest"];
export type StaffUpdateBody = components["schemas"]["StaffUpdateRequest"];

const BASE = "/api/v2/superadmin";

export const STAFF_KEYS = {
  areas: ["superadmin", "staff", "areas"] as const,
  roles: ["superadmin", "staff", "roles"] as const,
  role: (id: number) => ["superadmin", "staff", "roles", id] as const,
  list: ["superadmin", "staff", "list"] as const,
};

export function useStaffAreas() {
  return useQuery<StaffAreas>({
    queryKey: STAFF_KEYS.areas,
    queryFn: () => api<StaffAreas>(`${BASE}/staff-areas`),
  });
}

export function useStaffRoles(enabled = true) {
  return useQuery<StaffRoleList>({
    enabled,
    queryKey: STAFF_KEYS.roles,
    queryFn: () => api<StaffRoleList>(`${BASE}/staff-roles`),
  });
}

export function useStaffRole(id: number | null) {
  return useQuery<StaffRoleDetail>({
    enabled: id != null,
    queryKey: STAFF_KEYS.role(id ?? 0),
    queryFn: () => api<StaffRoleDetail>(`${BASE}/staff-roles/${id}`),
  });
}

export function useStaffList() {
  return useQuery<StaffList>({
    queryKey: STAFF_KEYS.list,
    queryFn: () => api<StaffList>(`${BASE}/staff`),
  });
}

/** `grants`: the Platform tab (`sa_stores.read`); `storeGrants`: the
 *  Store tab (`daily_book.read`), what a member may do while signed
 *  in as a store user. */
export async function createStaffRole(
  name: string, grants: string[], storeGrants: string[] = [],
): Promise<StaffRoleDetail> {
  return api<StaffRoleDetail>(`${BASE}/staff-roles`, {
    method: "POST", json: { name, grants, store_grants: storeGrants },
  });
}

export async function updateStaffRole(
  id: number, name: string, grants: string[], storeGrants: string[],
): Promise<StaffRoleDetail> {
  return api<StaffRoleDetail>(`${BASE}/staff-roles/${id}`, {
    method: "PUT", json: { name, grants, store_grants: storeGrants },
  });
}

export async function deleteStaffRole(id: number): Promise<void> {
  await api(`${BASE}/staff-roles/${id}`, { method: "DELETE" });
}

export async function createStaff(body: StaffCreateBody): Promise<StaffList> {
  return api<StaffList>(`${BASE}/staff`, { method: "POST", json: body });
}

export async function updateStaff(
  id: number, body: StaffUpdateBody,
): Promise<StaffList> {
  return api<StaffList>(`${BASE}/staff/${id}`, { method: "PATCH", json: body });
}

export async function deleteStaff(id: number): Promise<StaffList> {
  return api<StaffList>(`${BASE}/staff/${id}`, { method: "DELETE" });
}

/** True when every permission of `role` is one the viewer holds: a
 *  staff user gives only roles that fit inside their own (the server
 *  refuses the rest). The superadmin holds everything. */
export function roleFits(
  role: Pick<StaffRoleRow, "grants" | "store_grants">,
  mine: string[], isSuperadmin: boolean, mineStore: string[] = [],
): boolean {
  return isSuperadmin || (
    role.grants.every((g) => mine.includes(g))
    && role.store_grants.every((g) => mineStore.includes(g))
  );
}
