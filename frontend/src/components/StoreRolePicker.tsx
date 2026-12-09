import { useAdminUsers } from "../api/admin";
import type { RolePick } from "../lib/rolePick";
import { useAccessRoles } from "../api/roles";
import { useT } from "../i18n";
import { Field, Select } from "./ui";


/** The role someone gets at a store when they come from outside it
 *  (an invite, a person from another store): the store's Admin or one
 *  of its saved roles, never a one-person grid. The server checks
 *  every pick again (rank and boxes). */
export function RolePickField({
  value, onChange, roles, canGiveAdmin, disabled = false, error, hint,
}: {
  value: RolePick;
  onChange: (next: RolePick) => void;
  /** The store's saved roles. */
  roles: { id: number; name: string }[];
  /** Admin is offered only to whoever may give it. */
  canGiveAdmin: boolean;
  disabled?: boolean;
  error?: string | null;
  hint?: string;
}) {
  const t = useT();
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
        {roles.length > 0 && (
          <optgroup label={t("userForm.yourRoles")}>
            {roles.map((r) => (
              <option key={r.id} value={`saved:${r.id}`}>{r.name}</option>
            ))}
          </optgroup>
        )}
      </Select>
    </Field>
  );
}

/** The picker on the store's own pages: its saved roles, and Admin
 *  only when the server's `assignable_roles` includes it. */
export function StoreRolePicker(props: {
  value: RolePick;
  onChange: (next: RolePick) => void;
  disabled?: boolean;
  error?: string | null;
  hint?: string;
}) {
  const roles = useAccessRoles();
  const users = useAdminUsers();
  return (
    <RolePickField
      {...props}
      roles={roles.data?.roles ?? []}
      canGiveAdmin={(users.data?.assignable_roles ?? []).includes("admin")}
    />
  );
}
