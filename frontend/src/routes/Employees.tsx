import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import {
  memberIsYours, refreshPeople, updateEmployee, useEmployees, type EmployeeRow,
} from "../api/employees";
import { useStoreInvites, type StoreInviteRow } from "../api/invites";
import { useApiErrorToast } from "../lib/useApiErrorToast";
import { canDo } from "../lib/access";
import { getCurrentIdentity } from "../lib/auth";
import { csvDate, formatDate } from "../lib/datetime";
import { csvMoney } from "../lib/csv";
import { fmtMoney2 } from "../lib/formatters";
import { pageOf, sortRows } from "../lib/pagination";
import { accountTypeLabel } from "../lib/permissions";
import { useAddPopup } from "../lib/useAddPopup";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import {
  Button, Card, ConfirmDialog, DataTable, PageHeader,
  PageShell, Pill, RowActions, useToast, type DataColumn, type RowActionItem, searchRows,
} from "../components/ui";
import { EmployeeFormModal } from "../components/EmployeeFormModal";
import { InviteModal } from "../components/InviteModal";
import { StoreInvites } from "../components/StoreInvites";
import { MemberJobDialog, type MemberJob } from "../components/StoreMember";
import { PageCrumbs } from "../components/PageCrumbs";
import { useT } from "../i18n";
import styles from "./Employees.module.css";
import { navWord } from "../i18n/navWords";

// /app/employees — everybody who works at the store, ONE list, each
// person once (owner, 2026-12-28: "banda ek hi bar banega, admin bhi ek
// terha ka employee hi ha"): Admins, employees, people with no login
// and people from other stores. A line is the person: their login, their
// waiting invite and their pay hang on it. Every case and its test:
// api/Modules/Admin/SCENARIOS.md.
//
// The roster comes whole (pickers across the app read the same
// endpoint), so sort and paging run here, in the URL like every list.

const SORT_KEYS: Record<string, (r: EmployeeRow) => string | number> = {
  name:   (r) => r.name,
  login:  (r) => r.login?.username ?? "",
  rate:   (r) => (r.payroll_enabled ? r.hourly_rate : -1),
  hired:  (r) => (r.payroll_enabled ? r.hired_on ?? "" : ""),
  status: (r) => (r.is_active ? 1 : 0),
};

