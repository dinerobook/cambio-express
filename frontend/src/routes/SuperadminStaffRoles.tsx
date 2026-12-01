import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";

import {
  STAFF_KEYS, deleteStaffRole, useStaffRoles, type StaffRoleRow,
} from "../api/staff";
import {
  ButtonLink, Card, ConfirmDialog, EmptyState, ErrorState, Loading,
  PageHeader, PageShell, Pill, RowActions, useToast,
} from "../components/ui";
import { PageCrumbs } from "../components/PageCrumbs";
import { StaffTabs } from "../components/StaffTabs";
import { apiErrorMessage } from "../lib/api";
import { fmtNumber } from "../lib/formatters";
import { tn, useT } from "../i18n";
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

  const newButton = (
    <ButtonLink tone="primary" to="/superadmin/staff/roles/new" perm="sa_staff_roles.create">
      {t("staffRoles.new")}
    </ButtonLink>
  );
  const head = (
    <>
      <PageCrumbs />
      <PageHeader title={navWord("Staff")} subtitle={t("staffRoles.subtitle")} actions={newButton} />
      <StaffTabs />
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
      <Card padding="0">
        {list.length === 0 ? (
          <EmptyState title={t("staffRoles.none")} body={t("staffRoles.noneBody")} cta={newButton} />
        ) : (
          <ul className={styles.list}>
            {list.map((r) => (
              <li key={r.id} className={styles.item}>
                <div className={styles.main}>
                  <span className={styles.name}>
                    {r.name}
                    {r.is_mine && <Pill tone="info">{t("staffRoles.yours")}</Pill>}
                  </span>
                  <span className={styles.meta}>
                    {[
                      tn("staffRoles.people", r.members, fmtNumber),
                      tn("staffRoles.permissions", r.grants.length, fmtNumber),
                      r.created_by_name ? t("staff.madeBy", { name: r.created_by_name }) : "",
                    ].filter(Boolean).join(" · ")}
                  </span>
                </div>
                <RowActions
                  title={r.name}
                  actions={[
                    {
                      label: r.is_mine ? t("staffRoles.view") : t("staffRoles.edit"),
                      perm: "sa_staff_roles.read",
                      onClick: () => navigate(`/superadmin/staff/roles/${r.id}`),
                    },
                    {
                      label: t("staffRoles.delete"),
                      perm: "sa_staff_roles.delete",
                      tone: "danger",
                      hidden: !r.can_delete,
                      onClick: () => { setDeleteError(null); setDeleting(r); },
                    },
                  ]}
                />
              </li>
            ))}
          </ul>
        )}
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
