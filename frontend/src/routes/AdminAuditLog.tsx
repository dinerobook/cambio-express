import { fetchAdminAuditLog, useAdminAuditLog } from "../api/admin";
import { Card, InfoTip, PageHeader, PageShell } from "../components/ui";
import { roleLabel } from "../api/roles";
import { useHasMsb } from "../lib/useHasMsb";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { AuditTable } from "../components/AuditTable";
import { useAuditFilters } from "../components/auditFilters";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import { tn, useT } from "../i18n";

// /app/admin/audit-log — merged operator + transfer audit feed
// for the JWT principal's store. Filters and page live in the URL
// so the page is shareable; rows per page is the viewer's choice.

export default function AdminAuditLog() {
  const t = useT();
  const msb = useHasMsb();
  const filters = useUrlFilterState(
    { target: "", action: "", user: "" },
    { pageSizeKey: "admin-audit-log" },
  );
  const { target, action, user } = filters.params;
  const { page, perPage } = filters;
  const audit = useAuditFilters(target);

  const { data, isLoading, isError, error, refetch } = useAdminAuditLog(
    page, target, action, user, perPage,
  );

  return (
    <PageShell>

      <PageCrumbs />

      <PageHeader
        title={
          <>
            {t("audit.logTitle")}
            <InfoTip text={t(msb ? "audit.logTip" : "audit.logTipShop")} />
          </>
        }
        subtitle={data ? tn("audit.events", data.total, fmtNumber) : "—"}
      />

      <Card>
        <AuditTable
          controls={filters}
          filters={[
            ...audit,
            {
              key: "user", label: t("audit.user"),
              options: (data?.store_users ?? []).map((u) => ({
                value: String(u.id),
                label: u.role !== "admin" ? `${u.label} (${roleLabel(u.role)})` : u.label,
              })),
            },
          ]}
          rows={data?.rows}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          emptyTitle={t("audit.logEmpty")}
          page={data && {
            page: data.page, totalPages: data.total_pages, total: data.total,
            onPage: filters.setPage,
            perPage, onPerPage: filters.setPerPage,
          }}
          exportCsv={{
            filename: "audit-log",
            fetchPage: (p, n) => fetchAdminAuditLog(p, target, action, user, n),
          }}
        />
      </Card>

    </PageShell>
  );
}