export default function Employees() {
  const identity = getCurrentIdentity();
  const { data, isLoading, isError, error, refetch } = useEmployees();
  const invites = useStoreInvites();
  const filters = useUrlFilterState({ q: "" }, {
    pageSizeKey: "employees",
    defaultSort: { key: "name", direction: "asc" },
  });
  const qc = useQueryClient();
  const toast = useToast();
  const toastApiError = useApiErrorToast();
  const navigate = useNavigate();
  const t = useT();
  const [confirmRow, setConfirmRow] = useState<EmployeeRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [memberJob, setMemberJob] = useState<MemberJob | null>(null);
  // Add employee is a popup (owner, 2026-12-04); an old
  // /employees/new link lands here with ?add=1 and opens it.
  const add = useAddPopup("users.create");
  // Someone from outside the store joins by invite (owner,
  // 2026-12-04 / 2026-12-08): email + role, they accept.
  const [inviting, setInviting] = useState(false);

  async function toggleActive(row: EmployeeRow) {
    setBusy(true);
    try {
      await updateEmployee(row.id, { is_active: !row.is_active });
      toast({
        message: row.is_active
          ? t("employee.deactivated", { name: row.name })
          : t("employee.reactivated", { name: row.name }),
        tone: "success",
      });
      refreshPeople(qc);
    } catch (err) {
      toastApiError(err, t("employee.updateFailed"));
    } finally {
      setBusy(false);
      setConfirmRow(null);
    }
  }

  // An invite made for a person is on their own line, until it ends.
  const inviteOf = (r: EmployeeRow) => (r.login
    ? undefined : invites.data?.rows.find((i) => i.store_employee_id === r.id));
  const onALine = new Set((data?.rows ?? []).map((r) => inviteOf(r)?.id));

  function jobsOf(r: EmployeeRow): RowActionItem[] {
    // No access, no control: a login that outranks the viewer (an
    // Admin's, seen by an employee) gets no job here; the server
    // refuses it anyway.
    if (r.login?.from_other_store) {
      return memberIsYours(r.login) ? [
        {
          label: t("invite.changeRole"), perm: "users.update",
          onClick: () => setMemberJob({ kind: "role", person: r }),
        },
        {
          label: t("invite.removeHere"), perm: "users.update", tone: "danger",
          onClick: () => setMemberJob({ kind: "remove", person: r }),
        },
      ] : [];
    }
    if (r.login && !r.login.can_manage) return [];
    return [
      {
        // Deep-links the page's Login tab (E-3): "who can sign in" is
        // the most common reason to open somebody.
        label: r.login ? t("employee.manageAccess")
          : inviteOf(r) ? t("employee.seeInvite") : t("employee.addLogin"),
        perm: "users.update",
        onClick: () => navigate(`/employees/${r.id}/edit?tab=login`),
      },
      r.is_active
        ? {
            label: t("employee.deactivate"), tone: "danger",
            perm: "users.update",
            onClick: () => setConfirmRow(r),
            disabled: busy,
          }
        : {
            label: t("employee.reactivate"),
            perm: "users.update",
            onClick: () => { void toggleActive(r); },
            disabled: busy,
          },
    ];
  }

  const columns: DataColumn<EmployeeRow>[] = [
    { key: "name", header: t("common.name"), sortKey: "name", render: (r) => <strong>{r.name}</strong>,
      csv: (r) => r.name },
    { key: "login", header: t("employee.login"), sortKey: "login", render: (r) => <LoginCell row={r} invite={inviteOf(r)} />,
      csv: (r) => r.login?.username ?? "",
      words: (r) => [
        r.login ? accountTypeLabel(r.login.role) : inviteOf(r)?.email ?? t("employee.noLogin"),
        r.login?.store_role_name,
      ].filter(Boolean).join(" ") },
    {
      key: "rate", header: t("employee.rate"), sortKey: "rate", sortFirst: "desc",
      render: (r) => (!r.payroll_enabled
        ? <span className="ds-muted">{t("employee.notOnPayroll")}</span>
        : r.hourly_rate > 0 ? t("employee.perHour", { amount: fmtMoney2(r.hourly_rate) }) : "—"),
      csvHeader: t("employee.hourlyRate"),
      csv: (r) => (r.payroll_enabled && r.hourly_rate > 0 ? csvMoney(r.hourly_rate) : ""),
    },
    {
      key: "hired", header: t("employee.hired"), sortKey: "hired", sortFirst: "desc",
      kind: "date", render: (r) => (r.payroll_enabled && r.hired_on ? formatDate(r.hired_on) : "—"),
      csv: (r) => (r.payroll_enabled ? csvDate(r.hired_on) : ""),
    },
    {
      key: "status", header: t("common.status"), sortKey: "status", sortFirst: "desc",
      render: (r) => (
        <Pill tone={r.is_active ? "accent" : "neutral"}>
          {r.is_active ? t("common.active") : t("common.inactive")}
        </Pill>
      ),
      csv: (r) => (r.is_active ? t("common.active") : t("common.inactive")),
    },
    {
      key: "actions", header: "", label: "", align: "right",
      render: (r) => (
        <RowActions title={r.name} actions={jobsOf(r)} />
      ),
    },
  ];

  // Who may be here is the route table's call (users.read via
  // <Gate>), not a role check duplicated in the page.
  if (!identity) return null;

  const found = searchRows(data?.rows ?? [], columns, filters.params.q);
  const sorted = sortRows(found, SORT_KEYS, filters.sort?.key, filters.sort?.direction);
  const shown = pageOf(sorted, filters.page, filters.perPage);

  const addButton = (
    <Button perm="users.create" onClick={add.show}>{t("employee.add")}</Button>
  );

  return (
    <PageShell>
      <PageCrumbs />
      <PageHeader
        title={navWord("Employees")}
        actions={(
          <>
            <Button
              tone="secondary" perm="users.create"
              onClick={() => setInviting(true)}
            >
              {t("invite.button")}
            </Button>
            {addButton}
          </>
        )}
      />

      {add.open && <EmployeeFormModal onClose={add.close} />}
      {inviting && <InviteModal onClose={() => setInviting(false)} />}

      <Card>
        <DataTable
          columns={columns}
          rows={data ? shown.rows : undefined}
          rowKey={(r) => r.id}
          // The row opens the person (UI-STANDARDS §7 "Opening a row");
          // the row's menu keeps only the other jobs.
          onRowClick={canDo("users.update") ? (r) => navigate(`/employees/${r.id}/edit`) : undefined}
          rowLabel={(r) => t("common.openNamed", { name: r.name })}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          controls={filters} search={t("employee.search")}
          emptyTitle={t("employee.emptyTitle")}
          emptyBody={t("employee.emptyBody")}
          emptyCta={addButton}
          sort={filters.sort}
          page={{
            page: shown.page, totalPages: shown.totalPages, total: shown.total,
            onPage: filters.setPage,
            perPage: filters.perPage, onPerPage: filters.setPerPage,
          }}
          exportCsv={{
            filename: "employees",
            allRows: sorted,
            extraColumns: [
              { header: t("employee.accountType"), csv: (r) => (r.login ? accountTypeLabel(r.login.role) : "") },
            ],
          }}
        />
      </Card>

      <StoreInvites rows={(invites.data?.rows ?? []).filter((i) => !onALine.has(i.id))} />
      <MemberJobDialog job={memberJob} onClose={() => setMemberJob(null)} />

      <ConfirmDialog
        open={confirmRow != null}
        title={t("employee.deactivateTitle")}
        message={t("employee.deactivateBody", { name: confirmRow?.name ?? t("employee.thisEmployee") })}
        confirmLabel={t("employee.deactivate")}
        confirmTone="danger"
        busy={busy}
        onConfirm={() => { if (confirmRow) void toggleActive(confirmRow); }}
        onCancel={() => setConfirmRow(null)}
      />
    </PageShell>
  );
}

