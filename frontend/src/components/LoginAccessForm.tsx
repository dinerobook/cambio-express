import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";

import {
  clearAdminUserPermissions, setAdminUserPermissions,
  updateAdminUser, useAdminUser, useAdminUserPermissions, useAdminUsers,
  type AdminUserDetailResponse, type AdminUserUpdateBody, type PermMatrix,
} from "../api/admin";
import { apiErrorMessage } from "../lib/api";
import {
  adminBoxes, areasWithBoxes, hasPermission, toggleMatrixCell,
} from "../lib/permissions";
import { getCurrentIdentity } from "../lib/auth";
import {
  InfoTip,
  Alert, AppLink, Button, Checkbox, ErrorState, Field, FormActions,
  Loading, ModalActions, PageSkeleton, Select, useToast,
} from "./ui";
import { PermissionMatrixTable } from "./PermissionMatrixTable";
import { serverFieldErrors } from "../lib/loginFields";
import {
  assignAccessRole, roleLabel, useAccessRoles, useBuiltinRoles,
} from "../api/roles";
import { areasGranted, emptyMatrix } from "../lib/roleTemplates";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import styles from "./LoginAccessForm.module.css";
import { useT } from "../i18n";

// A login's access: the ONE role picker (Admin, one of the store's
// roles, or access for this one person) and whether the login is on.
// The person's name, email, phone, address and password are on their
// employee page (one person, one record, owner 2026-12-09).
//
// ONE form in two places: the popup the employee page's "Login &
// access" tab opens at once (owner, 2026-12-10: "direct popup show
// hona", with Unlink on it), and the old /admin/users/:uid/edit page
// for a bookmark. `inPopup` swaps the page's unsaved guard and pinned
// Save bar for the popup's own buttons.

type AccessMode = "role" | "custom" | `saved:${number}`;

function savedRoleId(mode: AccessMode): number | null {
  return mode.startsWith("saved:")
    ? Number(mode.slice("saved:".length)) : null;
}

interface UserDraft {
  username:  string;
  role:      string;
  is_active: boolean;
  // access="role" → no overlay; anything else carries the
  // resource×action matrix in `perm`.
  access:    AccessMode;
  perm:      PermMatrix | null;
}

function makeBlankUser(): UserDraft {
  return {
    username: "", role: "employee", is_active: true,
    access: "role", perm: null,
  };
}

// Fallbacks only while the live lists load — the permission
// endpoints return the authoritative resources/actions.
const FALLBACK_RESOURCES = [
  "transfers", "customers", "daily_book", "monthly", "batches",
  "bank_sync", "reports", "settings", "users", "time_clock",
  "return_checks", "lottery", "day_close", "catalog",
];
const FALLBACK_ACTIONS = ["create", "read", "update", "delete"];

export type LoginUser = AdminUserDetailResponse["user"];

