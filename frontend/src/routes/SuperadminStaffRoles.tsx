import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  STAFF_KEYS, deleteStaffRole, useStaffRoles, type StaffRoleRow,
} from "../api/staff";
import {
  ButtonLink, Card, ConfirmDialog, DataTable, ErrorState, Loading,
  PageHeader, PageShell, Pill, RowActions, useToast,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { resourceLabel } from "../components/PermissionMatrixTable";
import { TeamTabs } from "../components/TeamTabs";
import { apiErrorMessage } from "../lib/api";
import { fmtNumber } from "../lib/formatters";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { t as translate, useT } from "../i18n";
import { navWord } from "../i18n/navWords";
import styles from "./SuperadminStaff.module.css";

// /app/superadmin/staff/roles — the staff roles: a name and the
// superadmin features it allows. A role is deleted only once nobody
// has it, and a staff user deletes only roles they (or the staff
// below them) made.

export default function SuperadminStaffRoles() {
  const t = useT();
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const roles = useStaffRoles();
  const [deleting, setDeleting] = useState<StaffRoleRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  // In the address: Back from a row finds the list as it was.
  const found = useUrlFilterState({ q: "" });
  const newButton = (
    <ButtonLink tone="primary" to="/superadmin/staff/roles/new" perm="sa_staff_roles.create">
      {t("staffRoles.new")}
    </ButtonLink>
  );
  const head = (
    <>
      <PageCrumbs />
      <PageHeader title={navWord("Team")} tip={t("staffRoles.subtitle")} actions={newButton} />
      <TeamTabs />
    </>
  );

  if (roles.isLoading) return <PageShell>{head}<Loading /></PageShell>;
  if (roles.isError || !roles.data) {
    return (
      <PageShell>
        {head}
        <ErrorState
          message={apiErrorMessage(roles.error, t("staffRoles.loadFailed"))}
          onRetry={() => { void roles.refetch(); }}
          busy={roles.isFetching}
        />
      </PageShell>
    );
  }

  async function onDelete() {
    if (!deleting) return;
    setBusy(true);
    setDeleteError(null);
    try {
      await deleteStaffRole(deleting.id);
      await qc.invalidateQueries({ queryKey: STAFF_KEYS.roles });
      toast({ message: t("staffRoles.deleted", { name: deleting.name }), tone: "success" });
      setDeleting(null);
    } catch (err) {
      setDeleteError(apiErrorMessage(err, t("staffRoles.deleteFailed")));
    } finally {
      setBusy(false);
    }
  }

  const list = roles.data.roles;
  return (
    <PageShell>
      {head}
      <Card>
        <DataTable
          columns={[
            {
              key: "name", header: t("staffRoles.colRole"),
              render: (r) => (
                <span className={styles.name}>
                  {r.name}
                  {r.is_mine && <Pill tone="info">{t("staffRoles.yours")}</Pill>}
                </span>
              ),
            },
            { key: "people", header: t("staffRoles.colPeople"), align: "right", render: (r) => fmtNumber(r.members) },
            {
              key: "perms", header: t("staffRoles.colPermissions"),
              render: (r) => <span className={styles.meta}>{featureSummary(r.grants)}</span>,
            },
            {
              key: "by", header: t("staff.colMadeBy"),
              render: (r) => <span className={styles.meta}>{r.created_by_name || "—"}</span>,
            },
            {
              key: "actions", header: "", label: "", align: "right",
              render: (r) => (
                <RowActions
                  title={r.name}
                  actions={[{
                    label: t("staffRoles.delete"),
                    perm: "sa_staff_roles.delete",
                    tone: "danger",
                    hidden: !r.can_delete,
                    onClick: () => { setDeleteError(null); setDeleting(r); },
                  }]}
                />
              ),
            },
          ]}
          rows={list}
          rowKey={(r) => r.id}
          controls={found}
          // The row opens the role; its page shows it read-only for
          // the role you are in (UI-STANDARDS §7 "Opening a row").
          onRowClick={(r) => navigate(`/superadmin/staff/roles/${r.id}`)}
          rowLabel={(r) => t("common.openNamed", { name: r.name })}
          emptyTitle={t("staffRoles.none")}
          emptyBody={t("staffRoles.noneBody")}
        />
      </Card>

      <ConfirmDialog
        open={deleting != null}
        title={t("staffRoles.deleteTitle", { name: deleting?.name ?? "" })}
        message={t("staffRoles.deleteMessage")}
        confirmLabel={t("staffRoles.delete")}
        confirmTone="danger"
        busy={busy}
        error={deleteError}
        onConfirm={() => { void onDelete(); }}
        onCancel={() => setDeleting(null)}
      />
    </PageShell>
  );
}

/** A role's features by name: the first two and a count of the rest
 *  ("Stores, Tickets +2"), so the list says what a role opens without
 *  opening it. Areas keep the order the role's grants list them. */
function featureSummary(grants: string[]): string {
  const areas: string[] = [];
  for (const g of grants) {
    const area = g.split(".")[0];
    if (area && !areas.includes(area)) areas.push(area);
  }
  if (areas.length === 0) return translate("staffRoles.noFeatures");
  const shown = areas.slice(0, 2).map(resourceLabel).join(", ");
  return areas.length > 2 ? `${shown} +${fmtNumber(areas.length - 2)}` : shown;
}
