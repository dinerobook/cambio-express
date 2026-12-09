import type { RoleChoice } from "../api/invites";

// The value of the StoreRolePicker (components/StoreRolePicker.tsx):
// "admin", `saved:<id>` for one of the store's saved roles, or ""
// before anything is picked, and the body the server takes for it.

export type RolePick = "" | "admin" | `saved:${number}`;

export function pickFromChoice(c: RoleChoice): RolePick {
  if (c.role === "admin") return "admin";
  return c.store_role_id != null ? `saved:${c.store_role_id}` : "";
}

export function choiceFromPick(pick: RolePick): RoleChoice | null {
  if (pick === "admin") return { role: "admin", store_role_id: null };
  if (pick.startsWith("saved:")) {
    return { role: "employee", store_role_id: Number(pick.slice("saved:".length)) };
  }
  return null;
}
