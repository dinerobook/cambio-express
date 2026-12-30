import { useMyActivity } from "../api/account";
import { Card, InfoTip, PageHeader, PageShell } from "../components/ui";
import { AuditTable } from "../components/AuditTable";
import { auditFilters } from "../components/auditFilters";
import { useUrlFilterState } from "../lib/useUrlFilterState";
import { PageCrumbs } from "../components/PageCrumbs";
import { fmtNumber } from "../lib/formatters";
import { tn, useT } from "../i18n";

// /app/account/activity — cross-store per-user audit feed.
// Mirrors /app/admin/audit-log visually but is scoped to "things
// I did" across every store I've touched (handy for a multi-
// store cashier or an admin who works behind the counter).

export default function AccountActivity() {
  const t = useT();
  const filters = useUrlFilterState(
    { target: "", action: "" },
    { pageSizeKey: "my-activity" },
  );
  const { target, action } = filters.params;
  const { page, perPage } = filters;

  const { data, isLoading, isError, error, refetch } = useMyActivity({
    target, action, page, perPage,
  });

  return (
    <PageShell>

      <PageCrumbs />

      <PageHeader
        title={
          <>
            {t("audit.myTitle")}
            <InfoTip text={t("audit.myTip")} />
          </>
        }
        subtitle={data ? tn("audit.events", data.total, fmtNumber) : "—"}
      />

      <Card>
        <AuditTable
          controls={filters}
          filters={[
            ...auditFilters(),
          ]}
          who="store"
          rows={data?.rows}
          isLoading={isLoading} isError={isError} error={error}
          onRetry={() => { void refetch(); }}
          emptyTitle={t("audit.myEmpty")}
          page={data && {
            page: data.page, totalPages: data.total_pages, total: data.total,
            onPage: filters.setPage,
            perPage, onPerPage: filters.setPerPage,
          }}
        />
      </Card>

    </PageShell>
  );
}
