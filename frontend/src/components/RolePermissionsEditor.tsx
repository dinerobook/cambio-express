import { useEffect, useState, type ReactNode } from "react";
import { useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";

import { api, apiErrorMessage } from "../lib/api";
import { roleLabel, type PermMatrix } from "../api/roles";
import {
  actionsFor, adminBoxes, areasWithBoxes, toggleMatrixCell, type BoxFilter,
} from "../lib/permissions";
import { fmtNumber } from "../lib/formatters";
import { tn, useT } from "../i18n";
import { useUnsavedGuard } from "../lib/useUnsavedGuard";
import {
  Alert, Button, Card, Checkbox, ConfirmDialog, ErrorState, FormActions,
  Loading, SectionTitle, useToast,
} from "./ui";
import { PermissionMatrixTable } from "./PermissionMatrixTable";
import { RolePill } from "./RolePill";
import styles from "./RolePermissionsEditor.module.css";

/** What a store's role-matrix endpoint answers
 *  (`/superadmin/stores/{id}/permissions`). */
export interface RoleMatrixResponse {
  roles: string[];
  resources: string[];
  actions: string[];
  matrix: Record<string, PermMatrix>;
  /** Roles this caller may change. Absent: every role. */
  editable_roles?: string[];
  /** Roles this store has changed from the platform defaults.
   *  Present only on a store's grid, where "Reset to defaults"
   *  (`POST {endpoint}/reset`) puts a role back. */
  has_overrides?: string[];
}

/** The one editor for a set of roles' permission grids. Every
 *  page that edits role permissions renders this (UI-STANDARDS §6):
 *  the same grouped grid with an "All" column, the same
 *  unsaved-changes bar, the same save (only the roles that changed,
 *  each in full — the server replaces a role it is sent and leaves
 *  the rest alone) and the same confirmed reset. */
export function RolePermissionsEditor({
  endpoint, queryKey, enabled = true, hideLockedRoles = false, intro,
  readOnly = false, show,
}: {
  /** GET loads the grid, PUT `{matrix}` saves it. */
  endpoint: string;
  queryKey: QueryKey;
  enabled?: boolean;
  /** Leave out the roles the caller cannot change instead of
   *  showing them locked. */
  hideLockedRoles?: boolean;
  /** Shown above the grids once they load. */
  intro?: ReactNode;
  /** Show the grids without changing them: no boxes to click, no
   *  Save, no reset (a staff login that may only view them). */
  readOnly?: boolean;
  /** Show only the areas this says yes to, as one section (the
   *  superadmin store page shows one module's areas per tab). The
   *  draft and Save still cover every area, so a change made under
   *  one module survives a switch to another. */
  show?: (resource: string) => boolean;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const t = useT();
  const { data, isLoading, isError, error, refetch } = useQuery<RoleMatrixResponse>({
    enabled,
    queryKey,
    queryFn: () => api<RoleMatrixResponse>(endpoint),
  });
  const [draft, setDraft] = useState<RoleMatrixResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [resetting, setResetting] = useState<string | null>(null);
  const [resetError, setResetError] = useState<string | null>(null);

  useEffect(() => {
    if (data) setDraft(structuredClone(data)); // eslint-disable-line react-hooks/set-state-in-effect -- hydrate the editable draft from the server grid
  }, [data]);

  const changedCells = (role: string): number => {
    if (!data || !draft) return 0;
    let n = 0;
    for (const resource of draft.resources) {
      for (const action of draft.actions) {
        if (Boolean(data.matrix[role]?.[resource]?.[action])
          !== Boolean(draft.matrix[role]?.[resource]?.[action])) n += 1;
      }
    }
    return n;
  };
  const changed = draft ? draft.roles.reduce((n, r) => n + changedCells(r), 0) : 0;
  const isDirty = changed > 0;
  const guard = useUnsavedGuard(isDirty && !busy, {
    message: t("permEditor.unsavedMessage"),
  });

  const canEdit = (role: string) =>
    !readOnly && (!draft?.editable_roles || draft.editable_roles.includes(role));

  function update(role: string, resource: string, fn: (row: Record<string, boolean>) => Record<string, boolean>) {
    if (!canEdit(role)) return;
    setDraft((prev) => {
      if (!prev) return prev;
      const next = structuredClone(prev);
      next.matrix[role][resource] = fn(next.matrix[role][resource] ?? {});
      return next;
    });
  }

  function loaded(result: RoleMatrixResponse) {
    setDraft(structuredClone(result));
    qc.setQueryData(queryKey, result);
  }

  async function save() {
    if (!draft || !isDirty) return;
    const matrix: Record<string, PermMatrix> = {};
    for (const role of draft.roles) {
      if (canEdit(role) && changedCells(role) > 0) matrix[role] = draft.matrix[role];
    }
    setBusy(true);
    setSaveError(null);
    try {
      loaded(await api<RoleMatrixResponse>(endpoint, { method: "PUT", json: { matrix } }));
      toast({ message: tn("permEditor.updated", changed, fmtNumber), tone: "success" });
    } catch (err) {
      setSaveError(apiErrorMessage(err, t("permEditor.saveFailed")));
    } finally {
      setBusy(false);
    }
  }

  async function resetRole(role: string) {
    setBusy(true);
    setResetError(null);
    try {
      loaded(await api<RoleMatrixResponse>(`${endpoint}/reset`, { method: "POST", json: { role } }));
      setResetting(null);
      toast({ message: t("permEditor.resetDone", { role: roleLabel(role) }), tone: "success" });
    } catch (err) {
      setResetError(apiErrorMessage(err, t("permEditor.resetFailed")));
    } finally {
      setBusy(false);
    }
  }

  if (isLoading) return <Loading />;
  if (isError) {
    return (
      <ErrorState
        message={apiErrorMessage(error, t("permEditor.loadFailed"))}
        onRetry={() => { void refetch(); }}
      />
    );
  }
  if (!draft) return null;

  // Only the store Admin's boxes are shown, on every role (owner,
  // 2026-12-06); the Admin row is in the grid the server sends.
  const allowed: BoxFilter | undefined = adminBoxes(draft.matrix.admin);

  // Roles the server says this caller may never change; a read-only
  // view still shows the ones it could otherwise edit.
  const roles = hideLockedRoles
    ? draft.roles.filter((r) => !draft.editable_roles || draft.editable_roles.includes(r))
    : draft.roles;

  return (
    <>
      {intro}
      {saveError && <Alert tone="error">{saveError}</Alert>}

      {roles.map((role) => {
        const editable = canEdit(role);
        const customized = draft.has_overrides?.includes(role) ?? false;
        return (
          <Card key={role}>
            <div className={styles.roleHead}>
              <SectionTitle>
                <RolePill role={role} />
                {customized && <span className={styles.customized}>{t("permEditor.customized")}</span>}
                {!editable && <span className={styles.locked}>{t("permEditor.viewOnly")}</span>}
              </SectionTitle>
              {editable && customized && (
                <Button
                  tone="secondary" size="sm" disabled={busy}
                  onClick={() => { setResetError(null); setResetting(role); }}
                >
                  {t("permEditor.resetDefaults")}
                </Button>
              )}
            </div>
            {role === "admin" && !editable && (
              <p className={styles.roleNote}>{t("permEditor.adminFollows")}</p>
            )}
            <PermissionMatrixTable
              grouped={show == null}
              resources={areasWithBoxes(
                show ? draft.resources.filter(show) : draft.resources,
                draft.actions, allowed,
              )}
              available={allowed}
              actions={draft.actions}
              checked={(resource, action) => Boolean(draft.matrix[role]?.[resource]?.[action])}
              onToggle={(resource, action) =>
                update(role, resource, (row) => toggleMatrixCell(row, action, resource))}
              disabled={!editable}
              ariaContext={role}
              trailingColumn={{
                header: t("permEditor.all"),
                render: (resource) => {
                  const boxes = actionsFor(resource, draft.actions)
                    .filter((a) => allowed?.(resource, a) ?? true);
                  const all = boxes.every(
                    (a) => draft.matrix[role]?.[resource]?.[a],
                  );
                  return (
                    <Checkbox
                      checked={all}
                      disabled={!editable}
                      onChange={() => update(role, resource, (row) => {
                        const next = { ...row };
                        for (const a of boxes) next[a] = !all;
                        return next;
                      })}
                      aria-label={t("permEditor.allAria", { resource, role })}
                    />
                  );
                },
              }}
            />
          </Card>
        );
      })}

      {!readOnly && <FormActions guard={guard}>
        <Button
          tone="secondary"
          onClick={() => { if (data) setDraft(structuredClone(data)); }}
          disabled={!isDirty || busy}
        >
          {t("permEditor.discard")}
        </Button>
        <Button onClick={() => { void save(); }} busy={busy} disabled={!isDirty || busy}>
          {t("permEditor.save")}
        </Button>
      </FormActions>}

      <ConfirmDialog
        open={resetting != null}
        title={t("permEditor.resetTitle", { role: roleLabel(resetting ?? "").toLowerCase() })}
        message={t("permEditor.resetBody")}
        confirmLabel={t("permEditor.resetDefaults")}
        confirmTone="danger"
        busy={busy}
        error={resetError}
        onConfirm={() => { if (resetting) void resetRole(resetting); }}
        onCancel={() => setResetting(null)}
      />
    </>
  );
}
