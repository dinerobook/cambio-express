import { useAdminUsers } from "../api/admin";
import type { RoleChoice } from "../api/invites";
import { useAccessRoles } from "../api/roles";
import { useT } from "../i18n";
import { Field, Select } from "./ui";

/** The picker's value: "admin", `saved:<id>`, or "" (nothing yet). */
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

/** The role someone gets at this store when they come from outside
 *  it (an invite, a person from another store): the store's Admin or
 *  one of its saved roles, never a one-person grid. Admin is offered
 *  only to whoever may give it (the server's `assignable_roles`); the
 *  server checks every pick again (rank and boxes). */
export function StoreRolePicker({
  value, onChange, disabled = false, error, hint,
}: {
  value: RolePick;
  onChange: (next: RolePick) => void;
  disabled?: boolean;
  error?: string | null;
  hint?: string;
}) {
  const t = useT();
  const roles = useAccessRoles();
  const users = useAdminUsers();
  const canGiveAdmin = (users.data?.assignable_roles ?? []).includes("admin");
  const saved = roles.data?.roles ?? [];
  return (
    <Field label={t("invite.role")} required error={error ?? undefined} hint={hint}>
      <Select
        value={value}
        onChange={(e) => onChange(e.target.value as RolePick)}
        disabled={disabled}
      >
        {value === "" && <option value="">{t("userForm.chooseRole")}</option>}
        {(canGiveAdmin || value === "admin") && (
          <option value="admin">{t("userForm.adminFull")}</option>
        )}
        {saved.length > 0 && (
          <optgroup label={t("userForm.yourRoles")}>
            {saved.map((r) => (
              <option key={r.id} value={`saved:${r.id}`}>{r.name}</option>
            ))}
          </optgroup>
        )}
      </Select>
    </Field>
  );
}
