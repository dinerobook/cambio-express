import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import { useAdminUsers, type AdminUserRow } from "../api/admin";
import {
  deleteAccessRole, useAccessRoles, useBuiltinRoles,
  type AccessRole, type PermMatrix, roleLabel,
} from "../api/roles";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import {
  actionsFor, adminBoxes, areasWithBoxes, hasPermission, onlyAllowed,
} from "../lib/permissions";
import { areasGranted } from "../lib/roleTemplates";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  actionLabel, actionShort, groupResources, resourceLabel,
} from "../components/PermissionMatrixTable";
import {
  Button, ButtonLink, Card, ConfirmDialog, DataTable, EmptyState, ErrorState,
  Loading, Modal, ModalActions, PageHeader, PageShell, Pill, RowActions,
  Section, TabsBar, TabsLink, Table, tdStyle, useToast,
} from "../components/ui";
import styles from "./RolesAccess.module.css";
import { PageCrumbs } from "../components/PageCrumbs";
import { tn, useT } from "../i18n";
import { navWord } from "../i18n/navWords";

// Team → Roles & access. ONE place that says what each kind of
// person here can do: the two built-in roles (Admin / Employee —
// the store's defaults), the store's saved roles, and the people
// whose access was set by hand. Before this page those lived in
// three places (Team → Permissions, the bottom of Employees, and a
// grid inside every person's login form), and the login form grew
// a row for every area the product added.
//
// Two tabs, both compact: "Roles" lists one row per role; "Access
// by area" draws every area against every role, read-only, so
// "who can delete transfers?" is one look rather than N role
// pages. Editing a role happens on its own page (RoleEdit).

// The one built-in role: the store's Admin (every box of its
// modules). Employee and Accountant are ordinary saved roles (owner,
// 2026-12-08), listed with the rest.
const BUILTIN_ROLES = ["admin"];

interface RoleColumn {
  key: string;
  name: string;
  builtin: boolean;
  matrix: PermMatrix;
}

/** A person with no saved role and no hand-set grid follows the
 *  built-in role of their account type. */
function followsBuiltin(u: AdminUserRow): boolean {
  return u.store_role_id == null && !u.has_custom_permissions;
}

function personLabel(u: AdminUserRow): string {
  return u.full_name || u.username;
}

function peoplePill(n: number) {
  return (
    <Pill tone={n > 0 ? "accent" : "neutral"}>
      {tn("roles.people", n)}
    </Pill>
  );
}