function LoginCell({ row: r, invite }: { row: EmployeeRow; invite?: StoreInviteRow }) {
  const t = useT();
  const login = r.login;
  if (!login && !invite) return <Pill tone="neutral">{t("employee.noLogin")}</Pill>;
  return (
    <div className={styles.login}>
      {!login && invite && (
        <>
          {invite.status === "expired"
            ? <Pill tone="neutral">{t("employee.inviteExpired")}</Pill>
            : <Pill tone="warning">{t("employee.invitePending")}</Pill>}
          <span>{invite.email}</span>
        </>
      )}
      {login && (
        <>
          <Pill tone={login.role === "employee" ? "neutral" : "accent"}>
            {accountTypeLabel(login.role)}
          </Pill>
          {/* Nobody typed their name: the line says it once already. */}
          {login.username !== r.name && <span>{login.username}</span>}
          {/* Name the saved role when there is one — "Shift lead" says
              more than "Custom access" (R-3). */}
          {login.store_role_name
            ? <Pill tone="accent">{login.store_role_name}</Pill>
            : login.has_custom_permissions
              && <Pill tone="neutral">{t("employee.customAccess")}</Pill>}
          {login.from_other_store
            && <Pill tone="neutral">{t("employee.fromOtherStore")}</Pill>}
          {!login.is_active && <Pill tone="neutral">{t("employee.loginInactive")}</Pill>}
        </>
      )}
    </div>
  );
}
