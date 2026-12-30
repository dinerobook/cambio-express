import { useState, type FormEvent, type ReactNode } from "react";

import { apiErrorMessage } from "../lib/api";
import { areasGranted } from "../lib/roleTemplates";
import {
  InfoTip,
  Alert, AppLink, Button, Checkbox, ErrorState, Field, FormActions,
  PageSkeleton, Select, useToast,
} from "./ui";
import { PermissionMatrixTable } from "./PermissionMatrixTable";
import { roleLabel } from "../api/roles";
import { onlyAllowed } from "../lib/permissions";
import { useLoginAccess, type LoginAccess, type LoginUser } from "../lib/useLoginAccess";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import styles from "./LoginAccessForm.module.css";
import { useT } from "../i18n";

// A login's access: the ONE role picker (Admin, one of the store's
// roles, or access for this one person) and whether the login is on.
// The person's name, email, phone, address and password are on their
// employee page (one person, one record, owner 2026-12-09).
//
// The boxes (LoginAccessFields) are in two places: right on the card
// of the employee page's "Login & access" tab, saved with the page's
// own Save (owner, 2026-12-23: on the card, no popup and no button to
// open it), and on the old /admin/users/:uid/edit page for a bookmark
// (LoginAccessForm, with a Save of its own).

/** The boxes, with no form around them: the page saves `access`. */
export function LoginAccessFields({
  access, busy, top,
}: {
  access: LoginAccess;
  busy: boolean;
  /** The row above the picker: who signs in, and what sits beside
   *  it (the employee page's Unlink, the old page's link to them). */
  top: (user: LoginUser) => ReactNode;
}) {
  const t = useT();
  const {
    detail, draft, pick, pickRole, setActive, togglePerm, isSelf,
    isLastAdmin, fieldErrors, assignableRoles, resources, actions, allowed,
    roles, savedRole, adminMatrix,
  } = access;

  if (detail.isLoading) return <PageSkeleton header={false} />;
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

  return (
    <div className={styles.form}>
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
            {roles.length > 0 && (
              <optgroup label={t("userForm.yourRoles")}>
                {roles.map((r) => (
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
                savedRole != null
                  ? roles.find(
                      (r) => r.id === savedRole,
                    )?.name
                  : roleLabel("admin")
              }
              to={
                savedRole != null
                  ? `/team/roles/${savedRole}`
                  : "/team/roles/admin"
              }
              granted={areasGranted(
                savedRole != null
                  // What its Admin does not hold opens nothing.
                  ? draft.perm ? onlyAllowed(draft.perm, allowed) : undefined
                  : adminMatrix,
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
          onChange={setActive}
          disabled={busy || isSelf || isLastAdmin}
        >
          {t("userForm.accountActive")}
        </Checkbox>
      </Field>
    </div>
  );
}

export function LoginAccessForm({
  uid, top, onSaved, onCancel,
}: {
  uid: number;
  top: (user: LoginUser) => ReactNode;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const toast = useToast();
  const t = useT();
  const access = useLoginAccess(uid);
  const [busy, setBusy] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const guard = useUnsavedGuard(access.isDirty && !busy, {
    message: t("userForm.unsavedMessage"),
  });
  const editable = access.detail.data != null
    && access.detail.data.user.can_manage !== false;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setServerError(null);
    const saved = await access.save();
    setBusy(false);
    if (!saved.ok) {
      setServerError(saved.message);
      return;
    }
    toast({ message: t("userForm.loginUpdated"), tone: "success" });
    guard.proceed(onSaved);
  }

  return (
    <form onSubmit={onSubmit} autoComplete="off" noValidate className={styles.form}>
      {serverError && <Alert tone="error">{serverError}</Alert>}
      <LoginAccessFields access={access} busy={busy} top={top} />
      {editable && (
        <FormActions guard={guard}>
          <Button
            type="button" tone="secondary"
            onClick={() => guard.confirmLeave(onCancel)}
            disabled={busy}
          >
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy} disabled={busy}>
            {busy ? t("common.saving") : t("common.saveChanges")}
          </Button>
        </FormActions>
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