export function LoginAccessForm({
  uid, inPopup = false, top, onSaved, onCancel,
}: {
  uid: number;
  inPopup?: boolean;
  /** The row above the picker: who signs in, and what sits beside
   *  it (the popup's Unlink, the page's link to the employee). */
  top: (user: LoginUser) => ReactNode;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const t = useT();
  const identity = getCurrentIdentity();

  const detail = useAdminUser(uid);
  // The roster carries which account types the viewer may hand
  // out (rank rule) — the picker never offers one the server
  // would refuse.
  const roster = useAdminUsers();
  const assignableRoles = roster.data?.assignable_roles ?? ["admin", "employee"];
  const userPerms = useAdminUserPermissions(uid);
  const accessRoles = useAccessRoles();
  // Built-in role matrices seed "Custom" and feed the "N of M areas"
  // summary. The endpoint needs settings.read; ask by permission.
  const storePerms = useBuiltinRoles(hasPermission("settings", "read"));

  const [draft, setDraft] = useState<UserDraft>(makeBlankUser);
  // Baseline = last server-synced draft; drives the guard.
  const [baseline, setBaseline] = useState<UserDraft>(makeBlankUser);
  const [busy, setBusy] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!detail.data) return;
    const u = detail.data.user;
    const fields = {
      username:  u.username,
      role:      u.role || "employee",
      is_active: u.is_active,
    };
    // Merge (don't replace) so the perms effect below and this one
    // can hydrate independently in either order.
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate local editable draft + dirty baseline from server-fetched user record on edit
    setDraft((d) => ({ ...d, ...fields }));
    setBaseline((b) => ({ ...b, ...fields }));
  }, [detail.data]);

  useEffect(() => {
    if (!userPerms.data) return;
    // A user already in a saved role must show as that role, not
    // as "Custom" — otherwise a plain Save would push their matrix
    // through the overlay route and silently DETACH them.
    const savedId = detail.data?.user?.store_role_id ?? null;
    const p = savedId != null
      ? {
          access: `saved:${savedId}` as AccessMode,
          perm: structuredClone(userPerms.data.matrix),
        }
      : userPerms.data.has_custom
      ? {
          access: "custom" as const,
          perm: structuredClone(userPerms.data.matrix),
        }
      : { access: "role" as const, perm: null };
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate the custom-access half of the draft from the R-1 overlay endpoint
    setDraft((d) => ({ ...d, ...p }));
    setBaseline((b) => ({ ...b, ...p }));
  }, [userPerms.data, detail.data]);

  const isDirty = JSON.stringify(draft) !== JSON.stringify(baseline);
  // The page guards a half-made change; the popup asks nothing, like
  // every other popup form.
  const guard = useUnsavedGuard(!inPopup && isDirty && !busy, {
    message: t("userForm.unsavedMessage"),
  });

  const isSelf = useMemo(() => {
    if (!detail.data || !identity) return false;
    return detail.data.user.id === identity.user_id;
  }, [detail.data, identity]);
  // The store's only Admin: only the platform can change their role
  // or switch their login off (owner, 2026-12-04).
  const isLastAdmin = detail.data?.user.is_last_admin === true;

  function set<K extends keyof typeof draft>(
    key: K, value: (typeof draft)[K],
  ) {
    setDraft((d) => ({ ...d, [key]: value }));
    if (fieldErrors[key as string]) {
      setFieldErrors((e) => {
        const next = { ...e }; delete next[key as string]; return next;
      });
    }
  }

  const allResources =
    userPerms.data?.resources
    ?? storePerms.data?.resources
    ?? FALLBACK_RESOURCES;
  const actions =
    userPerms.data?.actions
    ?? storePerms.data?.actions
    ?? FALLBACK_ACTIONS;
  // Only the store Admin's boxes are offered (owner, 2026-12-06).
  const allowed = adminBoxes(accessRoles.data?.admin_grants);
  const resources = areasWithBoxes(allResources, actions, allowed);

  function seedCustomMatrix(): PermMatrix {
    // Start "Custom" from what the user can do TODAY: their resolved
    // matrix, else their role's store matrix.
    if (userPerms.data) {
      return structuredClone(userPerms.data.matrix);
    }
    const roleMatrix = storePerms.data?.matrix?.[draft.role];
    if (roleMatrix) return structuredClone(roleMatrix);
    return emptyMatrix(resources, actions);
  }

  function setAccess(mode: AccessMode) {
    setDraft((d) => {
      let perm = d.perm;
      const saved = savedRoleId(mode);
      if (saved != null) {
        // Show the saved role's matrix read-only: it is the role
        // that decides.
        const role = accessRoles.data?.roles.find((r) => r.id === saved);
        perm = role ? structuredClone(role.matrix) : perm;
      } else if (mode === "custom") perm = perm ?? seedCustomMatrix();
      else perm = null;
      return { ...d, access: mode, perm };
    });
  }

  // The one Role picker's value: "admin", a saved role, "custom", or
  // "" for a login that follows no role yet (shown only while it is
  // the current state).
  const pick: string = draft.role === "admin"
    ? "admin"
    : draft.access === "role" ? "" : draft.access;

  function pickRole(value: string) {
    if (fieldErrors.role) {
      setFieldErrors((e) => {
        const next = { ...e }; delete next.role; return next;
      });
    }
    if (value === "admin") {
      setDraft((d) => ({ ...d, role: "admin", access: "role", perm: null }));
      return;
    }
    if (value === "") return;
    setDraft((d) => ({ ...d, role: "employee" }));
    setAccess(value as AccessMode);
  }

  function togglePerm(resource: string, action: string) {
    setDraft((d) => {
      if (!d.perm) return d;
      const perm = structuredClone(d.perm);
      perm[resource] = toggleMatrixCell(perm[resource], action, resource);
      // Hand-editing any box means the matrix is theirs now.
      return { ...d, access: "custom", perm };
    });
  }

  if (detail.isLoading) {
    return inPopup ? <Loading /> : <PageSkeleton header={false} />;
  }
  if (detail.isError || !detail.data) {
    return (
      <ErrorState
        message={`${t("userForm.loadFailed")} ${apiErrorMessage(detail.error, "")}`.trimEnd()}
        onRetry={() => { void detail.refetch(); }}
      />
    );
  }
  const user = detail.data.user;
  if (user.can_manage === false) {
    // Rank rule: this login outranks the viewer. Nothing here is
    // editable, so there is no form to show.
    return (
      <Alert tone="info">
        {t("userForm.outranks", { name: user.full_name || user.username })}
      </Alert>
    );
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setServerError(null);
    setFieldErrors({});
    try {
      const savedRole = savedRoleId(draft.access);
      // A saved role is applied through the role endpoint. Sending
      // its matrix to the per-user overlay route instead would
      // immediately DETACH the user from the role they were just
      // put in (R-3's hand-edit rule).
      const wantsCustom =
        savedRole == null && draft.access !== "role" && draft.perm != null;
      const body: AdminUserUpdateBody = {
        role:      draft.role,
        is_active: draft.is_active,
      };
      await updateAdminUser(uid, body);
      // Custom access saves through the R-1 overlay endpoints — only
      // when it actually changed (each write revokes the user's
      // sessions, so no-op saves shouldn't log them out).
      if (!isSelf && savedRole !== savedRoleId(baseline.access)) {
        await assignAccessRole(uid, savedRole);
      }
      if (!isSelf && savedRole == null) {
        const hadCustom =
          baseline.access !== "role"
          && savedRoleId(baseline.access) == null;
        const permChanged =
          wantsCustom !== hadCustom
          || (wantsCustom
              && JSON.stringify(draft.perm)
                 !== JSON.stringify(baseline.perm));
        if (permChanged && wantsCustom && draft.perm) {
          await setAdminUserPermissions(uid, draft.perm);
        } else if (permChanged && !wantsCustom && hadCustom) {
          await clearAdminUserPermissions(uid);
        }
      }
      // The roster, this login and the employee list (its pills) are
      // stale now.
      void queryClient.invalidateQueries({ queryKey: ["admin", "users"] });
      void queryClient.invalidateQueries({ queryKey: ["employees"] });
      toast({ message: t("userForm.loginUpdated"), tone: "success" });
      if (inPopup) onSaved();
      else guard.proceed(onSaved);
    } catch (err) {
      const fields = serverFieldErrors(err);
      if (fields) setFieldErrors(fields);
      else setServerError(apiErrorMessage(err, t("common.networkError")));
    } finally {
      setBusy(false);
    }
  }

  const cancel = (
    <Button
      type="button"
      tone="secondary"
      onClick={() => (inPopup ? onCancel() : guard.confirmLeave(onCancel))}
      disabled={busy}
    >
      {t("common.cancel")}
    </Button>
  );
  const save = (
    <Button type="submit" busy={busy} disabled={busy}>
      {busy ? t("common.saving") : t("common.saveChanges")}
    </Button>
  );

  return (
    <form onSubmit={onSubmit} autoComplete="off" noValidate className={styles.form}>
      {serverError && <Alert tone="error">{serverError}</Alert>}

      <div className={styles.top}>{top(user)}</div>

      {/* ONE picker (owner, 2026-12-08): the store's Admin, one of
          the store's roles or access for this one person. */}
      <Field
        label={t("employee.role")}
        required
        error={fieldErrors.role}
        hint={
          isSelf ? t("userForm.selfRole")
            : isLastAdmin ? t("userForm.lastAdmin")
              : undefined
        }
        tip={t("userForm.roleHint")}
      >
        <div className={styles.pickerStack}>
          <Select
            value={pick}
            onChange={(e) => pickRole(e.target.value)}
            disabled={busy || isSelf || isLastAdmin}
          >
            {pick === "" && <option value="">{t("userForm.chooseRole")}</option>}
            {(assignableRoles.includes("admin") || draft.role === "admin") && (
              <option value="admin">{t("userForm.adminFull")}</option>
            )}
            {(accessRoles.data?.roles ?? []).length > 0 && (
              <optgroup label={t("userForm.yourRoles")}>
                {(accessRoles.data?.roles ?? []).map((r) => (
                  <option key={r.id} value={`saved:${r.id}`}>
                    {r.name}
                  </option>
                ))}
              </optgroup>
            )}
            <option value="custom">{t("userForm.customOnly")}</option>
          </Select>
          {pick !== "" && pick !== "custom" && (
            <RoleSummary
              name={
                savedRoleId(draft.access) != null
                  ? accessRoles.data?.roles.find(
                      (r) => r.id === savedRoleId(draft.access),
                    )?.name
                  : roleLabel("admin")
              }
              to={
                savedRoleId(draft.access) != null
                  ? `/team/roles/${savedRoleId(draft.access)}`
                  : "/team/roles/admin"
              }
              granted={areasGranted(
                savedRoleId(draft.access) != null
                  ? draft.perm ?? undefined
                  : storePerms.data?.matrix.admin,
              )}
              total={resources.length}
            />
          )}
          {draft.access === "custom" && draft.perm && (
            <>
              <Alert tone="info">
                {t("userForm.customNote")}
                <InfoTip text={t("userForm.customTip")} />
              </Alert>
              <PermissionMatrixTable
                resources={resources}
                actions={actions}
                available={allowed}
                checked={(resource, action) => draft.perm?.[resource]?.[action] ?? false}
                onToggle={togglePerm}
                disabled={busy}
                resourceHeader={t("userForm.area")}
                grouped
              />
            </>
          )}
        </div>
      </Field>

      <Field
        label=""
        error={fieldErrors.is_active}
        hint={
          isSelf ? t("userForm.selfActive")
            : isLastAdmin ? t("userForm.lastAdmin")
              : undefined
        }
      >
        <Checkbox
          checked={draft.is_active}
          onChange={(v) => set("is_active", v)}
          disabled={busy || isSelf || isLastAdmin}
        >
          {t("userForm.accountActive")}
        </Checkbox>
      </Field>

      {inPopup ? (
        <ModalActions>{cancel}{save}</ModalActions>
      ) : (
        <FormActions guard={guard}>{cancel}{save}</FormActions>
      )}
    </form>
  );
}

/** One line under the role picker in place of the grid: how much
 *  the role covers, and where to see or change it. */
function RoleSummary({
  name, to, granted, total,
}: {
  name: string | undefined;
  to: string;
  granted: number;
  total: number;
}) {
  const t = useT();
  return (
    <p className={styles.roleSummary}>
      {total > 0 && <>{t("userForm.canUse", { granted, total })} </>}
      <AppLink to={to}>{t("userForm.seeRole", { name: name ?? t("userForm.thisRole") })}</AppLink>
    </p>
  );
}