export default function RolesAccess({
  view = "roles",
}: {
  view?: "roles" | "area";
}) {
  const navigate = useNavigate();
  // In the address: Back from a row finds the list as it was.
  const found = useUrlFilterState({ q: "" });
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const t = useT();
  const saved = useAccessRoles();
  // The built-in defaults sit behind settings.read; without it the
  // page still works for saved roles, it just can't show them.
  const builtin = useBuiltinRoles(hasPermission("roles", "read"));
  const users = useAdminUsers();
  const [confirmDelete, setConfirmDelete] = useState<AccessRole | null>(null);
  const [busy, setBusy] = useState(false);

  async function remove(role: AccessRole) {
    setBusy(true);
    try {
      const res = await deleteAccessRole(role.id);
      void qc.invalidateQueries({ queryKey: ["admin", "roles"] });
      void qc.invalidateQueries({ queryKey: ["admin", "users"] });
      toast({ message: t("roles.deleted", { name: res.deleted }), tone: "success" });
    } catch (err) {
      toastApiError(err, t("roles.deleteFailed"));
    } finally {
      setBusy(false);
      setConfirmDelete(null);
    }
  }

  // The people who still have a saved role, by name.
  function holdersOf(role: AccessRole | null): string[] {
    if (role == null) return [];
    return (users.data?.rows ?? [])
      .filter((u) => u.store_role_id === role.id)
      .map((u) => u.full_name || u.username);
  }

  // Only the areas the store's Admin has (owner, 2026-12-06). A box a
  // role was given before the Admin's was taken back opens nothing, so it
  // is not drawn or counted.
  const allowed = adminBoxes(saved.data?.admin_grants);
  const resources = areasWithBoxes(
    saved.data?.resources ?? builtin.data?.resources ?? [],
    saved.data?.actions ?? builtin.data?.actions ?? [],
    allowed,
  );
  const people = (users.data?.rows ?? []).filter((u) => u.is_active);
  // People with access of their own, and employee logins that follow
  // no role yet (made before roles were required): both are given a
  // role from here.
  const custom = people.filter(
    (u) => u.store_role_id == null
      && (u.has_custom_permissions || (u.role !== "admin" && followsBuiltin(u))),
  );

  const builtinColumns: RoleColumn[] = (builtin.data?.roles ?? [])
    .filter((r) => BUILTIN_ROLES.includes(r))
    .map((r) => ({
      key: r,
      name: roleLabel(r),
      builtin: true,
      matrix: onlyAllowed(builtin.data?.matrix[r] ?? {}, allowed),
    }));
  const savedColumns: RoleColumn[] = (saved.data?.roles ?? []).map((r) => ({
    key: String(r.id),
    name: r.name,
    builtin: false,
    matrix: onlyAllowed(r.matrix, allowed),
  }));

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={navWord("Roles & access")}
        tip={t("roles.subtitle")}
        actions={
          <ButtonLink tone="primary" to="/team/roles/new" perm="roles.create">
            {t("roles.add")}
          </ButtonLink>
        }
      />

      <TabsBar>
        <TabsLink to="/team/roles" end>{t("roles.tabRoles")}</TabsLink>
        <TabsLink to="/team/roles/by-area">{t("roles.tabByArea")}</TabsLink>
      </TabsBar>

      {(saved.isLoading || builtin.isLoading) && <Loading />}
      {saved.isError && (
        <ErrorState
          message={t("roles.loadFailed")}
          onRetry={() => { void saved.refetch(); }}
        />
      )}

      {saved.data && view === "roles" && (
        <>
          <Card>
            <DataTable
              columns={[
                {
                  key: "role", header: t("employee.role"),
                  render: (row) => (row.kind === "builtin" ? (
                    <>{row.name}{" "}<Pill tone="neutral">{t("roles.builtin")}</Pill></>
                  ) : row.name),
                },
                { key: "people", header: t("roles.colPeople"), render: (row) => peoplePill(row.people) },
                {
                  key: "areas", header: t("roles.colAreas"),
                  render: (row) => (
                    <span className={styles.num}>
                      {t("roles.areasOf", { granted: areasGranted(row.matrix), total: resources.length })}
                    </span>
                  ),
                },
                {
                  key: "actions", header: "", label: "", align: "right",
                  render: (row) => (
                    <RowActions
                      title={row.name}
                      actions={[
                        {
                          label: t("roles.duplicate"),
                          perm: "roles.create",
                          onClick: () => navigate(`/team/roles/new?copy=${row.id}`),
                        },
                        ...(row.kind === "custom" ? [{
                          label: t("roles.delete"),
                          perm: "roles.delete",
                          tone: "danger" as const,
                          onClick: () => setConfirmDelete(row.role),
                        }] : []),
                      ]}
                    />
                  ),
                },
              ]}
              rows={[
                ...builtinColumns.map((col) => ({
                  kind: "builtin" as const, id: col.key, name: col.name, matrix: col.matrix,
                  people: people.filter((u) => u.role === col.key && followsBuiltin(u)).length,
                  role: null,
                })),
                ...saved.data.roles.map((r) => ({
                  kind: "custom" as const, id: String(r.id), name: r.name,
                  matrix: onlyAllowed(r.matrix, allowed),
                  people: r.member_count, role: r,
                })),
              ]}
              rowKey={(row) => `${row.kind}-${row.id}`}
              controls={found}
              // The row opens the role (UI-STANDARDS §7 "Opening a row"):
              // to edit, or to view a built-in this store may not change.
              onRowClick={(row) => navigate(`/team/roles/${row.id}`)}
              rowLabel={(row) => t("common.openNamed", { name: row.name })}
              emptyTitle={t("roles.emptyTitle")}
            />
            {saved.data.roles.length === 0 && (
              <EmptyState
                title={t("roles.emptyTitle")}
                body={t("roles.emptyBody")}
              />
            )}
          </Card>

          {custom.length > 0 && (
            <Section title={t("roles.customTitle")} tip={t("roles.customBody")}>
              <Card>
                <Table>
                  <tbody>
                    {custom.map((u) => (
                      <tr key={u.id}>
                        <td style={tdStyle}>
                          {personLabel(u)}{" "}
                          <Pill tone="warning">
                            {u.has_custom_permissions ? t("roles.customPill") : t("roles.noRolePill")}
                          </Pill>
                        </td>
                        <td style={{ ...tdStyle, textAlign: "right" }}>
                          <RowActions
                            title={personLabel(u)}
                            actions={[
                              {
                                label: t("roles.saveAsRole"),
                                perm: "roles.create",
                                tone: "primary",
                                onClick: () => navigate(
                                  `/team/roles/new?from_user=${u.id}`,
                                ),
                              },
                              {
                                label: t("roles.editAccess"),
                                perm: "users.update",
                                onClick: () => navigate(
                                  `/admin/users/${u.id}/edit`,
                                ),
                              },
                            ]}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </Card>
            </Section>
          )}
        </>
      )}

      {saved.data && view === "area" && (
        <AccessByArea
          resources={resources}
          actions={saved.data.actions}
          columns={[...builtinColumns, ...savedColumns]}
        />
      )}

      {/* A role still given to someone cannot be deleted (owner,
          2026-12-04): say who has it instead of offering Delete. */}
      <Modal
        open={confirmDelete != null && (confirmDelete.member_count ?? 0) > 0}
        onClose={() => setConfirmDelete(null)}
        title={t("roles.cannotDeleteTitle", { name: confirmDelete?.name ?? "" })}
        actions={
          <ModalActions>
            <Button tone="secondary" onClick={() => setConfirmDelete(null)}>
              {t("common.close")}
            </Button>
          </ModalActions>
        }
      >
        <p>
          {t("roles.stillGivenTo", {
            names: holdersOf(confirmDelete).join(", ") || String(confirmDelete?.member_count ?? 0),
          })}
        </p>
      </Modal>
      <ConfirmDialog
        open={confirmDelete != null && (confirmDelete.member_count ?? 0) === 0}
        title={t("roles.deleteTitle", { name: confirmDelete?.name ?? "" })}
        confirmTone="danger"
        message={t("roles.deleteNobody")}
        confirmLabel={t("roles.deleteRole")}
        busy={busy}
        onConfirm={() => { if (confirmDelete) void remove(confirmDelete); }}
        onCancel={() => setConfirmDelete(null)}
      />
    </PageShell>
  );
}

/** Every area × every role, read-only. Each cell is four small
 *  letters (C V E D) lit for what the role grants; a single-switch
 *  area (Lock / unlock days) shows its one letter. */
function AccessByArea({
  resources, actions, columns,
}: {
  resources: string[];
  actions: string[];
  columns: RoleColumn[];
}) {
  const t = useT();
  return (
    <Card>
      <div className="ds-table-scroll">
        <table className={styles.areaTable}>
          <thead>
            <tr>
              <th>{t("userForm.area")}</th>
              {columns.map((c) => <th key={c.key}>{c.name}</th>)}
            </tr>
          </thead>
          <tbody>
            {groupResources(resources).map((group) => [
              <tr key={`g-${group.key}`} className={styles.groupRow}>
                <td colSpan={columns.length + 1}>{group.title}</td>
              </tr>,
              ...group.resources.map((res) => (
                <tr key={res}>
                  <td>{resourceLabel(res)}</td>
                  {columns.map((c) => (
                    <td key={c.key}>
                      <span className={styles.chips}>
                        {actionsFor(res, actions).map((a) => {
                          const on = c.matrix[res]?.[a] ?? false;
                          const label = actionLabel(a);
                          const yesNo = on ? t("roles.yes") : t("roles.no");
                          return (
                            <span
                              key={a}
                              className={on ? styles.chipOn : styles.chip}
                              title={`${label}: ${yesNo}`}
                              aria-label={`${c.name}, ${resourceLabel(res)}, ${label}: ${yesNo}`}
                            >
                              {actionShort(a)}
                            </span>
                          );
                        })}
                      </span>
                    </td>
                  ))}
                </tr>
              )),
            ])}
          </tbody>
        </table>
      </div>
      <p className={styles.legend}>
        {actions.map((a) => `${actionShort(a)} ${actionLabel(a).toLowerCase()}`).join(" · ")}
      </p>
    </Card>
  );
}
